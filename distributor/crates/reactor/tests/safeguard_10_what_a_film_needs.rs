//! Playback opens as many connections as its films need: few for a steady film, more while too little is loaded ahead, and
//! never more than the plan. Seen from outside: what the stand-in provider counts, and what a player has.
//!
//! The films are small ones, and their pieces too: what counts is how long an article takes against how much film is in it.

mod stream_world;

use std::fmt::Write as _;
use std::io;
use std::sync::{Arc, LazyLock, Mutex};
use std::time::{Duration, Instant};

use base64::Engine as _;
use serde_json::{Value, json};
use stream_world::{Fault, World, lock, same, video};
use tokio::io::AsyncReadExt as _;
use tokio::task::JoinSet;

const PIECE: usize = 16 * 1024;
/// How many pieces are loaded ahead of a player at most.
const AHEAD: usize = 256;
/// What playback begins with, all films together.
const REST: usize = 12;
/// What it opens without a longer lack.
const NORMAL: usize = 25;
/// A reader that waits while all are busy may open one more. On a busy machine that comes more than once.
const WAITING: usize = 3;
/// A player holds so much of the film, and starts to play with this much.
const HOLDS: Duration = Duration::from_secs(10);
const STARTS_WITH: Duration = Duration::from_secs(2);
/// As long as something is loaded ahead of it, it holds more than this.
const STILL_FULL: Duration = Duration::from_secs(8);
/// Nobody sees a shorter one.
const FREEZE: Duration = Duration::from_millis(100);
/// As late as a real provider's articles are.
const USUAL: Duration = Duration::from_millis(120);

static FILM: LazyLock<Vec<u8>> = LazyLock::new(|| video(32_000_000));

/// Everything the program logs in this file's tests.
#[derive(Clone, Default)]
struct Log(Arc<Mutex<Vec<u8>>>);

impl io::Write for Log {
    fn write(&mut self, said: &[u8]) -> io::Result<usize> {
        lock(&self.0).extend_from_slice(said);
        Ok(said.len())
    }

    fn flush(&mut self) -> io::Result<()> {
        Ok(())
    }
}

static LOG: LazyLock<Log> = LazyLock::new(|| {
    let log = Log::default();
    let writer = log.clone();
    tracing_subscriber::fmt()
        .with_ansi(false)
        .with_max_level(tracing::Level::INFO)
        .with_writer(move || writer.clone())
        .init();
    log
});

/// A film as a player sees it.
#[derive(Clone, Copy)]
struct Film {
    id: &'static str,
    /// Its bytes a second, the same all the time.
    speed: u64,
}

impl Film {
    /// How long these bytes play.
    fn time(self, bytes: usize) -> Duration {
        Duration::from_micros(bytes as u64 * 1_000_000 / self.speed)
    }

    /// Posts `secs` of it, and tells its length. Every article is `late`.
    fn post(self, world: &World, secs: u64, late: Duration) {
        let bytes = usize::try_from(self.speed * secs).expect("a small film");
        world.film(self.id, &format!("{}.mkv", self.id), &FILM[..bytes], PIECE);
        world.lasts(self.id, self.time(bytes).as_secs_f64());
        self.late_from(world, 0, bytes.div_ceil(PIECE), late);
    }

    fn late_from(self, world: &World, from: usize, to: usize, late: Duration) {
        for piece in from..to {
            let piece = format!("{}-{piece}@x", self.id);
            world.provider.fault(&piece, Fault::Late(late));
        }
    }

    /// Plays it from the start for `secs`: takes what it gets until it holds [`HOLDS`], and then what it plays.
    async fn play(self, world: &World, secs: u64) -> Seen {
        let path = format!("/v1/stream/{}?biome=tv", self.id);
        let mut stream = world.open("GET", &path, "Range: bytes=0-\r\n", "").await;
        let mut buf = vec![0; PIECE];
        let (mut taken, mut played) = (0, Duration::ZERO);
        let (mut plays, mut was_full) = (false, false);
        let mut seen = Seen {
            frozen: Duration::ZERO,
            least: HOLDS,
        };
        let started = Instant::now();
        let mut last = started;
        while started.elapsed() < Duration::from_secs(secs) {
            let tick = tokio::time::sleep(Duration::from_millis(20));
            if self.time(taken).saturating_sub(played) < HOLDS {
                tokio::select! {
                    more = stream.read(&mut buf) => {
                        let more = more.expect("the film");
                        assert!(more > 0, "{}: the stream ended", self.id);
                        taken += more;
                    }
                    () = tick => {}
                }
            } else {
                was_full = true;
                tick.await;
            }
            let passed = last.elapsed();
            last += passed;
            let held = self.time(taken).saturating_sub(played);
            plays |= held >= STARTS_WITH;
            if plays {
                played += passed.min(held);
                seen.frozen += passed.saturating_sub(held);
            }
            if was_full {
                seen.least = seen.least.min(held);
            }
        }
        assert!(plays, "{}: it never began to play", self.id);
        println!("{}: {seen:?}", self.id);
        seen
    }
}

