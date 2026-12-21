//! The call's sound and the microphone in one track (CallRecorder.swift mixes them by their timestamps). Each source
//! is kept at real time against the recording's own clock: a gap (loopback gives nothing while nothing plays, a device
//! that stalls) is filled with silence, a device whose clock runs fast has its surplus dropped. The track is written
//! up to the point both sources have reached.

use std::collections::VecDeque;

pub const SR: u32 = 48_000;

#[derive(Default)]
struct Track {
    buf: VecDeque<f32>,
    total: u64, // samples ever taken in (silence included): the position after the last one
}

pub struct Mixer {
    tracks: Vec<Track>,
    out: u64,
    /// How far ahead of the clock a source may be before its surplus is dropped, in samples.
    ahead: u64,
    /// How far behind the clock a source may lag before silence fills the gap.
    behind: u64,
}

impl Mixer {
    pub fn new(sources: usize) -> Self {
        Mixer { tracks: (0..sources).map(|_| Track::default()).collect(), out: 0, ahead: SR as u64 / 4, behind: SR as u64 / 5 }
    }

    /// The end of the part: every source is brought up to the clock (silence where it gave nothing), so the sound
    /// lasts as long as the picture.
    pub fn close(&mut self, clock: u64) -> Vec<f32> {
        self.behind = 0;
        self.fill(clock);
        self.take()
    }

    /// New samples of source `i`; `clock` is the recording's position now (samples since the start, pauses left out).
    pub fn push(&mut self, i: usize, s: &[f32], clock: u64) {
        let t = &mut self.tracks[i];
        let room = (clock + self.ahead).saturating_sub(t.total) as usize;
        let n = s.len().min(room);
        t.buf.extend(&s[..n]);
        t.total += n as u64;
    }

    /// Silence for every source that is further behind the clock than allowed.
    pub fn fill(&mut self, clock: u64) {
        let behind = self.behind;
        for t in &mut self.tracks {
            if t.total + behind < clock {
                let gap = (clock - behind - t.total) as usize;
                t.buf.extend(std::iter::repeat_n(0.0, gap));
                t.total += gap as u64;
            }
        }
    }

    /// The mixed samples every source has reached, in order.
    pub fn take(&mut self) -> Vec<f32> {
        let end = self.tracks.iter().map(|t| t.total).min().unwrap_or(self.out);
        let n = end.saturating_sub(self.out) as usize;
        let mut out = vec![0f32; n];
        for t in &mut self.tracks {
            // a track's head is at its total minus what it holds; everything before `self.out` is already written
            let head = t.total - t.buf.len() as u64;
            let skip = self.out.saturating_sub(head) as usize;
            t.buf.drain(..skip.min(t.buf.len()));
            for (o, v) in out.iter_mut().zip(t.buf.drain(..n.min(t.buf.len()))) {
                *o += v;
            }
        }
        self.out = end;
        for o in &mut out {
            *o = o.clamp(-1.0, 1.0);
        }
        out
    }

    /// Everything after a pause: the clock goes on from where the track is, nothing waits from before.
    pub fn resync(&mut self) {
        for t in &mut self.tracks {
            t.buf.clear();
            t.total = self.out;
        }
    }

    pub fn written(&self) -> u64 {
        self.out
    }
}

/// float -> 16-bit PCM, the AAC encoder's input.
pub fn to_i16(s: &[f32]) -> Vec<u8> {
    let mut b = Vec::with_capacity(s.len() * 2);
    for v in s {
        b.extend_from_slice(&((v.clamp(-1.0, 1.0) * 32767.0).round() as i16).to_le_bytes());
    }
    b
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn two_sources_are_summed_where_both_arrived() {
        let mut m = Mixer::new(2);
        m.push(0, &[0.25; 100], 100);
        m.push(1, &[0.5; 60], 100);
        let a = m.take();
        assert_eq!(a.len(), 60);
        assert!((a[0] - 0.75).abs() < 1e-6);
        m.push(1, &[0.5; 40], 100);
        let b = m.take();
        assert_eq!(b.len(), 40);
        assert_eq!(m.written(), 100);
    }

    #[test]
    fn a_silent_source_is_filled_and_never_holds_the_track() {
        let mut m = Mixer::new(2);
        m.push(0, &[0.1; 48_000], 48_000);
        assert!(m.take().is_empty()); // the mic has given nothing yet
        m.fill(48_000);
        let a = m.take();
        assert_eq!(a.len(), 48_000 - (SR / 5) as usize);
        assert!((a[0] - 0.1).abs() < 1e-6);
    }

    #[test]
    fn closing_brings_the_sound_up_to_the_clock() {
        let mut m = Mixer::new(2);
        m.push(0, &[0.1; 1000], 48_000);
        m.close(48_000);
        assert_eq!(m.written(), 48_000);
    }

    #[test]
    fn a_fast_device_has_its_surplus_dropped() {
        let mut m = Mixer::new(1);
        m.push(0, &[0.0; 30_000], 0);
        assert_eq!(m.take().len(), (SR / 4) as usize);
    }

    #[test]
    fn the_sum_is_clamped_and_pcm_is_little_endian() {
        let mut m = Mixer::new(2);
        m.push(0, &[0.8], 10);
        m.push(1, &[0.8], 10);
        assert_eq!(m.take(), vec![1.0]);
        assert_eq!(to_i16(&[1.0, -1.0, 0.0]), vec![0xFF, 0x7F, 0x01, 0x80, 0, 0]);
    }

    #[test]
    fn after_a_pause_old_sound_is_dropped() {
        let mut m = Mixer::new(2);
        m.push(0, &[0.3; 10], 10);
        m.resync();
        m.push(0, &[0.1; 5], 15);
        m.push(1, &[0.1; 5], 15);
        let a = m.take();
        assert_eq!(a.len(), 5);
        assert!((a[0] - 0.2).abs() < 1e-6);
    }
}
