//! Turns an NZB into a file that can be streamed: reads the NZB, picks the video, and at once runs the gate and finds where
//! the video's bytes are, in a loose file, joined parts, a RAR set or a 7z, and reads its start. Nothing is unpacked or
//! written but the catalog.

use std::collections::{HashMap, HashSet, VecDeque};
use std::ops::Range;
use std::sync::atomic::{AtomicBool, Ordering::Relaxed};
use std::sync::{Arc, Mutex, MutexGuard, PoisonError};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use axum::Json;
use axum::extract::{Path, Request, State};
use axum::http::StatusCode;
use axum::response::{IntoResponse, Response};
use base64::Engine;
use bytes::Bytes;
use futures_util::future::{BoxFuture, Shared, WeakShared};
use futures_util::{FutureExt, StreamExt, TryStreamExt, stream};
use infinidysk_archive::crypt::{BLOCK, Cipher, Derived, Encryption, Kdf};
use infinidysk_archive::{Error as ArchiveError, Format, detect, rar, sevenzip};
use infinidysk_core::crypt::Crypt;
use infinidysk_core::{
    ByteRange, FileMeta, FilePart, MultipartFile, NzbFile as WholeFile, Segment, Segments,
};
use infinidysk_nntp::Body;
use serde_json::json;
use sha2::{Digest, Sha256};
use tokio::runtime::Handle;
use tokio::sync::{OnceCell, watch};
use tokio_util::sync::CancellationToken;

use crate::duration::{self, Said};
use crate::gate::{self, Gate};
use crate::names::{self, Episode, Naming, Unreadable};
use crate::nzb::{self, Nzb, NzbFile};
use crate::state::{AppState, Dirs};
use crate::types::{
    ApiError, ArchiveKind, CatalogFile, Config, Lane, MAX_PREPARE_BODY_BYTES, NzbHole,
    PrepareRequest, Prepared, Release, Timings, read_json, without_secrets,
};
use crate::who_waits::{Pressed, WhoWaits};
use crate::worked_out::{self, Sizes, Unopened, WorkedOut};

/// The longest a prepare may take while someone waits for it, and otherwise.
const MOST_WAITED: Duration = Duration::from_secs(30);
const MOST: Duration = Duration::from_secs(120);
/// The length is worth no longer wait than this.
const MOST_FOR_LENGTH: Duration = Duration::from_secs(3);
/// Read at once around an archive's header, and of a video to tell what it is.
const HEADER: u64 = 64 << 10;
const HEAD: u64 = 256 << 10;
/// Bytes that are no header are let be when a volume's last file ends less than this before its end.
const TAIL: u64 = 128 << 10;
/// The most pieces a file's layout may hold.
const MAX_SEGMENTS: u64 = 1_000_000;
/// Upper bound for a 7z archive's header bytes, decoded header and parsed index.
const MAX_SEVENZIP_HEADER: usize = 32 << 20;
/// Fetched articles one volume holds in memory for header neighbor reads.
const HELD_ARTICLES: usize = 8;

/// Where a disc image says that it is one.
const DISC_MARK: usize = (32 << 10) + 1;

/// So many connections stay open after a Prepare: enough for the film's start, which most often comes next.
pub(crate) const SPARE: usize = 12;
/// A Prepare that comes this soon after the last one finds all of its connections open.
const PAUSE: Duration = Duration::from_secs(1);

/// The jobs under way.
#[derive(Default)]
pub struct Prepares {
    jobs: Mutex<Jobs>,
    pressed: Pressed,
    gates: gate::Running,
    /// From the start of a Prepare until [`PAUSE`] after the last one. Only changed while `jobs` is held.
    busy: watch::Sender<bool>,
    /// The keys of the posts whose parts did not lie where that was worked out: every part of them is read.
    unlike: Mutex<HashSet<String>>,
}

/// The making of one file, which every job that asks for the same key waits for. It ends with the last of them.
type Making = BoxFuture<'static, Result<Prepared, ApiError>>;

#[derive(Default)]
struct Jobs {
    under_way: HashMap<String, Asker>,
    /// By key.
    makings: HashMap<String, UnderWay>,
    /// How many jobs ever began.
    begun: u64,
}

#[derive(Clone)]
struct Asker {
    cancelled: CancellationToken,
    /// Who waits for what it asks for, the other jobs' askers among them.
    who: WhoWaits,
}

struct UnderWay {
    made: WeakShared<Making>,
    who: WhoWaits,
}

impl UnderWay {
    fn has_ended(&self) -> bool {
        self.made.upgrade().is_none()
    }
}

struct Job<'a> {
    app: &'a AppState,
    id: String,
    cancelled: CancellationToken,
    /// It found its file already in the making.
    joined: bool,
}

impl Drop for Job<'_> {
    fn drop(&mut self) {
        let mut jobs = self.app.prepares.jobs();
        jobs.under_way.remove(&self.id);
        jobs.makings.retain(|_, making| !making.has_ended());
        let last = jobs.under_way.is_empty().then_some(jobs.begun);
        drop(jobs);
        // Without a runtime the program is stopping.
        if let (Some(begun), Ok(runtime)) = (last, Handle::try_current()) {
            runtime.spawn(let_go_of_spare(self.app.clone(), begun));
        }
    }
}

/// Gives back what a check ahead opened for itself, or a film that is over, as after a Prepare. While one is under way, its
/// end sees to it.
pub(crate) fn give_back(app: &AppState) {
    let jobs = app.prepares.jobs();
    if let (true, Ok(runtime)) = (jobs.under_way.is_empty(), Handle::try_current()) {
        runtime.spawn(let_go_of_spare(app.clone(), jobs.begun));
    }
}

/// Gives back the connections the Prepares opened for themselves, once the last one is over and no other began since.
async fn let_go_of_spare(app: AppState, begun: u64) {
    loop {
        tokio::select! {
            () = app.stop.cancelled() => return,
            () = tokio::time::sleep(PAUSE) => {}
        }
        // No Prepare begins while this is held.
        let jobs = app.prepares.jobs();
        if jobs.begun != begun {
            return; // that one sees to it
        }
        app.prepares.busy.send_replace(false);
        let over = if app.streams.is_playing() || app.checks.is_asking(&app) {
            app.usenet.client().let_go_of_spare_for_playback()
        } else {
            app.usenet.client().let_go_of_spare(SPARE)
        };
        drop(jobs);
        if over == 0 {
            return;
        }
        // The rest is still at work: on what a cancelled Prepare had asked for, or for a film.
    }
}

impl Prepares {
    #[must_use]
    pub fn new(_dirs: &Dirs) -> Self {
        Self::default()
    }

    /// A new config was taken: the next job reads it from the state.
    #[allow(clippy::unused_async, reason = "the shared state awaits it")]
    pub async fn configure(&self, _config: &Config) {}

    /// Whether what nobody waits for has to give way to a Prepare, now and at each change.
    pub(crate) fn under_way(&self) -> watch::Receiver<bool> {
        self.busy.subscribe()
    }

    fn jobs(&self) -> MutexGuard<'_, Jobs> {
        self.jobs.lock().unwrap_or_else(PoisonError::into_inner)
    }

    fn unlike(&self) -> MutexGuard<'_, HashSet<String>> {
        self.unlike.lock().unwrap_or_else(PoisonError::into_inner)
    }

    /// Every part of the post `key` is read from now on.
    pub(crate) fn read_whole(&self, key: &str) {
        self.unlike().insert(key.to_owned());
    }
}

impl<'a> Job<'a> {
    /// Gives the job, and what it waits for: the file its key is already made for, else a new one's making. Let go of the
    /// job last, for it looks which makings have ended.
    fn begin(
        app: &'a AppState,
        config: Arc<Config>,
        asked: PrepareRequest,
        started: Instant,
    ) -> Result<(Self, Shared<Making>), ApiError> {
        let mut jobs = app.prepares.jobs();
        if jobs.under_way.contains_key(&asked.job_id) {
            return Err(ApiError::bad_request("a job with this jobId is under way"));
        }
        let under_way = jobs
            .makings
            .get(&asked.key)
            .and_then(|making| Some((making.made.upgrade()?, making.who.clone())));
        let joined = under_way.is_some();
        let (id, key, lane) = (asked.job_id.clone(), asked.key.clone(), asked.lane);
        let (made, who) = if let Some(under_way) = under_way {
            under_way
        } else {
            jobs.makings.retain(|_, making| !making.has_ended());
            let most = config.limits.max_prepares;
            if most.is_some_and(|most| jobs.makings.len() >= most) {
                return Err(ApiError::busy());
            }
            let who = WhoWaits::new(lane, started.into(), &app.prepares.pressed);
            let made = in_time(app.clone(), config, asked, started, who.clone())
                .boxed()
                .shared();
            if let Some(weak) = made.downgrade() {
                let who = who.clone();
                jobs.makings.insert(key, UnderWay { made: weak, who });
            }
            (made, who)
        };
        if lane == Lane::Blocking {
            who.raise();
        }
        let cancelled = CancellationToken::new();
        let asker = Asker {
            cancelled: cancelled.clone(),
            who,
        };
        jobs.under_way.insert(id.clone(), asker);
        jobs.begun += 1;
        app.prepares.busy.send_replace(true);
        drop(jobs);
        if lane == Lane::Blocking {
            app.checks.press();
        }
        let job = Self {
            app,
            id,
            cancelled,
            joined,
        };
        Ok((job, made))
    }
}

/// [`prepare`], for as long as it may take. Who waits, waits [`MOST_WAITED`]: for a file already in the making counted from
/// the press, and never past [`MOST`] from its start.
async fn in_time(
    app: AppState,
    config: Arc<Config>,
    asked: PrepareRequest,
    started: Instant,
    who: WhoWaits,
) -> Result<Prepared, ApiError> {
    let last = tokio::time::Instant::from(started) + MOST;
    let too_long = async {
        tokio::select! {
            since = who.raised() => tokio::time::sleep_until(last.min(since + MOST_WAITED)).await,
            () = tokio::time::sleep_until(last) => {}
        }
    };
    tokio::select! {
        biased;
        made = prepare(&app, &config, asked, started, &who) => made,
        () = too_long => Err(ApiError::new(
            StatusCode::GATEWAY_TIMEOUT, "slow", "it could not be prepared in time",
        )),
        never = who.count() => match never {},
    }
}

