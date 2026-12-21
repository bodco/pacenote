//! The file of a part, written as it goes (AVAssetWriter on the Mac): Media Foundation's sink writer, H.264 or HEVC
//! from NV12 frames (the encoder of the graphics card when there is one) and AAC mono 48 kHz from 16-bit PCM. The
//! container is fragmented MP4 when Windows offers it, so a crash loses only the last seconds; plain MP4 otherwise.
//! A PC without an HEVC encoder records H.264 (the line says which codec was used).

use windows::core::{GUID, HSTRING};
use windows::Win32::Media::MediaFoundation::*;

type Res<T> = Result<T, String>;

fn e<E: std::fmt::Display>(what: &'static str) -> impl Fn(E) -> String {
    move |x| format!("{what}: {x}")
}

#[derive(Debug, Clone, Copy, PartialEq)]
pub struct VideoCfg {
    pub w: u32,
    pub h: u32,
    pub fps: u32,
    pub kbps: u32,
    pub hevc: bool,
}

pub struct Writer {
    w: IMFSinkWriter,
    video: Option<u32>,
    audio: u32,
    pub codec: &'static str,
    pub fragmented: bool,
}

pub fn startup() -> Res<()> {
    unsafe { MFStartup(MF_VERSION, MFSTARTUP_FULL) }.map_err(e("Media Foundation"))
}

/// 100-ns units for a time in seconds.
pub fn hns(sec: f64) -> i64 {
    (sec * 10_000_000.0).round() as i64
}

fn pack(a: u32, b: u32) -> u64 {
    ((a as u64) << 32) | b as u64
}

unsafe fn video_type(c: &VideoCfg, sub: &GUID, out: bool) -> windows::core::Result<IMFMediaType> {
    let t = MFCreateMediaType()?;
    t.SetGUID(&MF_MT_MAJOR_TYPE, &MFMediaType_Video)?;
    t.SetGUID(&MF_MT_SUBTYPE, sub)?;
    if out {
        t.SetUINT32(&MF_MT_AVG_BITRATE, c.kbps * 1000)?;
    }
    t.SetUINT32(&MF_MT_INTERLACE_MODE, MFVideoInterlace_Progressive.0 as u32)?;
    t.SetUINT64(&MF_MT_FRAME_SIZE, pack(c.w, c.h))?;
    t.SetUINT64(&MF_MT_FRAME_RATE, pack(c.fps, 1))?;
    t.SetUINT64(&MF_MT_PIXEL_ASPECT_RATIO, pack(1, 1))?;
    t.SetUINT32(&MF_MT_YUV_MATRIX, MFVideoTransferMatrix_BT709.0 as u32)?;
    t.SetUINT32(&MF_MT_VIDEO_NOMINAL_RANGE, MFNominalRange_16_235.0 as u32)?;
    Ok(t)
}

unsafe fn audio_type(aac: bool, kbps: u32) -> windows::core::Result<IMFMediaType> {
    let t = MFCreateMediaType()?;
    t.SetGUID(&MF_MT_MAJOR_TYPE, &MFMediaType_Audio)?;
    t.SetGUID(&MF_MT_SUBTYPE, if aac { &MFAudioFormat_AAC } else { &MFAudioFormat_PCM })?;
    t.SetUINT32(&MF_MT_AUDIO_BITS_PER_SAMPLE, 16)?;
    t.SetUINT32(&MF_MT_AUDIO_SAMPLES_PER_SECOND, crate::mix::SR)?;
    t.SetUINT32(&MF_MT_AUDIO_NUM_CHANNELS, 1)?;
    if aac {
        t.SetUINT32(&MF_MT_AUDIO_AVG_BYTES_PER_SECOND, aac_bytes(kbps))?;
    } else {
        t.SetUINT32(&MF_MT_AUDIO_BLOCK_ALIGNMENT, 2)?;
        t.SetUINT32(&MF_MT_AUDIO_AVG_BYTES_PER_SECOND, crate::mix::SR * 2)?;
    }
    Ok(t)
}

/// The AAC encoder takes 96, 128, 160 or 192 kbps (12000, 16000, 20000, 24000 bytes a second).
pub fn aac_bytes(kbps: u32) -> u32 {
    match kbps {
        0..=111 => 12_000,
        112..=143 => 16_000,
        144..=175 => 20_000,
        _ => 24_000,
    }
}

unsafe fn try_open(path: &str, video: Option<VideoCfg>, audio_kbps: u32, fragmented: bool) -> windows::core::Result<Writer> {
    let mut attrs = None;
    MFCreateAttributes(&mut attrs, 4)?;
    let attrs = attrs.unwrap();
    attrs.SetUINT32(&MF_READWRITE_ENABLE_HARDWARE_TRANSFORMS, 1)?;
    attrs.SetUINT32(&MF_SINK_WRITER_DISABLE_THROTTLING, 1)?;
    attrs.SetGUID(&MF_TRANSCODE_CONTAINERTYPE, if fragmented { &MFTranscodeContainerType_FMPEG4 } else { &MFTranscodeContainerType_MPEG4 })?;
    let w = MFCreateSinkWriterFromURL(&HSTRING::from(path), None, &attrs)?;
    let mut vs = None;
    let mut codec = "aac";
    if let Some(c) = video {
        let sub = if c.hevc { MFVideoFormat_HEVC } else { MFVideoFormat_H264 };
        let s = w.AddStream(&video_type(&c, &sub, true)?)?;
        w.SetInputMediaType(s, &video_type(&c, &MFVideoFormat_NV12, false)?, None)?;
        vs = Some(s);
        codec = if c.hevc { "hevc" } else { "h264" };
    }
    let a = w.AddStream(&audio_type(true, audio_kbps)?)?;
    w.SetInputMediaType(a, &audio_type(false, audio_kbps)?, None)?;
    w.BeginWriting()?;
    Ok(Writer { w, video: vs, audio: a, codec, fragmented })
}

