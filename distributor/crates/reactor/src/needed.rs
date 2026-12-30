//! How many connections playback may open: as many as the films need at the moment, and no fixed number. Once a second it
//! is looked at how much is loaded ahead of each player. What a look says depends only on what is handed to it and on the
//! looks before: no network, no clock and no lock in here.
//!
//! The number rises at once and never falls while a film is open, so it cannot go up and down. Connections without work
//! close by themselves after a minute, and after the last film it is back at the start.

use std::time::{Duration, Instant};

/// Playback may always open so many: enough for the heaviest disc on a healthy provider (5 connections read 119 MB/s), and
/// as many as a Prepare leaves open, so that a film's start neither opens nor closes any.
pub const REST: usize = 12;
/// For each film that is open at least so many: they do not wait for each other.
const PER_FILM: usize = 5;
/// Up to here one look is enough to add some. More are rarely needed, and are taken from whoever comes next.
const NORMAL: usize = 25;
/// The least that is added at once. Half of what there are is the rule, but on few that would take too many looks.
const STEP: usize = 5;
/// A stream younger than this is not judged: a cold start needs about a second for its first 10 MB.
const YOUNG: Duration = Duration::from_secs(2);
/// Above [`NORMAL`], too little has to be loaded in this many looks in a row: the speed is measured over three seconds, and
/// what was added last must show in it first.
const LOOKS: u32 = 5;
/// The last step helped when loading is faster by this many hundredths. Less than that is chance.
const HELPED: u64 = 10;
/// When it did not help, the line is full or the provider gives no more: this long nothing is added.
const WAIT: Duration = Duration::from_secs(30);
/// What all streams together may hold ahead of their players: `READ_AHEAD_TOTAL` of `stream.rs`.
const READ_AHEAD_TOTAL: u64 = 128 << 20;

/// The heaviest scenes of a disc, in bytes a second. A film whose length is not known may need as much.
const PEAK: u64 = 16_000_000;
/// Average speeds that a film can have, in bytes a second. Outside of them its length must be wrong.
const PLAUSIBLE: std::ops::RangeInclusive<u64> = 100_000..=30_000_000;

/// A film's average speed in bytes a second. None: its length is not known, or cannot be true.
pub fn average(size: u64, duration_sec: Option<f64>) -> Option<u64> {
    let length = Duration::try_from_secs_f64(duration_sec?).ok()?;
    let speed = (u128::from(size) * 1000).checked_div(length.as_millis())?;
    u64::try_from(speed).ok().filter(|s| PLAUSIBLE.contains(s))
}

/// How fast a film with this average speed may have to load. A scene can need three times the average, but no more than a
/// disc's peak; a film near that peak gets half more than its average. The three and the half are assumptions.
pub fn needs(average: Option<u64>) -> u64 {
    average.map_or(PEAK, |speed| (3 * speed).min(PEAK.max(speed * 3 / 2)))
}

/// One player's stream. All in bytes, or bytes a second.
#[derive(Clone, Debug)]
pub struct Stream {
    pub age: Duration,
    /// Loaded from the reading position up to the first gap. None: nobody can say just now, for it is being read from.
    pub in_a_row: Option<u64>,
    /// Everything that is asked for ahead of the player, loaded or not.
    pub asked: u64,
    /// How fast it loads, whatever the order.
    pub loading: u64,
    /// See [`needs`].
    pub needs: u64,
}

/// What a look sees.
#[derive(Clone, Debug)]
pub struct Now {
    pub at: Instant,
    pub streams: Vec<Stream>,
    /// How many films are open, with a stream or without.
    pub films: usize,
    /// How many connections are open, a Prepare's too.
    pub open: usize,
    /// The plan less its free places. 0: no provider can be asked.
    pub room: usize,
    /// A connection may be dead, and is being replaced.
    pub doubted: bool,
}

/// Why the number is another one now, or, for [`Why::NoHelp`], why it is not.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Why {
    NoFilm,
    /// There are more films, or the plan is another one.
    Rest,
    TooLittle,
    StillTooLittle,
    NoHelp,
}

