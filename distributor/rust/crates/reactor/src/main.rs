//! `kaiju-distributor -socket <path> [-data <dir>] [-cache <dir>]`: runs until its stdin closes or it is told to stop.

use std::io::{Read, Write};
use std::os::unix::fs::PermissionsExt;
use std::path::PathBuf;
use std::process::ExitCode;
use std::time::Duration;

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
    let socket: PathBuf = socket.ok_or("-socket is required")?;
    let beside = |name: &str| socket.with_file_name(name);
    let dirs = Dirs {
        data: data.unwrap_or_else(|| beside("data")),
        cache: cache.unwrap_or_else(|| beside("cache")),
    };
    Ok((socket, dirs))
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

    let listener = UnixListener::bind(&socket).map_err(|e| format!("control socket: {e}"))?;
    std::fs::set_permissions(&socket, std::fs::Permissions::from_mode(0o600))
        .map_err(|e| format!("control socket: {e}"))?;
    // `ready` is what Codename: Kaiju waits for; the second line is the one it writes to the container's log itself.
    let mut out = std::io::stdout();
    writeln!(out, "ready\n🧭 Distributor: ready")
        .and_then(|()| out.flush())
        .map_err(|e| e.to_string())?;

    let served = axum::serve(listener, server::router(app.clone()))
        .with_graceful_shutdown(stop.clone().cancelled_owned());
    tokio::select! {
        ended = async { served.await } => ended.map_err(|e| e.to_string())?,
        () = async { stop.cancelled().await; tokio::time::sleep(STOP_WAIT).await } => {}
    }
    let _ = std::fs::remove_file(&socket);
    Ok(())
}
