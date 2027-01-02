//! Start the private interpreter next to this executable, preserving the
//! user's directory and arguments. No PATH lookup for Python or ratnes.
use std::env;
use std::io;
use std::process::{self, Command};

const PROGRAM: &str = if cfg!(planner) { "ratnes-route" } else { "sentar" };

fn launch() -> io::Result<i32> {
    let exe = env::current_exe()?;
    let root = exe.parent().ok_or_else(|| io::Error::other("missing program directory"))?;
    let python = if cfg!(windows) { "python/python.exe" } else { "python/bin/python3.13" };
    let mut cmd = Command::new(root.join(python));
    // Isolate the release from site packages, PYTHONPATH and the working
    // directory. Keep assert checks, and don't write into the installation.
    let entry = if cfg!(planner) { "app/tools/route/route.py" } else { "app/tools/sentar/__main__.py" };
    cmd.args(["-I", "-B", "-X", "utf8"])
        .arg(root.join(entry))
        .args(env::args_os().skip(1));
    if env::var_os("RATNES").is_none_or(|path| path.is_empty()) {
        cmd.env("RATNES", root.join(if cfg!(windows) { "ratnes.exe" } else { "ratnes" }));
    }
    if env::var_os("SENTAR_PROBE").is_none() {
        cmd.env("SENTAR_PROBE", root.join(if cfg!(windows) { "app/probe.exe" } else { "app/probe" }));
    }
    #[cfg(unix)]
    {
        use std::os::unix::process::CommandExt;
        Err(cmd.exec())
    }
    #[cfg(windows)]
    {
        Ok(cmd.status()?.code().unwrap_or(1))
    }
}

fn main() {
    match launch() {
        Ok(code) => process::exit(code),
        Err(e) => {
            eprintln!("{PROGRAM}: could not start the bundled Python runtime ({e}). Extract the whole archive first.");
            process::exit(2)
        }
    }
}
