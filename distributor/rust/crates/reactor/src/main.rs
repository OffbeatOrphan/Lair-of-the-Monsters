//! `kaiju-distributor -socket <path> -data <dir> -cache <dir>`: runs until its stdin closes or it is told to stop.

use std::io::{Read, Write};
use std::os::unix::fs::FileTypeExt;
use std::path::{Path, PathBuf};
use std::process::ExitCode;
use std::time::Duration;

use nix::sys::stat::{Mode, umask};
use reactor::server;
use reactor::state::{AppState, Dirs};
use tokio::net::UnixListener;
use tokio::signal::unix::{SignalKind, signal};

/// Codename: Kaiju ends a program still up 1.5 s after it closed its stdin.
const STOP_WAIT: Duration = Duration::from_secs(1);

fn main() -> ExitCode {
    tracing_subscriber::fmt()
        .with_writer(std::io::stderr)
        .with_ansi(false)
        .without_time()
        .with_target(false)
        .with_max_level(tracing::Level::INFO)
        .init();
    match args(std::env::args().skip(1)).and_then(run) {
        Ok(()) => ExitCode::SUCCESS,
        Err(why) => {
            tracing::error!("{why}");
            ExitCode::FAILURE
        }
    }
}

fn args(mut given: impl Iterator<Item = String>) -> Result<(PathBuf, Dirs), String> {
    let (mut socket, mut data, mut cache) = (None, None, None);
    while let Some(name) = given.next() {
        let place = match name.trim_start_matches('-') {
            "socket" => &mut socket,
            "data" => &mut data,
            "cache" => &mut cache,
            _ => return Err(format!("unknown option {name}")),
        };
        *place = Some(PathBuf::from(
            given
                .next()
                .ok_or_else(|| format!("{name} needs a value"))?,
        ));
    }
    let socket = socket.ok_or("-socket is required")?;
    // No default: the socket's folder is deleted with the program, and the prepared files must outlive it.
    let dirs = Dirs {
        data: data.ok_or("-data is required")?,
        cache: cache.ok_or("-cache is required")?,
    };
    Ok((socket, dirs))
}

/// The control socket, never open to another user. One left behind by a program that was ended hard is replaced.
fn listen(socket: &Path) -> std::io::Result<UnixListener> {
    match std::fs::symlink_metadata(socket) {
        Ok(is) if is.file_type().is_socket() => std::fs::remove_file(socket)?,
        Ok(_) => return Err(std::io::Error::other("its path is another file's")),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => {}
        Err(e) => return Err(e),
    }
    let before = umask(Mode::from_bits_truncate(0o177));
    let listener = UnixListener::bind(socket);
    umask(before);
    listener
}

#[tokio::main]
async fn run((socket, dirs): (PathBuf, Dirs)) -> Result<(), String> {
    let app = AppState::new(dirs);
    let stop = app.stop.clone();
    // A thread, not a task: a read of stdin cannot be cancelled.
    std::thread::spawn({
        let stop = stop.clone();
        move || {
            let mut buf = [0; 256];
            while std::io::stdin().read(&mut buf).is_ok_and(|n| n > 0) {}
            stop.cancel();
        }
    });
    let mut term = signal(SignalKind::terminate()).map_err(|e| e.to_string())?;
    tokio::spawn({
        let stop = stop.clone();
        async move {
            tokio::select! { _ = term.recv() => {}, _ = tokio::signal::ctrl_c() => {} }
            stop.cancel();
        }
    });

    let listener = listen(&socket).map_err(|e| format!("control socket: {e}"))?;
    let ended = serve(listener, app).await;
    let _ = std::fs::remove_file(&socket);
    ended
}

async fn serve(listener: UnixListener, app: AppState) -> Result<(), String> {
    let stop = app.stop.clone();
    // `ready` is what Codename: Kaiju waits for; the second line is the one it writes to the container's log itself.
    let mut out = std::io::stdout();
    writeln!(out, "ready\n🧭 Distributor: ready")
        .and_then(|()| out.flush())
        .map_err(|e| e.to_string())?;

    let served = axum::serve(listener, server::router(app))
        .with_graceful_shutdown(stop.clone().cancelled_owned());
    tokio::select! {
        ended = async { served.await } => ended.map_err(|e| e.to_string())?,
        () = async { stop.cancelled().await; tokio::time::sleep(STOP_WAIT).await } => {}
    }
    Ok(())
}
