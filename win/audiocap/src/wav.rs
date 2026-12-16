//! A WAV file played as a device: real-time pacing against the wall clock, so the recorder measures speech lag as in
//! a live call. After the file ends the stream goes on as a quiet room (about -60 dBFS), not digital zeros, so the
//! recorder's microphone watchdog does not restart the "device" at the end of the call.

use crate::{log, Out, CHUNK, SR};
use std::io::Write;
use std::path::Path;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

/// 16 kHz mono float samples of a PCM 16-bit or float 32-bit WAV, channels averaged, resampled linearly.
pub fn decode(bytes: &[u8]) -> Result<Vec<f32>, String> {
    if bytes.len() < 12 || &bytes[0..4] != b"RIFF" || &bytes[8..12] != b"WAVE" {
        return Err("not a WAV file".into());
    }
    let (mut fmt, mut data) = (None, None);
    let mut i = 12;
    while i + 8 <= bytes.len() {
        let id = &bytes[i..i + 4];
        let len = u32::from_le_bytes(bytes[i + 4..i + 8].try_into().unwrap()) as usize;
        let body = &bytes[i + 8..(i + 8 + len).min(bytes.len())];
        match id {
            b"fmt " if body.len() >= 16 => fmt = Some(body),
            b"data" => data = Some(body),
            _ => {}
        }
        i += 8 + len + (len & 1);
    }
    let (fmt, data) = (fmt.ok_or("no fmt chunk")?, data.ok_or("no data chunk")?);
    let mut tag = u16::from_le_bytes([fmt[0], fmt[1]]);
    let ch = u16::from_le_bytes([fmt[2], fmt[3]]).max(1) as usize;
    let rate = u32::from_le_bytes(fmt[4..8].try_into().unwrap()) as usize;
    let bits = u16::from_le_bytes([fmt[14], fmt[15]]);
    if tag == 0xFFFE && fmt.len() >= 26 {
        tag = u16::from_le_bytes([fmt[24], fmt[25]]); // WAVE_FORMAT_EXTENSIBLE: the sub format
    }
    let frames: Vec<f32> = match (tag, bits) {
        (1, 16) => data.chunks_exact(2 * ch)
            .map(|f| f.chunks_exact(2).map(|s| i16::from_le_bytes([s[0], s[1]]) as f32 / 32768.0).sum::<f32>() / ch as f32)
            .collect(),
        (3, 32) => data.chunks_exact(4 * ch)
            .map(|f| f.chunks_exact(4).map(|s| f32::from_le_bytes(s.try_into().unwrap())).sum::<f32>() / ch as f32)
            .collect(),
        _ => return Err(format!("only 16-bit PCM or 32-bit float WAV is supported (format {tag}, {bits} bits)")),
    };
    if rate == 0 {
        return Err("sample rate 0".into());
    }
    Ok(resample(&frames, rate))
}

pub fn resample(a: &[f32], rate: usize) -> Vec<f32> {
    if rate == SR || a.is_empty() {
        return a.to_vec();
    }
    let step = rate as f64 / SR as f64;
    let n = ((a.len() as f64) / step).ceil() as usize;
    (0..n)
        .map(|k| {
            let x = k as f64 * step;
            let j = x as usize;
            let f = (x - j as f64) as f32;
            let (p, q) = (a[j.min(a.len() - 1)], a[(j + 1).min(a.len() - 1)]);
            p + (q - p) * f
        })
        .collect()
}

/// Where a (re)started file capture begins: whole chunks of the time since the shared epoch.
pub fn skip_samples(epoch: Option<f64>, now: f64) -> usize {
    match epoch {
        Some(e) => ((now - e).max(0.0) * SR as f64) as usize / CHUNK * CHUNK,
        None => 0,
    }
}

fn unix_now() -> f64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs_f64()).unwrap_or(0.0)
}

/// PN_AUDIO_EPOCH_FILE: the wall time the file sources started, shared by all launches of one run.
fn epoch() -> Option<f64> {
    let p = std::env::var("PN_AUDIO_EPOCH_FILE").ok().filter(|p| !p.is_empty())?;
    if let Some(t) = std::fs::read_to_string(&p).ok().and_then(|s| s.trim().parse::<f64>().ok()) {
        return Some(t);
    }
    let t = unix_now();
    let _ = std::fs::write(&p, format!("{t}"));
    Some(t)
}

/// A quiet room: about N(0, 0.001), from a small fixed-seed generator (sum of four uniforms).
pub struct Room(u64);

impl Room {
    pub fn new() -> Self {
        Room(0x9E37_79B9_7F4A_7C15)
    }
    pub fn fill(&mut self, out: &mut [f32]) {
        for s in out {
            let mut sum = 0.0f32;
            for _ in 0..4 {
                self.0 ^= self.0 << 13;
                self.0 ^= self.0 >> 7;
                self.0 ^= self.0 << 17;
                sum += (self.0 >> 40) as f32 / (1u64 << 24) as f32 - 0.5;
            }
            *s = sum * 0.001 * 1.732; // four uniforms on [-0.5, 0.5) have a std of 1/sqrt(3)
        }
    }
}

