//! A set in its normal order is prepared from a few of its parts: the built program, its control socket and a stand-in
//! provider that says which articles were downloaded. The volumes are all as long as each other, as an archiver makes them.

mod stream_world;

use std::collections::BTreeSet;
use std::fmt::Write as _;
use std::fs::File;
use std::io::{BufRead, BufReader};
use std::process::{Child, Command, Stdio};
use std::sync::Arc;

use std::time::{Duration, Instant};

use base64::Engine as _;
use cbc::cipher::block_padding::NoPadding;
use cbc::cipher::{BlockModeEncrypt, KeyIvInit};
use infinidysk_archive::crypt::{Kdf, Key};
use reactor::gate::aim;
use serde_json::{Value, json};
use stream_world::{Answer, Fault, Provider, read, same, until, video};
use tokio::io::{AsyncReadExt, AsyncWriteExt};
use tokio::net::UnixStream;

const INNER: &str = "The.Film.2026.1080p.mkv";
/// Longer than the start of the video that Prepare reads, so that the first part holds it.
const VOLUME: usize = 300_000;
/// No whole number of them is a volume, so that one a byte longer has no article more: the NZB does not tell it.
const PIECE: usize = 140_000;
/// So short that the start of the video goes through many parts.
const SMALL: usize = 21_000;

