//! W4 step 2b: a Windows Job Object for every process the shell starts. The job is made with KILL_ON_JOB_CLOSE and its
//! handle lives as long as the shell, so when the shell ends in any way (Quit, a crash, Task Manager) Windows ends the
//! core and everything the core started (pip, ffmpeg, a model server) with it. Nothing is left running in the background.

use std::process::Child;

#[cfg(windows)]
mod imp {
    use std::os::windows::io::AsRawHandle;
    use std::sync::OnceLock;
    use windows_sys::Win32::Foundation::{CloseHandle, HANDLE};
    use windows_sys::Win32::System::JobObjects::{
        AssignProcessToJobObject, CreateJobObjectW, JobObjectExtendedLimitInformation, SetInformationJobObject,
        JOBOBJECT_EXTENDED_LIMIT_INFORMATION, JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
    };

    pub struct Job(pub HANDLE);
    // A job handle is a kernel handle: it may be used from any thread.
    unsafe impl Send for Job {}
    unsafe impl Sync for Job {}

    impl Drop for Job {
        fn drop(&mut self) {
            unsafe { CloseHandle(self.0) };
        }
    }

    impl Job {
        pub fn new() -> Result<Job, String> {
            unsafe {
                let h = CreateJobObjectW(std::ptr::null(), std::ptr::null());
                if h.is_null() {
                    return Err(format!("CreateJobObject: {}", std::io::Error::last_os_error()));
                }
                let job = Job(h);
                let mut info: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = std::mem::zeroed();
                info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
                let ok = SetInformationJobObject(
                    h,
                    JobObjectExtendedLimitInformation,
                    &info as *const _ as *const _,
                    std::mem::size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
                );
                if ok == 0 {
                    return Err(format!("SetInformationJobObject: {}", std::io::Error::last_os_error()));
                }
                Ok(job)
            }
        }

        pub fn assign(&self, child: &std::process::Child) -> Result<(), String> {
            let ok = unsafe { AssignProcessToJobObject(self.0, child.as_raw_handle() as HANDLE) };
            if ok == 0 {
                return Err(format!("AssignProcessToJobObject: {}", std::io::Error::last_os_error()));
            }
            Ok(())
        }
    }

    pub fn shell_job() -> Option<&'static Job> {
        static JOB: OnceLock<Option<Job>> = OnceLock::new();
        JOB.get_or_init(|| Job::new().ok()).as_ref()
    }
}

/// W15 (parity A17): a child with everything it starts, in a job of its own inside the shell's job. Dropping it ends
/// the whole tree: ending only the first process would leave the recorder or the downloader it started running.
pub struct Tree(#[cfg(windows)] #[allow(dead_code)] imp::Job);

impl Tree {
    pub fn of(child: &Child) -> Result<Tree, String> {
        #[cfg(windows)]
        {
            let j = imp::Job::new()?;
            j.assign(child)?;
            Ok(Tree(j))
        }
        #[cfg(not(windows))]
        {
            let _ = child;
            Ok(Tree())
        }
    }
}

/// Puts a just-started child into the shell's job. A failure is reported, not fatal: the child still runs, and Quit
/// still stops it by its handle; only a crash of the shell could then leave it behind.
pub fn adopt(child: &Child) -> Result<(), String> {
    #[cfg(windows)]
    {
        match imp::shell_job() {
            Some(j) => j.assign(child),
            None => Err("no job object".into()),
        }
    }
    #[cfg(not(windows))]
    {
        let _ = child;
        Ok(())
    }
}

#[cfg(all(test, windows))]
mod tests {
    use super::imp::Job;
    use std::os::windows::process::CommandExt;
    use std::process::{Command, Stdio};
    use std::time::{Duration, Instant};

    /// A child and its own child (cmd starts ping) both end when the job's handle closes, as when the shell ends.
    #[test]
    fn closing_the_job_ends_the_child_and_its_children() {
        let job = Job::new().unwrap();
        let mut child = Command::new("cmd")
            .args(["/c", "ping -n 60 127.0.0.1 >nul"])
            .stdout(Stdio::null())
            .creation_flags(0x0800_0000)
            .spawn()
            .unwrap();
        job.assign(&child).unwrap();
        std::thread::sleep(Duration::from_millis(500));
        let pid = child.id();
        assert!(child.try_wait().unwrap().is_none(), "the child runs while the job is open");
        drop(job);
        let t = Instant::now();
        while child.try_wait().unwrap().is_none() {
            assert!(t.elapsed() < Duration::from_secs(5), "pid {pid} still runs after the job closed");
            std::thread::sleep(Duration::from_millis(50));
        }
        // ping (the grandchild) must be gone too: no ping.exe whose parent is our cmd.
        let q = format!("@(Get-CimInstance Win32_Process -Filter 'ParentProcessId={pid}').Count");
        let o = Command::new("powershell").args(["-NoProfile", "-Command", &q]).creation_flags(0x0800_0000).output().unwrap();
        assert_eq!(String::from_utf8_lossy(&o.stdout).trim(), "0", "a grandchild outlived the job");
    }
}