impl Why {
    /// For the log.
    pub const fn text(self) -> &'static str {
        match self {
            Self::NoFilm => "no film is open any more",
            Self::Rest => "the open films or the plan changed",
            Self::TooLittle => "too little is loaded ahead",
            Self::StillTooLittle => "still too little after 5 s",
            Self::NoHelp => "more connections bring nothing, waiting 30 s",
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Change {
    pub from: usize,
    /// The same as `from` for [`Why::NoHelp`] alone.
    pub to: usize,
    pub why: Why,
}

/// The number, and what the next look has to know of those before it.
#[derive(Debug)]
pub struct Needed {
    number: usize,
    /// How many looks in a row found too little loaded.
    short_for: u32,
    /// How fast all streams loaded at the last step. 0: enough was loaded since then, so the step did help.
    loading_before: u64,
    wait_until: Option<Instant>,
}

impl Default for Needed {
    fn default() -> Self {
        Self {
            number: REST,
            short_for: 0,
            loading_before: 0,
            wait_until: None,
        }
    }
}

impl Needed {
    /// How many connections playback may open.
    pub const fn number(&self) -> usize {
        self.number
    }

    /// Looks at what is loaded. Says what is to be done and written in the log, if anything is.
    pub fn look(&mut self, now: &Now) -> Option<Change> {
        let from = self.number;
        let why = self.judge(now);
        let to = self.number;
        (to != from || why == Why::NoHelp).then_some(Change { from, to, why })
    }

    fn judge(&mut self, now: &Now) -> Why {
        if now.room == 0 {
            return Why::Rest;
        }
        let rest = REST.max(PER_FILM * now.films).min(now.room);
        if now.films == 0 {
            *self = Self {
                number: rest,
                ..Self::default()
            };
            return Why::NoFilm;
        }
        self.number = self.number.clamp(rest, now.room);
        let loaded = now.loaded();
        if loaded == Loaded::Enough {
            self.loading_before = 0;
        }
        if loaded < Loaded::Unknown {
            self.short_for = 0;
        }
        if loaded != Loaded::TooLittle {
            return Why::Rest;
        }
        let next = self.next().min(now.room);
        // While dead ones are replaced, or others opened as many, it says nothing about playback's own number.
        if now.doubted || now.open >= next || next == self.number {
            self.short_for = 0;
            return Why::Rest;
        }
        self.short_for += 1;
        if self.wait_until.is_some_and(|until| now.at < until) {
            return Why::Rest;
        }
        let loading = now.streams.iter().map(|s| s.loading).sum();
        let many = self.number >= NORMAL;
        if many {
            if self.short_for < LOOKS {
                return Why::Rest;
            }
            if loading * 100 < self.loading_before * (100 + HELPED) {
                self.wait_until = Some(now.at + WAIT);
                return Why::NoHelp;
            }
        }
        self.number = next;
        self.loading_before = loading;
        self.short_for = 0;
        if many {
            Why::StillTooLittle
        } else {
            Why::TooLittle
        }
    }

    /// Half more, but not past [`NORMAL`] in one step.
    fn next(&self) -> usize {
        let next = self.number + STEP.max(self.number / 2);
        if self.number < NORMAL {
            next.min(NORMAL)
        } else {
            next
        }
    }
}

/// What a look finds loaded ahead of one player. The last of these counts for all streams together.
#[derive(PartialEq, Eq, PartialOrd, Ord)]
enum Loaded {
    /// At least half of what it may hold.
    Enough,
    /// Less, but the stream has only begun or loads as fast as its film could need: a player that fills its own cache
    /// empties the read-ahead too.
    Soon,
    /// Nobody can say.
    Unknown,
    TooLittle,
}

impl Now {
    fn loaded(&self) -> Loaded {
        let share = READ_AHEAD_TOTAL / (self.streams.len() as u64).max(1);
        let of_stream = |s: &Stream| match s.in_a_row {
            None => Loaded::Unknown,
            Some(loaded) if loaded >= s.asked.min(share) / 2 => Loaded::Enough,
            Some(_) if s.age < YOUNG || s.loading >= s.needs => Loaded::Soon,
            Some(_) => Loaded::TooLittle,
        };
        let all = self.streams.iter().map(of_stream);
        all.max().unwrap_or(Loaded::Unknown)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const MB: u64 = 1_000_000;
    /// What a stream asks for ahead of its player.
    const ASKED: u64 = 64 << 20;

    /// A film of 10 MB/s that loads `loading` MB/s, with `loaded` MB ahead of its player.
    fn film(loaded: u64, loading: u64) -> Stream {
        Stream {
            age: Duration::from_secs(60),
            in_a_row: Some(loaded * MB),
            asked: ASKED,
            loading: loading * MB,
            needs: needs(Some(10 * MB)),
        }
    }

    fn healthy() -> Stream {
        film(60, 10)
    }

    /// The room in a plan: all but the free places.
    fn room(plan: usize) -> usize {
        plan - (plan / 10).min(5)
    }

    /// Looks once a second, and keeps what the looks said.
    struct Run {
        needed: Needed,
        start: Instant,
        secs: u64,
        room: usize,
        /// None: as many as the number.
        open: Option<usize>,
        doubted: bool,
        said: Vec<(u64, usize, Why)>,
    }

    impl Run {
        fn new(room: usize) -> Self {
            Self {
                needed: Needed::default(),
                start: Instant::now(),
                secs: 0,
                room,
                open: None,
                doubted: false,
                said: Vec::new(),
            }
        }

        fn number(&self) -> usize {
            self.needed.number()
        }

        fn now(&self, streams: &[Stream], films: usize) -> Now {
            Now {
                at: self.start + Duration::from_secs(self.secs),
                streams: streams.to_vec(),
                films,
                open: self.open.unwrap_or_else(|| self.number()),
                room: self.room,
                doubted: self.doubted,
            }
        }

        /// So many seconds with these streams, each of its own film.
        fn secs(&mut self, secs: u64, streams: &[Stream]) -> &mut Self {
            for _ in 0..secs {
                self.secs += 1;
                let now = self.now(streams, streams.len());
                let from = self.number();
                if let Some(change) = self.needed.look(&now) {
                    assert_eq!((change.from, change.to), (from, self.number()));
                    self.said.push((self.secs, change.to, change.why));
                }
            }
            self
        }

        /// What was said since the last time: when, the number, why.
        #[track_caller]
        fn said(&mut self, want: &[(u64, usize, Why)]) -> &mut Self {
            assert_eq!(std::mem::take(&mut self.said), want);
            self
        }
    }

    use Why::{NoFilm, NoHelp, Rest, StillTooLittle, TooLittle};

    #[test]
    fn what_a_film_needs() {
        let speed = |average: u64| needs(Some(average * MB)) / MB;
        assert_eq!([2, 5, 10, 14].map(speed), [6, 15, 16, 21]);
        assert_eq!(needs(None), 16 * MB);
        assert_eq!(average(87_610 * MB, Some(8674.0)), Some(10_100_299));
        for wrong in [0.0, -1.0, f64::NAN, f64::INFINITY, 1.0, 1e9] {
            assert_eq!(average(87_610 * MB, Some(wrong)), None, "{wrong}");
        }
        assert_eq!(average(87_610 * MB, None), None);
    }

    /// The cases of the design, with what the model of a provider measured in them.
    #[test]
    fn films_and_their_numbers() {
        type Row<'a> = (&'a str, &'a [(u64, &'a [Stream])], &'a [(u64, usize, Why)]);
        let young = |mut stream: Stream| {
            stream.age = Duration::from_millis(1900);
            stream
        };
        let up_to_25 = [(1, 18, TooLittle), (2, 25, TooLittle)];
        let rows: &[Row] = &[
            ("a steady film", &[(300, &[healthy()])], &[]),
            ("a peak of 16 MB/s", &[(30, &[film(45, 16)])], &[]),
            (
                "a start, a jump",
                &[(1, &[young(film(0, 1))]), (9, &[healthy()])],
                &[],
            ),
            ("a player fills its cache", &[(20, &[film(0, 100)])], &[]),
            ("articles 0.4 s late", &[(60, &[film(20, 20)])], &[]),
            (
                "1 s late",
                &[
                    (1, &[film(0, 4)]),
                    (1, &[film(0, 6)]),
                    (60, &[film(50, 10)]),
                ],
                &up_to_25,
            ),
            (
                "2 s late",
                &[
                    (1, &[film(0, 1)]),
                    (1, &[film(0, 3)]),
                    (5, &[film(0, 8)]),
                    (60, &[film(44, 10)]),
                ],
                &[
                    (1, 18, TooLittle),
                    (2, 25, TooLittle),
                    (7, 37, StillTooLittle),
                ],
            ),
            ("two films", &[(60, &[healthy(), healthy()])], &[]),
            (
                "two films, 1 s late",
                &[
                    (2, &[film(0, 5)]),
                    (30, &[healthy()]),
                    (5, &[film(0, 9), film(20, 9)]),
                    (5, &[film(0, 13), film(20, 12)]),
                    (5, &[film(28, 15), film(28, 23)]),
                    (60, &[healthy(), healthy()]),
                ],
                &[
                    (1, 18, TooLittle),
                    (2, 25, TooLittle),
                    (37, 37, StillTooLittle),
                    (42, 55, StillTooLittle),
                    (47, 82, StillTooLittle),
                ],
            ),
            // Four need 20, six 30, and nobody lacked anything.
            (
                "four films, then six",
                &[
                    (9, &[healthy(), healthy(), healthy(), healthy()]),
                    (9, &vec![healthy(); 6]),
                ],
                &[(1, 20, Rest), (10, 30, Rest)],
            ),
        ];
        for (name, stretches, want) in rows {
            let mut run = Run::new(95);
            for (secs, streams) in *stretches {
                run.secs(*secs, streams);
            }
            assert_eq!(&run.said, want, "{name}");
        }
    }

    #[test]
    fn a_full_line_gets_no_more_connections() {
        let mut run = Run::new(95);
        run.secs(2, &[film(0, 6)]);
        run.said(&[(1, 18, TooLittle), (2, 25, TooLittle)]);
        // Not a tenth faster: said once, and tried again after 30 s.
        // One fast second with nothing loaded ahead is chance.
        run.secs(40, &[film(0, 6)])
            .secs(1, &[film(0, 16)])
            .secs(25, &[film(0, 6)]);
        run.said(&[(7, 25, NoHelp), (37, 25, NoHelp), (67, 25, NoHelp)]);
        // Then it does load faster.
        run.secs(30, &[film(0, 7)])
            .said(&[(97, 37, StillTooLittle)]);
    }

    /// Else a film that once loaded fast would get no more connections ever after.
    #[test]
    fn a_step_that_helped_is_not_held_against_the_next() {
        let mut run = Run::new(95);
        run.secs(7, &[film(0, 14)]).secs(100, &[healthy()]);
        run.said(&[(1, 18, TooLittle), (2, 25, TooLittle), (7, 25, NoHelp)]);
        run.secs(5, &[film(0, 5)])
            .said(&[(112, 37, StillTooLittle)]);
    }

    #[test]
    fn nothing_is_added_while_a_connection_is_in_doubt() {
        let mut run = Run::new(95);
        run.doubted = true;
        run.secs(20, &[film(0, 1)]).said(&[]);
        run.doubted = false;
        run.secs(2, &[film(0, 1)]);
        run.said(&[(21, 18, TooLittle), (22, 25, TooLittle)]);
        // Four looks before the doubt and four after it are not five in a row.
        run.secs(4, &[film(0, 2)]);
        run.doubted = true;
        run.secs(1, &[film(0, 2)]);
        run.doubted = false;
        run.secs(4, &[film(0, 2)]).said(&[]);
        run.secs(1, &[film(0, 2)]).said(&[(32, 37, StillTooLittle)]);
    }

    #[test]
    fn a_film_uses_what_a_prepare_opened() {
        let mut run = Run::new(95);
        run.open = Some(95);
        run.secs(20, &[film(0, 1)]).said(&[]);
        run.open = None;
        run.secs(1, &[film(0, 1)]).said(&[(21, 18, TooLittle)]);
        // As many as the next step would give, and one less.
        run.open = Some(25);
        run.secs(9, &[film(0, 1)]).said(&[]);
        run.open = Some(24);
        run.secs(1, &[film(0, 1)]).said(&[(31, 25, TooLittle)]);
    }

    #[test]
    fn a_film_of_unknown_length_follows_the_same_rule() {
        let unknown = |loaded, loading| Stream {
            needs: needs(None),
            ..film(loaded, loading)
        };
        Run::new(95).secs(60, &[unknown(60, 2)]).said(&[]);
        Run::new(95).secs(60, &[unknown(0, 16)]).said(&[]);
        let mut run = Run::new(95);
        run.secs(1, &[unknown(0, 15)]).said(&[(1, 18, TooLittle)]);
    }

    /// A reader that is at work for a moment has neither too little nor enough: the looks around it count on.
    #[test]
    fn a_look_that_cannot_tell_changes_nothing() {
        let unknown = Stream {
            in_a_row: None,
            ..film(0, 2)
        };
        let mut run = Run::new(95);
        run.secs(20, std::slice::from_ref(&unknown)).said(&[]);
        run.secs(2, &[film(0, 1)]);
        run.said(&[(21, 18, TooLittle), (22, 25, TooLittle)]);
        run.secs(4, &[film(0, 2)])
            .secs(3, std::slice::from_ref(&unknown))
            .said(&[]);
        run.secs(1, &[unknown, film(0, 2)]);
        run.said(&[(30, 37, StillTooLittle)]);
    }

    /// Six streams of a film cannot all have 64 MB ahead: each has its share of the 128 MB.
    #[test]
    fn many_streams_are_judged_by_their_share() {
        let mut run = Run::new(95);
        for (loaded, said) in [(12, &[][..]), (10, &[(6, 18, TooLittle)])] {
            for _ in 0..5 {
                run.secs += 1;
                let now = run.now(&vec![film(loaded, 1); 6], 1);
                if let Some(change) = run.needed.look(&now) {
                    run.said.push((run.secs, change.to, change.why));
                }
                if !run.said.is_empty() {
                    break;
                }
            }
            run.said(said);
        }
    }

    #[test]
    fn after_the_last_film_it_is_at_rest_again() {
        let mut run = Run::new(95);
        run.secs(2, &[film(0, 1)]).secs(5, &[film(0, 2)]);
        // Without a stream the film is still open for a while.
        let now = run.now(&[], 1);
        assert_eq!((run.needed.look(&now), run.number()), (None, 37));
        run.said.clear();
        run.secs(3, &[]).said(&[(8, 12, NoFilm)]);
        // Nothing of it is left for the next film.
        run.secs(2, &[film(0, 1)]).secs(5, &[film(0, 2)]);
        run.said(&[
            (11, 18, TooLittle),
            (12, 25, TooLittle),
            (17, 37, StillTooLittle),
        ]);
    }

    #[test]
    fn another_plan_and_none() {
        let mut run = Run::new(95);
        run.secs(2, &[film(0, 1)]).said.clear();
        run.room = 0; // no provider can be asked: that says nothing about the film
        run.secs(5, &[film(0, 0)]).said(&[]);
        run.room = 9;
        run.secs(5, &[film(0, 1)]).said(&[(8, 9, Rest)]);
        run.room = 95;
        run.secs(5, &[healthy()]).said(&[(13, 12, Rest)]);
    }

    #[test]
    fn every_plan_from_1_to_100() {
        for plan in 1..=100 {
            let room = room(plan);
            let mut run = Run::new(room);
            run.secs(100, &[healthy()]);
            assert_eq!(run.number(), room.min(12), "plan {plan}");
            run.said.clear();
            // It never has enough, and each step helps.
            for speed in 0..60 {
                run.secs(1, &[film(0, speed.min(15))]);
            }
            let steps = run.said.iter().filter(|said| said.2 != NoHelp);
            let numbers: Vec<_> = steps.map(|said| said.1).collect();
            assert!(
                numbers.is_sorted() && numbers.len() <= 6,
                "plan {plan}: {numbers:?}"
            );
            if room <= 25 {
                assert_eq!(run.number(), room, "plan {plan}: {numbers:?}");
            }
            assert!(run.number() <= room, "plan {plan}: {numbers:?}");
            assert_eq!(plan <= 13, numbers.is_empty(), "plan {plan}: {numbers:?}");
        }
    }

    #[test]
    fn whatever_the_looks_see() {
        let mut x = 7_u64;
        let mut chance = |below: u64| {
            x ^= x << 13;
            x ^= x >> 7;
            x ^= x << 17;
            x % below
        };
        let mut highest = 0;
        for plan in 1..=100 {
            let mut run = Run::new(room(plan));
            for look in 0..100 {
                run.secs += chance(3);
                run.doubted = chance(20) == 0;
                let prepare = usize::try_from(chance(100)).expect("small");
                run.open = (chance(10) == 0).then_some(prepare);
                let bad = look % 50 < 25;
                let streams: Vec<_> = (0..chance(4) + u64::from(bad))
                    .map(|_| Stream {
                        age: Duration::from_millis(chance(20_000)),
                        in_a_row: (chance(8) > 0).then(|| chance(if bad { MB } else { 40 * MB })),
                        asked: chance(ASKED),
                        loading: chance(20 * MB),
                        needs: needs(Some(chance(30 * MB))),
                    })
                    .collect();
                // A film stays open for a while, or the number would never get far.
                let films = usize::try_from(chance(40).min(8)).expect("small");
                let (now, before) = (run.now(&streams, films), run.number());
                let said = run.needed.look(&now);
                let number = run.number();
                assert!(number <= run.room, "{number}, {now:?}");
                assert!(
                    number >= (5 * films).max(12).min(run.room),
                    "{number}, {now:?}"
                );
                if films > 0 && before <= run.room {
                    assert!(number >= before, "{before} -> {number}, {now:?}");
                }
                // Nobody has to look at the number itself: each change is said.
                let change = said.map_or((before, before), |c| (c.from, c.to));
                assert_eq!(change, (before, number), "{now:?}");
                highest = highest.max(number);
            }
        }
        assert!(highest > 50, "only {highest}: these looks try nothing");
    }
}