/// The provider's connections.
const PLAN: usize = 100;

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
        Self::on(dir, provider, port, PLAN).await
    }

    async fn on(
        dir: Arc<tempfile::TempDir>,
        provider: Arc<Provider>,
        port: u16,
        plan: usize,
    ) -> Self {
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
        program.configure(plan, false).await;
        program
    }

    async fn configure(&self, plan: usize, check_ahead: bool) {
        let config = json!({
            "providers": [{"id": "a", "host": "127.0.0.1", "port": self.port, "tls": false, "connections": plan}],
            "settings": {"check_ahead": check_ahead, "gate_threshold": 300},
        });
        let said = self.ask("POST", "/v1/config", "", &config).await;
        assert_eq!(said.status, 200, "{}", said.json());
    }

    async fn notices(&self) -> Notices {
        let at = self.dir.path().join("socket");
        let mut s = UnixStream::connect(at).await.expect("the socket");
        s.write_all(b"GET /v1/notices HTTP/1.1\r\nHost: x\r\n\r\n")
            .await
            .expect("sent");
        // Its head: from then on it hears all.
        let mut head = [0; 12];
        s.read_exact(&mut head).await.expect("an answer");
        assert_eq!(&head, b"HTTP/1.1 200");
        Notices(s)
    }

    /// The program ended and started again, over the same folders.
    async fn again(self) -> Self {
        let (dir, provider, port) = (Arc::clone(&self.dir), Arc::clone(&self.provider), self.port);
        drop(self);
        Self::on(dir, provider, port, PLAN).await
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
        self.ask(
            "GET",
            &format!("/v1/stream/{id}?biome=tv"),
            "",
            &Value::Null,
        )
        .await
    }

    /// No question was sent twice about the articles of `key`.
    fn asked_once(&self, key: &str) {
        let start = format!("STAT {key}-");
        let mut asked = self.provider.asked();
        asked.retain(|a| a.starts_with(&start));
        asked.sort();
        let twice: Vec<_> = asked.windows(2).filter(|two| two[0] == two[1]).collect();
        assert!(twice.is_empty(), "{key}: asked twice: {twice:?}");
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

    /// The film's row of `/v1/live`.
    async fn live(&self, id: &str) -> Value {
        let said = self.ask("GET", "/v1/live", "", &Value::Null).await.json();
        let rows = said["copies"].as_array().expect("rows");
        let row = rows.iter().find(|row| row["id"] == id);
        row.expect("it plays").clone()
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

/// The lines of `/v1/notices` from when it was asked for.
struct Notices(UnixStream);

impl Notices {
    /// The most missing pieces they tell of in the film `id`, until none comes any more.
    async fn of(mut self, id: &str) -> usize {
        let (mut all, mut more) = (Vec::new(), [0; 4096]);
        while let Ok(Ok(n @ 1..)) =
            tokio::time::timeout(Duration::from_millis(300), self.0.read(&mut more)).await
        {
            all.extend_from_slice(&more[..n]);
        }
        String::from_utf8_lossy(&all)
            .lines()
            .filter_map(|line| serde_json::from_str::<Value>(line).ok())
            .filter(|line| line["copy"] == id)
            .filter_map(|line| line["missing"].as_u64())
            .max()
            .map_or(0, |most| usize::try_from(most).expect("few"))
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
    mp4_that_says_at(len, len - 36)
}

/// An MP4 film that says its length from byte `at` on.
fn mp4_that_says_at(len: usize, at: usize) -> Vec<u8> {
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
    let mut film = boxed(b"ftyp", b"isom");
    film.extend(boxed(b"mdat", &video(at - film.len() - 8)));
    film.extend(moov);
    if film.len() < len {
        film.extend(boxed(b"mdat", &video(len - film.len() - 8)));
    }
    film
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
    seven_of(&[(INNER, film)], false)
}

/// A stored 7z of these files, each name with its bytes. `locked`: with [`WORD`], its headers not.
fn seven_of(files: &[(&str, &[u8])], locked: bool) -> Vec<u8> {
    let number = |n: usize| {
        let n = u32::try_from(n).expect("small").to_le_bytes();
        [&[0xf0][..], &n].concat()
    };
    let sizes = |of: &mut dyn Iterator<Item = usize>| of.flat_map(number).collect::<Vec<_>>();
    let iv = [6; 16];
    let (coder, kdf) = if locked {
        let id = [0x24, 6, 0xf1, 7, 1, 18, 0x40 | 6, 0x0f];
        let (salt, cycles) = (vec![], 6);
        (
            [&id[..], &iv].concat(),
            Some(Kdf::SevenZip { salt, cycles }),
        )
    } else {
        (vec![1, 0], None)
    };
    let posted: Vec<Vec<u8>> = (files.iter())
        .map(|(_, bytes)| (kdf.as_ref()).map_or_else(|| bytes.to_vec(), |k| hidden(bytes, k, iv)))
        .collect();
    let count = u8::try_from(files.len()).expect("few");
    let names: Vec<u8> = (files.iter())
        .flat_map(|(name, _)| name.encode_utf16().chain([0]))
        .flat_map(u16::to_le_bytes)
        .collect();
    let mut head = vec![1, 4, 6, 0, count, 9];
    head.extend(sizes(&mut posted.iter().map(Vec::len)));
    head.extend([0, 7, 11, count, 0]);
    for _ in files {
        head.push(1);
        head.extend(&coder);
    }
    head.push(12);
    head.extend(sizes(&mut files.iter().map(|f| f.1.len())));
    head.extend([0, 0, 5, count, 0x11]);
    head.extend(number(names.len() + 1));
    head.push(0);
    head.extend(names);
    head.extend([0, 0]);
    let posted = posted.concat();
    let start = [
        &(posted.len() as u64).to_le_bytes()[..],
        &(head.len() as u64).to_le_bytes(),
        &crc32fast::hash(&head).to_le_bytes(),
    ]
    .concat();
    [
        &b"7z\xbc\xaf\x27\x1c\x00\x04"[..],
        &crc32fast::hash(&start).to_le_bytes(),
        &start,
        &posted,
        &head,
    ]
    .concat()
}

const WORD: &str = "open sesame";

/// `plain`, locked with [`WORD`] as an archiver does.
fn hidden(plain: &[u8], kdf: &Kdf, iv: [u8; 16]) -> Vec<u8> {
    let Key::Aes256(key) = kdf.derive(WORD).expect("a key").key else {
        panic!("RAR4's alone is shorter")
    };
    let mut data = plain.to_vec();
    data.resize(plain.len().next_multiple_of(16), 0);
    let len = data.len();
    cbc::Encryptor::<aes::Aes256>::new(&key.into(), &iv.into())
        .encrypt_padded::<NoPadding>(&mut data, len)
        .expect("whole blocks");
    data
}

/// A RAR5 of the film, locked with [`WORD`], its headers not.
fn locked_rar5(film: &[u8]) -> Files {
    let (salt, iv) = ([3; 16], [9; 16]);
    let (lg2, check) = (6, None);
    let posted = hidden(film, &Kdf::Rar5 { salt, lg2, check }, iv);
    let record = [&[1, 0, 0, lg2][..], &salt, &iv].concat();
    let record = [vint(record.len()), record].concat();
    let (parts, _) = volumes(&posted, &alike, |i, cut, more| {
        let main = if i > 0 {
            vec![vint(1), vint(0), vint(3), vint(i)]
        } else {
            vec![vint(1), vint(0), vint(1)]
        };
        let flags = 3 | (usize::from(i > 0) * 8) | (usize::from(more) * 16);
        let mut file = vec![vint(2), vint(flags), vint(record.len())];
        file.extend([cut.len(), 0, film.len(), 0, 0, 0, INNER.len()].map(vint));
        file.extend([INNER.into(), record.clone()]);
        [
            b"Rar!\x1a\x07\x01\x00".to_vec(),
            rar5_block(&main),
            rar5_block(&file),
            cut.to_vec(),
            rar5_block(&[vint(5), vint(0), vint(usize::from(more))]),
        ]
        .concat()
    });
    let named = |(i, bytes)| (format!("f.part{:03}.rar", i + 1), bytes);
    parts.into_iter().enumerate().map(named).collect()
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

/// The places in the whole post of the articles the gate asks for, when each holds `piece` bytes.
fn gates(files: &Files, piece: usize) -> BTreeSet<usize> {
    let mut end = 0;
    let parts = files.iter().map(|(_, bytes)| {
        let from = end;
        end += bytes.len().div_ceil(piece);
        from..end
    });
    let parts: Vec<_> = parts.collect();
    aim(&parts, 300, 1).into_iter().collect()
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
async fn a_part_that_lies_elsewhere_is_found_out_and_the_same_answer_goes_on() {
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
                assert!(got.whole(), "{key}: it stopped at {}", got.body.len());
                same(&got.body, &film, &key);
            }
            for _ in 0..2 {
                let (from, to) = (edges[4] + 1000, edges[4] + 2000);
                let got = p.part(&id, from, to).await;
                assert_eq!(got.status, 206, "{key}: {}", got.json());
                same(&got.body, &film[from..to], &key);
            }
            let made = p.prepare(&asked).await;
            assert_eq!(made.status, 200, "{key}: {}", made.json());
            assert_eq!(made.json()["libraryHit"], true, "{key}");
            p.plays_around(&key, &id, &film, edges.iter().copied())
                .await;
            same(&p.whole(&id).await.body, &film, &key);
        }
    }
}

#[tokio::test(flavor = "multi_thread")]
async fn a_restart_still_holds_a_part_against_what_was_worked_out() {
    let mut p = Program::start().await;
    for (what, files, film, edges) in mislaid() {
        let (id, _) = p.opens(&what, &files, PIECE).await;
        // The second time it is known where each part lies.
        for _ in 0..2 {
            p = p.again().await;
            p.plays_around(&what, &id, &film, edges[4..].iter().copied())
                .await;
        }
    }
}

#[tokio::test(flavor = "multi_thread")]
async fn a_damaged_part_among_some_that_lie_elsewhere_is_filled_at_its_own_place() {
    let p = Program::start().await;
    // So long that one piece is not too much to fill.
    let film = matroska(VOLUME * 29 + VOLUME / 2, true);
    for kind in KINDS {
        let key = format!("{kind:?}");
        let (files, edges) = kind.post(&film, &two_unlike(5));
        let (id, _) = p.opens(&key, &files, PIECE).await;
        p.provider
            .fault(&format!("{}0@x", article(&key, 7)), Fault::Gone);
        let left = without(&film, film_bytes(&files, &film, &edges, 7, 0));
        let got = p.whole(&id).await;
        assert!(got.whole(), "{key}: it stopped at {}", got.body.len());
        same(&got.body, &left, &key);
    }
}

#[tokio::test(flavor = "multi_thread")]
async fn a_part_that_lies_elsewhere_is_no_hole_and_a_damaged_one_beside_it_is_told() {
    let provider = Arc::<Provider>::default();
    // So far that the pieces read ahead are there before it is known where they lie.
    provider.far_away(Duration::from_millis(20));
    let port = provider.start();
    let dir = Arc::new(tempfile::tempdir().expect("a folder"));
    let p = Program::on(dir, provider, port, PLAN).await;
    p.configure(PLAN, true).await;
    let film = matroska(VOLUME * 29 + VOLUME / 2, true);
    for kind in KINDS {
        for damaged in [None, Some(5), Some(7)] {
            let key = format!("{kind:?}{damaged:?}");
            let (files, _) = kind.post(&film, &two_unlike(5));
            let (id, _) = p.opens(&key, &files, PIECE).await;
            if let Some(part) = damaged {
                let piece = format!("{}1@x", article(&key, part));
                p.provider.fault(&piece, Fault::Corrupt);
            }
            let notices = p.notices().await;
            let got = p.whole(&id).await;
            assert!(got.whole(), "{key}: it stopped at {}", got.body.len());
            let most = notices.of(&id).await;
            assert_eq!(most, usize::from(damaged.is_some()), "{key}");
        }
    }
}

/// The check of every piece before the press, of a film whose parts turn out to lie in another order while it plays. It is
/// done by then, or still asks.
#[tokio::test(flavor = "multi_thread")]
async fn a_part_that_lies_elsewhere_ends_no_check_and_asks_nothing_anew() {
    const EACH: usize = 3000;
    for (kind, done) in [(Kind::Rar4, true), (Kind::Rar5, true), (Kind::Rar5, false)] {
        let provider = Arc::<Provider>::default();
        if !done {
            provider.far_away(Duration::from_millis(50));
        }
        let port = provider.start();
        let dir = Arc::new(tempfile::tempdir().expect("a folder"));
        let p = Program::on(dir, provider, port, PLAN).await;
        p.configure(if done { PLAN } else { 4 }, true).await;
        let key = format!("{kind:?}{done}");
        let (film, mut files, _) = kind.of(10);
        let (a, b) = (files[5].1.clone(), files[6].1.clone());
        (files[5].1, files[6].1) = (b, a);
        let mut asked = p.request(&key, &files, EACH);
        asked["lane"] = json!("readAhead");
        let made = p.prepare(&asked).await;
        assert_eq!(made.status, 200, "{key}: {}", made.json());
        let id = made.json()["fileId"].as_str().expect("an id").to_owned();
        let check = format!("/v1/check/{id}");
        let release = json!({"release": {"title": "The.Film.2026"}});
        assert_eq!(p.ask("POST", &check, "", &release).await.status, 204);
        if done {
            until("the check is done", || p.lines("forewatch").len() == 1).await;
        } else {
            let before = p.provider.asks("STAT", &key);
            until("it asks", || p.provider.asks("STAT", &key) > before + 60).await;
        }

        let got = p.whole(&id).await;
        assert!(got.whole(), "{key}: it stopped at {}", got.body.len());
        same(&got.body, &film, &key);
        let said = p.ask("DELETE", &check, "", &Value::Null).await;
        assert_eq!(said.status, 200, "{key}: {}", said.json());
        let found = said.json();
        assert_eq!(
            (&found["gate"], &found["missing"], &found["pressed"]),
            (&json!(300), &json!(0), &json!(true)),
            "{key}: {found}"
        );
        until("its line", || !p.lines("forewatch").is_empty()).await;
        tokio::time::sleep(Duration::from_millis(500)).await;
        let lines = p.lines("forewatch");
        assert_eq!(lines.len(), 1, "{key}: {lines:?}");
        assert_eq!(lines[0]["title"], "The.Film.2026", "{key}");
        assert_eq!(lines[0]["gate"], 300, "{key}");
        if done {
            p.asked_once(&key);
        }
    }
}

#[tokio::test(flavor = "multi_thread")]
async fn parts_that_can_not_be_told_apart_give_no_byte() {
    let p = Program::start().await;
    for kind in [Kind::Rar4, Kind::Rar5] {
        let key = format!("{kind:?}");
        let (film, files, edges) = kind.of(10);
        let asked = p.request(&key, &files, PIECE);
        let made = p.prepare(&asked).await;
        let id = made.json()["fileId"].as_str().expect("an id").to_owned();
        for part in [5, 7] {
            // Which of the two is which, nothing says.
            p.provider
                .fault(&format!("{}0@x", article(&key, part)), Fault::Gone);
        }
        let got = p.whole(&id).await;
        assert!(!got.whole(), "{key}");
        assert!(got.body.len() <= edges[4], "{key}: past that part's border");
        same(&got.body, &film[..got.body.len()], &key);
        let got = p.part(&id, edges[4], edges[4] + 1000).await;
        assert_eq!(got.reason(), (404, "unknown_file".to_owned(), false));
        // Every part is read now, and the Source is refused as before.
        let said = p.prepare(&asked).await;
        let why = (422, "missing_articles".to_owned(), true);
        assert_eq!(said.reason(), why, "{key}");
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
async fn a_mislaid_part_that_only_the_films_length_is_read_from_has_them_all_read() {
    const LATE: u64 = 700;
    let p = Program::start().await;
    let film = mp4_that_says_at(VOLUME * 9 + VOLUME / 2, VOLUME * 5 + 1000);
    // Pieces of a film are held against its own boxes before that.
    for kind in [Kind::Rar4, Kind::Rar4Unnumbered, Kind::Rar5, Kind::Seven] {
        let key = format!("{kind:?}");
        let made = p
            .prepare(&p.request(&key, &kind.post(&film, &alike).0, PIECE))
            .await;
        assert_eq!(made.json()["durationSec"], 5400.0, "{key}");

        let key = format!("{key}Mislaid");
        let (files, edges) = kind.post(&film, &two_unlike(5));
        let asked = p.request(&key, &files, PIECE);
        // Asked for once with the others, and downloaded only when every part is.
        let late = Fault::Late(Duration::from_millis(LATE));
        p.provider.fault(&format!("{}0@x", article(&key, 8)), late);
        let said = p.prepare(&asked).await.json();
        assert_eq!(said["durationSec"], Value::Null, "{key}: {said}");
        assert_eq!(p.downloaded(&key, files.len()), all(files.len()), "{key}");
        let took = |step: &str| said["timings"][step].as_u64().expect("a time");
        assert!(took("durationMs") < LATE, "{key}: {said}");
        assert!(took("gateMs") >= LATE, "{key}: {said}");
        assert!(took("archiveMs") >= LATE, "{key}: {said}");
        assert!(took("totalMs") >= 2 * LATE, "{key}: {said}");
        p.asked_once(&key);
        let line = p.lines("archive").pop().expect("a line");
        assert_eq!(line["ms"], took("archiveMs"), "{key}: {line}");
        assert_eq!(line["opened"], files.len(), "{key}: {line}");
        let id = said["fileId"].as_str().expect("an id");
        p.plays_around(&key, id, &film, edges.into_iter()).await;
    }
}

#[tokio::test(flavor = "multi_thread")]
async fn a_start_that_runs_through_small_parts_has_each_piece_downloaded_once() {
    const EACH: usize = 100_000;
    let p = Program::start().await;
    for kind in KINDS {
        let key = format!("{kind:?}");
        let film = matroska(EACH * 10 - EACH / 2, true);
        let (files, edges) = kind.post(&film, &|_| EACH);
        let (id, opened) = p.opens(&key, &files, 40_000).await;
        assert_eq!(opened, BTreeSet::from([0, 1, 2, 9]), "{key}");
        for part in opened {
            for piece in 0..EACH.div_ceil(40_000) {
                let piece = format!("{}{piece}@x", article(&key, part));
                assert!(p.provider.asks("BODY", &piece) < 2, "{piece} came twice");
            }
        }
        p.plays_around(&key, &id, &film, edges.into_iter()).await;
    }
}

#[tokio::test(flavor = "multi_thread")]
async fn a_part_that_is_gone_is_found_before_the_film_plays() {
    let p = Program::start().await;
    for kind in KINDS {
        let key = format!("{kind:?}");
        let (_, files, _) = kind.of(10);
        let asked = p.request(&key, &files, 3000);
        let gone = 5;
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
        let gate = gates(&files, EACH);
        // One in the middle of a part nobody opens, and not among the gate's.
        let gone = (5..pieces(4) - 5)
            .find(|i| !gate.contains(&(before(4) + i)))
            .expect("one of them");
        let mut asked = p.request(&key, &files, EACH);
        // So a late answer is not asked for again.
        asked["lane"] = json!("readAhead");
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
        p.asked_once(&key);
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

#[tokio::test(flavor = "multi_thread")]
async fn a_7z_with_more_than_the_film_in_it_is_read_whole() {
    let p = Program::start().await;
    // A part of the first film is a byte shorter and one of the second a byte longer: the total is right.
    let sizes = |i: usize| match i {
        3 => VOLUME - 1,
        8 => VOLUME + 1,
        _ => VOLUME,
    };
    let one = matroska(VOLUME * 5, true);
    let two = matroska(VOLUME * 4 + VOLUME / 2, true);
    for (key, names) in [
        ("pack", ["Show.S01E01.mkv", "Show.S01E02.mkv"]),
        ("extras", ["Show.S01E02.Sample.mkv", "Show.S01E02.mkv"]),
    ] {
        let archive = seven_of(&[(names[0], &one), (names[1], &two)], false);
        let parts = cut(&archive, &sizes).0.into_iter().enumerate();
        let files: Files = parts
            .map(|(i, bytes)| (format!("f.7z.{:03}", i + 1), bytes))
            .collect();
        let mut asked = p.request(key, &files, PIECE);
        asked["episode"] = json!({"season": 1, "episode": 2});
        let made = p.prepare(&asked).await;
        assert_eq!(made.status, 200, "{key}: {}", made.json());
        assert_eq!(p.downloaded(key, files.len()), all(files.len()), "{key}");
        let id = made.json()["fileId"].as_str().expect("an id").to_owned();
        same(&p.whole(&id).await.body, &two, key);
    }
}

#[tokio::test(flavor = "multi_thread")]
async fn a_locked_set_is_read_whole() {
    let p = Program::start().await;
    let film = matroska(VOLUME * 9 + VOLUME / 2, true);
    let seven = cut(&seven_of(&[(INNER, &film)], true), &alike).0;
    let seven = seven.into_iter().enumerate();
    let seven: Files = seven
        .map(|(i, bytes)| (format!("f.7z.{:03}", i + 1), bytes))
        .collect();
    for (key, files) in [("7z", seven), ("rar", locked_rar5(&film))] {
        let mut asked = p.request(key, &files, PIECE);
        asked["password"] = json!(WORD);
        let made = p.prepare(&asked).await;
        assert_eq!(made.status, 200, "{key}: {}", made.json());
        assert_eq!(made.json()["archiveKind"], "encrypted", "{key}");
        assert_eq!(p.downloaded(key, files.len()), all(files.len()), "{key}");
        let id = made.json()["fileId"].as_str().expect("an id").to_owned();
        same(&p.whole(&id).await.body, &film, key);
    }
}

#[tokio::test(flavor = "multi_thread")]
async fn a_rar4_part_whose_end_is_gone_is_found_before_the_film_plays() {
    let p = Program::start().await;
    for kind in [Kind::Rar4, Kind::Rar4Unnumbered] {
        let key = format!("{kind:?}");
        let (_, files, _) = kind.of(10);
        let asked = p.request(&key, &files, 3000);
        let each = files[0].1.len().div_ceil(3000);
        let gate = gates(&files, 3000);
        // One whose last article the gate does not ask for.
        let gone = (3..9)
            .find(|part| !gate.contains(&(part * each + each - 1)))
            .expect("one of them");
        let last = format!("{}{}@x", article(&key, gone), each - 1);
        p.provider.fault(&last, Fault::Gone);
        let said = p.prepare(&asked).await;
        assert_eq!(
            said.reason(),
            (422, "missing_articles".to_owned(), true),
            "{key}"
        );
        assert_eq!(p.provider.asks("BODY", &last), 0, "{key}: a question alone");
    }
}

/// With more parts than pieces to ask for, the gate leaves the first piece of some parts out: these are asked for beside it.
#[tokio::test(flavor = "multi_thread")]
async fn of_more_parts_than_the_gate_has_pieces_each_is_asked_for_once() {
    const PARTS: usize = 400;
    const EACH: usize = 3000;
    let p = Program::start().await;
    for kind in KINDS {
        let film = matroska(SMALL * PARTS - SMALL / 2, true);
        let files = kind.post(&film, &|_| SMALL).0;
        let ends = matches!(kind, Kind::Rar4 | Kind::Rar4Unnumbered);
        let (each, gate) = (SMALL / EACH, gates(&files, EACH));
        let left_out = |piece: usize| {
            let part = (200..PARTS - 1).find(|part| !gate.contains(&(part * each + piece)));
            part.expect("one of them")
        };

        let key = format!("{kind:?}");
        let mut asked = p.request(&key, &files, EACH);
        // So a late answer is not asked for again.
        asked["lane"] = json!("readAhead");
        let made = p.prepare(&asked).await;
        assert_eq!(made.status, 200, "{key}: {}", made.json());
        let opened = p.downloaded(&key, files.len());
        assert!(!opened.contains(&left_out(0)), "{key}: {opened:?}");
        for part in (0..files.len()).filter(|part| !opened.contains(part)) {
            for piece in std::iter::once(0).chain(ends.then_some(each - 1)) {
                let id = format!("{}{piece}@x", article(&key, part));
                assert_eq!(p.provider.asks("STAT", &id), 1, "{id}");
            }
        }

        for piece in std::iter::once(0).chain(ends.then_some(each - 1)) {
            let key = format!("{kind:?}Without{piece}");
            let asked = p.request(&key, &files, EACH);
            let gone = format!("{}{piece}@x", article(&key, left_out(piece)));
            p.provider.fault(&gone, Fault::Gone);
            let said = p.prepare(&asked).await;
            assert_eq!(
                said.reason(),
                (422, "missing_articles".to_owned(), true),
                "{key}"
            );
            assert_eq!(p.provider.asks("BODY", &gone), 0, "{key}: a question alone");
        }
    }
}

/// The end of each RAR4 part lies in its two articles, and the gate leaves the first of many parts out.
#[tokio::test(flavor = "multi_thread")]
async fn the_only_two_articles_of_a_rar4_part_are_asked_for_once() {
    const PARTS: usize = 400;
    let p = Program::start().await;
    let film = matroska(SMALL * PARTS - SMALL / 2, true);
    for kind in [Kind::Rar4, Kind::Rar4Unnumbered] {
        let key = format!("{kind:?}");
        let files = kind.post(&film, &|_| SMALL).0;
        let mut asked = p.request(&key, &files, SMALL - 3);
        asked["lane"] = json!("readAhead");
        let made = p.prepare(&asked).await;
        assert_eq!(made.status, 200, "{key}: {}", made.json());
        assert!(p.downloaded(&key, files.len()).len() < PARTS / 2, "{key}");
        p.asked_once(&key);
    }
}

/// Which archive of the pack holds the episode, only their headers say: they are looked into before the gate begins.
#[tokio::test(flavor = "multi_thread")]
async fn what_was_asked_while_a_packs_archive_was_looked_for_is_not_asked_again() {
    let p = Program::start().await;
    let film = matroska(VOLUME * 9 + VOLUME / 2, true);
    let set = |name: &str, inside: &str| -> Files {
        let parts = volumes(&film, &alike, |i, cut, more| {
            rar5(i, cut, i > 0, more, inside, film.len())
        });
        let named = |(i, bytes)| (format!("{name}.part{:03}.rar", i + 1), bytes);
        parts.0.into_iter().enumerate().map(named).collect()
    };
    let mut files = set("one", "Show.S01E01.mkv");
    files.extend(set("two", "Show.S01E02.mkv"));
    let mut asked = p.request("pack", &files, PIECE);
    asked["lane"] = json!("readAhead");
    asked["episode"] = json!({"season": 1, "episode": 2});
    let said = p.prepare(&asked).await.json();
    assert_eq!(said["name"], "Show.S01E02.mkv", "{said}");
    let opened = p.downloaded("pack", files.len());
    assert!(!opened.contains(&15), "{opened:?}");
    let first = format!("{}0@x", article("pack", 15));
    assert_eq!(p.provider.asks("STAT", &first), 1);
    p.asked_once("pack");
}

/// Where in the film the bytes of `piece`, an article of `part`, are.
fn film_bytes(
    files: &Files,
    film: &[u8],
    edges: &[usize],
    part: usize,
    piece: usize,
) -> (usize, usize) {
    let (bytes, start, end) = (&files[part].1, edges[part - 1], edges[part]);
    let mark = &film[start..start + 64];
    let head = (bytes.windows(64))
        .position(|w| w == mark)
        .expect("it is there");
    let at = |of: usize| (start + of.saturating_sub(head)).min(end);
    (at(piece * PIECE), at((piece + 1) * PIECE))
}

/// The film with nothing where that piece was.
fn without(film: &[u8], (from, to): (usize, usize)) -> Vec<u8> {
    let mut film = film.to_vec();
    film[from..to].fill(0);
    film
}

#[tokio::test(flavor = "multi_thread")]
async fn a_damaged_piece_of_a_part_nobody_opened_is_filled_as_any_other() {
    let p = Program::start().await;
    for kind in KINDS {
        let (film, files, edges) = kind.of(30);
        for fault in [Fault::Gone, Fault::Corrupt] {
            // The piece in the middle says what the rule is.
            for piece in [1, 0, 2] {
                let key = format!("{kind:?}{fault:?}{piece}");
                let (id, _) = p.opens(&key, &files, PIECE).await;
                p.provider
                    .fault(&format!("{}{piece}@x", article(&key, 5)), fault);
                let since = Instant::now();
                let hole = film_bytes(&files, &film, &edges, 5, piece);
                let left = without(&film, hole);
                let got = p.whole(&id).await;
                assert_eq!(got.status, 200, "{key}");
                same(&got.body, &left, &key);
                assert_eq!(p.live(&id).await["missing"], 1, "{key}");
                // A player that comes in there again, and one that comes in at the part's border.
                for from in [edges[4], hole.0, edges[5] - 1000] {
                    let got = p.part(&id, from, from + 1000).await;
                    assert_eq!(got.status, 206, "{key}: {}", got.json());
                    same(&got.body, &left[from..from + 1000], &key);
                }
                assert!(since.elapsed() < Duration::from_secs(10), "{key}: it stood");
            }
        }
    }
}

#[tokio::test(flavor = "multi_thread")]
async fn a_player_that_jumps_to_a_parts_start_has_its_first_piece_downloaded_once() {
    let p = Program::start().await;
    for kind in KINDS {
        let key = format!("{kind:?}");
        let (film, files, edges) = kind.of(10);
        let (id, _) = p.opens(&key, &files, PIECE).await;
        let got = p.part(&id, edges[4], edges[4] + 1000).await;
        assert_eq!(got.status, 206, "{key}");
        same(&got.body, &film[edges[4]..edges[4] + 1000], &key);
        let first = format!("{}0@x", article(&key, 5));
        assert_eq!(p.provider.asks("BODY", &first), 1, "{key}");
    }
}

#[tokio::test(flavor = "multi_thread")]
async fn asking_a_part_where_it_lies_keeps_to_playbacks_share_of_the_plan() {
    // Half the plan, and a few more for a reader that comes to wait on a busy machine.
    const MOST: usize = 50 + 5;
    const PARTS: usize = 150;
    let film = matroska(VOLUME * PARTS - VOLUME / 2, true);
    for (what, sizes) in [
        ("a film that plays on", &alike as Sizes<'_>),
        ("a jump, and every part asked", &two_unlike(5)),
    ] {
        let provider = Arc::<Provider>::default();
        provider.far_away(Duration::from_millis(40));
        let port = provider.start();
        provider.keep_to_plan(PLAN, Duration::ZERO);
        let dir = Arc::new(tempfile::tempdir().expect("a folder"));
        let p = Program::on(dir, provider, port, PLAN).await;
        let (files, edges) = Kind::Rar4.post(&film, sizes);
        let (id, opened) = p.opens("a", &files, PIECE).await;
        assert!(opened.len() < 5, "{what}: {opened:?}");
        let since = Instant::now();
        while p.provider.open() > MOST - 5 {
            assert!(since.elapsed() < Duration::from_secs(20), "they stay open");
            tokio::time::sleep(Duration::from_millis(20)).await;
        }
        p.provider.most_from_now();
        if what.starts_with("a jump") {
            let (from, to) = (edges[4] + 1000, edges[4] + 2000);
            same(&p.part(&id, from, to).await.body, &film[from..to], what);
        } else {
            same(&p.whole(&id).await.body, &film, what);
        }
        let most = p.provider.most();
        println!("{what}: at most {most} connections");
        assert!(most <= MOST, "{what}: {most}");
    }
}
