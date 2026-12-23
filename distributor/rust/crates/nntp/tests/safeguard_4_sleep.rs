//! Codename: Kaiju's own test (VENDORED.md): a connection that slept with the machine gets no work. Each jump of the
//! wall clock here is a sleep: the clocks Tokio and `Instant` use stand still, as they do on a suspended machine.

use std::io::{BufRead, BufReader, Write};
use std::net::{TcpListener, TcpStream};
use std::sync::atomic::{AtomicBool, AtomicU64, AtomicUsize, Ordering::SeqCst};
use std::sync::{Arc, Mutex, PoisonError};
use std::thread;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use infinidysk_nntp::{Downloads, Endpoint, Pool, PoolConfig, TlsMode};

/// A provider that counts connections, and which of them an article came over.
#[derive(Default)]
struct Provider {
    logins: AtomicUsize,
    open: AtomicUsize,
    peak: AtomicUsize,
    quits: AtomicUsize,
    /// The connection each request came over, from 1.
    asked: Mutex<Vec<usize>>,
    /// Connections up to this number died without a sign: they stay open and answer nothing.
    dead: AtomicUsize,
    /// An article is held back while this is set.
    hold: AtomicBool,
}

impl Provider {
    fn start(self: &Arc<Self>) -> u16 {
        let listener = TcpListener::bind("127.0.0.1:0").expect("a free port");
        let port = listener.local_addr().expect("its address").port();
        let shared = Arc::clone(self);
        thread::spawn(move || {
            for stream in listener.incoming().flatten() {
                let provider = Arc::clone(&shared);
                // The thread of a connection closed just before this one sees that first. One left open on purpose is
                // held for 500 ms, so two at once are still counted.
                thread::sleep(Duration::from_millis(20));
                let number = provider.logins.fetch_add(1, SeqCst) + 1;
                let open = provider.open.fetch_add(1, SeqCst) + 1;
                provider.peak.fetch_max(open, SeqCst);
                thread::spawn(move || {
                    if provider.serve(&stream, number) != Some("quit") {
                        provider.open.fetch_sub(1, SeqCst);
                    }
                });
            }
        });
        port
    }

    fn serve(&self, mut out: &TcpStream, number: usize) -> Option<&'static str> {
        out.write_all(b"200 hello\r\n").ok()?;
        for line in BufReader::new(out).lines() {
            let line = line.ok()?;
            if number <= self.dead.load(SeqCst) {
                continue;
            }
            if line == "QUIT" {
                self.quits.fetch_add(1, SeqCst);
                // Counted as closed before the client hears it, so its next connection never seems one too many.
                self.open.fetch_sub(1, SeqCst);
                out.write_all(b"205 bye\r\n").ok();
                return Some("quit");
            }
            let mut asked = self.asked.lock().unwrap_or_else(PoisonError::into_inner);
            asked.push(number);
            drop(asked);
            while self.hold.load(SeqCst) {
                thread::sleep(Duration::from_millis(2));
            }
            out.write_all(b"223 0 <a@x>\r\n").ok()?;
        }
        None
    }

    fn asked(&self) -> Vec<usize> {
        let asked = self.asked.lock().unwrap_or_else(PoisonError::into_inner);
        asked.clone()
    }
}

struct World {
    provider: Arc<Provider>,
    pool: Arc<Pool>,
    /// Seconds since 1970 on the wall.
    clock: Arc<AtomicU64>,
}

impl World {
    fn new(connections: usize) -> Self {
        let provider = Arc::<Provider>::default();
        let endpoint = Endpoint::new(
            "127.0.0.1",
            provider.start(),
            TlsMode::Plain,
            None,
            Duration::from_secs(10),
        )
        .expect("an endpoint");
        let config = PoolConfig {
            max_connections: connections,
            pipeline_depth: 4,
            idle_timeout: Duration::from_secs(60),
            min_connections: 0,
        };
        let clock = Arc::new(AtomicU64::new(1_800_000_000));
        let wall = Arc::clone(&clock);
        let pool = Pool::new(endpoint, config, Downloads::new(connections * 4))
            .expect("a pool")
            .with_wall_clock(move || -> SystemTime {
                UNIX_EPOCH + Duration::from_secs(wall.load(SeqCst))
            });
        Self {
            provider,
            pool: Arc::new(pool),
            clock,
        }
    }

