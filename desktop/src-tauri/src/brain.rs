use serde::Deserialize;
use serde_json::json;
use std::io::{BufRead, BufReader};
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::{Arc, Mutex};
use std::time::Duration;

#[derive(Deserialize, Clone)]
struct Ready {
    port: u16,
    token: String,
}

#[derive(Default)]
struct State {
    ready: Option<Ready>,
    error: Option<String>,
    child: Option<Child>,
}

pub struct Brain {
    state: Mutex<State>,
    client: reqwest::Client,
}

impl Brain {
    pub fn new() -> Self {
        let client = reqwest::Client::builder()
            .no_proxy()
            .timeout(Duration::from_secs(180))
            .build()
            .expect("http client");
        Brain {
            state: Mutex::new(State::default()),
            client,
        }
    }

    fn command() -> Command {
        let mut cmd = if let Ok(exe) = std::env::var("NIKKI_BRAIN_EXE") {
            let mut c = Command::new(exe);
            c.arg("--api-only");
            c
        } else {
            let root = std::env::var("NIKKI_ROOT")
                .map(PathBuf::from)
                .unwrap_or_else(|_| PathBuf::from(".."));
            let python = std::env::var("NIKKI_PYTHON").unwrap_or_else(|_| "python".into());
            let mut c = Command::new(python);
            c.arg(root.join("main.py")).arg("--api-only").current_dir(root);
            c
        };
        cmd.stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null());
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            cmd.creation_flags(0x0800_0000);
        }
        cmd
    }

    pub fn spawn_in_background(self: Arc<Self>) {
        std::thread::spawn(move || {
            let mut child = match Self::command().spawn() {
                Ok(c) => c,
                Err(e) => {
                    self.state.lock().unwrap().error = Some(format!("could not start the brain: {e}"));
                    return;
                }
            };
            let stdout = child.stdout.take();
            self.state.lock().unwrap().child = Some(child);
            let Some(stdout) = stdout else { return };
            for line in BufReader::new(stdout).lines().map_while(Result::ok) {
                if let Ok(ready) = serde_json::from_str::<Ready>(&line) {
                    self.state.lock().unwrap().ready = Some(ready);
                    return;
                }
            }
            self.state.lock().unwrap().error = Some("the brain exited before it was ready".into());
        });
    }

    pub fn status(&self) -> serde_json::Value {
        let s = self.state.lock().unwrap();
        json!({
            "ready": s.ready.is_some(),
            "port": s.ready.as_ref().map(|r| r.port),
            "error": s.error,
        })
    }

    pub async fn chat(&self, text: &str) -> Result<String, String> {
        let ready = self
            .state
            .lock()
            .unwrap()
            .ready
            .clone()
            .ok_or_else(|| "Nikki is still waking up".to_string())?;
        let resp = self
            .client
            .post(format!("http://127.0.0.1:{}/v1/chat", ready.port))
            .bearer_auth(&ready.token)
            .json(&json!({ "text": text }))
            .send()
            .await
            .map_err(|e| e.to_string())?;
        if !resp.status().is_success() {
            return Err(format!("Nikki answered with {}", resp.status()));
        }
        let body: serde_json::Value = resp.json().await.map_err(|e| e.to_string())?;
        Ok(body["reply"].as_str().unwrap_or("").to_string())
    }

    pub fn stop(&self) {
        if let Some(mut child) = self.state.lock().unwrap().child.take() {
            let _ = child.kill();
            let _ = child.wait();
        }
    }
}
