//! WASAPI capture in shared mode. Windows converts the device format to 16 kHz mono float itself
//! (AUTOCONVERTPCM with SRC_DEFAULT_QUALITY), so no resampler lives here.

use crate::{json_str, log, Mic, Out, SR};
use std::io::Write;
use std::time::{Duration, Instant};
use wasapi::{initialize_mta, Device, DeviceEnumerator, Direction, SampleType, SessionState, StreamMode, WaveFormat};
use windows::Win32::Devices::FunctionDiscovery::PKEY_Device_EnumeratorName;
use windows::Win32::Foundation::PROPERTYKEY;
use windows::Win32::Media::Audio::PKEY_AudioEndpoint_FormFactor;
use windows::Win32::System::Com::STGM_READ;
use windows::Win32::System::Com::StructuredStorage::{PropVariantClear, PropVariantToStringAlloc};

type Res<T> = Result<T, String>;

fn err<E: std::fmt::Display>(what: &str) -> impl Fn(E) -> String + '_ {
    move |e| format!("{what}: {e}")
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

/// The computer's own microphone: not on USB or Bluetooth, and not a headset (endpoint form factors 3 headphones,
/// 5 headset). `enumerator` is the bus driver of the device (HDAUDIO, INTELAUDIO, USB, BTHENUM, ...).
pub fn is_builtin(enumerator: &str, form_factor: Option<u32>) -> bool {
    let e = enumerator.to_ascii_uppercase();
    !(e.starts_with("USB") || e.contains("BTH") || matches!(form_factor, Some(3) | Some(5)))
}

fn builtin(dev: &Device) -> bool {
    let e = prop(dev, &PKEY_Device_EnumeratorName).unwrap_or_default();
    let f = prop(dev, &PKEY_AudioEndpoint_FormFactor).and_then(|s| s.trim().parse().ok());
    is_builtin(&e, f)
}

fn name(dev: &Device) -> String {
    dev.get_friendlyname().unwrap_or_else(|_| "unknown device".into())
}

fn active(en: &DeviceEnumerator, dir: Direction) -> Vec<Device> {
    let Ok(col) = en.get_device_collection(dir) else { return vec![] };
    let n = col.get_nbr_devices().unwrap_or(0);
    (0..n).filter_map(|i| col.get_device_at_index(i).ok()).collect()
}

/// The device to record now, and whether it is the system default (then a change of the default moves the capture).
fn pick(en: &DeviceEnumerator, system: bool, mic: &Mic) -> Res<(Device, bool)> {
    if system {
        let want = std::env::var("PN_LOOPBACK_DEVICE").unwrap_or_default().to_lowercase();
        if !want.is_empty() {
            if let Some(d) = active(en, Direction::Render).into_iter().find(|d| name(d).to_lowercase().contains(&want)) {
                return Ok((d, false));
            }
            log(&format!("no output matches {want:?}, using the default"));
        }
        return Ok((en.get_default_device(Direction::Render).map_err(err("no output device"))?, true));
    }
    match mic {
        Mic::Uid(id) => match en.get_device(id) {
            Ok(d) => return Ok((d, false)),
            Err(e) => log(&format!("input {id} is not available ({e}), using the default")),
        },
        Mic::Builtin => match active(en, Direction::Capture).into_iter().find(builtin) {
            Some(d) => return Ok((d, false)),
            None => log("no built-in microphone found, using the default input"),
        },
        Mic::Default => {}
    }
    Ok((en.get_default_device(Direction::Capture).map_err(err("no input device"))?, true))
}

fn default_id(en: &DeviceEnumerator, system: bool) -> Option<String> {
    let dir = if system { Direction::Render } else { Direction::Capture };
    en.get_default_device(dir).ok()?.get_id().ok()
}

/// How many zero samples to add for a loopback that gave nothing: the whole time since the last sample once it is
/// longer than 0.1 s, so the stream stays at real time without drifting against the device clock while audio plays.
pub fn gap_samples(since_last: Duration) -> usize {
    if since_last >= Duration::from_millis(100) {
        (since_last.as_secs_f64() * SR as f64) as usize
    } else {
        0
    }
}

enum End {
    Stop,
    Reopen,
}

