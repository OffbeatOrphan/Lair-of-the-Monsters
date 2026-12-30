//! The provider's connections are for whoever needs them: a Prepare lets go of those it opened for itself.

mod stream_world;

use std::fmt::Write as _;
use std::time::Duration;

use base64::Engine as _;
use reactor::catalog::FileLookup as _;
use serde_json::{Value, json};
use stream_world::{Answer, Fault, World, same, until, video};

/// Small, for a Prepare reads much of a film to find its length.
const PIECE: usize = 200;
/// What stays open for the film's start.
const SPARE: usize = 12;

async fn world(plan: usize) -> World {
    world_of(&[plan]).await
}

/// Several providers with these plans, on one level. All are the one stand-in, which counts the connections of all.
async fn world_of(plans: &[usize]) -> World {
    let world = World::new().await;
    let providers: Vec<_> = plans
        .iter()
        .enumerate()
        .map(|(i, plan)| {
            json!({"id": format!("p{i}"), "host": "127.0.0.1", "port": world.port(), "tls": false, "username": "u",
                   "password": "p", "connections": plan})
        })
        .collect();
    world.configure(json!({ "providers": providers })).await;
    world
}

/// Posts a film of `pieces`, each answered `late` so that a Prepare opens many connections: its bytes, and what a Prepare
/// of it asks for.
fn posted(world: &World, name: &str, pieces: usize, late: Duration) -> (Vec<u8>, Value) {
    let mut film = video(pieces * PIECE);
    film[..4].copy_from_slice(&[0x1a, 0x45, 0xdf, 0xa3]); // Matroska's first bytes
    let posted = world.provider.post(name, &film, PIECE);
    let mut nzb = format!("<nzb><file subject='\"{name}.2024.mkv\" yEnc (1/{pieces})'><segments>");
    for (i, piece) in posted.items.iter().enumerate() {
        world.provider.fault(&piece.id, Fault::Late(late));
        let (bytes, number, id) = (piece.size + 30, i + 1, &piece.id);
        write!(
            nzb,
            "<segment bytes='{bytes}' number='{number}'>{id}</segment>"
        )
        .expect("text");
    }
    nzb += "</segments></file></nzb>";
    let asked = json!({"jobId": name, "key": name, "lane": "blocking", "release": {"title": format!("{name}.2024")},
                       "nzb": base64::engine::general_purpose::STANDARD.encode(nzb)});
    (film, asked)
}

/// A small plan needs quicker answers to be done in time.
fn late(plan: usize) -> Duration {
    Duration::from_millis(plan.min(20) as u64)
}

async fn prepare(world: &World, asked: &Value) -> Answer {
    let said = world.post("/v1/prepare", asked).await;
    assert_eq!(said.status, 200, "{}", said.json());
    said
}

/// No more than `most` are open soon, and it stays so.
async fn goes_down_to(world: &World, most: usize) {
    until("the spare connections are closed", || {
        world.provider.open() <= most
    })
    .await;
    tokio::time::sleep(Duration::from_millis(1500)).await;
    assert!(world.provider.open() <= most, "{}", world.provider.open());
}

/// Runs `check` for each plan, all at the same time: each has its own world.
async fn each_plan<F: Future<Output = ()> + Send + 'static>(check: impl Fn(usize) -> F) {
    let mut plans = tokio::task::JoinSet::new();
    for plan in [1, 4, 10, 20, 100] {
        plans.spawn(check(plan));
    }
    while let Some(done) = plans.join_next().await {
        done.expect("a plan's check");
    }
}

#[tokio::test(flavor = "multi_thread")]
async fn after_a_prepare_its_spare_connections_are_closed() {
    each_plan(|plan| async move {
        let world = world(plan).await;
        let (film, asked) = posted(&world, "one", 600, late(plan));
        let said = prepare(&world, &asked).await.json();
        let provider = &world.provider;
        assert_eq!(provider.peak(), plan, "a Prepare takes what it can");
        goes_down_to(&world, plan.min(SPARE)).await;
        assert_eq!(provider.open(), plan.min(SPARE), "plan {plan}");

        // The film's start finds its connections open.
        let logins = provider.logins();
        let id = said["fileId"].as_str().expect("a file");
        world.add((*world.app.catalog.file(id).expect("in the catalog")).clone());
        let got = world.part(id, &format!("0-{}", 12 * PIECE - 1)).await;
        assert_eq!(got.status, 206, "plan {plan}: {}", got.json());
        same(&got.body, &film[..12 * PIECE], "the film's start");
        assert_eq!(provider.logins(), logins, "plan {plan}: it had to log in");
        assert!(provider.peak() <= plan, "plan {plan}: {}", provider.peak());
    })
    .await;
}

