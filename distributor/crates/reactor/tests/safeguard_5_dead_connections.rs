//! A jump in a video never freezes, also when connections to the provider died without a sign while they had no work.

mod stream_world;

use std::time::{Duration, Instant};

use serde_json::json;
use stream_world::{Fault, World, same, video};

const PIECE: usize = 16 * 1024;
/// What one jump asks for.
const JUMP: usize = 24 * PIECE;

struct Watching {
    world: World,
    film: Vec<u8>,
}

impl Watching {
    /// A film under way over `plan` connections, all of them open.
    async fn new(plan: usize) -> Self {
        let world = World::new().await;
        world
            .configure(json!({
                "providers": [{"id": "one", "host": "127.0.0.1", "port": world.port(), "tls": false, "username": "u",
                               "password": "p", "connections": plan}],
            }))
            .await;
        let film = video(40 * JUMP);
        world.film("film", "film.mkv", &film, PIECE);
        let watching = Self { world, film };
        watching.jump(0).await;
        watching.world.app.usenet.client().prewarm(plan).await;
        watching
    }

    /// Jumps to a part nothing was read of, and says how long all of it took.
    async fn jump(&self, to: usize) -> Duration {
        let from = to * JUMP;
        let started = Instant::now();
        let got = self
            .world
            .part("film", &format!("{from}-{}", from + JUMP - 1))
            .await;
        let took = started.elapsed();
        assert_eq!(got.status, 206, "jump {to} after {took:?}: {}", got.json());
        same(&got.body, &self.film[from..from + JUMP], "the jump");
        took
    }
}

/// A pause in which every connection is without work: the player plays from its full cache.
const PAUSE: Duration = Duration::from_millis(700);

#[tokio::test(flavor = "multi_thread")]
async fn a_jump_right_after_every_idle_connection_died_does_not_freeze() {
    for plan in [1, 2, 4, 20, 100] {
        let watching = Watching::new(plan).await;
        tokio::time::sleep(PAUSE).await;
        let healthy = watching.jump(10).await;
        tokio::time::sleep(PAUSE).await;
        watching.world.provider.die();
        let dead = watching.jump(20).await;
        println!("plan {plan}: healthy {healthy:?}, dead {dead:?}");
        // Half a second to know it, and a login.
        assert!(dead < Duration::from_millis(1500), "plan {plan}: {dead:?}");
        let peak = watching.world.provider.peak();
        assert!(peak <= plan, "plan {plan}: {peak} at once");
    }
}

#[tokio::test(flavor = "multi_thread")]
async fn connections_that_died_are_replaced_before_the_next_jump() {
    let mut all = Vec::new();
    for plan in [4, 20, 100] {
        let watching = Watching::new(plan).await;
        tokio::time::sleep(PAUSE).await;
        let healthy = watching.jump(10).await;
        watching.world.provider.die();
        all.push((plan, watching, healthy));
    }
    // Each is asked after 10 s without work.
    tokio::time::sleep(Duration::from_secs(13)).await;
    for (plan, watching, healthy) in all {
        let provider = &watching.world.provider;
        let logins = provider.logins();
        let after = watching.jump(20).await;
        println!("plan {plan}: healthy {healthy:?}, after {after:?}");
        assert!(
            after < healthy + Duration::from_millis(200),
            "plan {plan}: {healthy:?}, then {after:?}"
        );
        assert_eq!(
            provider.logins(),
            logins,
            "plan {plan}: nothing left to open"
        );
        assert_eq!(provider.open(), plan, "plan {plan}");
        assert!(provider.peak() <= plan, "plan {plan}: {}", provider.peak());
    }
}

#[tokio::test(flavor = "multi_thread")]
async fn a_late_article_is_waited_for_and_costs_no_connection() {
    let watching = Watching::new(20).await;
    let provider = &watching.world.provider;
    for piece in 20 * 24..21 * 24 {
        provider.fault(
            &format!("film-{piece}@x"),
            Fault::Late(Duration::from_millis(1200)),
        );
    }
    tokio::time::sleep(PAUSE).await;
    let logins = provider.logins();
    let took = watching.jump(20).await;
    println!("late: {took:?}");
    assert_eq!(provider.logins(), logins, "none was taken for dead");
}

#[tokio::test(flavor = "multi_thread")]
async fn a_jump_does_not_freeze_when_only_the_older_connections_died() {
    let watching = Watching::new(20).await;
    tokio::time::sleep(PAUSE).await;
    let provider = &watching.world.provider;
    provider.die_up_to(10);
    let took = watching.jump(20).await;
    println!("half dead: {took:?}");
    assert!(took < Duration::from_millis(1500), "{took:?}");
    assert!(provider.peak() <= 20, "{}", provider.peak());
}