/// `POST /v1/prepare`. The job ends with its request too: nothing of it runs on for a caller that is gone, unless another
/// job waits for the same file.
pub async fn post_prepare(
    State(app): State<AppState>,
    request: Request,
) -> Result<Json<Prepared>, ApiError> {
    let started = Instant::now();
    let asked: PrepareRequest = read_json(request, MAX_PREPARE_BODY_BYTES).await?;
    if asked.job_id.is_empty() || asked.key.is_empty() {
        return Err(ApiError::bad_request("jobId and key are required"));
    }
    if asked.nzb_path.is_some() || asked.nzb.is_none() {
        return Err(ApiError::bad_request(
            "give nzb in base64; nzbPath is not supported",
        ));
    }
    let (catalog, key) = (Arc::clone(&app.catalog), asked.key.clone());
    // Another's work is not counted as this one's.
    let by_another = |mut prepared: Prepared| {
        prepared.library_hit = true;
        prepared.timings = Timings {
            total_ms: ms(started),
            ..Timings::default()
        };
        Json(prepared)
    };
    if let Some(known) = blocking(move || catalog.prepared(&key)).await? {
        return Ok(by_another(known));
    }
    let config = app.config();
    if config.providers.is_empty() {
        return Err(ApiError::new(
            StatusCode::SERVICE_UNAVAILABLE,
            "not_configured",
            "no provider is set",
        ));
    }
    let (job, made) = Job::begin(&app, config, asked, started)?;
    let cancelled = || ApiError::new(StatusCode::CONFLICT, "cancelled", "the job was cancelled");
    tokio::select! {
        biased;
        () = job.cancelled.cancelled() => Err(cancelled()),
        () = app.stop.cancelled() => Err(cancelled()),
        made = made => made.map(|made| if job.joined { by_another(made) } else { Json(made) }),
    }
}

/// `POST /v1/jobs/{id}/raise`: a viewer waits for it from now on.
pub async fn post_raise(State(app): State<AppState>, Path(id): Path<String>) -> Response {
    let job = app.prepares.jobs().under_way.get(&id).cloned();
    job.map_or_else(unknown_job, |job| {
        job.who.raise();
        app.checks.press();
        StatusCode::NO_CONTENT.into_response()
    })
}

/// `DELETE /v1/jobs/{id}`
pub async fn delete_job(State(app): State<AppState>, Path(id): Path<String>) -> Response {
    let job = app.prepares.jobs().under_way.get(&id).cloned();
    job.map_or_else(unknown_job, |job| {
        job.cancelled.cancel();
        StatusCode::NO_CONTENT.into_response()
    })
}

fn unknown_job() -> Response {
    ApiError::new(StatusCode::NOT_FOUND, "unknown_job", "no such job").into_response()
}

fn ms(since: Instant) -> u64 {
    u64::try_from(since.elapsed().as_millis()).unwrap_or(u64::MAX)
}

async fn blocking<T: Send + 'static>(
    work: impl FnOnce() -> T + Send + 'static,
) -> Result<T, ApiError> {
    tokio::task::spawn_blocking(work).await.map_err(|_| {
        ApiError::new(
            StatusCode::INTERNAL_SERVER_ERROR,
            "internal",
            "a step of it failed",
        )
    })
}

fn bad(reason: &'static str, why: &str) -> ApiError {
    ApiError::bad_source(StatusCode::UNPROCESSABLE_ENTITY, reason, why)
}

fn no_episode() -> ApiError {
    bad("no_episode", "the asked episode is not in it").for_this_episode_only()
}

fn unsupported(why: &str) -> ApiError {
    bad("unsupported_archive", why)
}

fn unreadable(what: Unreadable) -> ApiError {
    unsupported(what.why())
}

/// What a file's first bytes say it is, when that is no video: `inside` an archive or posted as it is.
fn no_video_at_all(head: &[u8], inside: bool) -> Option<Unreadable> {
    let zip = [&b"PK\x03\x04"[..], b"PK\x05\x06", b"PK\x07\x08"];
    if zip.iter().any(|z| head.starts_with(z)) {
        Some(if inside {
            Unreadable::Nested
        } else {
            Unreadable::Zip
        })
    } else if detect(head).is_some() {
        Some(Unreadable::Nested)
    } else {
        // The first volume descriptor of an ISO 9660 or a UDF image.
        let disc = head.get(DISC_MARK..)?;
        let is = [&b"CD001"[..], b"BEA01"]
            .iter()
            .any(|d| disc.starts_with(d));
        is.then_some(Unreadable::Disc)
    }
}

fn archive_refusal(error: &ArchiveError) -> ApiError {
    match error {
        ArchiveError::WrongPassword | ArchiveError::EncryptedHeader => {
            bad("wrong_password", "its password is missing or wrong")
        }
        _ => unsupported("its archive cannot be read"),
    }
}

/// A step of an archive's reader. One that panics refuses the Source, as an archive that cannot be read does: the
/// request is answered, and its reader is not used again.
fn caught<T>(step: impl FnOnce() -> T) -> Result<T, ApiError> {
    std::panic::catch_unwind(std::panic::AssertUnwindSafe(step))
        .map_err(|_| unsupported("its archive cannot be read"))
}

/// Reads the NZB of the request from base64.
fn read_nzb(asked: &mut PrepareRequest) -> Result<Nzb, ApiError> {
    let text = asked
        .nzb
        .take()
        .ok_or_else(|| ApiError::bad_request("nzb is required"))?;
    let raw = base64::engine::general_purpose::STANDARD
        .decode(text.trim_ascii())
        .map_err(|_| ApiError::bad_request("nzb is not base64"))?;
    nzb::parse(&raw)
}

/// What names say of whether the asked episode is in these files.
#[derive(Clone, Copy, PartialEq, Eq)]
enum Told {
    /// Theirs name it.
    Named,
    /// Nothing.
    Nothing,
    /// Something beside them names another episode: a video in them whose name says none is not the asked one.
    Doubted,
}

/// The files the video is in.
struct Target<'a> {
    files: Vec<&'a NzbFile>,
    /// Their names say nothing of what they are.
    random: bool,
    told: Told,
    /// The post has a file or a set for each episode: what is wrong with these is this episode's alone.
    of_pack: bool,
}

/// Indices into [`Nzb::files`] for one [`Target`], so choosing can finish inside [`blocking`].
struct ChosenTarget {
    files: Vec<usize>,
    random: bool,
    told: Told,
    of_pack: bool,
}

fn posted(files: &[&NzbFile]) -> u64 {
    files
        .iter()
        .fold(0_u64, |sum, f| sum.saturating_add(f.posted()))
}

/// What the names of the files, all of them together the video, say can never be streamed.
fn told_by_name(files: &[&NzbFile]) -> Option<Unreadable> {
    let names: Vec<&str> = files.iter().map(|f| f.name.as_str()).collect();
    if names.iter().any(|n| names::is_zip(n)) {
        Some(Unreadable::Zip)
    } else {
        let disc = !names.is_empty() && names::of_disc(&names).into_iter().all(|is| is);
        disc.then_some(Unreadable::Disc)
    }
}

/// The archive sets the video can be in, the likeliest first: more than one only when their names do not say which holds the
/// asked episode. `others`: all of the post that names another episode.
fn choose_set<'a>(
    sets: &[names::ArchiveSet<'a>],
    others: &[&NzbFile],
    episode: Option<&Episode>,
) -> Result<Vec<Target<'a>>, ApiError> {
    let mut sets: Vec<_> = sets.iter().collect();
    sets.sort_by_key(|s| std::cmp::Reverse(posted(&s.files)));
    let count = sets.len();
    let names =
        |s: &names::ArchiveSet<'_>, is: &dyn Fn(&str) -> bool| s.files.iter().any(|f| is(&f.name));
    let unnamed_is = |s: &names::ArchiveSet<'_>| {
        if others.is_empty() {
            return Told::Nothing;
        }
        let mine: HashSet<*const NzbFile> =
            s.files.iter().map(|f| std::ptr::from_ref(*f)).collect();
        if others
            .iter()
            .any(|other| !mine.contains(&std::ptr::from_ref(*other)))
        {
            Told::Doubted
        } else {
            Told::Nothing
        }
    };
    let Some(episode) = episode.filter(|_| count > 1) else {
        sets.truncate(1);
        let one = |s: &names::ArchiveSet<'a>| Target {
            files: s.files.clone(),
            random: s.random,
            told: if episode.is_some_and(|e| names(s, &|n| e.is_in(n))) {
                Told::Named
            } else {
                unnamed_is(s)
            },
            of_pack: false,
        };
        return Ok(sets.into_iter().map(one).collect());
    };
    let (named, unnamed): (Vec<_>, Vec<_>) = sets
        .into_iter()
        .partition(|s| names(s, &|n| episode.is_in(n)));
    let most = named.first().map_or(0, |s| posted(&s.files));
    // One larger than those named for it can be the video, and they what is beside it.
    let unnamed = unnamed
        .into_iter()
        .filter(|s| posted(&s.files) > most && names(s, &|n| !names::names_one_episode(n)));
    let of_pack = named.len() < count;
    let target = |s: &names::ArchiveSet<'a>, told| Target {
        files: s.files.clone(),
        random: s.random,
        told,
        of_pack: told == Told::Named && of_pack,
    };
    let targets: Vec<_> = (named.iter().map(|s| target(s, Told::Named)))
        .chain(unnamed.map(|s| target(s, unnamed_is(s))))
        .collect();
    if targets.is_empty() {
        return Err(no_episode());
    }
    Ok(targets)
}

#[cfg(test)]
static LAST_CHOOSE_THREAD: std::sync::Mutex<Option<std::thread::ThreadId>> =
    std::sync::Mutex::new(None);

