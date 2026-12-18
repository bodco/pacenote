//! A running PowerPoint slide show (rules/presentation.yaml > slide_sync A; SlideSync.swift on the Mac, AppleScript
//! there, COM automation here). Read only: the slide shown now, never a change in the deck. Keynote has no Windows
//! version. Also the slide pictures of a deck through PowerPoint (Slide.Export), when PowerPoint is installed.

use std::mem::ManuallyDrop;
use windows::core::{BSTR, GUID, HSTRING, IUnknown, Interface, PCWSTR};
use windows::Win32::System::Com::{
    CLSIDFromProgID, CoCreateInstance, CoInitializeEx, IDispatch, CLSCTX_LOCAL_SERVER, COINIT_APARTMENTTHREADED, DISPATCH_FLAGS,
    DISPATCH_METHOD, DISPATCH_PROPERTYGET, DISPPARAMS,
};
use windows::Win32::System::Ole::GetActiveObject;
use windows::Win32::System::Variant::{VariantClear, VariantToInt32, VARIANT, VT_BSTR, VT_DISPATCH, VT_I4};

type Res<T> = Result<T, String>;

pub enum Arg {
    I(i32),
    S(String),
}

fn variant(a: &Arg) -> VARIANT {
    let mut v = VARIANT::default();
    unsafe {
        let inner = &mut v.Anonymous.Anonymous;
        match a {
            Arg::I(i) => {
                inner.vt = VT_I4;
                inner.Anonymous.lVal = *i;
            }
            Arg::S(s) => {
                inner.vt = VT_BSTR;
                inner.Anonymous.bstrVal = ManuallyDrop::new(BSTR::from(s.as_str()));
            }
        }
    }
    v
}

/// `obj.name(args)` as a property get or a method call.
pub fn invoke(obj: &IDispatch, name: &str, args: &[Arg], flags: DISPATCH_FLAGS) -> Res<VARIANT> {
    unsafe {
        let w = HSTRING::from(name);
        let names = [PCWSTR(w.as_ptr())];
        let mut id = 0i32;
        obj.GetIDsOfNames(&GUID::zeroed(), names.as_ptr(), 1, 0x0400, &mut id).map_err(|e| format!("{name}: {e}"))?;
        // COM takes the arguments last first
        let mut vs: Vec<VARIANT> = args.iter().rev().map(variant).collect();
        let dp = DISPPARAMS { rgvarg: vs.as_mut_ptr(), rgdispidNamedArgs: std::ptr::null_mut(), cArgs: vs.len() as u32, cNamedArgs: 0 };
        let mut out = VARIANT::default();
        let r = obj.Invoke(id, &GUID::zeroed(), 0x0400, flags, &dp, Some(&mut out), None, None);
        for v in vs.iter_mut() {
            let _ = VariantClear(v);
        }
        r.map_err(|e| format!("{name}: {e}"))?;
        Ok(out)
    }
}

pub fn get(obj: &IDispatch, name: &str, args: &[Arg]) -> Res<VARIANT> {
    invoke(obj, name, args, DISPATCH_PROPERTYGET | DISPATCH_METHOD)
}

pub fn disp(mut v: VARIANT) -> Res<IDispatch> {
    unsafe {
        let r = if v.Anonymous.Anonymous.vt == VT_DISPATCH {
            (*v.Anonymous.Anonymous.Anonymous.pdispVal).clone().ok_or_else(|| "empty object".to_string())
        } else {
            Err("not an object".into())
        };
        let _ = VariantClear(&mut v);
        r
    }
}

pub fn int(mut v: VARIANT) -> Res<i32> {
    unsafe {
        let r = VariantToInt32(&v).map_err(|e| e.to_string());
        let _ = VariantClear(&mut v);
        r
    }
}

fn running() -> Option<IDispatch> {
    unsafe {
        let clsid = CLSIDFromProgID(&HSTRING::from("PowerPoint.Application")).ok()?;
        let mut unk: Option<IUnknown> = None;
        GetActiveObject(&clsid, None, &mut unk).ok()?;
        unk?.cast().ok()
    }
}

