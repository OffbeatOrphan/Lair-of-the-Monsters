//! The prepared files, kept across restarts: one file each in the `-data` folder, `<fileId>.film`. Its head (what
//! `/v1/prepared` answers) is read at the start, the rest when it is asked for. One that cannot be read is dropped: the
//! Source is prepared again.

use std::collections::{HashMap, VecDeque};
use std::fs::{self, File};
use std::io::{self, Read, Write};
use std::os::unix::fs::OpenOptionsExt;
use std::path::PathBuf;
use std::sync::{Arc, Mutex, MutexGuard, PoisonError};

use axum::Json;
use axum::extract::{Query, State};
use axum::http::StatusCode;
use axum::response::{IntoResponse, Response};
use infinidysk_core::blob;
use serde::Deserialize;

use crate::state::{AppState, Dirs};
use crate::types::{ApiError, CatalogFile, Prepared};

const MARK: &[u8; 4] = b"KJF1";
const END: &str = "film";
/// Mark, checksum of all after it, length of the head.
const FIXED: usize = 12;
const MAX_HEAD: usize = 1 << 20;
/// The files whose segments stay in memory: a big film's take some MB.
const HELD: usize = 16;

/// What the streamer asks of the catalog. A test gives it a stand-in (`AppState::with`).
pub trait FileLookup: Send + Sync {
    fn file(&self, file_id: &str) -> Option<Arc<CatalogFile>>;
    /// Forgets every prepared file (`/v1/cache/clear`, scope `all`).
    fn clear(&self);
}

#[derive(Default)]
struct Known {
    /// The `fileId` of each key.
    ids: HashMap<String, String>,
    keys: HashMap<String, String>,
    held: VecDeque<Arc<CatalogFile>>,
}

impl Known {
    fn add(&mut self, id: &str, key: &str) -> Option<String> {
        self.keys.insert(id.to_owned(), key.to_owned());
        let old = self.ids.insert(key.to_owned(), id.to_owned());
        old.filter(|old| old != id)
    }

    fn forget(&mut self, id: &str) {
        self.held.retain(|f| f.prepared.file_id != id);
        if let Some(key) = self.keys.remove(id)
            && self.ids.get(&key).is_some_and(|now| now == id)
        {
            self.ids.remove(&key);
        }
    }

    /// The file when it is in memory.
    fn find(&mut self, id: &str) -> Option<Arc<CatalogFile>> {
        let held = self.held.iter().find(|f| f.prepared.file_id == id).cloned();
        if let Some(file) = &held {
            self.hold(file);
        }
        held
    }

    fn hold(&mut self, file: &Arc<CatalogFile>) {
        self.held
            .retain(|f| f.prepared.file_id != file.prepared.file_id);
        self.held.push_front(Arc::clone(file));
        self.held.truncate(HELD);
    }
}

pub struct Catalog {
    dir: PathBuf,
    known: Mutex<Known>,
}

fn broken() -> io::Error {
    io::Error::from(io::ErrorKind::InvalidData)
}

fn read_head(path: &std::path::Path) -> io::Result<Prepared> {
    let mut file = File::open(path)?;
    let mut fixed = [0; FIXED];
    file.read_exact(&mut fixed)?;
    let len = u32::from_le_bytes([fixed[8], fixed[9], fixed[10], fixed[11]]) as usize;
    if &fixed[..4] != MARK || len > MAX_HEAD {
        return Err(broken());
    }
    let mut head = vec![0; len];
    file.read_exact(&mut head)?;
    Ok(serde_json::from_slice(&head)?)
}

fn read_whole(path: &std::path::Path) -> io::Result<CatalogFile> {
    let prepared = read_head(path)?;
    let all = fs::read(path)?;
    let sum = crc32fast::hash(all.get(8..).ok_or_else(broken)?).to_le_bytes();
    let head = u32::from_le_bytes([all[8], all[9], all[10], all[11]]) as usize;
    if all[4..8] != sum {
        return Err(broken());
    }
    let meta = blob::decode_meta(all.get(FIXED + head..).ok_or_else(broken)?);
    Ok(CatalogFile {
        prepared,
        meta: meta.map_err(|_| broken())?,
    })
}

