//! The picture of a screen or one window through Windows Graphics Capture (ScreenCaptureKit's place on the Mac).
//! A free-threaded frame pool is read when the recorder wants a frame: the newest one is copied to the CPU. Windows
//! draws its yellow frame around what is recorded (the Mac's frame around the chosen window). Pacenote's own windows
//! are kept out by the shell (display affinity "exclude from capture" while it records).

use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;
use windows::core::Interface;
use windows::Foundation::TypedEventHandler;
use windows::Graphics::Capture::{Direct3D11CaptureFramePool, GraphicsCaptureItem, GraphicsCaptureSession};
use windows::Graphics::DirectX::Direct3D11::IDirect3DDevice;
use windows::Graphics::DirectX::DirectXPixelFormat;
use windows::Graphics::SizeInt32;
use windows::Win32::Foundation::{HMODULE, HWND};
use windows::Win32::Graphics::Direct3D::D3D_DRIVER_TYPE_HARDWARE;
use windows::Win32::Graphics::Direct3D11::{
    D3D11CreateDevice, ID3D11Device, ID3D11DeviceContext, ID3D11Texture2D, D3D11_CPU_ACCESS_READ, D3D11_CREATE_DEVICE_BGRA_SUPPORT,
    D3D11_MAPPED_SUBRESOURCE, D3D11_MAP_READ, D3D11_SDK_VERSION, D3D11_TEXTURE2D_DESC, D3D11_USAGE_STAGING,
};
use windows::Win32::Graphics::Dxgi::IDXGIDevice;
use windows::Win32::Graphics::Gdi::HMONITOR;
use windows::Win32::System::WinRT::Direct3D11::{CreateDirect3D11DeviceFromDXGIDevice, IDirect3DDxgiInterfaceAccess};
use windows::Win32::System::WinRT::Graphics::Capture::IGraphicsCaptureItemInterop;

type Res<T> = Result<T, String>;

fn e<E: std::fmt::Display>(what: &'static str) -> impl Fn(E) -> String {
    move |x| format!("{what}: {x}")
}

/// What a part records from.
#[derive(Debug, Clone, PartialEq)]
pub enum Source {
    /// A monitor by its device name ("" the primary one).
    Display(String),
    Window(isize),
}

impl Source {
    pub fn parse(s: &str) -> Res<Source> {
        if let Some(d) = s.strip_prefix("display:") {
            return Ok(Source::Display(d.to_string()));
        }
        if let Some(w) = s.strip_prefix("window:") {
            return w.trim().parse::<isize>().map(Source::Window).map_err(|_| format!("bad window {w}"));
        }
        Err(format!("unknown source {s}"))
    }
}

pub struct Frame {
    pub bgra: Vec<u8>,
    pub w: u32,
    pub h: u32,
}

pub struct Capture {
    device: ID3D11Device,
    ctx: ID3D11DeviceContext,
    d3d: IDirect3DDevice,
    pool: Direct3D11CaptureFramePool,
    session: GraphicsCaptureSession,
    _item: GraphicsCaptureItem,
    size: SizeInt32,
    staging: Option<(ID3D11Texture2D, u32, u32)>,
    closed: Arc<AtomicBool>,
    pub label: String,
}

fn device() -> Res<(ID3D11Device, ID3D11DeviceContext, IDirect3DDevice)> {
    unsafe {
        let (mut dev, mut ctx) = (None, None);
        D3D11CreateDevice(None, D3D_DRIVER_TYPE_HARDWARE, HMODULE::default(), D3D11_CREATE_DEVICE_BGRA_SUPPORT, None, D3D11_SDK_VERSION, Some(&mut dev), None, Some(&mut ctx))
            .map_err(e("Direct3D device"))?;
        let dev: ID3D11Device = dev.ok_or("no Direct3D device")?;
        let dxgi: IDXGIDevice = dev.cast().map_err(e("DXGI device"))?;
        let d3d: IDirect3DDevice = CreateDirect3D11DeviceFromDXGIDevice(&dxgi).map_err(e("WinRT device"))?.cast().map_err(e("WinRT device"))?;
        Ok((dev, ctx.ok_or("no device context")?, d3d))
    }
}

pub fn item(src: &Source) -> Res<(GraphicsCaptureItem, String)> {
    let interop = windows::core::factory::<GraphicsCaptureItem, IGraphicsCaptureItemInterop>().map_err(e("capture interop"))?;
    unsafe {
        match src {
            Source::Display(id) => {
                let d = crate::list::display_for(id).ok_or("no display")?;
                let it: GraphicsCaptureItem = interop.CreateForMonitor(HMONITOR(d.monitor as *mut _)).map_err(e("capture the screen"))?;
                Ok((it, format!("display:{}", d.id)))
            }
            Source::Window(h) => {
                let it: GraphicsCaptureItem = interop.CreateForWindow(HWND(*h as *mut _)).map_err(e("capture the window"))?;
                let name = it.DisplayName().map(|s| s.to_string()).unwrap_or_default();
                Ok((it, format!("window:{name}")))
            }
        }
    }
}

impl Capture {
    pub fn supported() -> bool {
        GraphicsCaptureSession::IsSupported().unwrap_or(false)
    }

