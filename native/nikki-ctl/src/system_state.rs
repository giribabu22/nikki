use serde_json::{json, Value};

#[derive(Debug, Clone, Default, PartialEq)]
pub(crate) struct Media {
    pub playing: bool,
    pub track: String,
    pub position_ms: i64,
}

#[derive(Debug, Clone, Default, PartialEq)]
pub(crate) struct SystemState {
    pub volume: Option<i32>,
    pub muted: Option<bool>,
    pub media: Option<Media>,
}

impl SystemState {
    pub(crate) fn report(&self, sent: bool, verified: bool) -> Value {
        json!({
            "sent": sent,
            "verified": verified,
            "volume": self.volume,
            "muted": self.muted,
            "playing": self.media.as_ref().map(|m| m.playing),
            "message": if verified { "System state confirmed." } else { "System state was not confirmed." },
        })
    }
}

pub(crate) fn already_done(key: &str, before: &SystemState) -> bool {
    match key {
        "media_play" => before.media.as_ref().is_some_and(|m| m.playing),
        "media_pause" => before.media.as_ref().is_some_and(|m| !m.playing),
        _ => false,
    }
}

pub(crate) fn confirmed(key: &str, before: &SystemState, after: &SystemState) -> bool {
    let media = before.media.as_ref().zip(after.media.as_ref());
    match key {
        "volume_up" => before.volume.zip(after.volume).is_some_and(|(b, a)| a > b || a >= 100),
        "volume_down" => before.volume.zip(after.volume).is_some_and(|(b, a)| a < b || a <= 0),
        "volume_mute" => before.muted.zip(after.muted).is_some_and(|(b, a)| a != b),
        "media_play" => after.media.as_ref().is_some_and(|m| m.playing),
        "media_pause" => after.media.as_ref().is_some_and(|m| !m.playing),
        "media_play_pause" => media.is_some_and(|(b, a)| a.playing != b.playing),
        "media_stop" => before.media.is_some() && after.media.as_ref().is_none_or(|m| !m.playing),
        "media_next" => media.is_some_and(|(b, a)| !a.track.is_empty() && a.track != b.track),
        "media_previous" => media.is_some_and(|(b, a)| (!a.track.is_empty() && a.track != b.track) || a.position_ms + 1000 < b.position_ms),
        _ => false,
    }
}

#[cfg(windows)]
pub(crate) fn read(key: &str) -> SystemState {
    use windows::Win32::System::Com::{CoInitializeEx, CoUninitialize, COINIT_MULTITHREADED};
    let started = unsafe { CoInitializeEx(None, COINIT_MULTITHREADED) }.is_ok();
    let state = if key.starts_with("volume_") {
        let (volume, muted) = read_volume().map_or((None, None), |(v, m)| (Some(v), Some(m)));
        SystemState { volume, muted, media: None }
    } else {
        SystemState { media: read_media().ok(), ..Default::default() }
    };
    if started {
        unsafe { CoUninitialize() };
    }
    state
}

#[cfg(not(windows))]
pub(crate) fn read(_key: &str) -> SystemState {
    SystemState::default()
}

pub(crate) fn read_all() -> SystemState {
    #[cfg(windows)]
    {
        use windows::Win32::System::Com::{CoInitializeEx, CoUninitialize, COINIT_MULTITHREADED};
        let started = unsafe { CoInitializeEx(None, COINIT_MULTITHREADED) }.is_ok();
        let (volume, muted) = read_volume().map_or((None, None), |(v, m)| (Some(v), Some(m)));
        let media = read_media().ok();
        if started {
            unsafe { CoUninitialize() };
        }
        SystemState { volume, muted, media }
    }
    #[cfg(not(windows))]
    {
        SystemState::default()
    }
}

pub(crate) fn set_volume(percent: u8) -> SystemState {
    #[cfg(windows)]
    {
        use windows::Win32::System::Com::{CoInitializeEx, CoUninitialize, COINIT_MULTITHREADED};
        let started = unsafe { CoInitializeEx(None, COINIT_MULTITHREADED) }.is_ok();
        let target = f32::from(percent.min(100)) / 100.0;
        let _ = write_volume(target);
        let (volume, muted) = read_volume().map_or((None, None), |(v, m)| (Some(v), Some(m)));
        if started {
            unsafe { CoUninitialize() };
        }
        SystemState { volume, muted, media: None }
    }
    #[cfg(not(windows))]
    {
        let _ = percent;
        SystemState::default()
    }
}

pub(crate) fn set_mute(muted: bool) -> SystemState {
    #[cfg(windows)]
    {
        use windows::Win32::System::Com::{CoInitializeEx, CoUninitialize, COINIT_MULTITHREADED};
        let started = unsafe { CoInitializeEx(None, COINIT_MULTITHREADED) }.is_ok();
        let _ = write_mute(muted);
        let (volume, actual_muted) = read_volume().map_or((None, None), |(v, m)| (Some(v), Some(m)));
        if started {
            unsafe { CoUninitialize() };
        }
        SystemState { volume, muted: actual_muted, media: None }
    }
    #[cfg(not(windows))]
    {
        let _ = muted;
        SystemState::default()
    }
}

pub(crate) fn volume_matches(target: u8, state: &SystemState) -> bool {
    state.volume.is_some_and(|v| (v - i32::from(target)).abs() <= 1)
}

pub(crate) fn mute_matches(target: bool, state: &SystemState) -> bool {
    state.muted == Some(target)
}

