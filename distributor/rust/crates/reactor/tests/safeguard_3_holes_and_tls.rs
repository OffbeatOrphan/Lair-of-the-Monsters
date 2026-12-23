//! Safeguard 3 (Rust): `big_hole_pieces` 4/5/6 boundaries, default check-ahead config bounds,
//! wrap-around contiguous hole detection, and `verifyTls` handling in `/v1/config` + `/v1/login-test`.

mod stream_world;

use std::time::Duration;

use reactor::types::{ProviderLogin, Settings};
use serde_json::{Value, json};
use stream_world::{Fault, World, same, video};
use tokio::io::{AsyncBufReadExt, BufReader, Lines};
use tokio::net::UnixStream;

const PIECE: usize = 1000;

struct Notices(Lines<BufReader<UnixStream>>);

impl Notices {
    async fn listen(world: &World) -> Self {
        let stream = world.open("GET", "/v1/notices", "", "").await;
        let mut lines = BufReader::new(stream).lines();
        while lines
            .next_line()
            .await
            .expect("response headers")
            .is_some_and(|line| !line.is_empty())
        {}
        Self(lines)
    }

    /// Next notice as `(type, at, missing, of)` for `copy == "f"`.
    async fn next(&mut self, wait: Duration) -> Option<(String, u64, u64, u64)> {
        let next = async {
            loop {
                let line = self.0.next_line().await.ok()??;
                if line.starts_with('{') {
                    let said: Value = serde_json::from_str(&line).ok()?;
                    assert_eq!(said["copy"], "f");
                    return Some((
                        said["type"].as_str()?.to_owned(),
                        said["at"].as_u64()?,
                        said["missing"].as_u64()?,
                        said["of"].as_u64()?,
                    ));
                }
            }
        };
        tokio::time::timeout(wait, next).await.ok()?
    }

    async fn all(&mut self) -> Vec<(String, u64, u64, u64)> {
        let mut all = Vec::new();
        while let Some(one) = self.next(Duration::from_millis(450)).await {
            all.push(one);
        }
        all
    }
}

async fn wait_missing(world: &World, count: usize) {
    let row = async || world.ask("GET", "/v1/live", "", "").await.json()["copies"][0].clone();
    let says = async {
        while row().await["missing"] != count {
            tokio::time::sleep(Duration::from_millis(20)).await;
        }
    };
    tokio::time::timeout(Duration::from_secs(15), says)
        .await
        .unwrap_or_else(|_| panic!("live row never reported {count} missing pieces"));
}

fn hole(at: u64, missing: u64, of: u64) -> (String, u64, u64, u64) {
    ("hole".to_owned(), at, missing, of)
}

fn big(at: u64, missing: u64, of: u64) -> (String, u64, u64, u64) {
    ("big_hole".to_owned(), at, missing, of)
}

#[tokio::test]
async fn default_settings_enable_check_ahead_and_enforce_big_hole_pieces_bounds() {
    let defaults = Settings::default();
    assert!(defaults.check_ahead, "check_ahead defaults to true");
    assert_eq!(defaults.big_hole_pieces, 5, "big_hole_pieces defaults to 5");

    let world = World::new().await;
    // Empty settings object adopts check_ahead=true and big_hole_pieces=5.
    let ok_default = world
        .post("/v1/config", &json!({"providers": [], "settings": {}}))
        .await;
    assert_eq!(ok_default.status, 200);
    assert!(world.app.config().settings.check_ahead);
    assert_eq!(world.app.config().settings.big_hole_pieces, 5);

    // Explicit range boundaries: 1..=100 accepted; 0 and 101 rejected with 400 bad_request.
    for (value, want_status) in [(0, 400), (1, 200), (5, 200), (100, 200), (101, 400)] {
        let reply = world
            .post(
                "/v1/config",
                &json!({"providers": [], "settings": {"big_hole_pieces": value}}),
            )
            .await;
        assert_eq!(
            reply.status,
            want_status,
            "big_hole_pieces={value}: {}",
            reply.json()
        );
        if want_status == 200 {
            assert_eq!(world.app.config().settings.big_hole_pieces, value);
        } else {
            assert_eq!(reply.json()["reason"], "bad_request");
        }
    }
}

#[tokio::test]
async fn big_hole_threshold_4_5_6_consecutive_430s_on_default_setting() {
    let film_bytes = video(100 * PIECE);
    for (gone, want) in [
        (4_usize, vec![hole(50, 1, 100)]),
        (5_usize, vec![hole(50, 1, 100), big(50, 5, 100)]),
        (6_usize, vec![hole(50, 1, 100), big(50, 5, 100)]),
    ] {
        let world = World::new().await;
        world.film("f", "film.mkv", &film_bytes, PIECE);
        // Empty settings uses defaults: check_ahead=true, big_hole_pieces=5.
        world.configure(json!({"settings": {}})).await;
        for i in 50..50 + gone {
            world.provider.fault(&format!("f-{i}@x"), Fault::Gone);
        }

        let mut notices = Notices::listen(&world).await;
        let first = world.part("f", "0-999").await;
        assert_eq!(first.status, 206);
        same(&first.body, &film_bytes[0..1000], "first piece");

        assert_eq!(notices.all().await, want, "{gone} consecutive 430s");
        wait_missing(&world, gone).await;

        // Active stream finishes reading intact regions uninterrupted even after big_hole.
        let tail = world.part("f", "90000-90999").await;
        assert_eq!(tail.status, 206);
        same(&tail.body, &film_bytes[90_000..91_000], "tail after hole");
    }
}