/// Where the video can be, by the NZB alone: never none, and mostly one.
fn choose<'a>(
    nzb: &'a Nzb,
    asked: &PrepareRequest,
    episode: Option<&Episode>,
) -> Result<Vec<Target<'a>>, ApiError> {
    #[cfg(test)]
    {
        *LAST_CHOOSE_THREAD
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner) = Some(std::thread::current().id());
    }
    let every: Vec<&str> = nzb.files.iter().map(|f| f.name.as_str()).collect();
    let disc: Vec<&NzbFile> = (nzb.files.iter().zip(names::of_disc(&every)))
        .filter_map(|(f, is)| is.then_some(f))
        .collect();
    let disc_ptrs: HashSet<*const NzbFile> = disc.iter().map(|d| std::ptr::from_ref(*d)).collect();
    let mut videos = names::videos_of(&nzb.files, &asked.release.title);
    videos.retain(|f| !disc_ptrs.contains(&std::ptr::from_ref(*f)));
    let archives: Vec<&NzbFile> = nzb
        .files
        .iter()
        .filter(|f| names::is_archive(&f.name))
        .collect();
    let sets = names::archive_sets(&archives);
    let readable = sets.iter().filter(|s| told_by_name(&s.files).is_none());
    let bad_sizes = || bad("bad_nzb", "the NZB's sizes do not add up");
    let in_sets: u64 = readable
        .map(|s| posted(&s.files))
        .try_fold(0_u64, u64::checked_add)
        .ok_or_else(bad_sizes)?;
    let others = nzb.files.iter().filter(|f| !names::is_par2(&f.name));
    let all: u64 = others
        .clone()
        .map(NzbFile::posted)
        .try_fold(0_u64, u64::checked_add)
        .ok_or_else(bad_sizes)?;
    // Beside a video a disc is an extra; so it is beside a larger archive or a larger file that no name tells.
    let in_disc = posted(&disc);
    if videos.is_empty()
        && in_disc > in_sets
        && in_disc.checked_mul(2).ok_or_else(bad_sizes)? >= all
    {
        return Err(unreadable(Unreadable::Disc));
    }
    let other = |f: &&&NzbFile| episode.is_some_and(|e| e.is_not_in(&f.name));
    let from_videos =
        !videos.is_empty() && in_sets <= posted(&videos).checked_mul(2).ok_or_else(bad_sizes)?;
    let targets = if from_videos {
        let sized: Vec<_> = videos
            .iter()
            .map(|f| (f.name.as_str(), f.posted()))
            .collect();
        let at = names::pick_video(&sized, episode).ok_or_else(no_episode)?;
        let named = episode.is_none_or(|e| e.is_in(&videos[at].name));
        if !named && archives.iter().any(|f| other(&f)) {
            return Err(no_episode());
        }
        vec![Target {
            files: vec![videos[at]],
            random: false,
            told: Told::Named,
            of_pack: episode.is_some() && videos.len() > 1,
        }]
    } else if !sets.is_empty() {
        let others: Vec<&NzbFile> = (videos.iter().chain(&archives))
            .filter(other)
            .copied()
            .collect();
        choose_set(&sets, &others, episode)?
    } else {
        // A name that says nothing: the largest file, when it is most of the post, else all such files as one set.
        let alike: Vec<&NzbFile> = (others.clone())
            .filter(|f| names::says_nothing(&f.name))
            .collect();
        let largest = others
            .max_by_key(|f| f.posted())
            .filter(|f| u128::from(f.posted()) * 2 > u128::from(all));
        let files = match largest {
            Some(largest) => vec![largest],
            None if alike.len() > 1 && u128::from(posted(&alike)) * 2 > u128::from(all) => alike,
            None => return Err(bad("no_video", "it holds no video")),
        };
        vec![Target {
            files,
            random: true,
            told: Told::Nothing,
            of_pack: false,
        }]
    };
    let first = &targets[0];
    if let Some(what) = told_by_name(&first.files) {
        return Err(scoped(unreadable(what), first.of_pack));
    }
    let hole = if videos.is_empty() {
        nzb::hole_in_archive(&sets, &archives, &nzb.files, episode)
    } else {
        nzb::hole_in_video(&videos, &nzb.files, episode)
    };
    if let Some((hole, episode_only)) = hole {
        return Err(scoped(ApiError::nzb_hole(hole), episode_only));
    }
    // What Codename: Kaiju found left out itself, when it is of these files.
    let set_of = |name: &str| names::archive_part_of(name).map(|p| (p.set, p.naming));
    let told = asked.nzb_holes.iter().find(|h| {
        first.files.iter().any(|f| {
            f.name.eq_ignore_ascii_case(&h.file)
                || (h.article.is_none()
                    && set_of(&h.file).is_some()
                    && set_of(&f.name) == set_of(&h.file))
        })
    });
    if let Some(hole) = told {
        return Err(scoped(ApiError::nzb_hole(hole.clone()), first.of_pack));
    }
    Ok(targets)
}

fn scoped(error: ApiError, episode_only: bool) -> ApiError {
    if episode_only && error.is_bad_source {
        error.for_this_episode_only()
    } else {
        error
    }
}

/// The archive keys of one job. A derivation under way stops with it.
struct Keys {
    password: Option<String>,
    made: tokio::sync::Mutex<HashMap<Kdf, Derived>>,
    stop: Arc<AtomicBool>,
}

impl Drop for Keys {
    fn drop(&mut self) {
        self.stop.store(true, Relaxed);
    }
}

impl Keys {
    async fn derive(&self, kdf: &Kdf) -> Result<Derived, ApiError> {
        let Some(password) = self.password.clone() else {
            return Err(archive_refusal(&ArchiveError::WrongPassword));
        };
        // Held meanwhile: the volumes of a set mostly share one, so the others find it made.
        let mut made = self.made.lock().await;
        if let Some(derived) = made.get(kdf) {
            return Ok(derived.clone());
        }
        let (stop, of) = (Arc::clone(&self.stop), kdf.clone());
        let derived = blocking(move || of.derive_until(&password, &stop))
            .await?
            .map_err(|e| archive_refusal(&e))?;
        made.insert(kdf.clone(), derived.clone());
        drop(made);
        Ok(derived)
    }
}

/// Where a posted file's articles lie in it.
struct Layout {
    size: u64,
    starts: Vec<u64>,
    segments: Segments,
}

/// The parts are all as long as the first but the last: every poster's do. Checked by the count, else guessed from what
/// the NZB says each has, and never trusted.
fn layout(file: &NzbFile, first: &Body) -> Layout {
    laid_out(
        file,
        first.file_size,
        first.data.len() as u64,
        first.offset == 0,
    )
}

/// `layout`, of a file of `size` bytes whose first article has `part` of them, and begins the file or not.
fn laid_out(file: &NzbFile, size: u64, part: u64, begins: bool) -> Layout {
    let shift = u64::from(file.segments.first().is_some_and(|s| s.number == 0));
    let highest = file
        .segments
        .last()
        .map_or(0, |s| u64::from(s.number) + shift);
    let count = if part == 0 { 0 } else { size.div_ceil(part) };
    let numbered = file.segments.windows(2).all(|w| w[0].number < w[1].number);
    let most = (file.segments.len() as u64)
        .saturating_mul(2)
        .min(MAX_SEGMENTS);
    let mut items = Vec::new();
    let trusted = numbered && begins && highest == count && highest <= most;
    let item = |id: &str, size: u64| Segment {
        id: id.to_owned(),
        size: u32::try_from(size).unwrap_or(u32::MAX),
        fallbacks: Vec::new(),
    };
    if trusted {
        let mut listed = file.segments.iter().peekable();
        let mut at = 0;
        for number in 1..=highest {
            // One not listed keeps its place, without an id.
            let there = listed.next_if(|s| u64::from(s.number) + shift == number);
            let len = part.min(size - at);
            items.push(item(there.map_or("", |s| &s.id), len));
            at += len;
        }
    } else {
        let posted = file.posted().max(1);
        let mut left = size;
        for (i, s) in file.segments.iter().enumerate() {
            let guess = u128::from(size) * u128::from(s.bytes) / u128::from(posted);
            let last = i + 1 == file.segments.len();
            let len = if last {
                left
            } else {
                left.min(u64::try_from(guess).unwrap_or(left))
            };
            items.push(item(&s.id, len));
            left -= len;
        }
    }
    let starts = items
        .iter()
        .scan(0_u64, |at, s| {
            let start = *at;
            *at = at.saturating_add(u64::from(s.size));
            Some(start)
        })
        .collect();
    Layout {
        size,
        starts,
        segments: Segments {
            items,
            sizes_trusted: trusted,
            ..Segments::default()
        },
    }
}

/// One posted file, read by its articles. Those fetched are kept: a header's neighbours are asked for more than once.
struct Volume<'a> {
    app: &'a AppState,
    who: &'a WhoWaits,
    file: &'a NzbFile,
    layout: OnceCell<Layout>,
    held: Mutex<VecDeque<(usize, Body)>>,
    /// Where it lies, worked out from the others of its set and not read.
    worked_out: Mutex<Option<Arc<Place>>>,
    /// It was opened after that, and says otherwise.
    mislaid: AtomicBool,
}

/// What was worked out of one part.
struct Place {
    /// Of all of them, without a part.
    of: Arc<WorkedOut>,
    part: Unopened,
    layout: Layout,
}

impl<'a> Volume<'a> {
    fn new(app: &'a AppState, who: &'a WhoWaits, file: &'a NzbFile) -> Self {
        Self {
            app,
            who,
            file,
            layout: OnceCell::new(),
            held: Mutex::default(),
            worked_out: Mutex::default(),
            mislaid: AtomicBool::new(false),
        }
    }

    /// One whose place was worked out has to agree with that: nothing is read from it else.
    async fn open(&self) -> Result<&Layout, ApiError> {
        self.layout
            .get_or_try_init(|| async {
                let first = self.file.segments.first();
                let id = &first.ok_or_else(|| self.hole(0))?.id;
                let body = self.fetch(0, id).await?;
                let laid = layout(self.file, &body);
                if let Some(place) = self.place()
                    && !(laid.segments.sizes_trusted
                        && self.agrees(&place.of, &place.part, &body).await?)
                {
                    self.mislaid.store(true, Relaxed);
                    return Err(ApiError::new(
                        StatusCode::SERVICE_UNAVAILABLE,
                        "provider_unavailable",
                        "a part of it is not where the others put it",
                    ));
                }
                Ok(laid)
            })
            .await
    }

    async fn agrees(
        &self,
        of: &WorkedOut,
        part: &Unopened,
        first: &Body,
    ) -> Result<bool, ApiError> {
        let from = self.file.segments.len() - part.ends.len();
        let mut ends = Vec::with_capacity(part.ends.len());
        for (i, id) in part.ends.iter().enumerate() {
            ends.push(self.fetch(from + i, id).await?);
        }
        Ok(of.agrees(part, first, &ends))
    }

    fn place(&self) -> Option<Arc<Place>> {
        self.worked_out
            .lock()
            .unwrap_or_else(PoisonError::into_inner)
            .clone()
    }

    fn set_place(&self, place: Option<Place>) {
        *self
            .worked_out
            .lock()
            .unwrap_or_else(PoisonError::into_inner) = place.map(Arc::new);
        self.mislaid.store(false, Relaxed);
    }

    /// Where its articles lie: read, or worked out. None: neither yet.
    fn laid<T>(&self, of: impl FnOnce(&Layout) -> T) -> Option<T> {
        match self.layout.get() {
            Some(read) => Some(of(read)),
            None => self.place().map(|place| of(&place.layout)),
        }
    }

    /// Its sizes, once opened. None too when its articles are not all as long as the first.
    fn sizes(&self) -> Option<Sizes> {
        let of = self.layout.get().filter(|of| of.segments.sizes_trusted)?;
        Some(Sizes {
            size: of.size,
            article: of.segments.items.first()?.size.into(),
        })
    }

    /// Forgets the articles it keeps.
    fn let_go(&self) {
        self.held
            .lock()
            .unwrap_or_else(PoisonError::into_inner)
            .clear();
    }

    fn hole(&self, at: usize) -> ApiError {
        ApiError::nzb_hole(NzbHole {
            file: self.file.name.clone(),
            article: u32::try_from(at + 1).ok(),
        })
    }

