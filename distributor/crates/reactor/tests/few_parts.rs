//! A set in its normal order is prepared from a few of its parts: the built program, its control socket and a stand-in
//! provider that says which articles were downloaded. The volumes are all as long as each other, as an archiver makes them.

mod stream_world;

use std::collections::BTreeSet;
use std::fmt::Write as _;
use std::fs::File;
use std::io::{BufRead, BufReader};
use std::process::{Child, Command, Stdio};
use std::sync::Arc;

use base64::Engine as _;
use reactor::gate::pick_sample;
use serde_json::{Value, json};
use stream_world::{Answer, Fault, Provider, read, same, until, video};
use tokio::io::AsyncWriteExt;
use tokio::net::UnixStream;

const INNER: &str = "The.Film.2026.1080p.mkv";
/// Longer than the start of the video that Prepare reads, so that the first part holds it.
const VOLUME: usize = 300_000;
/// No whole number of them is a volume, so that one a byte longer has no article more: the NZB does not tell it.
const PIECE: usize = 140_000;
/// So short that the start of the video goes through many parts.
const SMALL: usize = 21_000;

type Files = Vec<(String, Vec<u8>)>;

struct Program {
    child: Child,
    dir: Arc<tempfile::TempDir>,
    provider: Arc<Provider>,
    port: u16,
}

impl Program {
    async fn start() -> Self {
        let provider = Arc::<Provider>::default();
        let port = provider.start();
        let dir = Arc::new(tempfile::tempdir().expect("a folder"));
        Self::on(dir, provider, port).await
    }

    async fn on(dir: Arc<tempfile::TempDir>, provider: Arc<Provider>, port: u16) -> Self {
        let log = File::options()
            .create(true)
            .append(true)
            .open(dir.path().join("log"))
            .expect("a log");
        let mut child = Command::new(env!("CARGO_BIN_EXE_kaiju-distributor"))
            .args(["-socket".into(), dir.path().join("socket")])
            .args(["-data".into(), dir.path().join("data")])
            .args(["-cache".into(), dir.path().join("cache")])
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(log)
            .spawn()
            .expect("the program");
        let out = child.stdout.take().expect("piped");
        let mut lines = BufReader::new(out).lines().map_while(Result::ok);
        assert_eq!(lines.next().as_deref(), Some("ready"));
        assert!(lines.next().is_some());
        let program = Self {
            child,
            dir,
            provider,
            port,
        };
        let config = json!({
            "providers": [{"id": "a", "host": "127.0.0.1", "port": port, "tls": false, "connections": 100}],
            "settings": {"check_ahead": false, "gate_threshold": 300},
        });
        let said = program.ask("POST", "/v1/config", "", &config).await;
        assert_eq!(said.status, 200, "{}", said.json());
        program
    }

    /// The program ended and started again, over the same folders.
    async fn again(self) -> Self {
        let (dir, provider, port) = (Arc::clone(&self.dir), Arc::clone(&self.provider), self.port);
        drop(self);
        Self::on(dir, provider, port).await
    }

    async fn ask(&self, method: &str, path: &str, headers: &str, body: &Value) -> Answer {
        let body = body.to_string();
        let whole = format!(
            "{method} {path} HTTP/1.1\r\nHost: x\r\nConnection: close\r\n{headers}Content-Length: {}\r\n\r\n{body}",
            body.len()
        );
        let mut s = UnixStream::connect(self.dir.path().join("socket"))
            .await
            .expect("the socket");
        s.write_all(whole.as_bytes()).await.expect("sent");
        read(s).await
    }

    /// Posts the files under `key`, in articles of `piece` bytes, and gives what prepare is asked for them.
    fn request(&self, key: &str, files: &[(String, Vec<u8>)], piece: usize) -> Value {
        let mut nzb = "<nzb>".to_owned();
        for (f, (name, bytes)) in files.iter().enumerate() {
            write!(nzb, "<file subject='\"{name}\" yEnc (1/9)'><segments>").expect("text");
            let posted = self.provider.post(&article(key, f), bytes, piece);
            for (i, piece) in posted.items.iter().enumerate() {
                let (bytes, id, number) = (piece.size + 20, &piece.id, i + 1);
                write!(
                    nzb,
                    "<segment bytes='{bytes}' number='{number}'>{id}</segment>"
                )
                .expect("text");
            }
            nzb += "</segments></file>";
        }
        nzb += "</nzb>";
        json!({
            "jobId": key, "key": key, "lane": "blocking", "release": {"title": "a1b2c3 obfuscated"},
            "nzb": base64::engine::general_purpose::STANDARD.encode(nzb),
        })
    }