/// The slide shown now in the first slide show window (its index in the deck file, hidden slides counted, as the
/// Mac reads it), or 0 when PowerPoint shows no slide show.
pub fn current() -> i32 {
    let Some(app) = running() else { return 0 };
    let f = || -> Res<i32> {
        let wins = disp(get(&app, "SlideShowWindows", &[])?)?;
        if int(get(&wins, "Count", &[])?)? < 1 {
            return Ok(0);
        }
        let w = disp(get(&wins, "Item", &[Arg::I(1)])?)?;
        let view = disp(get(&w, "View", &[])?)?;
        let slide = disp(get(&view, "Slide", &[])?)?;
        int(get(&slide, "SlideIndex", &[])?)
    };
    f().unwrap_or(0)
}

/// Follows the show: one JSON line on every change ({"app": "PowerPoint", "n": 5}, n 0 without a show), until stdin
/// closes. Polls once a second, as the Mac does.
pub fn follow() {
    unsafe {
        let _ = CoInitializeEx(None, COINIT_APARTMENTTHREADED);
    }
    let gone = std::sync::Arc::new(std::sync::atomic::AtomicBool::new(false));
    let g2 = gone.clone();
    std::thread::spawn(move || {
        let mut s = String::new();
        while std::io::stdin().read_line(&mut s).map(|n| n > 0).unwrap_or(false) {
            s.clear();
        }
        g2.store(true, std::sync::atomic::Ordering::SeqCst);
    });
    let mut last = -1;
    while !gone.load(std::sync::atomic::Ordering::SeqCst) {
        let n = current();
        if n != last {
            last = n;
            println!("{{\"app\":\"PowerPoint\",\"n\":{n}}}");
        }
        std::thread::sleep(std::time::Duration::from_secs(1));
    }
}

/// The slides of a deck as PNG pictures (NN.png, the deck's numbering: hidden slides left out) through PowerPoint,
/// opened read-only and without a window. Err when PowerPoint is not installed.
pub fn thumbs(file: &str, out: &str, width: i32) -> Res<usize> {
    unsafe {
        let _ = CoInitializeEx(None, COINIT_APARTMENTTHREADED);
        let clsid = CLSIDFromProgID(&HSTRING::from("PowerPoint.Application")).map_err(|_| "PowerPoint is not installed".to_string())?;
        let app: IDispatch = CoCreateInstance(&clsid, None, CLSCTX_LOCAL_SERVER).map_err(|e| format!("PowerPoint: {e}"))?;
        let pres_list = disp(get(&app, "Presentations", &[])?)?;
        // Open(FileName, ReadOnly, Untitled, WithWindow): msoTrue = -1, msoFalse = 0
        let pres = disp(invoke(&pres_list, "Open", &[Arg::S(file.into()), Arg::I(-1), Arg::I(0), Arg::I(0)], DISPATCH_METHOD)?)?;
        let slides = disp(get(&pres, "Slides", &[])?)?;
        let count = int(get(&slides, "Count", &[])?)?;
        let height = width * 10 / 16;
        let mut n = 0usize;
        let res = (|| -> Res<()> {
            for i in 1..=count {
                let s = disp(get(&slides, "Item", &[Arg::I(i)])?)?;
                let tr = disp(get(&s, "SlideShowTransition", &[])?)?;
                if int(get(&tr, "Hidden", &[])?)? != 0 {
                    continue;
                }
                n += 1;
                let p = std::path::Path::new(out).join(format!("{n:02}.png"));
                invoke(&s, "Export", &[Arg::S(p.display().to_string()), Arg::S("PNG".into()), Arg::I(width), Arg::I(height)], DISPATCH_METHOD)?;
            }
            Ok(())
        })();
        let _ = invoke(&pres, "Close", &[], DISPATCH_METHOD);
        // PowerPoint quits only when nothing else of the user's is open in it
        if let Ok(v) = get(&pres_list, "Count", &[]) {
            if int(v).unwrap_or(1) == 0 {
                let _ = invoke(&app, "Quit", &[], DISPATCH_METHOD);
            }
        }
        res.map(|_| n)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn no_show_means_zero() {
        // PowerPoint is not running in the test (or runs no show): the follower reports 0, never an error
        let n = current();
        assert!(n >= 0);
    }

    #[test]
    fn variants_hold_their_values() {
        let v = variant(&Arg::I(7));
        assert_eq!(int(v).unwrap(), 7);
    }
}
