//! Frames on the CPU: a captured BGRA picture scaled into the fixed output size (letterboxed, the aspect kept) and
//! turned into NV12 (BT.709, limited range) for the encoder. The Mac scales in ScreenCaptureKit; here the picture is
//! small (10 to 15 frames a second, at most 2560 wide), so plain loops are fast enough and easy to test.

/// The rectangle inside an `ow` x `oh` frame where a `sw` x `sh` picture goes: as large as fits, centered, even.
pub fn fit(sw: u32, sh: u32, ow: u32, oh: u32) -> (u32, u32, u32, u32) {
    if sw == 0 || sh == 0 {
        return (0, 0, ow, oh);
    }
    let s = (ow as f64 / sw as f64).min(oh as f64 / sh as f64);
    let w = (((sw as f64 * s).round() as u32) & !1).clamp(2, ow);
    let h = (((sh as f64 * s).round() as u32) & !1).clamp(2, oh);
    (((ow - w) / 2) & !1, ((oh - h) / 2) & !1, w, h)
}

/// The output size for a source of `w` x `h` pixels: no wider than `max_w`, even numbers (RecordingPreset.outputSize).
pub fn output_size(w: u32, h: u32, max_w: u32) -> (u32, u32) {
    let (mut pw, mut ph) = (w.max(2) as f64, h.max(2) as f64);
    if pw > max_w as f64 {
        ph = ph * max_w as f64 / pw;
        pw = max_w as f64;
    }
    let even = |x: f64| ((x.round() as u32) & !1).max(2);
    (even(pw), even(ph))
}

/// Scales a BGRA picture (`stride` bytes a row) to `dw` x `dh` by averaging the source pixels under each output
/// pixel (sharp text when shrinking), or by nearest neighbour when growing.
pub fn scale_bgra(src: &[u8], sw: u32, sh: u32, stride: usize, dw: u32, dh: u32) -> Vec<u8> {
    let mut out = vec![0u8; (dw * dh * 4) as usize];
    if sw == 0 || sh == 0 || dw == 0 || dh == 0 {
        return out;
    }
    let (fx, fy) = (sw as f64 / dw as f64, sh as f64 / dh as f64);
    for y in 0..dh {
        let y0 = ((y as f64 * fy) as u32).min(sh - 1);
        let y1 = (((y + 1) as f64 * fy).ceil() as u32).clamp(y0 + 1, sh);
        for x in 0..dw {
            let x0 = ((x as f64 * fx) as u32).min(sw - 1);
            let x1 = (((x + 1) as f64 * fx).ceil() as u32).clamp(x0 + 1, sw);
            let (mut b, mut g, mut r, mut n) = (0u32, 0u32, 0u32, 0u32);
            for yy in y0..y1 {
                let row = yy as usize * stride;
                for xx in x0..x1 {
                    let i = row + xx as usize * 4;
                    b += src[i] as u32;
                    g += src[i + 1] as u32;
                    r += src[i + 2] as u32;
                    n += 1;
                }
            }
            let o = ((y * dw + x) * 4) as usize;
            out[o] = (b / n) as u8;
            out[o + 1] = (g / n) as u8;
            out[o + 2] = (r / n) as u8;
            out[o + 3] = 255;
        }
    }
    out
}

fn yuv(r: i32, g: i32, b: i32) -> (u8, i32, i32) {
    let y = (47 * r + 157 * g + 16 * b + 4096 + 128) >> 8;
    let u = -26 * r - 87 * g + 113 * b; // each row sums to 0: grey has no colour
    let v = 112 * r - 102 * g - 10 * b;
    (y.clamp(16, 235) as u8, u, v)
}

/// An NV12 frame of `ow` x `oh` (black outside `rect`) with the BGRA picture `pic` (rect's size) inside `rect`.
pub fn to_nv12(pic: &[u8], ow: u32, oh: u32, rect: (u32, u32, u32, u32)) -> Vec<u8> {
    let (ow, oh) = (ow as usize, oh as usize);
    let (rx, ry, rw, rh) = (rect.0 as usize, rect.1 as usize, rect.2 as usize, rect.3 as usize);
    let mut f = vec![16u8; ow * oh];
    f.resize(ow * oh + ow * oh / 2, 128);
    let px = |x: usize, y: usize| -> Option<(i32, i32, i32)> {
        if x < rx || y < ry || x >= rx + rw || y >= ry + rh {
            return None;
        }
        let i = ((y - ry) * rw + (x - rx)) * 4;
        Some((pic[i + 2] as i32, pic[i + 1] as i32, pic[i] as i32))
    };
    for y in (0..oh).step_by(2) {
        for x in (0..ow).step_by(2) {
            let (mut su, mut sv, mut n) = (0i32, 0i32, 0i32);
            for (dx, dy) in [(0, 0), (1, 0), (0, 1), (1, 1)] {
                let (xx, yy) = (x + dx, y + dy);
                if xx >= ow || yy >= oh {
                    continue;
                }
                let (yv, u, v) = match px(xx, yy) {
                    Some((r, g, b)) => yuv(r, g, b),
                    None => (16, 0, 0),
                };
                f[yy * ow + xx] = yv;
                su += u;
                sv += v;
                n += 1;
            }
            let n = n.max(1) * 256;
            let c = ow * oh + (y / 2) * ow + x;
            f[c] = (128 + (su + n / 2).div_euclid(n)).clamp(16, 240) as u8;
            if c + 1 < f.len() {
                f[c + 1] = (128 + (sv + n / 2).div_euclid(n)).clamp(16, 240) as u8;
            }
        }
    }
    f
}