#[tokio::test(flavor = "multi_thread")]
async fn after_a_refused_prepare_too() {
    each_plan(|plan| async move {
        let world = world(plan).await;
        let (_, asked) = posted(&world, "gone", 600, late(plan));
        for piece in 300..600 {
            world.provider.fault(&format!("gone{piece}@x"), Fault::Gone);
        }
        let said = world.post("/v1/prepare", &asked).await;
        assert_ne!(said.status, 200, "plan {plan}");
        let peak = world.provider.peak();
        assert!(peak >= plan.min(SPARE + 1), "plan {plan}: only {peak}");
        goes_down_to(&world, plan.min(SPARE)).await;
        assert!(world.provider.peak() <= plan, "plan {plan}");
    })
    .await;
}

#[tokio::test(flavor = "multi_thread")]
async fn after_a_cancelled_prepare_too() {
    each_plan(|plan| async move {
        let world = world(plan).await;
        // So late that its connections are still at work when the first look comes.
        let (_, asked) = posted(&world, "one", 600, Duration::from_millis(600));
        let cancel = async {
            until("all are open", || world.provider.open() == plan).await;
            tokio::time::sleep(Duration::from_millis(200)).await; // and most have logged in
            world.ask("DELETE", "/v1/jobs/one", "", "").await
        };
        let (said, cancelled) = tokio::join!(world.post("/v1/prepare", &asked), cancel);
        assert_eq!((said.status, cancelled.status), (409, 204), "plan {plan}");
        goes_down_to(&world, plan.min(SPARE)).await;
        assert!(world.provider.peak() <= plan, "plan {plan}");
    })
    .await;
}

#[tokio::test(flavor = "multi_thread")]
async fn a_prepare_soon_after_another_finds_the_connections_open() {
    let world = world(100).await;
    let mut logins = 0;
    for n in 0..5 {
        let (_, asked) = posted(&world, &format!("n{n}-"), 600, late(100));
        prepare(&world, &asked).await;
        if n == 0 {
            logins = world.provider.logins();
        }
        tokio::time::sleep(Duration::from_millis(300)).await;
    }
    // A request that is given up while its connection logs in costs one, so a few are none too many.
    let more = world.provider.logins() - logins;
    assert!(more < 100 - SPARE, "{more} new logins: they were closed");
}

#[tokio::test(flavor = "multi_thread")]
async fn a_prepare_that_begins_as_the_spare_ones_close_goes_well() {
    let mut worlds = tokio::task::JoinSet::new();
    for first in 0..5 {
        worlds.spawn(async move {
            let world = world(20).await;
            for n in 0..3 {
                let name = format!("n{n}-");
                let (_, asked) = posted(&world, &name, 200, Duration::from_millis(5));
                prepare(&world, &asked).await;
                // Around the pause of one second, a little before to a little after.
                tokio::time::sleep(Duration::from_millis(990 + 2 * (first * 3 + n))).await;
            }
            let peak = world.provider.peak();
            assert!(peak <= 20, "{peak}");
        });
    }
    while let Some(done) = worlds.join_next().await {
        done.expect("a world's Prepares");
    }
}

#[tokio::test(flavor = "multi_thread")]
async fn several_providers_share_the_numbers() {
    for (plans, all) in [
        (&[50, 50][..], 100),
        (&[1, 100], 101),
        (&[3, 50, 7], 60),
        (&[4, 4], 8),
    ] {
        let world = world_of(plans).await;
        let (provider, client) = (&world.provider, world.app.usenet.client());
        for ask in [1, 25, 200] {
            client.prewarm(ask).await;
            assert_eq!(provider.open(), all.min(ask), "{plans:?}: asked for {ask}");
        }
        for keep in [25, SPARE] {
            assert_eq!(client.let_go_of_spare(keep), 0);
            goes_down_to(&world, all.min(keep)).await;
            assert_eq!(provider.open(), all.min(keep), "{plans:?}: kept {keep}");
        }
        assert_eq!(provider.peak(), all, "{plans:?}");
    }
}