    async fn prepare(&self, asked: &Value) -> Answer {
        self.ask("POST", "/v1/prepare", "", asked).await
    }

    /// Prepares the files, and the parts it downloaded something of before it answered.
    async fn opens(&self, key: &str, files: &Files, piece: usize) -> (String, BTreeSet<usize>) {
        let made = self.prepare(&self.request(key, files, piece)).await;
        let said = made.json();
        assert_eq!(made.status, 200, "{key}: {said}");
        let id = said["fileId"].as_str().expect("an id").to_owned();
        (id, self.downloaded(key, files.len()))
    }

    fn downloaded(&self, key: &str, parts: usize) -> BTreeSet<usize> {
        let asked = self.provider.asked();
        let of = |f: &usize| {
            let start = format!("BODY {}", article(key, *f));
            asked.iter().any(|a| a.starts_with(&start))
        };
        (0..parts).filter(of).collect()
    }

    async fn part(&self, id: &str, from: usize, to: usize) -> Answer {
        let range = format!("Range: bytes={from}-{}\r\n", to - 1);
        self.ask("GET", &format!("/v1/stream/{id}"), &range, &Value::Null)
            .await
    }

    async fn whole(&self, id: &str) -> Answer {
        self.ask("GET", &format!("/v1/stream/{id}"), "", &Value::Null)
            .await
    }

    /// The film's bytes around each of `edges`.
    async fn plays_around(
        &self,
        what: &str,
        id: &str,
        film: &[u8],
        edges: impl Iterator<Item = usize>,
    ) {
        for edge in edges {
            let (from, to) = (edge.saturating_sub(300), (edge + 300).min(film.len()));
            let got = self.part(id, from, to).await;
            assert_eq!(got.status, 206, "{what}, {edge}: {}", got.json());
            same(&got.body, &film[from..to], &format!("{what}, {edge}"));
        }
    }

    /// The step lines of this step, whole ones only: the program may be writing the next.
    fn lines(&self, step: &str) -> Vec<Value> {
        let log = std::fs::read_to_string(self.dir.path().join("log")).expect("a log");
        log.split_inclusive('\n')
            .filter(|l| l.ends_with('\n'))
            .filter_map(|l| l.strip_prefix("[KAIJU-STEP] "))
            .map(|l| serde_json::from_str::<Value>(l).expect("JSON"))
            .filter(|l| l["step"] == step)
            .collect()
    }
}

impl Drop for Program {
    fn drop(&mut self) {
        drop(self.child.stdin.take());
        let _ = self.child.wait();
    }
}

/// What the names of the articles of one part begin with.
fn article(key: &str, part: usize) -> String {
    format!("{key}-{part}-")
}

// ---- the films

/// A Matroska film of `len` bytes that says so itself, or not.
fn matroska(len: usize, says: bool) -> Vec<u8> {
    let mut film = vec![0x1a, 0x45, 0xdf, 0xa3, 0x80, 0x18, 0x53, 0x80, 0x67];
    if says {
        film.extend((1_u64 << 56 | (len - 17) as u64).to_be_bytes());
    } else {
        film.push(0xff);
    }
    film.extend([0x15, 0x49, 0xa9, 0x66, 0x8b, 0x44, 0x89, 0x88]);
    film.extend(5_400_000_f64.to_be_bytes());
    film.extend(video(len - film.len()));
    film
}

/// An MP4 film that says its length at its end.
fn mp4(len: usize) -> Vec<u8> {
    let boxed = |name: &[u8], content: &[u8]| {
        let size = u32::try_from(content.len() + 8).expect("small");
        [&size.to_be_bytes(), name, content].concat()
    };
    let mvhd = [
        &[0; 12][..],
        &1000_u32.to_be_bytes(),
        &5_400_000_u32.to_be_bytes(),
    ]
    .concat();
    let moov = boxed(b"moov", &boxed(b"mvhd", &mvhd));
    let start = boxed(b"ftyp", b"isom");
    let content = video(len - moov.len() - start.len() - 8);
    [start, boxed(b"mdat", &content), moov].concat()
}

// ---- the archives

/// The bytes of a part.
type Sizes<'a> = &'a dyn Fn(usize) -> usize;