/// What the player had.
#[derive(Debug)]
struct Seen {
    /// How long it had nothing to play.
    frozen: Duration,
    /// The least it held after it had been full. It stays about full as long as something is loaded ahead of it.
    least: Duration,
}

/// A provider with this plan, who counts what is open.
async fn world(plan: usize) -> Arc<World> {
    LazyLock::force(&LOG);
    let world = World::new().await;
    world.provider.keep_to_plan(plan, Duration::ZERO);
    let provider = json!({"id": "one", "host": "127.0.0.1", "port": world.port(), "tls": false, "username": "u",
                          "password": "p", "connections": plan});
    world.configure(json!({ "providers": [provider] })).await;
    Arc::new(world)
}

/// Plays it beside whatever else the test does.
fn player(world: &Arc<World>, film: Film, secs: u64) -> tokio::task::JoinHandle<Seen> {
    let world = Arc::clone(world);
    tokio::spawn(async move { film.play(&world, secs).await })
}

async fn secs(secs: u64) {
    tokio::time::sleep(Duration::from_secs(secs)).await;
}

/// Catches: connections opened for each piece that is read ahead, a number that goes up and down, and spare ones that are
/// closed and opened again.
#[tokio::test(flavor = "multi_thread")]
async fn a_steady_film_keeps_its_few_connections() {
    let world = world(100).await;
    let provider = &world.provider;
    let film = Film {
        id: "steady",
        speed: 250_000,
    };
    film.post(&world, 120, USUAL);
    let playing = player(&world, film, 90);
    secs(10).await;
    let logins = provider.logins();
    let seen = playing.await.expect("the player");
    let (most, later) = (provider.most(), provider.logins() - logins);
    println!("a steady film: {most} at most, {later} logins after 10 s");
    assert!(seen.frozen < FREEZE, "{seen:?}");
    assert!(most <= REST + WAITING, "{most} at once");
    assert_eq!(later, 0, "logins after the first 10 s");
}

/// Catches: a number that counts for each film, and a jump that is taken for a film that lacks something.
#[tokio::test(flavor = "multi_thread")]
async fn two_steady_films_and_jumps_make_do_with_them_too() {
    let world = world(100).await;
    let films = ["one", "two"].map(|id| Film { id, speed: 250_000 });
    let mut playing = Vec::new();
    for film in films {
        film.post(&world, 120, USUAL);
        playing.push(player(&world, film, 20));
        secs(4).await;
    }
    for piece in [900, 1200, 1500] {
        jump(&world, films[0], piece).await;
        secs(3).await;
    }
    for playing in playing {
        let seen = playing.await.expect("the player");
        assert!(seen.frozen < FREEZE, "{seen:?}");
    }
    let most = world.provider.most();
    println!("two steady films: {most} at most");
    assert!(most <= REST + WAITING, "{most} at once");
}

/// Eight pieces from `piece` on, by the same player.
async fn jump(world: &World, film: Film, piece: usize) -> Duration {
    let (from, to) = (piece * PIECE, (piece + 8) * PIECE);
    let (path, range) = (
        format!("/v1/stream/{}?biome=tv", film.id),
        format!("Range: bytes={from}-{}\r\n", to - 1),
    );
    let started = Instant::now();
    let got = world.ask("GET", &path, &range, "").await;
    let took = started.elapsed();
    assert_eq!(got.status, 206, "after {took:?}: {}", got.json());
    same(&got.body, &FILM[from..to], "the jump");
    took
}

/// Twelve connections load 0.2 MB/s of these, less than the film plays. Catches: a number that stays where it began.
#[tokio::test(flavor = "multi_thread")]
async fn articles_1_s_late_get_more_connections_from_the_start() {
    let mut cases = JoinSet::new();
    for ids in [&["late"][..], &["late-a", "late-b"]] {
        cases.spawn(async move {
            let world = world(100).await;
            let mut playing = Vec::new();
            for id in ids {
                let film = Film { id, speed: 200_000 };
                film.post(&world, 60, Duration::from_secs(1));
                playing.push(player(&world, film, 25));
            }
            secs(1).await;
            let first = world.provider.most();
            for playing in playing {
                let seen = playing.await.expect("the player");
                assert!(seen.frozen < FREEZE, "{ids:?}: {seen:?}");
            }
            let most = world.provider.most();
            println!("{ids:?}: {first} at first, {most} at most");
            assert!(first <= REST + WAITING, "{ids:?}: {first} at first");
            assert!(most > REST + WAITING, "{ids:?}: only {most}");
        });
    }
    while let Some(done) = cases.join_next().await {
        done.expect("the films");
    }
}