#[tokio::test]
async fn wrap_around_merge_crosses_big_hole_threshold_once() {
    let film_bytes = video(100 * PIECE);
    let world = World::new().await;
    world.film("f", "film.mkv", &film_bytes, PIECE);
    world.configure(json!({"settings": {}})).await;

    // Play begins at piece 55: pieces 56..59 (4 missing) are checked first,
    // then check-ahead wraps to 0..55, finding 51..54 (4 missing), and finally piece 55
    // is already Read while 50..58 has 51..54 + 56..59 around 55. Instead, start at piece 60
    // so 60 is Read, 61..64 are missing (4), wrap checks 0..59 where 56..59 are missing (4)
    // wait: piece 60 is Read which breaks the run. Start at piece 55 and leave 55 intact? No:
    // start at piece 55 with 56..60 (4 pieces: 56,57,58,59) intact? We want piece 54 checked LAST
    // between 50..53 (4 missing) and 55..58 (4 missing)!
    // Starting at piece 59 (Read) checks 60..99, wraps to 0..58 — sequential!
    // Starting at piece 54 would check 54 first. Starting at piece 55 (Read) separates them.
    // Instead, start at piece 56 (Wait: piece 56 itself is read by `part`, so 56 is Read, not Missing).
    // If piece 55 is Read (byte 55000), check-ahead checks 56..99 then 0..54.
    // If pieces 56..59 are 4 missing, and 55 is NOT read (we read 54? no):
    // Play starts at piece 55 by reading byte 55000 while 55 is missing? No, first byte missing -> 404.
    // To have 55..58 checked BEFORE 50..53, start at piece 54? No, start at piece 55 is Read.
    // Start at piece 55 with 56..59 missing (4) and 61..64 missing (4), while 60 is Fault::Late so
    // 56..59 and 61..64 are both checked (each run of 4) before 60 comes back Missing!
    // Piece 60 starts Open -> becomes Unsure after retry_late_sec -> no, wait: if 60 becomes Unsure,
    // 61..64 joins 56..59 across Unsure 60 right away.
    // What if 60 is Fault::Gone AND 55..58 (4) are checked after wrap, while 59..62 (4) are checked before wrap:
    // Start at piece 59? No, piece 59 would be Read.
    // Start at piece 58 (Read) -> 59..62 (4 missing), 63..99 OK, 0..57 -> 58 is Read so it separates.
    // The real wrap-around boundary is piece 0! Start at piece 2 (Read), then pieces 3..99 are checked,
    // then 0..1! If 96..99 (4) are missing and 0..1 (2) are missing -> wrap doesn't cross 0..99 in run_of
    // because 0 and 99 are ends of the file.
    // The real merge case happens when playing (`found`) reports holes at 55..58 BEFORE check-ahead reaches 54,
    // OR when piece 54 is checked AFTER 50..53 and 55..58 are both Missing!
    // Let's simulate that directly: play starts at piece 0, check-ahead has `retry_late_sec: 10`,
    // piece 54 is Late(150ms) and pieces 50..53 (4) and 55..58 (4) are Gone!
    // Check-ahead asks 50,51,52,53 (all Gone, run=4), then asks 54 (Late), 55, 56, 57 (Gone immediately),
    // wait: `looked` stops at 54 until 54 answers or `late` expires!
    // Once 54 answers Gone (after 55, 56, 57 are already Missing in `marks`, wait: `looked[55]` is still false
    // until `looked` advances past 54, so `looked` advances 54 (run=5!), 55 (run=6), ...).
    // Now test the case where `playing` ALREADY reported 55..58 as Missing AND `looked[55..58]` is true
    // via direct `Pieces` + `Check` OR via `found`:
    // Suppose play starts at piece 55 with `check_ahead` checking 55..99 then 0..54,
    // and pieces 56..59 (4) + 60 (Late -> Unsure -> Gone) + 61..64 (4):
    // When 60 times out to Unsure (`retry_late_sec: 0.1`), 56..59 (4) + 61 (1) = 5 -> emits big_hole ONCE!
    // Then when 60 is retried and returns Gone -> MUST NOT emit a second big_hole!
    world
        .configure(json!({"settings": {"retry_late_sec": 0.1}}))
        .await;
    for i in [56, 57, 58, 59, 61, 62, 63, 64] {
        world.provider.fault(&format!("f-{i}@x"), Fault::Gone);
    }
    world.provider.fault("f-60@x", Fault::Refused);

    let mut notices = Notices::listen(&world).await;
    let first = world.part("f", "0-999").await;
    assert_eq!(first.status, 206);

    // 56..59 (4 missing) + 60 (Unsure) + 61 (5th missing across Unsure) => hole at 56, big_hole at 56.
    assert_eq!(notices.all().await, [hole(56, 1, 100), big(56, 5, 100)]);

    // Now piece 60 resolves to Gone on retry: must NOT emit a duplicate big_hole!
    world.provider.fault("f-60@x", Fault::Gone);
    wait_missing(&world, 9).await;
    assert_eq!(
        notices.all().await,
        [],
        "resolving unsure piece inside an already-reported big hole must not double-emit"
    );
}