/// The small picture for the picker and the tips window: a 24-bit BMP as a data URL (WebView2 shows BMP).
pub fn bmp_data_url(pic: &[u8], w: u32, h: u32) -> String {
    let row = (w as usize * 3 + 3) & !3;
    let size = 54 + row * h as usize;
    let mut b = Vec::with_capacity(size);
    b.extend_from_slice(b"BM");
    b.extend_from_slice(&(size as u32).to_le_bytes());
    b.extend_from_slice(&[0, 0, 0, 0]);
    b.extend_from_slice(&54u32.to_le_bytes());
    b.extend_from_slice(&40u32.to_le_bytes());
    b.extend_from_slice(&(w as i32).to_le_bytes());
    b.extend_from_slice(&(h as i32).to_le_bytes());
    b.extend_from_slice(&1u16.to_le_bytes());
    b.extend_from_slice(&24u16.to_le_bytes());
    b.extend_from_slice(&[0u8; 24]);
    for y in (0..h as usize).rev() {
        let start = b.len();
        for x in 0..w as usize {
            let i = (y * w as usize + x) * 4;
            b.extend_from_slice(&pic[i..i + 3]);
        }
        b.resize(start + row, 0);
    }
    format!("data:image/bmp;base64,{}", base64(&b))
}

pub fn base64(d: &[u8]) -> String {
    const A: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut s = String::with_capacity(d.len().div_ceil(3) * 4);
    for c in d.chunks(3) {
        let n = (c[0] as u32) << 16 | (*c.get(1).unwrap_or(&0) as u32) << 8 | *c.get(2).unwrap_or(&0) as u32;
        s.push(A[(n >> 18) as usize & 63] as char);
        s.push(A[(n >> 12) as usize & 63] as char);
        s.push(if c.len() > 1 { A[(n >> 6) as usize & 63] as char } else { '=' });
        s.push(if c.len() > 2 { A[n as usize & 63] as char } else { '=' });
    }
    s
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_wide_picture_is_letterboxed_and_even() {
        assert_eq!(fit(1920, 1080, 1280, 720), (0, 0, 1280, 720));
        assert_eq!(fit(1000, 1000, 1280, 720), (280, 0, 720, 720));
        let (x, y, w, h) = fit(1279, 301, 1280, 720);
        assert!(w % 2 == 0 && h % 2 == 0 && x % 2 == 0 && y % 2 == 0 && w <= 1280);
        assert_eq!(fit(0, 0, 640, 360), (0, 0, 640, 360));
    }

    #[test]
    fn output_size_matches_the_mac_preset_rule() {
        assert_eq!(output_size(2560, 1440, 1280), (1280, 720));
        assert_eq!(output_size(1279, 721, 1920), (1278, 720));
        assert_eq!(output_size(1, 1, 1280), (2, 2));
    }

    #[test]
    fn halving_averages_four_pixels() {
        // 2 x 2 source: white, black, black, white -> one grey pixel
        let src = [255, 255, 255, 255, 0, 0, 0, 255, 0, 0, 0, 255, 255, 255, 255, 255];
        let out = scale_bgra(&src, 2, 2, 8, 1, 1);
        assert_eq!(&out[..3], &[127, 127, 127]);
        let up = scale_bgra(&src, 2, 2, 8, 4, 4);
        assert_eq!(up.len(), 64);
        assert_eq!(&up[..3], &[255, 255, 255]);
    }

    #[test]
    fn nv12_colors_follow_bt709_limited() {
        let white = [255u8, 255, 255, 255].repeat(4);
        let f = to_nv12(&white, 2, 2, (0, 0, 2, 2));
        assert_eq!(f.len(), 6);
        assert_eq!(&f[..4], &[235, 235, 235, 235]);
        assert_eq!(&f[4..], &[128, 128]);
        let red = [0u8, 0, 255, 255].repeat(4);
        let r = to_nv12(&red, 2, 2, (0, 0, 2, 2));
        assert!((60..=66).contains(&r[0]), "Y {}", r[0]);
        assert!(r[4] < 110 && r[5] > 230, "U {} V {}", r[4], r[5]);
        // outside the picture: black
        let b = to_nv12(&white, 4, 2, (2, 0, 2, 2));
        assert_eq!(b[0], 16);
        assert_eq!(b[2], 235);
    }

    #[test]
    fn bmp_and_base64() {
        assert_eq!(base64(b"Mike"), "TWlrZQ==");
        assert_eq!(base64(b"Emi"), "RW1p");
        let u = bmp_data_url(&[1, 2, 3, 255], 1, 1);
        assert!(u.starts_with("data:image/bmp;base64,Qk0"));
    }
}