    async fn fetch(&self, at: usize, id: &str) -> Result<Body, ApiError> {
        {
            let mut held = self.held.lock().unwrap_or_else(PoisonError::into_inner);
            if let Some(pos) = held.iter().position(|(i, _)| *i == at) {
                let (_, body) = held.remove(pos).expect("just found");
                held.push_front((at, body.clone()));
                drop(held);
                return Ok(body);
            }
        }
        if id.is_empty() {
            return Err(self.hole(at));
        }
        let body = self.app.usenet.prepare_body(self.who, id).await;
        let body = body.map_err(|e| gate::refusal(&e))?;
        let mut held = self.held.lock().unwrap_or_else(PoisonError::into_inner);
        held.retain(|(i, _)| *i != at);
        held.push_front((at, body.clone()));
        held.truncate(HELD_ARTICLES);
        drop(held);
        Ok(body)
    }

    /// The file's bytes from `offset`: `len` of them, or as many as there are before its end.
    async fn read(&self, offset: u64, len: u64) -> Result<Vec<u8>, ApiError> {
        let of = self.open().await?;
        let end = offset.saturating_add(len).min(of.size);
        let mut out = Vec::new();
        let mut at = of
            .starts
            .partition_point(|s| *s <= offset)
            .saturating_sub(1);
        while offset.saturating_add(out.len() as u64) < end {
            let want = offset.saturating_add(out.len() as u64);
            let Some(item) = of.segments.items.get(at) else {
                break;
            };
            let body = self.fetch(at, &item.id).await?;
            let from = want
                .checked_sub(body.offset)
                .and_then(|n| usize::try_from(n).ok())
                .filter(|n| *n <= body.data.len());
            let Some(from) = from else {
                // Posted in parts of unlike size: this one is elsewhere than the count says.
                return Err(ApiError::new(
                    StatusCode::SERVICE_UNAVAILABLE,
                    "provider_unavailable",
                    "an article is not where the post puts it",
                ));
            };
            let to = body
                .data
                .len()
                .min(from + usize::try_from(end - want).unwrap_or(usize::MAX));
            out.extend_from_slice(&body.data[from..to]);
            at += 1;
        }
        Ok(out)
    }

    /// The part of a stitched file that lies in this one.
    fn part(&self, data: &Range<u64>, split_after: bool) -> Option<FilePart> {
        self.laid(|of| {
            let first = of
                .starts
                .partition_point(|s| *s <= data.start)
                .checked_sub(1)?;
            let end = of.starts.partition_point(|s| *s < data.end);
            Some(FilePart {
                segments: Segments {
                    items: of.segments.items.get(first..end)?.to_vec(),
                    sizes_trusted: of.segments.sizes_trusted,
                    ..Segments::default()
                },
                offset: of.starts[first],
                data: ByteRange {
                    start: data.start,
                    end: data.end,
                },
                split_after,
                proof: None,
            })
        })?
    }
}

/// The video, and where its bytes are.
struct Found {
    name: String,
    size: u64,
    /// Volume, its bytes there, and whether the next volume goes on with it.
    parts: Vec<(usize, Range<u64>, bool)>,
    crypt: Option<Crypt>,
    /// The archive itself proved the password.
    proved: bool,
    kind: ArchiveKind,
}