pub fn play<W: Write>(path: &str, out: &mut Out<W>) -> Result<(), String> {
    let bytes = std::fs::read(Path::new(path)).map_err(|e| format!("{path}: {e}"))?;
    let a = decode(&bytes).map_err(|e| format!("{path}: {e}"))?;
    let skip = skip_samples(epoch(), unix_now());
    let name = Path::new(path).file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
    log(&format!("file {name}: {:.1} s, starting at {:.1} s", a.len() as f64 / SR as f64, skip as f64 / SR as f64));
    let t0 = Instant::now() - Duration::from_secs_f64(skip as f64 / SR as f64);
    let (mut sent, mut room, mut chunk) = (skip, Room::new(), vec![0f32; CHUNK]);
    loop {
        let due = t0 + Duration::from_secs_f64(sent as f64 / SR as f64);
        if let Some(wait) = due.checked_duration_since(Instant::now()) {
            std::thread::sleep(wait);
        }
        room.fill(&mut chunk);
        if sent < a.len() {
            let n = (a.len() - sent).min(CHUNK);
            chunk[..n].copy_from_slice(&a[sent..sent + n]);
        }
        if !out.push(&chunk) {
            return Ok(());
        }
        sent += CHUNK;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn wav(rate: u32, ch: u16, samples: &[i16]) -> Vec<u8> {
        let data: Vec<u8> = samples.iter().flat_map(|s| s.to_le_bytes()).collect();
        let mut v = b"RIFF".to_vec();
        v.extend(((36 + data.len()) as u32).to_le_bytes());
        v.extend(b"WAVEfmt ");
        v.extend(16u32.to_le_bytes());
        v.extend(1u16.to_le_bytes());
        v.extend(ch.to_le_bytes());
        v.extend(rate.to_le_bytes());
        v.extend((rate * ch as u32 * 2).to_le_bytes());
        v.extend((ch * 2).to_le_bytes());
        v.extend(16u16.to_le_bytes());
        v.extend(b"LIST");
        v.extend(3u32.to_le_bytes());
        v.extend([1, 2, 3, 0]); // an odd chunk with its pad byte
        v.extend(b"data");
        v.extend((data.len() as u32).to_le_bytes());
        v.extend(data);
        v
    }

    #[test]
    fn stereo_is_averaged_to_mono() {
        let a = decode(&wav(16000, 2, &[16384, 0, -32768, -32768])).unwrap();
        assert_eq!(a, vec![0.25, -1.0]);
    }

    #[test]
    fn other_rates_are_resampled_to_16_khz() {
        let a = decode(&wav(48000, 1, &vec![8192; 4800])).unwrap();
        assert_eq!(a.len(), 1600);
        assert!(a.iter().all(|s| (s - 0.25).abs() < 1e-6));
        let r = resample(&[0.0, 1.0, 2.0, 3.0], 8000);
        assert_eq!(r, vec![0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.0]);
    }

    #[test]
    fn a_bad_file_is_refused() {
        assert!(decode(b"RIFF....WAVX").is_err());
        let mut w = wav(16000, 1, &[0; 4]);
        w[20] = 2; // ADPCM
        assert!(decode(&w).unwrap_err().contains("only 16-bit"));
    }

    #[test]
    fn a_restart_resumes_at_whole_chunks_of_the_shared_epoch() {
        assert_eq!(skip_samples(None, 100.0), 0);
        assert_eq!(skip_samples(Some(100.0), 102.37), 36800);
        assert_eq!(skip_samples(Some(100.0), 99.0), 0);
    }

    #[test]
    fn the_quiet_room_is_quiet_but_not_zero() {
        let mut b = vec![0f32; 16000];
        Room::new().fill(&mut b);
        let rms = (b.iter().map(|s| s * s).sum::<f32>() / b.len() as f32).sqrt();
        assert!(rms > 0.0005 && rms < 0.002, "rms {rms}");
        assert!(b.iter().all(|s| s.abs() < 0.01));
    }

    #[test]
    fn play_paces_the_file_in_real_time_then_goes_quiet() {
        let dir = std::env::temp_dir().join(format!("audiocap-test-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let p = dir.join("one.wav");
        std::fs::write(&p, wav(16000, 1, &vec![16384; 3200])).unwrap();
        let mut buf = Vec::new();
        let t = Instant::now();
        play(p.to_str().unwrap(), &mut Out::new(&mut buf, Some(0.5))).unwrap();
        let took = t.elapsed().as_secs_f64();
        assert!(took > 0.35 && took < 1.5, "took {took}");
        let s: Vec<f32> = buf.chunks_exact(4).map(|b| f32::from_le_bytes(b.try_into().unwrap())).collect();
        assert_eq!(s.len(), 8000);
        assert!(s[..3200].iter().all(|x| *x == 0.5));
        assert!(s[3200..].iter().all(|x| x.abs() < 0.01) && s[3200..].iter().any(|x| *x != 0.0));
        let _ = std::fs::remove_dir_all(&dir);
    }
}