impl Catalog {
    /// Reads the folder. A file half written when the program ended is deleted.
    #[must_use]
    pub fn new(dirs: &Dirs) -> Self {
        let mut known = Known::default();
        let mut found: Vec<_> = fs::read_dir(&dirs.data)
            .into_iter()
            .flatten()
            .flatten()
            .filter_map(|e| Some((e.metadata().ok()?.modified().ok()?, e.path())))
            .collect();
        found.sort(); // of two with one key the newer stays
        for (_, path) in found {
            let ext = path.extension().and_then(|e| e.to_str());
            let stem = path.file_stem().and_then(|s| s.to_str());
            let gone = match (ext, stem) {
                (Some("tmp"), Some(stem)) if stem.rsplit('.').next() == Some(END) => {
                    Some(path.clone())
                }
                (Some(END), Some(id)) => match read_head(&path) {
                    Ok(p) if p.file_id == id => {
                        let old = known.add(id, &p.key);
                        old.map(|old| {
                            known.forget(&old);
                            dirs.data.join(format!("{old}.{END}"))
                        })
                    }
                    _ => Some(path.clone()),
                },
                _ => None,
            };
            if let Some(gone) = gone {
                let _ = fs::remove_file(gone);
            }
        }
        Self {
            dir: dirs.data.clone(),
            known: Mutex::new(known),
        }
    }

    fn known(&self) -> MutexGuard<'_, Known> {
        self.known.lock().unwrap_or_else(PoisonError::into_inner)
    }

    fn path(&self, id: &str) -> PathBuf {
        self.dir.join(format!("{id}.{END}"))
    }

    /// The file prepared under `key`, as a library hit. Its whole entry is read, so what it names can be streamed.
    pub fn prepared(&self, key: &str) -> Option<Prepared> {
        let id = self.known().ids.get(key).cloned()?;
        Some(Prepared {
            library_hit: true,
            ..self.file(&id)?.prepared.clone()
        })
    }

    /// Keeps a prepared file, in the place of the one its key had. Not on disk (`Err`), it is known until the next restart.
    pub fn keep(&self, file: CatalogFile) -> io::Result<()> {
        let id = file.prepared.file_id.clone();
        let file = Arc::new(file);
        let written = self.write(&id, &file);
        let old = {
            let mut known = self.known();
            known.hold(&file);
            let old = known.add(&id, &file.prepared.key);
            if let Some(old) = &old {
                known.forget(old);
            }
            old
        };
        if let Some(old) = old {
            let _ = fs::remove_file(self.path(&old));
        }
        written
    }

    fn write(&self, id: &str, file: &CatalogFile) -> io::Result<()> {
        let head = serde_json::to_vec(&file.prepared)?;
        let meta = blob::encode_meta(&file.meta).map_err(|_| broken())?;
        let len = u32::try_from(head.len())
            .map_err(|_| broken())?
            .to_le_bytes();
        let body = [&len[..], &head, &meta].concat();
        fs::create_dir_all(&self.dir)?;
        let tmp = self
            .dir
            .join(format!("{id}.{}.film.tmp", uuid::Uuid::new_v4()));
        let done = (|| {
            // It can hold an archive's key: for this user alone.
            let mut out = fs::OpenOptions::new()
                .write(true)
                .create_new(true)
                .mode(0o600)
                .open(&tmp)?;
            out.write_all(MARK)?;
            out.write_all(&crc32fast::hash(&body).to_le_bytes())?;
            out.write_all(&body)?;
            out.sync_all()?;
            fs::rename(&tmp, self.path(id))
        })();
        if done.is_err() {
            let _ = fs::remove_file(&tmp);
        }
        done
    }
}

impl FileLookup for Catalog {
    fn file(&self, file_id: &str) -> Option<Arc<CatalogFile>> {
        if !self.known().keys.contains_key(file_id) {
            return None; // never a path a caller made up
        }
        if let Some(held) = self.known().find(file_id) {
            return Some(held);
        }
        match read_whole(&self.path(file_id)) {
            Ok(file) => {
                let file = Arc::new(file);
                self.known().hold(&file);
                Some(file)
            }
            Err(why) => {
                self.known().forget(file_id);
                if why.kind() != io::ErrorKind::NotFound {
                    tracing::warn!(
                        "a prepared file could not be read and is dropped: {}",
                        why.kind()
                    );
                    let _ = fs::remove_file(self.path(file_id));
                }
                None
            }
        }
    }

    fn clear(&self) {
        let known = std::mem::take(&mut *self.known());
        for id in known.keys.keys() {
            let _ = fs::remove_file(self.path(id));
        }
    }
}

#[derive(Deserialize)]
pub struct PreparedQuery {
    pub key: String,
}

/// `GET /v1/prepared?key=`
pub async fn get_prepared(State(app): State<AppState>, query: Query<PreparedQuery>) -> Response {
    let catalog = Arc::clone(&app.catalog);
    let found = tokio::task::spawn_blocking(move || catalog.prepared(&query.key)).await;
    found.ok().flatten().map_or_else(
        || ApiError::new(StatusCode::NOT_FOUND, "not_prepared", "not prepared").into_response(),
        |prepared| Json(prepared).into_response(),
    )
}