fn run<W: Write>(en: &DeviceEnumerator, system: bool, mic: &Mic, out: &mut Out<W>) -> Res<End> {
    let (dev, follows_default) = pick(en, system, mic)?;
    let id = dev.get_id().unwrap_or_default();
    let label = name(&dev);
    let mut client = dev.get_iaudioclient().map_err(err("audio client"))?;
    let fmt = WaveFormat::new(32, 32, SampleType::Float, SR, 1, None);
    let mode = StreamMode::PollingShared { autoconvert: true, buffer_duration_hns: 2_000_000 }; // 200 ms buffer
    client.initialize_client(&fmt, Direction::Capture, mode, None).map_err(err("start capture"))?;
    let cap = client.get_audiocaptureclient().map_err(err("capture client"))?;
    client.start_stream().map_err(err("start stream"))?;
    log(&format!("{} {}{}", if system { "loopback of" } else { "mic" }, label, if follows_default { " (default)" } else { "" }));
    let mut buf = vec![0u8; SR * 4]; // 1 s, more than one packet ever holds
    let mut zeros = Vec::new();
    let (mut last, mut checked) = (Instant::now(), Instant::now());
    loop {
        std::thread::sleep(Duration::from_millis(10));
        loop {
            let n = match cap.get_next_packet_size() {
                Ok(Some(n)) => n,
                Ok(None) => 0,
                Err(e) => {
                    log(&format!("device lost ({e}), reopening"));
                    return Ok(End::Reopen);
                }
            };
            if n == 0 {
                break;
            }
            let (frames, _) = cap.read_from_device(&mut buf).map_err(err("read"))?;
            let s: Vec<f32> = buf[..frames as usize * 4].chunks_exact(4).map(|b| f32::from_le_bytes(b.try_into().unwrap())).collect();
            last = Instant::now();
            if !out.push(&s) {
                let _ = client.stop_stream();
                return Ok(End::Stop);
            }
        }
        if system {
            let gap = gap_samples(last.elapsed());
            if gap > 0 {
                zeros.resize(gap, 0f32);
                last = Instant::now();
                if !out.push(&zeros) {
                    let _ = client.stop_stream();
                    return Ok(End::Stop);
                }
            }
        }
        if follows_default && checked.elapsed() >= Duration::from_secs(1) {
            checked = Instant::now();
            if default_id(en, system).is_some_and(|d| d != id) {
                log("the default device changed, switching");
                let _ = client.stop_stream();
                return Ok(End::Reopen);
            }
        }
    }
}

pub fn capture<W: Write>(system: bool, mic: &Mic, out: &mut Out<W>) -> Res<()> {
    let _ = initialize_mta();
    let en = DeviceEnumerator::new().map_err(err("device list"))?;
    let mut fails = 0;
    loop {
        match run(&en, system, mic, out) {
            Ok(End::Stop) => return Ok(()),
            Ok(End::Reopen) => fails = 0,
            Err(e) => {
                fails += 1;
                if fails >= 3 {
                    return Err(e); // the recorder restarts the capture with its backoff
                }
                log(&format!("{e}, retrying"));
            }
        }
        std::thread::sleep(Duration::from_millis(500));
    }
}

pub fn list_inputs() -> String {
    let _ = initialize_mta();
    let Ok(en) = DeviceEnumerator::new() else { return "[]".into() };
    let def = default_id(&en, false).unwrap_or_default();
    let items: Vec<String> = active(&en, Direction::Capture)
        .iter()
        .filter_map(|d| {
            let id = d.get_id().ok()?;
            Some(format!(
                "{{\"uid\":{},\"name\":{},\"builtin\":{},\"default\":{}}}",
                json_str(&id),
                json_str(&name(d)),
                builtin(d),
                id == def
            ))
        })
        .collect();
    format!("[{}]", items.join(","))
}

/// The Mac tool says whether the default output device is running; here: an app has an active stream on it.
pub fn output_running() -> bool {
    let _ = initialize_mta();
    let check = || -> Option<bool> {
        let en = DeviceEnumerator::new().ok()?;
        let sessions = en.get_default_device(Direction::Render).ok()?.get_iaudiosessionmanager().ok()?.get_audiosessionenumerator().ok()?;
        let n = sessions.get_count().ok()?;
        Some((0..n).any(|i| sessions.get_session(i).ok().and_then(|s| s.get_state().ok()) == Some(SessionState::Active)))
    };
    check().unwrap_or(false)
}

