//! The gate asks for all its pieces in one run: an answer that is late holds back no other, and a copy that is too slow is
//! given up wherever in the gate that is.

mod stream_world;

use std::collections::HashSet;
use std::fmt::Write as _;
use std::time::Duration;

use base64::Engine as _;
use serde_json::{Value, json};
use stream_world::{Answer, Fault, World, until, video};

/// Not smaller, for a Prepare reads the first 256 KB one piece after the other.
const PIECE: usize = 8 * 1024;
/// The gate's number, as it is when nobody changed it.
const GATE: usize = 750;
/// Two pieces the film's start does not need. The first was among the 300 that were asked for first, once; the other was not.
const EARLY: &str = "film376@x";
const LATER: &str = "film375@x";

async fn world(slow_copy_sec: f64) -> World {
    let world = World::new().await;
    let provider = json!({"id": "one", "host": "127.0.0.1", "port": world.port(), "tls": false, "username": "u",
                          "password": "p", "connections": 20});
    let settings = json!({"check_ahead": false, "slow_copy_sec": slow_copy_sec});
    world
        .configure(json!({"providers": [provider], "settings": settings}))
        .await;
    world
}

/// Posts a film of `pieces`: what a Prepare of it asks for.
fn posted(world: &World, pieces: usize, lane: &str) -> Value {
    let mut film = video(pieces * PIECE);
    film[..4].copy_from_slice(&[0x1a, 0x45, 0xdf, 0xa3]); // Matroska's first bytes
    let posted = world.provider.post("film", &film, PIECE);
    let mut nzb = format!("<nzb><file subject='\"Film.2024.mkv\" yEnc (1/{pieces})'><segments>");
    for (i, piece) in posted.items.iter().enumerate() {
        let (bytes, number, id) = (piece.size + 30, i + 1, &piece.id);
        write!(
            nzb,
            "<segment bytes='{bytes}' number='{number}'>{id}</segment>"
        )
        .expect("text");
    }
    nzb += "</segments></file></nzb>";
    json!({"jobId": "film", "key": "film", "lane": lane, "release": {"title": "Film.2024"},
           "nzb": base64::engine::general_purpose::STANDARD.encode(nzb)})
}

/// The pieces the gate asked for, each once.
fn looked_for(world: &World) -> HashSet<String> {
    let asked = world.provider.asked().into_iter();
    asked
        .filter_map(|line| line.strip_prefix("STAT ").map(str::to_owned))
        .collect()
}

async fn prepare(world: &World, asked: &Value) -> Answer {
    tokio::time::timeout(Duration::from_secs(8), world.post("/v1/prepare", asked))
        .await
        .expect("an answer, though a piece is held back")
}

#[tokio::test(flavor = "multi_thread")]
async fn one_answer_held_back_holds_back_no_other() {
    let world = world(10.0).await;
    let asked = posted(&world, GATE, "blocking");
    let provider = &world.provider;
    provider.fault(EARLY, Fault::GoneHeld);
    provider.hold(true);
    let meanwhile = async {
        until("every other piece is asked for", || {
            looked_for(&world).len() == GATE
        })
        .await;
        // The connection that holds it back answers nothing: this is another one.
        until("the late piece is asked for again", || {
            provider.asks("STAT", EARLY) == 2
        })
        .await;
        provider.hold(false);
    };
    let (said, ()) = tokio::join!(prepare(&world, &asked), meanwhile);
    let missing = (422, "missing_articles".to_owned(), true);
    assert_eq!(said.reason(), missing, "one piece missing refuses the copy");
}

#[tokio::test(flavor = "multi_thread")]
async fn a_copy_that_is_slow_anywhere_is_given_up_and_is_not_bad() {
    for piece in [EARLY, LATER] {
        let world = world(1.0).await;
        let asked = posted(&world, GATE, "blocking");
        world.provider.fault(piece, Fault::GoneHeld);
        world.provider.hold(true);
        let said = prepare(&world, &asked).await;
        world.provider.hold(false);
        assert_eq!(said.reason(), (504, "slow".to_owned(), false), "{piece}");
    }
}

#[tokio::test(flavor = "multi_thread")]
async fn a_copy_nobody_waits_for_may_be_slow() {
    let world = world(1.0).await;
    let asked = posted(&world, GATE, "readAhead");
    let late = Fault::Late(Duration::from_millis(1500));
    world.provider.fault(EARLY, late);
    let said = prepare(&world, &asked).await;
    assert_eq!(said.status, 200, "{}", said.json());
}

/// An upload that broke off: its last 2% are on no provider.
#[tokio::test(flavor = "multi_thread")]
async fn a_copy_whose_end_is_missing_is_refused_long_before_the_last_question() {
    let pieces = 5000;
    let world = world(10.0).await;
    let asked = posted(&world, pieces, "blocking");
    for piece in pieces * 98 / 100..pieces {
        world.provider.fault(&format!("film{piece}@x"), Fault::Gone);
    }
    let said = prepare(&world, &asked).await;
    let missing = (422, "missing_articles".to_owned(), true);
    assert_eq!(said.reason(), missing);
    let questions = looked_for(&world).len();
    assert!(
        questions <= 300,
        "{questions} questions before it was refused"
    );
}

#[tokio::test(flavor = "multi_thread")]
async fn as_many_pieces_are_asked_for_as_the_gates_number_says() {
    let world = world(10.0).await;
    let asked = posted(&world, GATE + 150, "blocking");
    let said = prepare(&world, &asked).await;
    assert_eq!(said.status, 200, "{}", said.json());
    assert_eq!(looked_for(&world).len(), GATE);
}