/// Every part as long as the others.
fn alike(_: usize) -> usize {
    VOLUME
}

/// Cuts the film so that each volume is as long as `sizes` says, headers and all. Gives where each cut is too.
fn volumes(
    film: &[u8],
    sizes: Sizes<'_>,
    make: impl Fn(usize, &[u8], bool) -> Vec<u8>,
) -> (Vec<Vec<u8>>, Vec<usize>) {
    let (mut out, mut edges, mut at) = (Vec::new(), Vec::new(), 0);
    loop {
        let (i, left) = (out.len(), &film[at..]);
        let around = |len: usize, more| make(i, &left[..len], more).len() - len;
        if left.len() < sizes(i) && left.len() + around(left.len(), false) <= sizes(i) {
            out.push(make(i, left, false));
            return (out, edges);
        }
        let mut len = sizes(i).min(left.len());
        for _ in 0..3 {
            len = (sizes(i) - around(len, true)).min(left.len());
        }
        out.push(make(i, &left[..len], true));
        at += len;
        edges.push(at);
    }
}

fn rar4_block(kind: u8, flags: u16, rest: &[u8]) -> Vec<u8> {
    let size = u16::try_from(7 + rest.len()).expect("small").to_le_bytes();
    let head = [&[kind][..], &flags.to_le_bytes(), &size, rest].concat();
    [&crc32fast::hash(&head).to_le_bytes()[..2], &head].concat()
}

/// One volume of a stored RAR4 with a file of `size` bytes. `numbered`: its end says its number.
fn rar4(i: usize, cut: &[u8], more: bool, size: usize, numbered: bool) -> Vec<u8> {
    let u32le = |n: usize| u32::try_from(n).expect("small").to_le_bytes();
    let mut file = [u32le(cut.len()), u32le(size)].concat();
    file.extend([3, 0, 0, 0, 0, 0, 0, 0, 0, 29, 0x30]);
    file.extend(u16::try_from(INNER.len()).expect("small").to_le_bytes());
    file.extend([0; 4]);
    file.extend(INNER.bytes());
    let more = u16::from(more);
    let number = u16::try_from(i).expect("small").to_le_bytes();
    let end = if numbered {
        rar4_block(0x7b, more | 8, &number)
    } else {
        rar4_block(0x7b, more, &[])
    };
    [
        b"Rar!\x1a\x07\x00".to_vec(),
        rar4_block(0x73, 1 | (u16::from(i == 0) * 0x100), &[0; 6]),
        rar4_block(0x74, 0x8000 | u16::from(i > 0) | (more * 2), &file),
        cut.to_vec(),
        end,
    ]
    .concat()
}

fn vint(mut n: usize) -> Vec<u8> {
    let mut out = Vec::new();
    while n > 127 {
        out.push(u8::try_from(n & 127).expect("7 bits") | 128);
        n >>= 7;
    }
    out.push(u8::try_from(n).expect("7 bits"));
    out
}

fn rar5_block(parts: &[Vec<u8>]) -> Vec<u8> {
    let content = parts.concat();
    let sized = [vint(content.len()), content].concat();
    [crc32fast::hash(&sized).to_le_bytes().to_vec(), sized].concat()
}

/// One volume of a stored RAR5 with a part of `name`, a file of `size` bytes.
fn rar5(i: usize, cut: &[u8], before: bool, more: bool, name: &str, size: usize) -> Vec<u8> {
    let main = if i > 0 {
        vec![vint(1), vint(0), vint(3), vint(i)]
    } else {
        vec![vint(1), vint(0), vint(1)]
    };
    let flags = 2 | (usize::from(before) * 8) | (usize::from(more) * 16);
    let mut file = vec![vint(2), vint(flags)];
    file.extend([cut.len(), 0, size, 0, 0, 0, name.len()].map(vint));
    file.push(name.into());
    [
        b"Rar!\x1a\x07\x01\x00".to_vec(),
        rar5_block(&main),
        rar5_block(&file),
        cut.to_vec(),
        rar5_block(&[vint(5), vint(0), vint(usize::from(more))]),
    ]
    .concat()
}