/// D9, D10: the processes with an active capture session on any active microphone now (IAudioSessionManager2 per
/// capture endpoint, the session's process id, its image path). The system sounds session (pid 0) and this process
/// are left out; who else counts (Pacenote's own recorder, Windows' listeners) the shell and the core decide.
/// Err when Windows cannot say: the caller treats that as "held".
pub fn mic_sessions() -> Res<Vec<crate::Holder>> {
    let _ = initialize_mta();
    let en = DeviceEnumerator::new().map_err(err("device enumerator"))?;
    let devs = en.get_device_collection(Direction::Capture).map_err(err("capture devices"))?;
    let n = devs.get_nbr_devices().map_err(err("capture devices"))?;
    let me = std::process::id();
    let mut out = vec![];
    for i in 0..n {
        let dev = devs.get_device_at_index(i).map_err(err("capture device"))?;
        let sessions = dev.get_iaudiosessionmanager().and_then(|m| m.get_audiosessionenumerator()).map_err(err("sessions"))?;
        let count = sessions.get_count().map_err(err("sessions"))?;
        for j in 0..count {
            let Ok(s) = sessions.get_session(j) else { continue };
            if s.get_state().ok() != Some(SessionState::Active) {
                continue;
            }
            let Ok(pid) = s.get_process_id() else { continue };
            if pid == 0 || pid == me {
                continue;
            }
            let path = image_path(pid).unwrap_or_default();
            let exe = path.rsplit(['\\', '/']).next().filter(|x| !x.is_empty()).map(str::to_string).unwrap_or_else(|| format!("pid {pid}"));
            out.push(crate::Holder { pid, exe, path });
        }
    }
    Ok(out)
}

fn image_path(pid: u32) -> Option<String> {
    use windows::Win32::Foundation::CloseHandle;
    use windows::Win32::System::Threading::{OpenProcess, QueryFullProcessImageNameW, PROCESS_NAME_WIN32, PROCESS_QUERY_LIMITED_INFORMATION};
    unsafe {
        let h = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, false, pid).ok()?;
        let mut buf = [0u16; 1024];
        let mut len = buf.len() as u32;
        let r = QueryFullProcessImageNameW(h, PROCESS_NAME_WIN32, windows::core::PWSTR(buf.as_mut_ptr()), &mut len);
        let _ = CloseHandle(h);
        r.ok()?;
        Some(String::from_utf16_lossy(&buf[..len as usize]))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn builtin_means_not_usb_bluetooth_or_a_headset() {
        assert!(is_builtin("HDAUDIO", Some(4)));
        assert!(is_builtin("INTELAUDIO", None));
        assert!(!is_builtin("USB", Some(4)));
        assert!(!is_builtin("BTHENUM", Some(4)));
        assert!(!is_builtin("BTHHFENUM", None));
        assert!(!is_builtin("HDAUDIO", Some(5)));
    }

    #[test]
    fn loopback_gaps_are_filled_only_past_a_tenth_of_a_second() {
        assert_eq!(gap_samples(Duration::from_millis(30)), 0);
        assert_eq!(gap_samples(Duration::from_millis(250)), 4000);
    }

    /// Real devices of this computer: `cargo test -- --ignored`.
    #[test]
    #[ignore]
    fn real_mic_sessions_list_without_this_process() {
        let list = mic_sessions().unwrap();
        assert!(list.iter().all(|h| h.pid != std::process::id() && h.pid != 0));
        eprintln!("{list:?}");
    }

    /// Real devices of this computer: `cargo test -- --ignored`.
    #[test]
    #[ignore]
    fn real_system_capture_keeps_real_time_even_in_silence() {
        let mut buf = Vec::new();
        let t = Instant::now();
        capture(true, &Mic::Default, &mut Out::new(&mut buf, Some(2.0))).unwrap();
        assert_eq!(buf.len(), 2 * SR * 4);
        let took = t.elapsed().as_secs_f64();
        assert!(took > 1.7 && took < 3.0, "took {took}");
    }

    #[test]
    #[ignore]
    fn real_list_inputs_is_a_json_array() {
        let s = list_inputs();
        println!("{s}");
        assert!(s.starts_with('[') && s.ends_with(']'));
    }
}