#[cfg(windows)]
fn endpoint_volume() -> windows::core::Result<windows::Win32::Media::Audio::Endpoints::IAudioEndpointVolume> {
    use windows::Win32::Media::Audio::Endpoints::IAudioEndpointVolume;
    use windows::Win32::Media::Audio::{eMultimedia, eRender, IMMDeviceEnumerator, MMDeviceEnumerator};
    use windows::Win32::System::Com::{CoCreateInstance, CLSCTX_ALL};
    unsafe {
        let devices: IMMDeviceEnumerator = CoCreateInstance(&MMDeviceEnumerator, None, CLSCTX_ALL)?;
        devices.GetDefaultAudioEndpoint(eRender, eMultimedia)?.Activate::<IAudioEndpointVolume>(CLSCTX_ALL, None)
    }
}

#[cfg(windows)]
fn read_volume() -> windows::core::Result<(i32, bool)> {
    let endpoint = endpoint_volume()?;
    unsafe {
        Ok(((endpoint.GetMasterVolumeLevelScalar()? * 100.0).round() as i32, endpoint.GetMute()?.as_bool()))
    }
}

#[cfg(windows)]
fn write_volume(scalar: f32) -> windows::core::Result<()> {
    let endpoint = endpoint_volume()?;
    unsafe { endpoint.SetMasterVolumeLevelScalar(scalar.clamp(0.0, 1.0), std::ptr::null()) }
}

#[cfg(windows)]
fn write_mute(muted: bool) -> windows::core::Result<()> {
    let endpoint = endpoint_volume()?;
    unsafe { endpoint.SetMute(muted, std::ptr::null()) }
}

#[cfg(windows)]
fn read_media() -> windows::core::Result<Media> {
    use windows::Media::Control::{
        GlobalSystemMediaTransportControlsSessionManager as Manager, GlobalSystemMediaTransportControlsSessionPlaybackStatus as Status,
    };
    let session = Manager::RequestAsync()?.get()?.GetCurrentSession()?;
    let playing = session.GetPlaybackInfo()?.PlaybackStatus()? == Status::Playing;
    let track = session
        .TryGetMediaPropertiesAsync()
        .and_then(|found| found.get())
        .and_then(|p| Ok(format!("{}\n{}", p.Title()?, p.Artist()?)))
        .unwrap_or_default();
    let position_ms = session.GetTimelineProperties().and_then(|t| t.Position()).map_or(0, |p| p.Duration / 10_000);
    Ok(Media { playing, track: track.trim().to_string(), position_ms })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn volume(level: i32, muted: bool) -> SystemState {
        SystemState { volume: Some(level), muted: Some(muted), media: None }
    }

    fn media(playing: bool, track: &str, position_ms: i64) -> SystemState {
        SystemState { media: Some(Media { playing, track: track.into(), position_ms }), ..Default::default() }
    }

    #[test]
    fn volume_is_confirmed_from_the_real_level() {
        assert!(confirmed("volume_up", &volume(20, false), &volume(30, false)));
        assert!(!confirmed("volume_up", &volume(20, false), &volume(20, false)));
        assert!(confirmed("volume_up", &volume(100, false), &volume(100, false)));
        assert!(confirmed("volume_down", &volume(20, false), &volume(10, false)));
        assert!(!confirmed("volume_down", &volume(20, false), &volume(30, false)));
        assert!(confirmed("volume_mute", &volume(20, false), &volume(20, true)));
        assert!(!confirmed("volume_up", &SystemState::default(), &volume(30, false)));
    }

    #[test]
    fn playback_is_confirmed_from_the_media_session() {
        let none = SystemState::default();
        assert!(confirmed("media_play_pause", &media(true, "a", 0), &media(false, "a", 0)));
        assert!(!confirmed("media_play_pause", &media(true, "a", 0), &media(true, "a", 0)));
        assert!(confirmed("media_next", &media(true, "a", 0), &media(true, "b", 0)));
        assert!(!confirmed("media_next", &media(true, "a", 0), &media(true, "a", 0)));
        assert!(!confirmed("media_next", &media(true, "a", 0), &media(true, "", 0)));
        assert!(confirmed("media_previous", &media(true, "a", 9000), &media(true, "a", 100)));
        assert!(confirmed("media_stop", &media(true, "a", 0), &none));
        for key in ["media_play", "media_pause", "media_play_pause", "media_next", "media_previous", "media_stop"] {
            assert!(!confirmed(key, &none, &none), "{key}");
        }
    }

    #[test]
    fn pause_never_starts_something_already_paused() {
        assert!(already_done("media_pause", &media(false, "a", 0)));
        assert!(!already_done("media_pause", &media(true, "a", 0)));
        assert!(already_done("media_play", &media(true, "a", 0)));
        assert!(!already_done("media_play_pause", &media(false, "a", 0)));
        assert!(!already_done("media_pause", &SystemState::default()));
    }

    #[test]
    fn reports_never_carry_the_track_name() {
        let shown = media(true, "private title", 5).report(true, true).to_string();
        assert!(!shown.contains("private title"));
    }

    #[test]
    fn exact_volume_and_mute_matchers_verify_readback() {
        assert!(volume_matches(50, &volume(50, false)));
        assert!(volume_matches(50, &volume(51, false)));
        assert!(!volume_matches(50, &volume(45, false)));
        assert!(!volume_matches(50, &SystemState::default()));

        assert!(mute_matches(true, &volume(20, true)));
        assert!(!mute_matches(true, &volume(20, false)));
        assert!(!mute_matches(false, &SystemState::default()));
    }
}
