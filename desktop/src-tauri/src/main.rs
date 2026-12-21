#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod brain;

use brain::Brain;
use std::sync::Arc;
use tauri::{
    menu::{Menu, MenuItem},
    tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent},
    AppHandle, Manager, State, WindowEvent,
};

#[tauri::command]
fn status(brain: State<'_, Arc<Brain>>) -> serde_json::Value {
    brain.status()
}

#[tauri::command]
async fn chat(text: String, brain: State<'_, Arc<Brain>>) -> Result<String, String> {
    brain.chat(&text).await
}

fn show_main(app: &AppHandle) {
    if let Some(win) = app.get_webview_window("main") {
        let _ = win.show();
        let _ = win.unminimize();
        let _ = win.set_focus();
    }
}

fn main() {
    let brain = Arc::new(Brain::new());
    let app = tauri::Builder::default()
        .manage(brain.clone())
        .invoke_handler(tauri::generate_handler![status, chat])
        .setup(|app| {
            let open = MenuItem::with_id(app, "open", "Open Nikki", true, None::<&str>)?;
            let quit = MenuItem::with_id(app, "quit", "Quit", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&open, &quit])?;
            let mut tray = TrayIconBuilder::new()
                .tooltip("Nikki")
                .menu(&menu)
                .show_menu_on_left_click(false)
                .on_menu_event(|app, event| match event.id.as_ref() {
                    "open" => show_main(app),
                    "quit" => app.exit(0),
                    _ => {}
                })
                .on_tray_icon_event(|tray, event| {
                    if let TrayIconEvent::Click {
                        button: MouseButton::Left,
                        button_state: MouseButtonState::Up,
                        ..
                    } = event
                    {
                        show_main(tray.app_handle());
                    }
                });
            if let Some(icon) = app.default_window_icon() {
                tray = tray.icon(icon.clone());
            }
            tray.build(app)?;
            let brain = app.state::<Arc<Brain>>().inner().clone();
            brain.spawn_in_background();
            Ok(())
        })
        .on_window_event(|window, event| {
            if let WindowEvent::CloseRequested { api, .. } = event {
                api.prevent_close();
                let _ = window.hide();
            }
        })
        .build(tauri::generate_context!())
        .expect("failed to build the Nikki shell");

    app.run(move |_app, event| {
        if let tauri::RunEvent::Exit = event {
            brain.stop();
        }
    });
}