impl Found {
    async fn read(
        &self,
        volumes: &[Volume<'_>],
        offset: u64,
        len: u64,
    ) -> Result<Vec<u8>, ApiError> {
        let end = offset.saturating_add(len).min(self.size);
        let Some(crypt) = &self.crypt else {
            return self.posted(volumes, offset, end).await;
        };
        let block = BLOCK as u64;
        let from = offset / block * block;
        // A block needs the one before it.
        let before = from.saturating_sub(block);
        let to = end
            .checked_next_multiple_of(block)
            .ok_or_else(|| unsupported("its archive's sizes do not add up"))?;
        let mut bytes = self.posted(volumes, before, to).await?;
        let mut iv = crypt.iv;
        if from > 0 && bytes.len() >= BLOCK {
            iv.copy_from_slice(&bytes[..BLOCK]);
            bytes.drain(..BLOCK);
        }
        Cipher::new(&crypt.key).decrypt(&mut iv, &mut bytes);
        let skip = usize::try_from(offset - from).unwrap_or(0).min(bytes.len());
        bytes.drain(..skip);
        bytes.truncate(usize::try_from(end - offset).unwrap_or(usize::MAX));
        Ok(bytes)
    }

    /// The video's first bytes. Refused when they show that it is none, or that the password was wrong.
    async fn start(&self, volumes: &[Volume<'_>]) -> Result<Bytes, ApiError> {
        let head = self.read(volumes, 0, HEAD).await?;
        let named = names::has_video_extension(&self.name);
        let known = names::sniff(&head).is_some();
        let other = no_video_at_all(&head, self.kind.is_archive()).map(unreadable);
        match other {
            Some(why) if !named => Err(why),
            _ if known => Ok(head.into()),
            _ if !self.proved => Err(archive_refusal(&ArchiveError::WrongPassword)),
            Some(why) => Err(why),
            None if !named => Err(bad("no_video", "it holds no video")),
            None => Ok(head.into()),
        }
    }

    async fn posted(
        &self,
        volumes: &[Volume<'_>],
        from: u64,
        to: u64,
    ) -> Result<Vec<u8>, ApiError> {
        let bad_sizes = || unsupported("its archive's sizes do not add up");
        let (mut out, mut at) = (Vec::new(), 0_u64);
        for (volume, data, _) in &self.parts {
            let len = data.end.checked_sub(data.start).ok_or_else(bad_sizes)?;
            let end = at.checked_add(len).ok_or_else(bad_sizes)?;
            let (a, b) = (from.max(at), to.min(end));
            if a < b {
                let start = data.start.checked_add(a - at).ok_or_else(bad_sizes)?;
                out.extend(volumes[*volume].read(start, b - a).await?);
            }
            at = end;
        }
        Ok(out)
    }

    fn meta(&self, volumes: &[Volume<'_>]) -> Option<FileMeta> {
        if self.kind == ArchiveKind::Plain {
            let segments = volumes[self.parts.first()?.0]
                .layout
                .get()?
                .segments
                .clone();
            return Some(FileMeta::Nzb(WholeFile {
                segments,
                proof: None,
            }));
        }
        let part = |(v, data, split): &(usize, Range<u64>, bool)| volumes[*v].part(data, *split);
        Some(FileMeta::Multipart(MultipartFile {
            parts: self.parts.iter().map(part).collect::<Option<_>>()?,
            crypt: self.crypt.clone(),
        }))
    }

    /// The parts of the film whose places were worked out and not read. A player gets nothing of them before each has
    /// said the same.
    fn worked_out(&self, volumes: &[Volume<'_>]) -> Option<WorkedOut> {
        let mut out: Option<WorkedOut> = None;
        for (part, (volume, ..)) in self.parts.iter().enumerate() {
            let volume = &volumes[*volume];
            if volume.layout.get().is_some() {
                continue;
            }
            let place = volume.place()?;
            let all = out.get_or_insert_with(|| WorkedOut::clone(&place.of));
            all.parts.push(Unopened {
                part,
                ..place.part.clone()
            });
        }
        out
    }
}

/// What a job looks for, and with what.
#[derive(Clone, Copy)]
struct Search<'a> {
    keys: &'a Keys,
    release: &'a str,
    episode: Option<&'a Episode>,
    gate: &'a Gate<'a>,
    /// The pieces the gate asks for. None as long as it is not known which copy it checks.
    by_gate: &'a HashSet<&'a str>,
    at_once: usize,
    random: bool,
    /// Whether a set in its normal order is opened in a few places only.
    few: bool,
    /// Set once a video in one of the archives names another episode.
    other: &'a AtomicBool,
}

/// What the headers of one RAR volume say.
struct Scanned {
    at: usize,
    number: Option<u32>,
    format: Option<Format>,
    entries: Vec<rar::Entry>,
    /// Its headers were encrypted, and the password opened them.
    opened: bool,
}

fn whole(name: &str, size: u64, kind: ArchiveKind) -> Found {
    Found {
        name: name.to_owned(),
        size,
        parts: vec![(0, 0..size, false)],
        crypt: None,
        proved: true,
        kind,
    }
}

/// Whether the file's name has nothing but a number to say its place: a scrambled set's, or a joined video's.
fn numbered(file: &NzbFile) -> bool {
    names::archive_part_of(&file.name).is_some_and(|p| p.naming == Naming::Number)
}

/// `data` of the volumes laid end to end, by volume.
fn across(volumes: &[Volume<'_>], data: &Range<u64>) -> Vec<(usize, Range<u64>, bool)> {
    let (mut out, mut at) = (Vec::new(), 0_u64);
    for (i, volume) in volumes.iter().enumerate() {
        let size = volume.laid(|l| l.size).unwrap_or(0);
        let end = at.saturating_add(size);
        let (a, b) = (data.start.max(at), data.end.min(end));
        if a < b {
            out.push((i, a - at..b - at, b < data.end));
        }
        at = end;
    }
    out
}

/// Where the file that was cut into the volumes ends, as its own start says: a 7z's, a Matroska's or an MP4's. None: it does
/// not say.
async fn own_end(
    volumes: &[Volume<'_>],
    all: u64,
    format: Option<Format>,
) -> Result<Option<u64>, ApiError> {
    /// More than a film has before its end.
    const MOST_BOXES: usize = 16;
    let laid = Found {
        parts: across(volumes, &(0..all)),
        ..whole("", all, ArchiveKind::Pieces)
    };
    let head = laid.read(volumes, 0, 4096).await?;
    if format == Some(Format::SevenZip) {
        let number = |at: usize| Some(u64::from_le_bytes(head.get(at..at + 8)?.try_into().ok()?));
        let end = number(12).zip(number(20));
        return Ok(end.and_then(|(from, len)| from.checked_add(len)?.checked_add(32)));
    }
    if head.get(4..8) != Some(b"ftyp") {
        return Ok(duration::matroska_end(&head));
    }
    let mut at = 0;
    for _ in 0..MOST_BOXES {
        let head = laid.read(volumes, at, 16).await?;
        match duration::box_end(&head).and_then(|len| at.checked_add(len)) {
            Some(end) if end < all => at = end,
            end => return Ok(end),
        }
    }
    Ok(None)
}

/// How long the volumes are together.
fn total(volumes: &[Volume<'_>]) -> Result<u64, ApiError> {
    volumes
        .iter()
        .filter_map(|v| v.laid(|l| l.size))
        .try_fold(0_u64, u64::checked_add)
        .ok_or_else(|| unsupported("its archive's sizes do not add up"))
}

fn is_mislaid(volumes: &[Volume<'_>]) -> bool {
    volumes.iter().any(|v| v.mislaid.load(Relaxed))
}

/// The set breaks off at or before the volume `scan`: one the NZB does not list. By name when the names tell.
fn volume_gone(volumes: &[Volume<'_>], scan: &Scanned, place: usize) -> ApiError {
    let name = &volumes[scan.at].file.name;
    let like = names::archive_part_of(name).and_then(|p| {
        let place = u32::try_from(place).ok()?;
        let order = if p.naming == Naming::PartRar {
            place + 1
        } else {
            place
        };
        matches!(p.naming, Naming::PartRar | Naming::Rar)
            .then(|| names::volume_name_like(name, p.naming, order))?
    });
    ApiError::nzb_hole(NzbHole {
        file: like.unwrap_or_else(|| name.clone()),
        article: None,
    })
}

/// The first article of each of these volumes.
fn firsts(places: &[usize]) -> Vec<(usize, usize)> {
    places.iter().map(|&i| (i, 0)).collect()
}

/// The last article of each of these volumes that has more than one.
fn lasts(volumes: &[Volume<'_>], places: &[usize]) -> Vec<(usize, usize)> {
    let last = |i: usize| volumes[i].file.segments.len().saturating_sub(1);
    let all = places.iter().map(|&i| (i, last(i)));
    all.filter(|&(_, at)| at > 0).collect()
}

/// The volumes that are not among `few`.
fn others(volumes: &[Volume<'_>], few: &[usize]) -> Vec<usize> {
    (0..volumes.len()).filter(|i| !few.contains(i)).collect()
}

impl Search<'_> {
    /// The volumes to open first, when the NZB lists a set in its normal order. None: all of them.
    fn few_of(&self, volumes: &[Volume<'_>], format: Option<Format>) -> Option<Vec<usize>> {
        let files: Vec<_> = volumes.iter().map(|v| v.file).collect();
        (self.few && !self.random && worked_out::are_alike(&files))
            .then(|| worked_out::few(volumes.len(), format))
    }

    /// Asks for articles of the volumes that are not opened, each a volume and its article there: the first ones, and
    /// those that hold a RAR4 volume's end. So one that is gone is found before the film plays. Left out are those the
    /// gate asks for itself, once it is known which copy it checks, and those known to be there: most often all the first
    /// ones, but not in a set of more volumes than it asks for pieces.
    async fn are_there(
        &self,
        volumes: &[Volume<'_>],
        articles: Vec<(usize, usize)>,
    ) -> Result<(), ApiError> {
        let mut ids = Vec::with_capacity(articles.len());
        for (i, at) in articles {
            let volume = &volumes[i];
            let article = volume.file.segments.get(at);
            let id = article.ok_or_else(|| volume.hole(at))?.id.as_str();
            if !self.by_gate.contains(id) {
                ids.push(id);
            }
        }
        self.gate.check_also(&ids).await
    }

    /// Notes what was worked out for the volumes that are not opened.
    fn place(volumes: &[Volume<'_>], mut all: WorkedOut) {
        let parts = std::mem::take(&mut all.parts);
        let of = Arc::new(all);
        for part in parts {
            let volume = &volumes[part.part];
            volume.set_place(Some(Place {
                layout: laid_out(volume.file, of.size, of.article, true),
                of: Arc::clone(&of),
                part,
            }));
        }
    }

    /// Opens the volumes of a file that was cut as it is: a few of them, and none else when the file's own `end` is then
    /// where they put it.
    async fn open_pieces(
        &self,
        volumes: &[Volume<'_>],
        format: Option<Format>,
    ) -> Result<(), ApiError> {
        let Some(few) = self.few_of(volumes, format) else {
            return self.open_all(volumes).await;
        };
        let rest = others(volumes, &few);
        tokio::try_join!(
            self.open_these(volumes, &few),
            self.are_there(volumes, firsts(&rest))
        )?;
        let files: Vec<_> = volumes.iter().map(|v| v.file).collect();
        let known: Option<Vec<_>> = few
            .iter()
            .map(|&i| Some((i, volumes[i].sizes()?)))
            .collect();
        let worked_out = known
            .and_then(|known| worked_out::sizes(&known))
            .and_then(|of| worked_out::in_pieces(&files, &few, of));
        if let Some(all) = worked_out {
            Self::place(volumes, all);
            let all = total(volumes)?;
            // Not read, or mislaid on the way there: no reason to refuse it yet.
            if own_end(volumes, all, format).await.ok().flatten() == Some(all) {
                return Ok(());
            }
            for volume in volumes {
                volume.set_place(None);
            }
        }
        self.open_all(volumes).await
    }

    async fn open_all(&self, volumes: &[Volume<'_>]) -> Result<(), ApiError> {
        self.open_these(volumes, &others(volumes, &[])).await
    }

    async fn open_these(&self, volumes: &[Volume<'_>], places: &[usize]) -> Result<(), ApiError> {
        // A loop, not `map`: a closure's borrow is not general enough for a handler's future.
        let mut opened = Vec::with_capacity(places.len());
        for &i in places {
            let volume = &volumes[i];
            // The first holds the start, the last a 7z's header; files with random names are looked at next. Of a few,
            // all: the start may run through them.
            let few = places.len() < volumes.len();
            let keep = self.random || few || i == 0 || i + 1 == volumes.len();
            opened.push(async move {
                volume.open().await?;
                if !keep {
                    volume.let_go();
                }
                Ok(())
            });
        }
        stream::iter(opened)
            .buffer_unordered(self.at_once)
            .try_collect()
            .await
    }

    /// Which of the targets holds the asked episode, when their names do not say: each is looked into in turn. Gives its
    /// volumes, and the video when it was found on the way. One whose name says no episode is only taken when no other names
    /// one.
    async fn settle<'v>(
        &self,
        app: &'v AppState,
        who: &'v WhoWaits,
        mut targets: Vec<Target<'v>>,
    ) -> Result<(Target<'v>, Vec<Volume<'v>>, Option<Found>), ApiError> {
        let opened = |target: &Target<'v>| -> Vec<Volume<'v>> {
            let files = target.files.iter();
            files.map(|f| Volume::new(app, who, f)).collect()
        };
        if targets.len() == 1 {
            let target = targets.remove(0);
            let volumes = opened(&target);
            if self.episode.is_some() && target.random && volumes.len() > 1 {
                // A 7z an episode, each under a random name, looks like one set.
                let of_it = Self {
                    random: true,
                    ..*self
                };
                of_it.open_all(&volumes).await?;
                for volume in &volumes {
                    if detect(&volume.read(0, 8).await?) == Some(Format::SevenZip) {
                        targets.push(Target {
                            files: vec![volume.file],
                            random: false,
                            told: target.told,
                            of_pack: false,
                        });
                    }
                }
            }
            if targets.len() < 2 {
                if target.told != Told::Doubted {
                    return Ok((target, volumes, None));
                }
                targets = vec![target];
            }
        }
        let all: u64 = targets
            .iter()
            .map(|t| posted(&t.files))
            .try_fold(0_u64, u64::checked_add)
            .ok_or_else(|| bad("bad_nzb", "the NZB's sizes do not add up"))?;
        let mut why: Option<ApiError> = None;
        // The first found by no name: the asked episode, unless a video in another archive names one.
        let mut unnamed = None;
        for mut target in targets {
            let volumes = opened(&target);
            let of_it = Self {
                random: target.random,
                ..*self
            };
            match of_it.locate(&volumes).await {
                Ok(found) => {
                    // Most of the post is no single episode's.
                    target.of_pack |= u128::from(posted(&target.files)) * 2 <= u128::from(all);
                    if target.told == Told::Named
                        || self.episode.is_none_or(|e| e.is_in(&found.name))
                    {
                        return Ok((target, volumes, Some(found)));
                    }
                    if target.told == Told::Doubted {
                        why = Some(no_episode());
                    } else if unnamed.is_none() {
                        unnamed = Some((target, volumes, Some(found)));
                    }
                }
                Err(e) if matches!(e.reason, "no_episode" | "no_video") => {
                    if e.episode_only || why.is_none() {
                        why = Some(e);
                    }
                }
                // Not known to hold the episode: what is wrong with it is no reason yet.
                Err(e) if target.told != Told::Named && e.is_bad_source => why = why.or(Some(e)),
                Err(e) => return Err(scoped(e, target.of_pack)),
            }
        }
        match unnamed {
            Some(_) if self.other.load(Relaxed) => Err(no_episode()),
            Some(found) => Ok(found),
            None => Err(why.unwrap_or_else(no_episode)),
        }
    }

    /// Which of an archive's files is the video. One whose name says nothing counts when it is most of the archive; its
    /// first bytes are looked at later.
    fn pick(&self, files: &[(&str, u64)]) -> Result<usize, ApiError> {
        let paths: Vec<&str> = files.iter().map(|(name, _)| *name).collect();
        let disc = names::of_disc(&paths);
        let is_video = |i: &usize| {
            !disc[*i] && names::is_video_in_archive(files[*i].0, files[*i].1, self.release)
        };
        let places: Vec<usize> = (0..files.len()).filter(is_video).collect();
        let size = |of: &dyn Fn(usize) -> bool| -> Result<u64, ApiError> {
            (0..files.len())
                .filter(|i| of(*i))
                .try_fold(0_u64, |sum, i| sum.checked_add(files[i].1))
                .ok_or_else(|| unsupported("its archive's sizes do not add up"))
        };
        // However small it is beside a video, as 0.8.0.
        if paths.iter().any(|path| names::is_inner_archive(path)) {
            return Err(unreadable(Unreadable::Nested));
        }
        if places.is_empty() {
            let all = size(&|_| true)?;
            if disc.contains(&true) && u128::from(size(&|i| disc[i])?) * 2 >= u128::from(all) {
                return Err(unreadable(Unreadable::Disc));
            }
            let largest = (0..files.len()).max_by_key(|i| files[*i].1);
            return largest
                .filter(|i| u128::from(files[*i].1) * 2 > u128::from(all))
                .ok_or_else(|| bad("no_video", "its archive holds no video"));
        }
        let videos: Vec<_> = places.iter().map(|i| files[*i]).collect();
        if let Some(e) = self.episode
            && videos.iter().any(|(name, _)| e.is_not_in(name))
        {
            self.other.store(true, Relaxed);
        }
        names::pick_video(&videos, self.episode)
            .map(|i| places[i])
            .ok_or_else(no_episode)
    }

    async fn crypt(&self, how: &Encryption, size: u64) -> Result<(Crypt, bool), ApiError> {
        let derived = self.keys.derive(&how.kdf).await?;
        let crypt = Crypt {
            iv: how.iv(&derived),
            key: derived.key,
            size,
        };
        Ok((crypt, matches!(how.kdf, Kdf::Rar5 { check: Some(_), .. })))
    }

    /// `pick`, for an archive whose videos are all `packed`: that is wrong for every episode, also for one not in it.
    fn pick_of(&self, files: &[(&str, u64)], packed: &[bool]) -> Result<usize, ApiError> {
        let mut videos = (files.iter().zip(packed))
            .filter(|((name, size), _)| names::is_video_in_archive(name, *size, self.release));
        self.pick(files).map_err(|e| {
            if e.reason == "no_episode" && videos.all(|(_, packed)| *packed) {
                unsupported("its archive is compressed")
            } else {
                e
            }
        })
    }

    /// Where the video is. When a volume is not where that was worked out, every one of them is read.
    async fn locate(&self, volumes: &[Volume<'_>]) -> Result<Found, ApiError> {
        let found = self.look(volumes).await;
        if is_mislaid(volumes) {
            return self.look_at_all(volumes).await;
        }
        found
    }

    async fn look_at_all(&self, volumes: &[Volume<'_>]) -> Result<Found, ApiError> {
        for volume in volumes {
            volume.set_place(None);
        }
        let of_all = Self {
            few: false,
            ..*self
        };
        of_all.look(volumes).await
    }

    async fn look(&self, volumes: &[Volume<'_>]) -> Result<Found, ApiError> {
        let (mut first, mut format) = (0, None);
        // A par2 can have the first number of a scrambled set.
        let random = self.random
            || (volumes.len() > 1
                && numbered(volumes[0].file)
                && volumes[0].read(0, 8).await? == b"PAR2\0PKT");
        let this = Self { random, ..*self };
        if random {
            // Which of them is what, only their first bytes say.
            this.open_all(volumes).await?;
            let mut largest = 0;
            for (i, v) in volumes.iter().enumerate() {
                let size = v.open().await?.size;
                let is = detect(&v.read(0, 8).await?);
                if format.is_none() && is.is_some() {
                    (first, format) = (i, is);
                } else if format.is_none() && size > largest {
                    (first, largest) = (i, size);
                }
            }
        } else {
            format = detect(&volumes[0].read(0, 8).await?);
        }
        match format {
            Some(of @ (Format::Rar4 | Format::Rar5)) => return this.rar(volumes, of).await,
            Some(Format::SevenZip) if random => {
                return self.seven(&volumes[first..=first]).await.map(|mut found| {
                    found.parts.iter_mut().for_each(|p| p.0 += first);
                    found
                });
            }
            Some(Format::SevenZip) => return self.seven(volumes).await,
            None => {}
        }
        let name = &volumes[first].file.name;
        let size = volumes[first].open().await?.size;
        let part = names::archive_part_of(name);
        if let Some(what) = no_video_at_all(&volumes[first].read(0, 8).await?, false) {
            return Err(unreadable(what));
        }
        if volumes.len() > 1 && !random {
            // `film.mkv.001`: one file cut in pieces.
            let part = part.filter(|p| p.naming == Naming::Number);
            let set = part
                .ok_or_else(|| unsupported("its archive is of a kind that is not read"))?
                .set;
            self.open_pieces(volumes, None).await?;
            let all = total(volumes)?;
            let mut found = whole(
                name.get(..set.len()).unwrap_or(name),
                all,
                ArchiveKind::Pieces,
            );
            found.parts = across(volumes, &(0..all));
            return Ok(found);
        }
        // `film.mkv.001` alone is the video itself.
        let own = part
            .filter(|p| p.naming == Naming::Number)
            .and_then(|p| name.get(..p.set.len()))
            .filter(|set| names::has_video_extension(set));
        let mut found = whole(own.unwrap_or(name), size, ArchiveKind::Plain);
        found.parts[0].0 = first;
        Ok(found)
    }

    /// Walks a volume's headers. A film that is compressed ends the whole search at once.
    async fn scan(&self, at: usize, volume: &Volume<'_>) -> Result<Option<Scanned>, ApiError> {
        let size = volume.open().await?.size;
        let mut scanner = rar::Scanner::new();
        let (mut from, mut bytes) = (0, volume.read(0, HEADER).await?);
        // An old RAR says a volume's number at its end only, which no name says of a scrambled set.
        let unnamed = self.random || numbered(volume.file);
        if unnamed && !matches!(detect(&bytes), Some(Format::Rar4 | Format::Rar5)) {
            return Ok(None); // a par2 among files whose names do not tell it
        }
        let mut opened = false;
        let mut entries: Vec<rar::Entry> = Vec::new();
        loop {
            let step = match caught(|| scanner.next(from, &bytes))? {
                Ok(step) => step,
                // Bytes after the last file that are no header: some posters' volumes end so.
                Err(ArchiveError::Corrupt { .. } | ArchiveError::HeaderCrc(_))
                    if (entries.last()).is_some_and(|e| size.saturating_sub(e.data.end) < TAIL) =>
                {
                    break;
                }
                Err(e) => return Err(archive_refusal(&e)),
            };
            match step {
                rar::Step::Need { offset, len } => {
                    let whole = offset == from && bytes.len() as u64 >= size.saturating_sub(offset);
                    if offset >= size || whole {
                        break; // no end header: some posters' volumes have none
                    }
                    let next = volume.read(offset, len.max(HEADER)).await?;
                    if offset == from && next.len() <= bytes.len() {
                        break;
                    }
                    (from, bytes) = (offset, next);
                }
                rar::Step::Key(kdf) => {
                    let derived = self.keys.derive(&kdf).await?;
                    scanner.add_key(kdf, derived);
                }
                rar::Step::End { .. } => break,
                rar::Step::Entry(entry) => {
                    opened = scanner.has_decrypted();
                    let ours = self.episode.is_none_or(|e| {
                        e.is_in(&entry.name) || !names::names_one_episode(&entry.name)
                    });
                    let long = entry.size.unwrap_or(0);
                    if !entry.stored
                        && ours
                        && !names::is_extra(&entry.name)
                        && names::is_video_in_archive(&entry.name, long, self.release)
                    {
                        return Err(unsupported("its archive is compressed"));
                    }
                    // Else the next file can start here, however near the end: the next episode of a pack.
                    let last = entry.split_after || entry.data.end >= size;
                    entries.push(entry);
                    if last && !(scanner.format() == Some(Format::Rar4) && scanner.volume().multi) {
                        break;
                    }
                }
            }
        }
        Ok(Some(Scanned {
            at,
            number: scanner.volume().number,
            format: scanner.format(),
            entries,
            opened,
        }))
    }

    /// Walks the headers of these volumes, all at once. `keep`: their articles are read again.
    async fn scan_these(
        &self,
        volumes: &[Volume<'_>],
        places: &[usize],
        keep: bool,
    ) -> Result<Vec<Scanned>, ApiError> {
        let mut scans = Vec::with_capacity(places.len());
        for &i in places {
            scans.push(async move {
                let scan = self.scan(i, &volumes[i]).await?;
                // A volume that only goes on with a file is not read again: in a big set these are hundreds of MB.
                let goes_on = |s: &Scanned| s.entries.iter().all(|e| e.split_before);
                if !keep && scan.as_ref().is_some_and(goes_on) {
                    volumes[i].let_go();
                }
                Ok(scan)
            });
        }
        let scans: Vec<Option<Scanned>> = stream::iter(scans)
            .buffer_unordered(self.at_once)
            .try_collect()
            .await?;
        let mut scans: Vec<Scanned> = scans.into_iter().flatten().collect();
        scans.sort_by_key(|s| s.at);
        Ok(scans)
    }

    /// What the volumes that are not in `few` would say, worked out from those that are. None: they have to be read.
    async fn work_out(
        &self,
        volumes: &[Volume<'_>],
        few: &[Scanned],
        format: Format,
    ) -> Result<Option<Vec<Scanned>>, ApiError> {
        let files: Vec<_> = volumes.iter().map(|v| v.file).collect();
        let opened = few.iter().filter(|s| !s.opened).map(|s| {
            Some(worked_out::Volume {
                at: s.at,
                number: s.number,
                entries: &s.entries,
                sizes: volumes[s.at].sizes()?,
            })
        });
        let opened: Option<Vec<_>> = opened.collect();
        let opened = opened.filter(|all| all.len() == few.len());
        let Some(all) = opened.and_then(|all| worked_out::in_rar(&files, &all, format)) else {
            return Ok(None);
        };
        // What a player's stream will ask of the others, those in the middle that were opened have to say already.
        for scan in &few[1..few.len() - 1] {
            let volume = &volumes[scan.at];
            let data = scan.entries[0].data.clone();
            let Some(part) = all.like(volume.file, scan.at, scan.number, data) else {
                return Ok(None);
            };
            let first = volume.fetch(0, &part.first).await?;
            if !volume.agrees(&all, &part, &first).await? {
                return Ok(None);
            }
        }
        let like = &few[1].entries[0];
        let scans = all.parts.iter().map(|part| Scanned {
            at: part.part,
            number: part.number,
            format: Some(format),
            entries: vec![rar::Entry {
                data: part.data.clone(),
                ..like.clone()
            }],
            opened: false,
        });
        let scans = scans.collect();
        // The last article was asked for with the first. Seldom the end begins in the one before it.
        let two = all.parts.iter().filter(|part| part.ends.len() > 1);
        let before: Vec<_> = two
            .map(|part| (part.part, volumes[part.part].file.segments.len() - 2))
            .collect();
        self.are_there(volumes, before).await?;
        Self::place(volumes, all);
        Ok(Some(scans))
    }

    async fn rar(&self, volumes: &[Volume<'_>], format: Format) -> Result<Found, ApiError> {
        let mut few = None;
        // Names that are numbers alone can be a scrambled set's.
        if !numbered(volumes[0].file) {
            few = self.few_of(volumes, Some(format));
        }
        if few.is_some() {
            let first = &volumes[0].file.segments[0].id;
            let first = volumes[0].fetch(0, first).await?;
            few = few.filter(|_| worked_out::begins_plain(&first));
        }
        let mut scans = Vec::new();
        let mut rest = others(volumes, &[]);
        if let Some(few) = few {
            rest = others(volumes, &few);
            let ends = async {
                match format {
                    Format::Rar4 => self.are_there(volumes, lasts(volumes, &rest)).await,
                    _ => Ok(()),
                }
            };
            let ended;
            (scans, (), ended) = tokio::try_join!(
                self.scan_these(volumes, &few, true),
                self.are_there(volumes, firsts(&rest)),
                async { Ok(ends.await) },
            )?;
            if let Some(worked_out) = self.work_out(volumes, &scans, format).await? {
                // Only now it is known that there is an end in them.
                ended?;
                scans.extend(worked_out);
                rest.clear();
            }
        }
        if !rest.is_empty() {
            scans.extend(self.scan_these(volumes, &rest, false).await?);
        }
        scans.sort_by_key(|s| s.at);
        let bad_sizes = || unsupported("its archive's sizes do not add up");
        let mut sizes: Vec<(&str, u64)> = Vec::new();
        for entry in scans.iter().flat_map(|s| &s.entries) {
            let here = entry
                .data
                .end
                .checked_sub(entry.data.start)
                .ok_or_else(bad_sizes)?;
            match sizes.iter_mut().find(|(name, _)| *name == entry.name) {
                Some((_, size)) if entry.size.is_none() => {
                    *size = size.checked_add(here).ok_or_else(bad_sizes)?;
                }
                Some(_) => {}
                None => sizes.push((&entry.name, entry.size.unwrap_or(here))),
            }
        }
        let packed: Vec<bool> = (sizes.iter())
            .map(|(name, _)| {
                let mut of_it = scans.iter().flat_map(|s| &s.entries);
                of_it.any(|e| e.name == *name && !e.stored)
            })
            .collect();
        let (name, size) = sizes[self.pick_of(&sizes, &packed).map_err(|e| {
            if sizes.is_empty() {
                unsupported("its archive lists no file")
            } else {
                e
            }
        })?];
        let name = &name.to_owned();
        if self.random {
            // Another archive's volumes can be among them, as its subtitles'.
            scans.retain(|s| s.entries.iter().any(|e| e.name == *name));
        }
        // The volumes' own numbers say their order, whatever their names say.
        let numbers: HashSet<u32> = scans.iter().filter_map(|s| s.number).collect();
        let mut scrambled = false;
        if numbers.len() == scans.len() {
            scrambled = scans.windows(2).any(|w| w[0].number > w[1].number);
            scans.sort_by_key(|s| s.number);
        } else if (self.random || !numbers.is_empty()) && scans.len() > 1 {
            return Err(unsupported("its volumes do not say their order"));
        }
        let mut parts: Vec<(usize, Range<u64>, bool)> = Vec::new();
        let (mut goes_on, mut last_number, mut entry_of) = (false, None::<u32>, None);
        for scan in &scans {
            let here = scan.entries.iter().find(|e| e.name == *name);
            let contiguous = !goes_on
                || last_number
                    .zip(scan.number)
                    .is_none_or(|(a, b)| a.checked_add(1) == Some(b));
            let Some(entry) = here.filter(|e| {
                contiguous && e.split_before == goes_on && (goes_on || parts.is_empty())
            }) else {
                if goes_on || here.is_some() {
                    return Err(volume_gone(volumes, scan, parts.len()));
                }
                continue;
            };
            if !entry.stored {
                return Err(unsupported("its archive is compressed"));
            }
            parts.push((scan.at, entry.data.clone(), entry.split_after));
            goes_on = entry.split_after;
            last_number = scan.number;
            entry_of.get_or_insert((entry, scan.format));
        }
        let Some((entry, format)) = entry_of else {
            return Err(unsupported("its archive lists no file"));
        };
        if goes_on {
            let last = scans
                .last()
                .ok_or_else(|| unsupported("its archive lists no file"))?;
            return Err(volume_gone(volumes, last, scans.len()));
        }
        let posted: u64 = parts
            .iter()
            .try_fold(0_u64, |sum, (_, r, _)| {
                sum.checked_add(r.end.checked_sub(r.start)?)
            })
            .ok_or_else(bad_sizes)?;
        let (mut crypt, mut proved) = (None, true);
        if entry.encrypted {
            let how = entry.crypt.as_ref();
            let how =
                how.ok_or_else(|| unsupported("its archive has a cipher that is not read"))?;
            let made = self.crypt(how, size).await?;
            (crypt, proved) = (Some(made.0), made.1 || scans.iter().any(|s| s.opened));
        }
        let needs = if crypt.is_some() {
            size.checked_next_multiple_of(BLOCK as u64)
                .ok_or_else(bad_sizes)?
        } else {
            size
        };
        if posted < needs || (crypt.is_none() && posted != size) {
            return Err(unsupported("its archive's sizes do not add up"));
        }
        Ok(Found {
            name: name.to_owned(),
            size,
            parts,
            kind: match (format, scrambled || self.random) {
                _ if crypt.is_some() => ArchiveKind::Encrypted,
                (Some(Format::Rar4), true) => ArchiveKind::ScrambledRar4,
                (Some(Format::Rar4), false) => ArchiveKind::Rar4,
                (_, true) => ArchiveKind::ScrambledRar5,
                (_, false) => ArchiveKind::Rar5,
            },
            crypt,
            proved,
        })
    }

    /// The same with every part read.
    async fn seven_whole(&self, volumes: &[Volume<'_>]) -> Result<Found, ApiError> {
        for volume in volumes {
            volume.set_place(None);
        }
        let of_all = Self {
            few: false,
            ..*self
        };
        Box::pin(of_all.seven(volumes)).await
    }

    async fn seven(&self, volumes: &[Volume<'_>]) -> Result<Found, ApiError> {
        self.open_pieces(volumes, Some(Format::SevenZip)).await?;
        let all = total(volumes)?;
        let mut reader = sevenzip::Reader::with_limit(MAX_SEVENZIP_HEADER);
        let laid = Found {
            parts: across(volumes, &(0..all)),
            ..whole("", all, ArchiveKind::SevenZip)
        };
        let (mut from, mut bytes, mut opened) = (0, Vec::new(), false);
        let entries = loop {
            // Off the threads everything else shares: a header of megabytes is unpacked, checked and listed in one go.
            let step;
            (reader, bytes, step) = blocking(move || {
                let step = caught(|| reader.next(from, &bytes));
                (reader, bytes, step)
            })
            .await?;
            match step?.map_err(|e| archive_refusal(&e))? {
                sevenzip::Step::Need { offset, len } => {
                    let Some(end) = offset.checked_add(len).filter(|&end| end <= all) else {
                        return Err(unsupported("its archive ends too soon"));
                    };
                    let next = laid.posted(volumes, offset, end).await?;
                    if (next.len() as u64) < len {
                        return Err(unsupported("its archive ends too soon"));
                    }
                    (from, bytes) = (offset, next);
                }
                sevenzip::Step::Key(kdf) => {
                    let derived = self.keys.derive(&kdf).await?;
                    reader.add_key(kdf, derived);
                    opened = true; // read on, its headers match their checksum
                }
                sevenzip::Step::Done(entries) => break entries,
            }
        };
        // Only the parts that the video lies in are held against what was worked out. One before it that is of another
        // length would put the video elsewhere, unseen: so it has to be the only file, and to begin in the first part.
        let first = volumes[0].laid(|l| l.size).unwrap_or(0);
        let alone =
            entries.len() == 1 && (entries[0].data.as_ref()).is_none_or(|data| data.start < first);
        // A locked one is read whole as a locked RAR is.
        let locked = opened || entries.iter().any(|e| e.encrypted);
        if (!alone || locked) && volumes.iter().any(|v| v.place().is_some()) {
            return self.seven_whole(volumes).await;
        }
        let sizes: Vec<_> = entries.iter().map(|e| (e.name.as_str(), e.size)).collect();
        let packed: Vec<bool> = entries.iter().map(|e| e.data.is_none()).collect();
        let entry = &entries[self.pick_of(&sizes, &packed)?];
        let data = entry.data.as_ref().filter(|d| d.end <= all);
        let data = data.ok_or_else(|| unsupported("its archive is compressed"))?;
        let crypt = match &entry.crypt {
            Some(how) => Some(self.crypt(how, entry.size).await?.0),
            None if entry.encrypted => {
                return Err(unsupported("its archive has a cipher that is not read"));
            }
            None => None,
        };
        Ok(Found {
            name: entry.name.clone(),
            size: entry.size,
            parts: across(volumes, data),
            proved: crypt.is_none() || opened,
            kind: if crypt.is_some() {
                ArchiveKind::Encrypted
            } else {
                ArchiveKind::SevenZip
            },
            crypt,
        })
    }
}

/// The job's row in `/v1/live`.
struct Row<'a>(&'a AppState, &'a str);

impl Drop for Row<'_> {
    fn drop(&mut self) {
        let mut playing = false;
        self.0.live.update(self.1, |row| playing = row.playing);
        if !playing {
            self.0.live.remove(self.1);
        }
    }
}

/// The time as `Date.toISOString` writes it.
fn iso(at: SystemTime) -> String {
    let ms = at
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_millis();
    let (days, ms) = (ms / 86_400_000, ms % 86_400_000);
    // Howard Hinnant's civil_from_days: years that begin in March, in eras of 400.
    let z = days + 719_468;
    let (era, doe) = (z / 146_097, z % 146_097);
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let (day, month) = (
        doy - (153 * mp + 2) / 5 + 1,
        if mp < 10 { mp + 3 } else { mp - 9 },
    );
    let year = yoe + era * 400 + u128::from(month <= 2);
    let (s, m, h) = (ms / 1000 % 60, ms / 60_000 % 60, ms / 3_600_000);
    format!(
        "{year:04}-{month:02}-{day:02}T{h:02}:{m:02}:{s:02}.{:03}Z",
        ms % 1000
    )
}

/// One step line, as `src/utils/stepTiming.ts` writes them, on stderr with the rest of the log.
fn step(step: &str, asked: &PrepareRequest, ms: u64, ok: bool, more: serde_json::Value) {
    step_of(step, &asked.release, ms, ok, more);
}

pub(crate) fn step_of(step: &str, of: &Release, ms: u64, ok: bool, more: serde_json::Value) {
    let source = of.indexer.as_deref().map(without_secrets);
    let title = without_secrets(&of.title);
    let mut line = json!({
        "step": step, "source": source, "ms": ms, "ok": ok,
        "t": iso(SystemTime::now()), "title": title,
    });
    if let (Some(line), serde_json::Value::Object(more)) = (line.as_object_mut(), more) {
        line.extend(more);
        line.retain(|_, v| !v.is_null());
    }
    eprintln!("[KAIJU-STEP] {}", without_secrets(&line.to_string()));
}

fn password(asked: &PrepareRequest, nzb: &Nzb) -> Option<String> {
    let title = &asked.release.title;
    let in_title = title
        .split_once("{{")
        .and_then(|(_, rest)| rest.split_once("}}"));
    [
        asked.password.clone(),
        nzb.password.clone(),
        in_title.map(|(word, _)| word.to_owned()),
    ]
    .into_iter()
    .flatten()
    .find(|word| !word.is_empty())
}

async fn prepare(
    app: &AppState,
    config: &Config,
    mut asked: PrepareRequest,
    started: Instant,
    who: &WhoWaits,
) -> Result<Prepared, ApiError> {
    let since = Instant::now();
    let (asked, nzb, episode, chosen) = blocking(move || -> Result<_, ApiError> {
        let nzb = read_nzb(&mut asked)?;
        let episode = asked.episode.as_ref().map(Episode::new);
        let chosen = {
            let targets = choose(&nzb, &asked, episode.as_ref())?;
            let index: HashMap<*const NzbFile, usize> = nzb
                .files
                .iter()
                .enumerate()
                .map(|(i, f)| (std::ptr::from_ref(f), i))
                .collect();
            targets
                .into_iter()
                .map(|t| ChosenTarget {
                    files: t
                        .files
                        .into_iter()
                        .map(|f| index[&std::ptr::from_ref(f)])
                        .collect(),
                    random: t.random,
                    told: t.told,
                    of_pack: t.of_pack,
                })
                .collect::<Vec<_>>()
        };
        Ok((asked, nzb, episode, chosen))
    })
    .await??;
    let targets: Vec<Target<'_>> = chosen
        .into_iter()
        .map(|t| Target {
            files: t.files.into_iter().map(|i| &nzb.files[i]).collect(),
            random: t.random,
            told: t.told,
            of_pack: t.of_pack,
        })
        .collect();
    let parse_ms = ms(since);
    let since = Instant::now();
    let keys = Keys {
        password: password(&asked, &nzb),
        made: tokio::sync::Mutex::default(),
        stop: Arc::default(),
    };
    let gate = Gate {
        usenet: &app.usenet,
        running: &app.prepares.gates,
        config,
        who,
        goes_before: &|| app.prepares.pressed.any() || app.streams.is_playing(),
        there: Mutex::default(),
        here: gate::Here::default(),
    };
    let search = Search {
        keys: &keys,
        release: &asked.release.title,
        episode: episode.as_ref(),
        gate: &gate,
        by_gate: &HashSet::new(),
        at_once: gate::at_once(config),
        random: false,
        // Always open every archive volume via BODY rather than partial opening.
        few: false,
        other: &AtomicBool::new(false),
    };
    let (target, volumes, mut ready) = search.settle(app, who, targets).await?;
    let settle_ms = ms(since);
    let mut seen = HashSet::new();
    let mut pieces: Vec<&str> = Vec::new();
    let mut parts = Vec::with_capacity(target.files.len());
    for file in &target.files {
        let from = pieces.len();
        let ids = file.segments.iter().map(|s| s.id.as_str());
        pieces.extend(ids.filter(|id| seen.insert(*id)));
        parts.push(from..pieces.len());
    }
    if pieces.is_empty() {
        return Err(bad("bad_nzb", "the NZB lists no article of the video"));
    }
    // A post with a file for each episode: `target` is the asked one's alone.
    let episodes = match asked.episodes {
        Some(count) if !target.of_pack => count.get(),
        _ => 1,
    };
    let by_gate = gate::aim(&parts, config.settings.gate_threshold, episodes);
    let by_gate: HashSet<&str> = by_gate.into_iter().map(|at| pieces[at]).collect();
    let search = Search {
        random: target.random,
        by_gate: &by_gate,
        ..search
    };
    let hash = Sha256::digest(format!("{}\n{}", asked.key, pieces[0]));
    let mut file_id = [0; 16];
    file_id.copy_from_slice(&hash[..16]);
    let file_id = format!("{:032x}", u128::from_be_bytes(file_id));
    let mut timings = Timings {
        parse_ms,
        ..Timings::default()
    };

    let since = Instant::now();
    app.live.update(&file_id, |row| row.total = pieces.len());
    let _row = Row(app, &file_id);
    let gated = async {
        let mut yes = 0;
        let said = gate
            .check(&pieces, &parts, episodes, |count| {
                yes = count;
                app.live.update(&file_id, |row| row.checked = count);
            })
            .await;
        let (ended, reason) = match said.as_ref().map_err(|why| why.reason) {
            Ok(()) => ("open", None),
            Err("missing_articles") => ("bad", Some("missing_430")),
            Err("slow") => ("slow", Some("slow_copy")),
            Err(_) => ("incomplete", Some("provider_error")),
        };
        step(
            "gate",
            &asked,
            ms(since),
            said.is_ok(),
            json!({"yes": yes, "ended": ended, "reason": reason}),
        );
        said.map(|()| ms(since))
    };
    // Only multi-part archives download many volume headers in `located` (`ready` is `None` and more than one volume);
    // single-file films only read the start and keep full Gate concurrency from poll 0.
    let reading = (ready.is_none() && volumes.len() > 1).then(|| gate.reading());
    let located = async {
        let _reading = reading;
        let found = match ready.take() {
            Some(found) => found,
            None => search.locate(&volumes).await?,
        };
        let head = found.start(&volumes).await;
        let (found, head) = if is_mislaid(&volumes) {
            let found = search.look_at_all(&volumes).await?;
            let head = found.start(&volumes).await?;
            (found, head)
        } else {
            (found, head?)
        };
        Ok((found, head, settle_ms + ms(since)))
    };
    let both = Box::pin(gate.in_its_time(async { tokio::try_join!(gated, located) }));
    let both = both.await.map_err(|e| scoped(e, target.of_pack));
    let (gate_ms, (mut found, mut head, mut archive_ms)) = both?;
    timings.gate_ms = gate_ms;

    // Not beside the gate: its questions could use up the time there is for a length that is further on.
    let since = Instant::now();
    let length = async {
        match duration::read(&head, 0, found.size) {
            Said::From(at) => {
                let more = found.read(&volumes, at, HEAD).await.ok()?;
                Some(duration::read(&more, at, found.size))
            }
            said => Some(said),
        }
    };
    let mut length = tokio::time::timeout(MOST_FOR_LENGTH, length).await;
    timings.duration_ms = ms(since);
    if is_mislaid(&volumes) {
        // Seen only now, by the part that holds the length: that is then left unknown.
        length = Ok(None);
        let since = Instant::now();
        let again = async {
            let found = search.look_at_all(&volumes).await?;
            let head = found.start(&volumes).await?;
            Ok((found, head))
        };
        (found, head) = again.await.map_err(|e| scoped(e, target.of_pack))?;
        archive_ms += ms(since);
    }
    timings.archive_ms = archive_ms;
    if volumes.len() > 1 {
        let opened = volumes.iter().filter(|v| v.layout.get().is_some()).count();
        let said = json!({"opened": opened, "worked_out": volumes.len() - opened});
        step("archive", &asked, archive_ms, true, said);
    }

    let worked_out = found.worked_out(&volumes);
    let meta = found
        .meta(&volumes)
        .ok_or_else(|| unsupported("its archive's sizes do not add up"))?;
    timings.total_ms = ms(started);
    let base = found.name.rsplit(['/', '\\']).next().unwrap_or(&found.name);
    let name: String = base.chars().filter(|c| !c.is_control()).collect();
    let mime = names::mime(&name, &head).to_owned();
    let prepared = Prepared {
        file_id: file_id.clone(),
        key: asked.key.clone(),
        name,
        size: found.size,
        mime,
        duration_sec: match length {
            Ok(Some(Said::Seconds(s))) => Some(s),
            _ => None,
        },
        archive_kind: found.kind,
        library_hit: false,
        timings,
    };
    let (catalog, file) = (
        Arc::clone(&app.catalog),
        CatalogFile {
            prepared: prepared.clone(),
            meta,
            worked_out,
        },
    );
    let there = gate
        .there
        .into_inner()
        .unwrap_or_else(PoisonError::into_inner);
    app.checks
        .found_by_gate(&file, &there, by_gate.len(), &asked.release);
    if let Err(why) = blocking(move || catalog.keep(file)).await? {
        tracing::warn!(
            "a prepared file is not on disk, a restart forgets it: {}",
            why.kind()
        );
    }
    Ok(prepared)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_step_lines_time_is_iso() {
        let at = |s: u64| iso(UNIX_EPOCH + Duration::from_millis(s));
        assert_eq!(at(0), "1970-01-01T00:00:00.000Z");
        assert_eq!(at(1_709_210_096_789), "2024-02-29T12:34:56.789Z");
    }

    #[test]
    fn a_reader_step_that_panics_refuses_the_source() {
        assert_eq!(caught(|| 7).ok(), Some(7));
        let refused = caught(|| -> u8 { panic!("a reader's own fault") }).expect_err("refused");
        assert_eq!(
            (refused.status, refused.reason, refused.is_bad_source),
            (
                StatusCode::UNPROCESSABLE_ENTITY,
                "unsupported_archive",
                true
            )
        );
    }

    #[test]
    fn secrets_in_braces_and_queries_are_hidden() {
        assert_eq!(
            without_secrets("Film.2024.{{first}}.and.%7b%7bsecond%7d%7d.mkv"),
            "Film.2024.{{***}}.and.{{***}}.mkv"
        );
        assert_eq!(
            without_secrets("https://idx.test/nzb?id=9&APIKEY=k1&PASSWORD=p2#top"),
            "https://idx.test/nzb?id=9&APIKEY=***&PASSWORD=***#top"
        );
        assert_eq!(without_secrets("Plain.Film.2024"), "Plain.Film.2024");
    }

    #[tokio::test]
    async fn choose_runs_off_the_shared_async_threads() {
        let folder = tempfile::tempdir().expect("tempdir");
        let dirs = crate::state::Dirs {
            data: folder.path().join("data"),
            cache: folder.path().join("cache"),
        };
        let app = AppState::with(dirs, None, Arc::new(crate::repair_hook::NoopRepair));
        let cfg: Config = serde_json::from_value(json!({
            "providers": [{
                "id": "one",
                "host": "127.0.0.1",
                "port": 119,
                "tls": false,
                "username": "",
                "password": "",
                "connections": 1,
                "priority": 0
            }]
        }))
        .expect("config");
        app.set_config(cfg);
        let nzb = "<nzb><file subject='\"Film.iso\"'><segments><segment bytes='100' number='1'>a@x</segment></segments></file></nzb>";
        let body = json!({
            "jobId": "job-1",
            "key": "key-1",
            "lane": "blocking",
            "release": {"title": "Film.2024"},
            "nzb": base64::engine::general_purpose::STANDARD.encode(nzb),
        })
        .to_string();
        let req = axum::http::Request::builder()
            .method("POST")
            .uri("/v1/prepare")
            .body(axum::body::Body::from(body))
            .expect("request");
        *LAST_CHOOSE_THREAD
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner) = None;
        let runtime_thread = std::thread::current().id();
        let result = post_prepare(State(app), req).await;
        let why = result.expect_err("disc image is refused in choose");
        assert_eq!(why.reason, "unsupported_archive");
        let ran_on = *LAST_CHOOSE_THREAD
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner);
        assert!(ran_on.is_some(), "choose must have run");
        assert_ne!(
            ran_on,
            Some(runtime_thread),
            "choose must run off the async runtime thread"
        );
    }
}