/// The provider is well at first, and then so slow that 25 connections load less than the film plays. Catches: a number that
/// ends at 25, and one that rises only after nothing is loaded ahead any more.
#[tokio::test(flavor = "multi_thread")]
async fn a_provider_that_gets_slow_gets_more_than_25_before_the_player_lacks_anything() {
    let world = world(100).await;
    let film = Film {
        id: "slower",
        speed: 300_000,
    };
    film.post(&world, 75, Duration::from_millis(10));
    // What is asked for in the first moments: what the player holds, and what is loaded ahead of it.
    let healthy = 183 + AHEAD;
    let all = 75 * 300_000_usize;
    film.late_from(&world, healthy, all.div_ceil(PIECE), Duration::from_secs(2));
    let playing = player(&world, film, 40);
    secs(3).await;
    let first = world.provider.most();
    let seen = playing.await.expect("the player");
    let most = world.provider.most();
    println!("a provider that gets slow: {first} at first, {most} at most");
    assert!(first <= REST + WAITING, "{first} at first");
    assert!(most > NORMAL + WAITING, "only {most}");
    assert!(seen.least > STILL_FULL, "{seen:?}");
    let said = String::from_utf8_lossy(&lock(&LOG.0)).into_owned();
    for line in [
        "playback connections: 12 -> 18, too little is loaded ahead",
        "playback connections: 25 -> 37, still too little after 5 s",
    ] {
        assert!(said.contains(line), "not in the log: {line}\n{said}");
    }
}

/// What a Prepare of another film asks for, which wants every connection for a while.
fn another(world: &World) -> Value {
    const PIECES: usize = 400;
    const SMALL: usize = 8 * 1024; // not smaller, for a Prepare reads the first 256 KB one piece after the other
    let mut film = FILM[..PIECES * SMALL].to_vec();
    film[..4].copy_from_slice(&[0x1a, 0x45, 0xdf, 0xa3]); // Matroska's first bytes
    let posted = world.provider.post("another", &film, SMALL);
    let mut nzb = format!("<nzb><file subject='\"another.2024.mkv\" yEnc (1/{PIECES})'><segments>");
    for (i, piece) in posted.items.iter().enumerate() {
        let late = Fault::Late(Duration::from_millis(10));
        world.provider.fault(&piece.id, late);
        let (bytes, number, id) = (piece.size + 30, i + 1, &piece.id);
        write!(
            nzb,
            "<segment bytes='{bytes}' number='{number}'>{id}</segment>"
        )
        .expect("text");
    }
    nzb += "</segments></file></nzb>";
    json!({"jobId": "another", "key": "another", "lane": "blocking", "release": {"title": "Another.2024"},
           "nzb": base64::engine::general_purpose::STANDARD.encode(nzb)})
}

/// The film needs half of a small plan's connections all the time, so the number goes up to the plan's room. Catches: a rule
/// that forgets the plan or its free places, and a Prepare that comes before the film that plays.
#[tokio::test(flavor = "multi_thread")]
async fn no_plan_is_passed_by_a_film_that_lacks_something_a_jump_and_a_prepare() {
    let mut plans = JoinSet::new();
    for (plan, late) in [(1, 40), (4, 160), (10, 370), (20, 740), (100, 1000)] {
        plans.spawn(async move {
            let world = world(plan).await;
            let film = Film {
                id: "film",
                speed: 200_000,
            };
            film.post(&world, 90, Duration::from_millis(late));
            let playing = player(&world, film, 25);
            secs(12).await;
            let asked = another(&world);
            let prepare = async {
                let started = Instant::now();
                let said = world.post("/v1/prepare", &asked).await;
                (said, started.elapsed())
            };
            let jumps = async {
                tokio::time::sleep(Duration::from_millis(200)).await;
                jump(&world, film, 900).await
            };
            let ((said, prepared), jumped) = tokio::join!(prepare, jumps);
            let seen = playing.await.expect("the player");
            let most = world.provider.most();
            println!(
                "plan {plan}: {most} at most, jump {jumped:?}, Prepare {prepared:?}, {seen:?}"
            );
            // The film may need a plan's only connection for itself: the Prepare is then told so.
            if plan > 1 {
                assert_eq!(said.status, 200, "plan {plan}: {}", said.json());
            }
            assert!(most <= plan, "plan {plan}: {most} at once");
            assert_eq!(world.provider.refused(), 0, "plan {plan}");
            assert!(seen.frozen < FREEZE, "plan {plan}: {seen:?}");
        });
    }
    while let Some(done) = plans.join_next().await {
        done.expect("a plan");
    }
}
