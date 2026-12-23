//! The built program over its real control socket, with a stand-in provider.

mod provider;

use std::io::{BufRead, BufReader, Read, Write};
use std::os::unix::net::UnixStream;
use std::process::{Child, Command, Stdio};
use std::sync::Arc;
use std::time::Duration;

use reactor::repair_hook::{NoopRepair, RepairLookup};
use reactor::types::Lane;
use reactor::usenet::Usenet;
use serde_json::{Value, json};

struct Program {
    child: Child,
    folder: tempfile::TempDir,
    said: Vec<String>,
}

impl Program {
    fn start() -> Self {
        let folder = tempfile::tempdir().unwrap();
        let mut child = Command::new(env!("CARGO_BIN_EXE_kaiju-distributor"))
            .arg("-socket")
            .arg(folder.path().join("control.sock"))
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .spawn()
            .unwrap();
        let out = BufReader::new(child.stdout.take().unwrap());
        let said = out.lines().take(2).map(Result::unwrap).collect();
        Self {
            child,
            folder,
            said,
        }
    }

    fn open(&self, method: &str, path: &str, body: &str) -> UnixStream {
        let mut s = UnixStream::connect(self.folder.path().join("control.sock")).unwrap();
        s.set_read_timeout(Some(Duration::from_secs(20))).unwrap();
        let length = body.len();
        write!(s, "{method} {path} HTTP/1.1\r\nHost: x\r\nConnection: close\r\nContent-Length: {length}\r\n\r\n{body}").unwrap();
        s
    }

    fn ask(&self, method: &str, path: &str, body: &str) -> (u16, Value) {
        let mut text = String::new();
        self.open(method, path, body)
            .read_to_string(&mut text)
            .unwrap();
        let (head, body) = text.split_once("\r\n\r\n").unwrap();
        (
            head[9..12].parse().unwrap(),
            serde_json::from_str(body).unwrap_or(Value::Null),
        )
    }
}

impl Drop for Program {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

fn spec(port: u16, password: &str) -> Value {
    json!({"id": "one", "host": "127.0.0.1", "port": port, "tls": false, "username": "someone", "password": password,
           "connections": 5, "accountType": "block", "backbone": "b"})
}

#[test]
fn it_says_ready_and_ends_when_its_stdin_closes() {
    let mut p = Program::start();
    assert_eq!(p.said, ["ready", "🧭 Distributor: ready"]);
    let mut notices = p.open("GET", "/v1/notices", "");
    let mut head = [0; 12];
    notices.read_exact(&mut head).unwrap();
    assert_eq!(&head, b"HTTP/1.1 200");
    drop(p.child.stdin.take());
    assert!(
        p.child.wait().unwrap().success(),
        "an open answer does not hold it up"
    );
}

#[test]
fn a_config_is_taken_whole_or_refused_without_repeating_a_value() {
    let p = Program::start();
    assert_eq!(p.ask("GET", "/v1/health", "").1["configured"], false);
    let mut two = spec(119, "secret-word");
    two["id"] = "two".into();
    let config = json!({"providers": [spec(119, "secret-word"), two], "settings": {"gate_threshold": 800, "quiet_zone_ms": 5}});
    assert_eq!(
        p.ask("POST", "/v1/config", &config.to_string()),
        (200, json!({"providers": 2, "connections": 10}))
    );
    let (_, health) = p.ask("GET", "/v1/health", "");
    assert_eq!(
        (&health["configured"], &health["pool"]["plan"]),
        (&true.into(), &10.into())
    );
    assert_eq!(
        health["providers"][0]["priority"], 1,
        "a block account is asked last"
    );
    assert_eq!(
        p.ask("GET", "/v1/live", "").1,
        json!({"plan": 10, "open": 0, "busy": 0, "by_copy": {}, "other": 0, "copies": []})
    );

    for (bad, why) in [
        (
            json!({"providers": [spec(119, "a"), spec(119, "b")]}),
            "id of its own",
        ),
        (
            json!({"providers": [], "settings": {"send_threshold": 900}}),
            "send_threshold",
        ),
        (json!({}), "missing field `providers`"),
        (
            json!({"providers": [{"id": "x", "host": "h", "port": "secret-word", "connections": 1}]}),
            "wrong type",
        ),
    ] {
        let (status, said) = p.ask("POST", "/v1/config", &bad.to_string());
        assert_eq!((status, &said["isBadSource"]), (400, &false.into()));
        let error = said["error"].as_str().unwrap();
        assert!(
            error.contains(why) && !error.contains("secret-word"),
            "{error}"
        );
    }
    assert_eq!(
        p.ask("GET", "/v1/health", "").1["pool"]["plan"],
        10,
        "a refused config changes nothing"
    );
}

#[test]
fn a_login_is_tried_for_real() {
    let provider = provider::start("right-word");
    let p = Program::start();
    let ask = |password| {
        p.ask(
            "POST",
            "/v1/login-test",
            &spec(provider.port, password).to_string(),
        )
    };
    assert_eq!(ask("right-word"), (200, json!({"ok": true})));
    let (status, said) = ask("wrong-word");
    assert_eq!(
        (status, &said["ok"], &said["code"]),
        (200, &false.into(), &481.into())
    );
    let message = said["message"].as_str().unwrap();
    assert!(
        message.contains("rejected the login") && !message.contains("wrong-word"),
        "{message}"
    );
}

#[test]
fn what_is_not_built_yet_says_so_and_the_rest_is_json_too() {
    let p = Program::start();
    for (method, path) in [
        ("POST", "/v1/prepare"),
        ("GET", "/v1/prepared?key=k"),
        ("DELETE", "/v1/jobs/j"),
        ("GET", "/v1/stream/f?_norange=1"),
        ("POST", "/v1/cache/clear"),
    ] {
        let (status, said) = p.ask(method, path, "{}");
        assert_eq!(
            (status, &said["reason"]),
            (501, &"not_implemented".into()),
            "{method} {path}"
        );
    }
    assert_eq!(p.ask("HEAD", "/v1/stream/f", "").0, 501);
    assert_eq!(p.ask("GET", "/v1/nothing", "").1["error"], "not found");
    assert_eq!(p.ask("PUT", "/v1/health", "").0, 405);
}

#[tokio::test]
async fn every_lane_reaches_the_provider_through_one_client() {
    let provider = provider::start("right-word");
    let repairs: Arc<dyn RepairLookup> = Arc::new(NoopRepair);
    let usenet = Usenet::new(repairs);
    let endpoint = infinidysk_nntp::Endpoint::new(
        "127.0.0.1",
        provider.port,
        infinidysk_nntp::TlsMode::Plain,
        None,
        Duration::from_secs(5),
    )
    .unwrap();
    let limits = infinidysk_nntp::PoolConfig {
        max_connections: 2,
        pipeline_depth: 1,
        idle_timeout: Duration::from_secs(5),
        min_connections: 0,
    };
    let pool = infinidysk_nntp::Pool::with_own_downloads(endpoint, limits).unwrap();
    usenet.client().replace([infinidysk_nntp::Provider {
        pool,
        key: "one".into(),
        name: "one".into(),
        priority: 0,
        backbone: None,
    }]);
    for lane in [Lane::Blocking, Lane::ReadAhead, Lane::Background] {
        assert_eq!(
            &usenet.body(lane, "here@x", None).await.unwrap().data[..],
            provider::BYTES
        );
        usenet.stat(lane, "here@x").await.unwrap();
        assert!(matches!(
            usenet.stat(lane, "gone@x").await,
            Err(infinidysk_nntp::Error::NotFound)
        ));
    }
}