    async fn ask(&self) {
        self.pool.stat("a@x").await.expect("the article is there");
    }

    fn sleep(&self, secs: u64) {
        self.clock.fetch_add(secs, SeqCst);
    }

    fn logins(&self) -> usize {
        self.provider.logins.load(SeqCst)
    }
}

async fn until(what: &str, is: impl Fn() -> bool) {
    let wait = async {
        while !is() {
            tokio::time::sleep(Duration::from_millis(2)).await;
        }
    };
    tokio::time::timeout(Duration::from_secs(5), wait)
        .await
        .unwrap_or_else(|_| panic!("it never came to that: {what}"));
}

#[tokio::test]
async fn an_idle_connection_is_used_again_up_to_70_seconds_and_replaced_after() {
    for plan in [1, 2, 3, 4, 5] {
        for (secs, over) in [(69, vec![1, 1]), (70, vec![1, 1]), (71, vec![1, 2])] {
            let world = World::new(plan);
            world.ask().await;
            world.sleep(secs);
            world.ask().await;
            assert_eq!(world.provider.asked(), over, "plan {plan}, {secs} s");
        }
    }
}

#[tokio::test]
async fn a_connection_that_died_in_the_sleep_costs_no_wait_for_its_answer_and_no_place_over_the_plan()
 {
    for plan in [1, 3, 4, 5] {
        let world = World::new(plan);
        world.ask().await;
        world.provider.dead.store(1, SeqCst);
        world.sleep(71);
        let started = Instant::now();
        world.ask().await;
        let took = started.elapsed();
        // The read of a dead one ends after 10 s, its QUIT after 0.5 s.
        assert!(took < Duration::from_millis(1500), "plan {plan}: {took:?}");
        assert_eq!(world.provider.asked(), [1, 2], "plan {plan}");
        assert!(world.provider.peak.load(SeqCst) <= plan, "plan {plan}");
    }
}

#[tokio::test]
async fn every_idle_connection_that_slept_is_closed_not_only_the_one_asked_for() {
    for plan in [3, 4, 5] {
        let world = World::new(plan);
        world.pool.prewarm(plan).await;
        assert_eq!(world.logins(), plan);
        world.sleep(71);
        world.ask().await;
        until("all said goodbye", || {
            world.provider.quits.load(SeqCst) == plan
        })
        .await;
        assert_eq!(world.provider.asked(), [plan + 1], "plan {plan}");
        assert_eq!(world.provider.peak.load(SeqCst), plan, "plan {plan}");
    }
}

#[tokio::test]
async fn each_answer_starts_the_70_seconds_again() {
    let world = World::new(1);
    for _ in 0..4 {
        world.ask().await;
        world.sleep(69);
    }
    assert_eq!(world.provider.asked(), [1; 4]);
}

#[tokio::test]
async fn a_clock_set_back_closes_nothing() {
    let world = World::new(1);
    world.ask().await;
    world.clock.fetch_sub(3600, SeqCst);
    world.ask().await;
    assert_eq!(world.provider.asked(), [1, 1]);
}

#[tokio::test]
async fn a_connection_with_work_is_kept_through_the_jump() {
    let world = World::new(1);
    world.provider.hold.store(true, SeqCst);
    let pool = Arc::clone(&world.pool);
    let first = tokio::spawn(async move { pool.stat("a@x").await });
    until("it is asked", || world.provider.asked().len() == 1).await;
    world.sleep(71);
    let pool = Arc::clone(&world.pool);
    let second = tokio::spawn(async move { pool.stat("a@x").await });
    tokio::time::sleep(Duration::from_millis(50)).await;
    world.provider.hold.store(false, SeqCst);
    for asked in [first, second] {
        asked.await.expect("no panic").expect("answered");
    }
    assert_eq!(world.provider.asked(), [1, 1]);
}