impl Writer {
    /// Opens the part's file: HEVC falls back to H.264, fragmented MP4 to plain MP4.
    pub fn open(path: &str, video: Option<VideoCfg>, audio_kbps: u32) -> Res<Writer> {
        let mut last = String::new();
        let mut tries: Vec<(Option<VideoCfg>, bool)> = vec![];
        for frag in [true, false] {
            if let Some(c) = video {
                if c.hevc {
                    tries.push((Some(c), frag));
                }
                tries.push((Some(VideoCfg { hevc: false, ..c }), frag));
            } else {
                tries.push((None, frag));
            }
        }
        for (v, frag) in tries {
            let _ = std::fs::remove_file(path);
            match unsafe { try_open(path, v, audio_kbps, frag) } {
                Ok(w) => return Ok(w),
                Err(x) => {
                    last = format!("{x}");
                    crate::log(&format!("writer {} {}: {last}", v.map(|c| if c.hevc { "hevc" } else { "h264" }).unwrap_or("audio"), if frag { "fmp4" } else { "mp4" }));
                }
            }
        }
        Err(format!("cannot write {path}: {last}"))
    }

    fn write(&self, stream: u32, bytes: &[u8], t: i64, d: i64) -> Res<()> {
        unsafe {
            let buf = MFCreateMemoryBuffer(bytes.len() as u32).map_err(e("buffer"))?;
            let mut p = std::ptr::null_mut();
            buf.Lock(&mut p, None, None).map_err(e("lock"))?;
            std::ptr::copy_nonoverlapping(bytes.as_ptr(), p, bytes.len());
            buf.Unlock().map_err(e("unlock"))?;
            buf.SetCurrentLength(bytes.len() as u32).map_err(e("length"))?;
            let s = MFCreateSample().map_err(e("sample"))?;
            s.AddBuffer(&buf).map_err(e("add buffer"))?;
            s.SetSampleTime(t).map_err(e("time"))?;
            s.SetSampleDuration(d).map_err(e("duration"))?;
            self.w.WriteSample(stream, &s).map_err(e("write"))
        }
    }

    pub fn video(&self, nv12: &[u8], t: i64, d: i64) -> Res<()> {
        match self.video {
            Some(s) => self.write(s, nv12, t, d),
            None => Ok(()),
        }
    }

    pub fn audio(&self, pcm: &[u8], t: i64) -> Res<()> {
        if pcm.is_empty() {
            return Ok(());
        }
        let d = hns(pcm.len() as f64 / 2.0 / crate::mix::SR as f64);
        self.write(self.audio, pcm, t, d)
    }

    pub fn finish(self) -> Res<()> {
        unsafe { self.w.Finalize() }.map_err(e("finish the file"))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn aac_rates_and_time_units() {
        assert_eq!(aac_bytes(64), 12_000);
        assert_eq!(aac_bytes(96), 12_000);
        assert_eq!(aac_bytes(128), 16_000);
        assert_eq!(aac_bytes(400), 24_000);
        assert_eq!(hns(1.5), 15_000_000);
        assert_eq!(pack(1280, 720), (1280u64 << 32) | 720);
    }

    /// Writes 2 s of a moving picture and a tone with the real encoders: `cargo test -- --ignored`.
    #[test]
    #[ignore]
    fn real_encoders_write_a_playable_file() {
        startup().unwrap();
        let dir = std::env::temp_dir().join("pnmedia-test");
        let _ = std::fs::create_dir_all(&dir);
        for (name, v) in [("t.mp4", Some(VideoCfg { w: 320, h: 180, fps: 10, kbps: 300, hevc: true })), ("t.m4a", None)] {
            let p = dir.join(name);
            let w = Writer::open(p.to_str().unwrap(), v, 96).unwrap();
            for i in 0..20 {
                if let Some(c) = v {
                    let pic: Vec<u8> = (0..c.w * c.h).flat_map(|k| [((k + i * 7) % 255) as u8, 80, 160, 255]).collect();
                    let f = crate::pixels::to_nv12(&pic, c.w, c.h, (0, 0, c.w, c.h));
                    w.video(&f, hns(i as f64 / 10.0), hns(0.1)).unwrap();
                }
                let tone: Vec<f32> = (0..4800).map(|k| ((k as f32 + i as f32 * 4800.0) * 0.06).sin() * 0.3).collect();
                w.audio(&crate::mix::to_i16(&tone), hns(i as f64 / 10.0)).unwrap();
            }
            println!("{name}: {} {}", w.codec, if w.fragmented { "fmp4" } else { "mp4" });
            w.finish().unwrap();
            assert!(std::fs::metadata(&p).unwrap().len() > 1000);
        }
    }
}