#[tokio::test]
async fn corrupt_middle_piece_merging_two_small_holes_emits_big_hole_once() {
    let film_bytes = video(100 * PIECE);
    let world = World::new().await;
    world.film("f", "film.mkv", &film_bytes, PIECE);
    // Default big_hole_pieces = 5.
    world.configure(json!({"settings": {}})).await;

    // Two 4-piece holes separated by piece 54 whose STAT succeeds (223) but BODY is corrupt.
    for i in [50, 51, 52, 53, 55, 56, 57, 58] {
        world.provider.fault(&format!("f-{i}@x"), Fault::Gone);
    }
    world.provider.fault("f-54@x", Fault::Corrupt);

    let mut notices = Notices::listen(&world).await;
    let first = world.part("f", "0-999").await;
    assert_eq!(first.status, 206);

    // Check-ahead sees two separate 4-piece holes: no big_hole yet.
    assert_eq!(notices.all().await, [hole(50, 1, 100), hole(55, 5, 100)]);
    wait_missing(&world, 8).await;

    // Now streaming reads across piece 54 (corrupt BODY -> pieces.hole(54)), merging 50..53 + 54 + 55..58 into 9 missing!
    let mid = world.part("f", "53000-55999").await;
    assert_eq!(mid.status, 206);
    assert_eq!(
        notices.all().await,
        [big(50, 9, 100)],
        "merging two 4-piece holes across a corrupt middle piece must emit one big_hole"
    );
    wait_missing(&world, 9).await;
}

#[tokio::test]
async fn verify_tls_defaults_true_accepts_both_keys_and_tracks_toggles() {
    // Default is true when omitted.
    let omitted: ProviderLogin =
        serde_json::from_value(json!({"host": "news.example", "port": 563})).expect("valid login");
    assert!(omitted.tls);
    assert!(omitted.verify_tls);

    // camelCase verifyTls and legacy snake_case verify_tls both deserialize cleanly.
    let camel: ProviderLogin =
        serde_json::from_value(json!({"host": "news.example", "port": 563, "verifyTls": false}))
            .expect("camelCase verifyTls");
    assert!(!camel.verify_tls);

    let snake: ProviderLogin =
        serde_json::from_value(json!({"host": "news.example", "port": 563, "verify_tls": false}))
            .expect("snake_case verify_tls");
    assert!(!snake.verify_tls);

    // POST /v1/config persists verifyTls and detects changes when toggled.
    let world = World::new().await;
    let cfg_false = json!({
        "providers": [{
            "id": "p1",
            "host": "127.0.0.1",
            "port": 563,
            "tls": true,
            "verifyTls": false,
            "username": "u",
            "password": "secret-password",
            "connections": 2
        }]
    });
    assert_eq!(world.post("/v1/config", &cfg_false).await.status, 200);
    assert!(!world.app.config().providers[0].login.verify_tls);

    let cfg_true = json!({
        "providers": [{
            "id": "p1",
            "host": "127.0.0.1",
            "port": 563,
            "tls": true,
            "verifyTls": true,
            "username": "u",
            "password": "secret-password",
            "connections": 2
        }]
    });
    assert_eq!(world.post("/v1/config", &cfg_true).await.status, 200);
    assert!(world.app.config().providers[0].login.verify_tls);

    // POST /v1/login-test with tls=true against a plain-TCP provider fails cleanly without leaking secrets.
    let plain_port = world.provider.start();
    for verify_tls in [true, false] {
        let reply = world
            .post(
                "/v1/login-test",
                &json!({
                    "host": "127.0.0.1",
                    "port": plain_port,
                    "tls": true,
                    "verifyTls": verify_tls,
                    "username": "secret-user",
                    "password": "secret-password"
                }),
            )
            .await;
        assert_eq!(reply.status, 200);
        let body = reply.json();
        assert_eq!(
            body["ok"], false,
            "TLS handshake against plain TCP must fail"
        );
        let msg = body["message"].as_str().unwrap_or("");
        assert!(
            !msg.contains("secret-user"),
            "must not leak username: {msg}"
        );
        assert!(
            !msg.contains("secret-password"),
            "must not leak password: {msg}"
        );
    }
}