    pub fn open(src: &Source, cursor: bool) -> Res<Capture> {
        let (device, ctx, d3d) = device()?;
        let (it, label) = item(src)?;
        let size = it.Size().map_err(e("source size"))?;
        let pool = Direct3D11CaptureFramePool::CreateFreeThreaded(&d3d, DirectXPixelFormat::B8G8R8A8UIntNormalized, 2, size).map_err(e("frame pool"))?;
        let session = pool.CreateCaptureSession(&it).map_err(e("capture session"))?;
        let _ = session.SetIsCursorCaptureEnabled(cursor);
        let closed = Arc::new(AtomicBool::new(false));
        let c2 = closed.clone();
        let _ = it.Closed(&TypedEventHandler::new(move |_, _| {
            c2.store(true, Ordering::SeqCst);
            Ok(())
        }));
        session.StartCapture().map_err(e("start capture"))?;
        Ok(Capture { device, ctx, d3d, pool, session, _item: it, size, staging: None, closed, label })
    }

    /// The window was closed (or the screen unplugged): the part records nothing new until the source changes.
    pub fn closed(&self) -> bool {
        self.closed.load(Ordering::SeqCst)
    }

    /// The newest frame since the last call, copied to the CPU (BGRA, rows packed), or None when nothing new came.
    pub fn latest(&mut self) -> Res<Option<Frame>> {
        let mut last = None;
        while let Ok(f) = self.pool.TryGetNextFrame() {
            if let Some(old) = last.replace(f) {
                let _ = old.Close();
            }
        }
        let Some(frame) = last else { return Ok(None) };
        let cs = frame.ContentSize().map_err(e("frame size"))?;
        let surface = frame.Surface().map_err(e("frame surface"))?;
        let access: IDirect3DDxgiInterfaceAccess = surface.cast().map_err(e("frame access"))?;
        let tex: ID3D11Texture2D = unsafe { access.GetInterface() }.map_err(e("frame texture"))?;
        let mut desc = D3D11_TEXTURE2D_DESC::default();
        unsafe { tex.GetDesc(&mut desc) };
        let need = match &self.staging {
            Some((_, w, h)) => *w != desc.Width || *h != desc.Height,
            None => true,
        };
        if need {
            let mut sd = desc;
            sd.Usage = D3D11_USAGE_STAGING;
            sd.BindFlags = 0;
            sd.CPUAccessFlags = D3D11_CPU_ACCESS_READ.0 as u32;
            sd.MiscFlags = 0;
            sd.MipLevels = 1;
            sd.ArraySize = 1;
            let mut st = None;
            unsafe { self.device.CreateTexture2D(&sd, None, Some(&mut st)) }.map_err(e("staging texture"))?;
            self.staging = Some((st.ok_or("no staging texture")?, desc.Width, desc.Height));
        }
        let (st, tw, th) = self.staging.as_ref().unwrap();
        let (w, h) = ((cs.Width.max(1) as u32).min(*tw), (cs.Height.max(1) as u32).min(*th));
        let mut out = vec![0u8; (w * h * 4) as usize];
        unsafe {
            self.ctx.CopyResource(st, &tex);
            let mut m = D3D11_MAPPED_SUBRESOURCE::default();
            self.ctx.Map(st, 0, D3D11_MAP_READ, 0, Some(&mut m)).map_err(e("map frame"))?;
            let src = std::slice::from_raw_parts(m.pData as *const u8, (m.RowPitch * th) as usize);
            for y in 0..h as usize {
                let a = y * m.RowPitch as usize;
                out[y * w as usize * 4..(y + 1) * w as usize * 4].copy_from_slice(&src[a..a + w as usize * 4]);
            }
            self.ctx.Unmap(st, 0);
        }
        let _ = frame.Close();
        // the window grew or shrank: the pool follows, so the next frames are whole
        if cs.Width != self.size.Width || cs.Height != self.size.Height {
            self.size = cs;
            let _ = self.pool.Recreate(&self.d3d, DirectXPixelFormat::B8G8R8A8UIntNormalized, 2, cs);
        }
        Ok(Some(Frame { bgra: out, w, h }))
    }

    pub fn source_size(&self) -> (u32, u32) {
        (self.size.Width.max(2) as u32, self.size.Height.max(2) as u32)
    }

    pub fn stop(&self) {
        let _ = self.session.Close();
        let _ = self.pool.Close();
    }
}

impl Drop for Capture {
    fn drop(&mut self) {
        self.stop();
    }
}

/// One frame of a source, waiting up to `wait` for it (the picker's thumbnail).
pub fn snapshot(src: &Source, wait: std::time::Duration) -> Res<Frame> {
    let mut c = Capture::open(src, false)?;
    let t = std::time::Instant::now();
    loop {
        if let Some(f) = c.latest()? {
            return Ok(f);
        }
        if t.elapsed() > wait {
            return Err("no frame".into());
        }
        std::thread::sleep(std::time::Duration::from_millis(15));
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn sources_parse() {
        assert_eq!(Source::parse("display:"), Ok(Source::Display(String::new())));
        assert_eq!(Source::parse("display:\\\\.\\DISPLAY2"), Ok(Source::Display("\\\\.\\DISPLAY2".into())));
        assert_eq!(Source::parse("window:4567"), Ok(Source::Window(4567)));
        assert!(Source::parse("window:x").is_err());
        assert!(Source::parse("screen").is_err());
    }

    #[test]
    #[ignore]
    fn real_snapshot_of_the_primary_screen() {
        let _ = unsafe { windows::Win32::System::WinRT::RoInitialize(windows::Win32::System::WinRT::RO_INIT_MULTITHREADED) };
        let f = snapshot(&Source::Display(String::new()), std::time::Duration::from_secs(3)).unwrap();
        assert!(f.w > 100 && f.h > 100 && f.bgra.len() == (f.w * f.h * 4) as usize);
    }
}
