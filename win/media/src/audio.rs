//! The two sounds of a recording, each on its own thread: what the computer plays (WASAPI loopback of the default
//! output, the other side of the call) and the microphone (the same choice as the call's: default, builtin or uid:).
//! Windows converts to 48 kHz mono float itself (AUTOCONVERTPCM), as in win/audiocap. A change of the default device
//! moves the capture; a lost device is opened again.

use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc::Sender;
use std::sync::Arc;
use std::time::{Duration, Instant};
use wasapi::{initialize_mta, Device, DeviceEnumerator, Direction, SampleType, StreamMode, WaveFormat};
use windows::Win32::Devices::FunctionDiscovery::PKEY_Device_EnumeratorName;
use windows::Win32::Foundation::PROPERTYKEY;
use windows::Win32::Media::Audio::PKEY_AudioEndpoint_FormFactor;
use windows::Win32::System::Com::StructuredStorage::{PropVariantClear, PropVariantToStringAlloc};
use windows::Win32::System::Com::STGM_READ;

use crate::mix::SR;

pub struct Chunk {
    pub source: usize,
    pub samples: Vec<f32>,
}

fn prop(dev: &Device, key: &PROPERTYKEY) -> Option<String> {
    unsafe {
        let store = dev.as_immdevice().OpenPropertyStore(STGM_READ).ok()?;
        let mut v = store.GetValue(key).ok()?;
        let s = PropVariantToStringAlloc(&v).ok().and_then(|p| p.to_string().ok());
        let _ = PropVariantClear(&mut v);
        s
    }
}

/// The computer's own microphone: not on USB or Bluetooth and not a headset (win/audiocap device::is_builtin).
pub fn is_builtin(enumerator: &str, form_factor: Option<u32>) -> bool {
    let e = enumerator.to_ascii_uppercase();
    !(e.starts_with("USB") || e.contains("BTH") || matches!(form_factor, Some(3) | Some(5)))
}

fn pick(en: &DeviceEnumerator, system: bool, mic: &str) -> Result<(Device, bool), String> {
    if system {
        return Ok((en.get_default_device(Direction::Render).map_err(|e| format!("no output device: {e}"))?, true));
    }
    if let Some(id) = mic.strip_prefix("uid:") {
        if let Ok(d) = en.get_device(id) {
            return Ok((d, false));
        }
    }
    if mic == "builtin" {
        if let Ok(col) = en.get_device_collection(Direction::Capture) {
            for i in 0..col.get_nbr_devices().unwrap_or(0) {
                if let Ok(d) = col.get_device_at_index(i) {
                    let e = prop(&d, &PKEY_Device_EnumeratorName).unwrap_or_default();
                    let f = prop(&d, &PKEY_AudioEndpoint_FormFactor).and_then(|s| s.trim().parse().ok());
                    if is_builtin(&e, f) {
                        return Ok((d, false));
                    }
                }
            }
        }
    }
    Ok((en.get_default_device(Direction::Capture).map_err(|e| format!("no input device: {e}"))?, true))
}

fn run(en: &DeviceEnumerator, source: usize, system: bool, mic: &str, tx: &Sender<Chunk>, stop: &AtomicBool) -> Result<bool, String> {
    let (dev, follows) = pick(en, system, mic)?;
    let id = dev.get_id().unwrap_or_default();
    let mut client = dev.get_iaudioclient().map_err(|e| format!("audio client: {e}"))?;
    let fmt = WaveFormat::new(32, 32, SampleType::Float, SR as usize, 1, None);
    let mode = StreamMode::PollingShared { autoconvert: true, buffer_duration_hns: 2_000_000 };
    client.initialize_client(&fmt, Direction::Capture, mode, None).map_err(|e| format!("start capture: {e}"))?;
    let cap = client.get_audiocaptureclient().map_err(|e| format!("capture client: {e}"))?;
    client.start_stream().map_err(|e| format!("start stream: {e}"))?;
    crate::log(&format!("{} {}", if system { "loopback of" } else { "mic" }, dev.get_friendlyname().unwrap_or_default()));
    let mut buf = vec![0u8; SR as usize * 4];
    let mut checked = Instant::now();
    while !stop.load(Ordering::SeqCst) {
        std::thread::sleep(Duration::from_millis(10));
        loop {
            let n = match cap.get_next_packet_size() {
                Ok(Some(n)) => n,
                Ok(None) => 0,
                Err(_) => {
                    let _ = client.stop_stream();
                    return Ok(true);
                }
            };
            if n == 0 {
                break;
            }
            let (frames, _) = cap.read_from_device(&mut buf).map_err(|e| format!("read: {e}"))?;
            let s: Vec<f32> = buf[..frames as usize * 4].chunks_exact(4).map(|b| f32::from_le_bytes(b.try_into().unwrap())).collect();
            if tx.send(Chunk { source, samples: s }).is_err() {
                let _ = client.stop_stream();
                return Ok(false);
            }
        }
        if follows && checked.elapsed() >= Duration::from_secs(1) {
            checked = Instant::now();
            let dir = if system { Direction::Render } else { Direction::Capture };
            if en.get_default_device(dir).ok().and_then(|d| d.get_id().ok()).is_some_and(|d| d != id) {
                let _ = client.stop_stream();
                return Ok(true);
            }
        }
    }
    let _ = client.stop_stream();
    Ok(false)
}

/// Starts one source's thread; it ends when `stop` is set or the receiver is gone.
pub fn start(source: usize, system: bool, mic: String, tx: Sender<Chunk>, stop: Arc<AtomicBool>) -> std::thread::JoinHandle<()> {
    std::thread::spawn(move || {
        let _ = initialize_mta();
        let Ok(en) = DeviceEnumerator::new() else {
            crate::log("no audio devices");
            return;
        };
        let mut fails = 0;
        while !stop.load(Ordering::SeqCst) {
            match run(&en, source, system, &mic, &tx, &stop) {
                Ok(true) => fails = 0,
                Ok(false) => return,
                Err(e) => {
                    fails += 1;
                    crate::log(&format!("{e} (try {fails})"));
                    if fails > 20 {
                        return; // the mixer fills the silence; the recording goes on without this source
                    }
                }
            }
            std::thread::sleep(Duration::from_millis(500));
        }
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn builtin_is_the_same_rule_as_audiocap() {
        assert!(is_builtin("HDAUDIO", Some(4)));
        assert!(!is_builtin("USB", None));
        assert!(!is_builtin("BTHENUM", None));
        assert!(!is_builtin("HDAUDIO", Some(5)));
    }
}
