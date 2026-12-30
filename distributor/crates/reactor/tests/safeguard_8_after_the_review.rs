//! Connections that are let go of, hang or are slow: what the review of the faster switch and the spare connections found.

mod stream_world;

use std::sync::Arc;
use std::time::{Duration, Instant};

use serde_json::json;
use stream_world::{Provider, World, same, until, video};

const PIECE: usize = 16 * 1024;
/// The pieces one jump asks for.
const JUMP: usize = 24;
/// What stays open for a film's start, and what playback opens by itself.
const SPARE: usize = 12;
const PLAYBACK_MOST: usize = 25;
/// Every connection is without work for this long: a player plays from its full cache.
const PAUSE: Duration = Duration::from_millis(300);

struct House {
    world: World,
    film: Vec<u8>,
}

impl House {
    /// A film, and a provider that keeps to a plan of `plan` and counts a closed connection for `still_counts` more.
    async fn new(plan: usize, still_counts: Duration) -> Self {
        let world = World::new().await;
        world.provider.keep_to_plan(plan, still_counts);
        world
            .configure(json!({
                "providers": [{"id": "one", "host": "127.0.0.1", "port": world.port(), "tls": false, "username": "u",
                               "password": "p", "connections": plan}],
            }))
            .await;
        let film = video(20 * JUMP * PIECE);
        world.film("film", "film.mkv", &film, PIECE);
        Self { world, film }
    }

    fn provider(&self) -> &Arc<Provider> {
        &self.world.provider
    }

    async fn open(&self, connections: usize) {
        self.world.app.usenet.client().prewarm(connections).await;
    }

    fn let_go_of_spare(&self, keep: usize) -> usize {
        self.world.app.usenet.client().let_go_of_spare(keep)
    }

    /// Jumps to a part nothing was read of, and says how long all of it took.
    async fn jump(&self, to: usize) -> Duration {
        let bytes = to * JUMP * PIECE..(to + 1) * JUMP * PIECE;
        let started = Instant::now();
        let range = format!("{}-{}", bytes.start, bytes.end - 1);
        let got = self.world.part("film", &range).await;
        let took = started.elapsed();
        assert_eq!(got.status, 206, "jump {to}, {took:?}: {}", got.json());
        same(&got.body, &self.film[bytes], "the jump");
        took
    }
}

/// Catches: closed connections the provider still counts, for whose refusal the pool cuts its plan down for minutes.
#[tokio::test(flavor = "multi_thread")]
async fn a_refusal_after_spare_connections_were_let_go_of_costs_no_plan() {
    for (plan, usable) in [(20, 18), (100, 95)] {
        let house = House::new(plan, Duration::from_secs(1)).await;
        let provider = house.provider();
        house.open(plan).await;
        assert_eq!(provider.open(), usable);
        assert_eq!(house.let_go_of_spare(SPARE), 0);
        until("the spare ones are closed", || provider.open() == SPARE).await;
        // The next Prepare wants them all, while the provider still counts those just closed.
        let started = Instant::now();
        while provider.open() < usable {
            house.open(plan).await;
            tokio::time::sleep(Duration::from_millis(50)).await;
            let (open, took) = (provider.open(), started.elapsed());
            assert!(
                took < Duration::from_secs(5),
                "plan {plan}: {open} after {took:?}"
            );
        }
        println!(
            "plan {plan}: all open again after {:?}, refused {}",
            started.elapsed(),
            provider.refused()
        );
        assert!(provider.refused() > 0, "the test is no test");
    }
}

/// Catches: logins under way that count as open, so that those which are logged in are closed for them.
#[tokio::test(flavor = "multi_thread")]
async fn logins_that_hang_cost_no_connection_that_is_there() {
    let house = House::new(100, Duration::ZERO).await;
    let provider = house.provider();
    house.open(SPARE).await;
    provider.shut_doors(true);
    let app = house.world.app.clone();
    let more = tokio::spawn(async move { app.usenet.client().prewarm(SPARE + 8).await });
    until("eight more are being opened", || {
        provider.open() == SPARE + 8
    })
    .await;
    assert_eq!(
        house.let_go_of_spare(SPARE),
        8,
        "so many are still too many"
    );
    tokio::time::sleep(PAUSE).await;
    assert_eq!(provider.alive(), SPARE);
    provider.shut_doors(false);
    more.await.expect("the rest opens");
    assert_eq!(house.let_go_of_spare(SPARE), 0);
    until("the spare ones are closed", || provider.open() == SPARE).await;
}

/// Catches: a trim that goes on limiting how many of a film's own connections are replaced when they die later.
#[tokio::test(flavor = "multi_thread")]
async fn after_a_trim_a_films_dead_connections_are_all_replaced() {
    let house = House::new(100, Duration::ZERO).await;
    let provider = house.provider();
    house.open(100).await;
    tokio::time::sleep(PAUSE).await;
    provider.fell(&provider.numbers()[..1]);
    let all = provider.open();
    house.jump(1).await;
    until("the dead one is closed", || provider.open() < all).await;
    house.let_go_of_spare(SPARE);
    until("the spare ones are closed", || provider.open() <= SPARE).await;
    house.open(PLAYBACK_MOST).await;
    tokio::time::sleep(PAUSE).await;
    let numbers = provider.numbers();
    assert_eq!(numbers.len(), PLAYBACK_MOST);
    provider.fell(&numbers[..15]);
    house.jump(3).await;
    until("the film has its connections again", || {
        provider.forgot_the_dead() && provider.open() >= PLAYBACK_MOST
    })
    .await;
}