/// A stored 7z of the film.
fn seven(film: &[u8]) -> Vec<u8> {
    let number = |n: usize| {
        let n = u32::try_from(n).expect("small").to_le_bytes();
        [&[0xf0][..], &n].concat()
    };
    let name: Vec<u8> = INNER
        .encode_utf16()
        .chain([0])
        .flat_map(u16::to_le_bytes)
        .collect();
    let mut head = vec![1, 4, 6, 0, 1, 9];
    head.extend(number(film.len()));
    head.extend([0, 7, 11, 1, 0, 1, 1, 0, 12]);
    head.extend(number(film.len()));
    head.extend([0, 0, 5, 1, 0x11]);
    head.extend([u8::try_from(name.len() + 1).expect("short"), 0]);
    head.extend(name);
    head.extend([0, 0]);
    let start = [
        &(film.len() as u64).to_le_bytes()[..],
        &(head.len() as u64).to_le_bytes(),
        &crc32fast::hash(&head).to_le_bytes(),
    ]
    .concat();
    [
        &b"7z\xbc\xaf\x27\x1c\x00\x04"[..],
        &crc32fast::hash(&start).to_le_bytes(),
        &start,
        film,
        &head,
    ]
    .concat()
}

/// Cuts a file as it is, and says where.
fn cut(file: &[u8], sizes: Sizes<'_>) -> (Vec<Vec<u8>>, Vec<usize>) {
    let (mut out, mut edges, mut at) = (Vec::new(), Vec::new(), 0);
    while at < file.len() {
        let end = (at + sizes(out.len())).min(file.len());
        out.push(file[at..end].to_vec());
        edges.push(end);
        at = end;
    }
    edges.pop();
    (out, edges)
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Kind {
    Rar4,
    /// Its volumes do not say their number.
    Rar4Unnumbered,
    Rar5,
    Seven,
    Pieces,
}

const KINDS: [Kind; 5] = [
    Kind::Rar4,
    Kind::Rar4Unnumbered,
    Kind::Rar5,
    Kind::Seven,
    Kind::Pieces,
];

impl Kind {
    /// The parts of the film, and where in the film each but the last ends.
    fn post(self, film: &[u8], sizes: Sizes<'_>) -> (Files, Vec<usize>) {
        let size = film.len();
        let (parts, edges) = match self {
            Self::Rar4 | Self::Rar4Unnumbered => volumes(film, sizes, |i, cut, more| {
                rar4(i, cut, more, size, self == Self::Rar4)
            }),
            Self::Rar5 => volumes(film, sizes, |i, cut, more| {
                rar5(i, cut, i > 0, more, INNER, size)
            }),
            Self::Seven => {
                let (parts, edges) = cut(&seven(film), sizes);
                let edges = edges.iter().map(|e| (e - 32).min(size));
                (parts, edges.collect())
            }
            Self::Pieces => cut(film, sizes),
        };
        let name = |i: usize| match self {
            Self::Rar4 | Self::Rar4Unnumbered | Self::Rar5 => format!("f.part{:03}.rar", i + 1),
            Self::Seven => format!("f.7z.{:03}", i + 1),
            Self::Pieces => format!("{INNER}.{:03}", i + 1),
        };
        let parts = parts.into_iter().enumerate();
        (parts.map(|(i, bytes)| (name(i), bytes)).collect(), edges)
    }

    /// A film that fills `parts` parts, and those parts.
    fn of(self, parts: usize) -> (Vec<u8>, Files, Vec<usize>) {
        let film = matroska(VOLUME * parts - VOLUME / 2, true);
        let (files, edges) = self.post(&film, &alike);
        assert_eq!(files.len(), parts, "{self:?}");
        (film, files, edges)
    }
}

/// One of its parts is a byte shorter, and the next one a byte longer.
fn two_unlike(short: usize) -> impl Fn(usize) -> usize {
    move |i| {
        if i == short {
            VOLUME - 1
        } else if i == short + 1 {
            VOLUME + 1
        } else {
            VOLUME
        }
    }
}

fn all(parts: usize) -> BTreeSet<usize> {
    (0..parts).collect()
}

// ---- the tests

#[tokio::test(flavor = "multi_thread")]
async fn a_few_parts_are_downloaded_and_the_film_is_the_same_across_every_border() {
    let p = Program::start().await;
    for kind in KINDS {
        let what = format!("{kind:?}");
        let (film, files, edges) = kind.of(10);
        let (id, opened) = p.opens(&what, &files, PIECE).await;
        assert_eq!(opened, BTreeSet::from([0, 1, 2, 9]), "{what}");
        for part in 3..9 {
            let first = format!("{}0@x", article(&what, part));
            assert!(p.provider.asks("STAT", &first) > 0, "{what}, part {part}");
        }
        p.plays_around(&what, &id, &film, edges.into_iter()).await;
        let whole = p.whole(&id).await;
        assert_eq!(whole.status, 200, "{what}");
        same(&whole.body, &film, &what);
    }
}

#[tokio::test(flavor = "multi_thread")]
async fn a_big_set_is_prepared_from_as_few() {
    for parts in [100, 500] {
        for kind in [Kind::Rar4, Kind::Rar5, Kind::Seven, Kind::Pieces] {
            let p = Program::start().await;
            let what = format!("{kind:?} of {parts}");
            let (film, files, edges) = kind.of(parts);
            let (id, opened) = p.opens("a", &files, PIECE).await;
            println!(
                "{what}: {opened:?}, at most {} connections",
                p.provider.peak()
            );
            let mut few = BTreeSet::from([0, 1, 2, parts - 1]);
            if kind == Kind::Rar5 && parts > 129 {
                few.insert(128); // from here on its number takes a byte more
            }
            assert_eq!(opened, few, "{what}");
            let some = edges.into_iter().skip(1).step_by(parts / 9);
            p.plays_around(&what, &id, &film, some).await;
            let edge = VOLUME * 127 + VOLUME / 2;
            if parts > 129 {
                let near = (0..5).map(|i| edge + i * VOLUME / 2);
                p.plays_around(&what, &id, &film, near).await;
            }
        }
    }
}

#[tokio::test(flavor = "multi_thread")]
async fn an_mp4_in_pieces_says_its_own_end() {
    let p = Program::start().await;
    let film = mp4(VOLUME * 9 + 5000);
    let (files, edges) = Kind::Pieces.post(&film, &alike);
    let (id, opened) = p.opens("mp4", &files, PIECE).await;
    assert_eq!(opened, BTreeSet::from([0, 1, 2, 9]));
    p.plays_around("mp4", &id, &film, edges.into_iter()).await;
}

#[tokio::test(flavor = "multi_thread")]
async fn a_set_that_does_not_come_out_exactly_is_read_whole() {
    let p = Program::start().await;
    for kind in KINDS {
        let film = matroska(VOLUME * 9 + VOLUME / 2, true);
        for (off, sizes) in [
            (
                "a byte",
                (|i| VOLUME - usize::from(i == 5)) as fn(usize) -> usize,
            ),
            ("half a part", |i| if i == 5 { VOLUME / 2 } else { VOLUME }),
        ] {
            let what = format!("{kind:?}, {off}");
            let (files, edges) = kind.post(&film, &sizes);
            let key = what.replace([' ', ','], "");
            let (id, opened) = p.opens(&key, &files, PIECE).await;
            assert_eq!(opened, all(files.len()), "{what}");
            p.plays_around(&what, &id, &film, edges.into_iter()).await;
        }
    }
}

#[tokio::test(flavor = "multi_thread")]
async fn scrambled_sets_packs_and_films_that_do_not_say_their_end_are_read_whole() {
    let p = Program::start().await;
    let (film, files, edges) = Kind::Rar5.of(10);
    let mut scrambled: Files = files
        .iter()
        .enumerate()
        .map(|(i, (_, bytes))| (format!("{:032x}", i * 7 % 10 + 77), bytes.clone()))
        .collect();
    scrambled.sort();
    let mut swapped = files.clone();
    // The names of the first two are changed about.
    let (first, second) = (files[0].1.clone(), files[1].1.clone());
    (swapped[0].1, swapped[1].1) = (second, first);
    for (key, files) in [("scrambled", scrambled), ("swapped", swapped)] {
        let (id, opened) = p.opens(key, &files, PIECE).await;
        assert_eq!(opened, all(10), "{key}");
        p.plays_around(key, &id, &film, edges.iter().copied()).await;
    }

    // Two films in one set: the asked one ends in the middle of a volume, and the other begins there.
    let other = "Another.Film.2026.1080p.mkv";
    let (long, short) = (matroska(VOLUME * 7, true), matroska(VOLUME * 2, true));
    let (mut parts, edges) = volumes(&long, &alike, |i, cut, more| {
        rar5(i, cut, i > 0, more, INNER, long.len())
    });
    let end = rar5_block(&[vint(5), vint(0), vint(0)]).len();
    let last = parts.last_mut().expect("some");
    last.truncate(last.len() - end);
    let second = rar5(0, &short[..1000], false, true, other, short.len());
    last.extend(&second[8 + rar5_block(&[vint(1), vint(0), vint(1)]).len()..]);
    let from = parts.len();
    for (i, cut) in short[1000..].chunks(VOLUME / 2).enumerate() {
        let more = 1000 + (i + 1) * (VOLUME / 2) < short.len();
        parts.push(rar5(from + i, cut, true, more, other, short.len()));
    }
    let named = |(i, bytes)| (format!("f.part{:03}.rar", i + 1), bytes);
    let files: Files = parts.into_iter().enumerate().map(named).collect();
    let (id, opened) = p.opens("pack", &files, PIECE).await;
    assert_eq!(opened, all(files.len()), "pack");
    p.plays_around("pack", &id, &long, edges.into_iter()).await;

    let film = matroska(VOLUME * 9 + 5000, false);
    let (files, edges) = Kind::Pieces.post(&film, &alike);
    let (id, opened) = p.opens("endless", &files, PIECE).await;
    assert_eq!(opened, all(10), "endless");
    p.plays_around("endless", &id, &film, edges.into_iter())
        .await;
}

/// The set's total comes out exactly and yet two of its parts are not where that puts them.
fn mislaid() -> Vec<(String, Files, Vec<u8>, Vec<usize>)> {
    let film = matroska(VOLUME * 9 + VOLUME / 2, true);
    let mut out = Vec::new();
    for kind in KINDS {
        let (files, edges) = kind.post(&film, &two_unlike(5));
        out.push((format!("{kind:?}"), files, film.clone(), edges));
    }
    for kind in [Kind::Rar4, Kind::Rar5] {
        let (mut files, edges) = kind.post(&film, &alike);
        let (a, b) = (files[5].1.clone(), files[6].1.clone());
        (files[5].1, files[6].1) = (b, a);
        out.push((format!("{kind:?}Swapped"), files, film.clone(), edges));
    }
    out
}

#[tokio::test(flavor = "multi_thread")]
async fn a_part_that_says_otherwise_gives_no_byte_and_the_set_is_read_whole() {
    let p = Program::start().await;
    for (what, files, film, edges) in mislaid() {
        for from_the_start in [true, false] {
            let key = format!("{what}{from_the_start}");
            let asked = p.request(&key, &files, PIECE);
            let made = p.prepare(&asked).await;
            assert_eq!(made.status, 200, "{key}: {}", made.json());
            let id = made.json()["fileId"].as_str().expect("an id").to_owned();
            assert_eq!(p.downloaded(&key, 10), BTreeSet::from([0, 1, 2, 9]));
            if from_the_start {
                let got = p.whole(&id).await;
                assert!(!got.whole(), "{key}: it was let out");
                assert!(got.body.len() <= edges[4], "{key}: past that part's border");
                same(&got.body, &film[..got.body.len()], &key);
            }
            // The first request in that part, and each after it.
            for _ in 0..2 {
                let got = p.part(&id, edges[4] + 1000, edges[4] + 2000).await;
                assert_eq!(
                    got.reason(),
                    (404, "unknown_file".to_owned(), false),
                    "{key}"
                );
            }
            let made = p.prepare(&asked).await;
            assert_eq!(made.status, 200, "{key}: {}", made.json());
            assert_eq!(made.json()["libraryHit"], false, "{key}");
            assert_eq!(p.downloaded(&key, 10), all(10), "{key}");
            p.plays_around(&key, &id, &film, edges.iter().copied())
                .await;
            same(&p.whole(&id).await.body, &film, &key);
        }
    }
}

#[tokio::test(flavor = "multi_thread")]
async fn a_restart_still_holds_a_part_against_what_was_worked_out() {
    let mut p = Program::start().await;
    for (what, files, _, edges) in mislaid() {
        let (id, _) = p.opens(&what, &files, PIECE).await;
        p = p.again().await;
        let got = p.part(&id, 0, 1000).await;
        assert_eq!(got.status, 206, "{what}: it was not forgotten");
        let got = p.part(&id, edges[4] + 1000, edges[4] + 2000).await;
        assert_eq!(
            got.reason(),
            (404, "unknown_file".to_owned(), false),
            "{what}"
        );
    }
}

#[tokio::test(flavor = "multi_thread")]
async fn a_prepare_that_reads_a_mislaid_part_itself_reads_them_all() {
    let p = Program::start().await;
    for kind in KINDS {
        let what = format!("{kind:?}");
        let film = matroska(SMALL * 30, true);
        let sizes = |i: usize| match i {
            5 => SMALL - 1,
            6 => SMALL + 1,
            _ => SMALL,
        };
        let (files, edges) = kind.post(&film, &sizes);
        let (id, opened) = p.opens(&what, &files, 6000).await;
        assert_eq!(opened, all(files.len()), "{what}");
        p.plays_around(&what, &id, &film, edges.into_iter()).await;
    }
}

#[tokio::test(flavor = "multi_thread")]
async fn a_part_that_is_gone_is_found_before_the_film_plays() {
    let p = Program::start().await;
    for kind in KINDS {
        let key = format!("{kind:?}");
        let (_, files, _) = kind.of(10);
        let asked = p.request(&key, &files, 3000);
        let each = files[0].1.len().div_ceil(3000);
        let all: Vec<usize> = (0..files.iter().map(|f| f.1.len().div_ceil(3000)).sum()).collect();
        let gate = pick_sample(&all, 300);
        // One whose first article the gate does not ask for.
        let gone = (3..9)
            .find(|part| !gate.contains(&(part * each)))
            .expect("one of them");
        let first = format!("{}0@x", article(&key, gone));
        p.provider.fault(&first, Fault::Gone);
        let said = p.prepare(&asked).await;
        assert_eq!(
            said.reason(),
            (422, "missing_articles".to_owned(), true),
            "{key}"
        );
    }
}

/// The check of every piece before a press asks by name, so it needs no part opened.
#[tokio::test(flavor = "multi_thread")]
async fn the_parts_nobody_opened_are_checked_piece_by_piece() {
    const EACH: usize = 3000;
    let p = Program::start().await;
    let config = json!({
        "providers": [{"id": "a", "host": "127.0.0.1", "port": p.port, "tls": false, "connections": 100}],
        "settings": {"check_ahead": true, "gate_threshold": 300},
    });
    assert_eq!(p.ask("POST", "/v1/config", "", &config).await.status, 200);
    for (done, kind) in KINDS.into_iter().enumerate() {
        let key = format!("{kind:?}");
        let (_, files, _) = kind.of(10);
        let pieces = |part: usize| files[part].1.len().div_ceil(EACH);
        let before = |part: usize| (0..part).map(pieces).sum::<usize>();
        let all: Vec<usize> = (0..before(files.len())).collect();
        let gate = pick_sample(&all, 300);
        // One in the middle of a part nobody opens, and not among the gate's.
        let gone = (5..pieces(4) - 5)
            .find(|i| !gate.contains(&(before(4) + i)))
            .expect("one of them");
        let asked = p.request(&key, &files, EACH);
        let name = format!("{}{gone}@x", article(&key, 4));
        p.provider.fault(&name, Fault::Gone);
        let made = p.prepare(&asked).await;
        assert_eq!(made.status, 200, "{key}: {}", made.json());
        assert!(!p.downloaded(&key, files.len()).contains(&4), "{key}");
        let check = format!(
            "/v1/check/{}",
            made.json()["fileId"].as_str().expect("an id")
        );
        assert_eq!(p.ask("POST", &check, "", &json!({})).await.status, 204);

        until("the check is done", || p.lines("forewatch").len() > done).await;
        let found = p.ask("DELETE", &check, "", &Value::Null).await.json();
        assert_eq!(
            (&found["missing"], &found["left"]),
            (&json!(1), &json!(0)),
            "{key}: {found}"
        );
    }
}

#[tokio::test(flavor = "multi_thread")]
async fn the_log_says_how_many_parts_were_opened_and_how_many_worked_out() {
    let p = Program::start().await;
    let (film, files, _) = Kind::Rar5.of(10);
    p.opens("few", &files, PIECE).await;
    let sizes = |i| VOLUME - usize::from(i == 5);
    p.opens("every", &Kind::Rar5.post(&film, &sizes).0, PIECE)
        .await;
    let said: Vec<_> = p
        .lines("archive")
        .iter()
        .map(|l| {
            (
                l["ok"].clone(),
                l["opened"].clone(),
                l["worked_out"].clone(),
            )
        })
        .collect();
    let line = |opened: usize, worked_out: usize| (json!(true), json!(opened), json!(worked_out));
    assert_eq!(said, [line(4, 6), line(10, 0)]);
}
