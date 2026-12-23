//! What every handler shares. One of each for the whole program: nothing here belongs to one Biome or one provider.

use std::ops::Deref;
use std::path::PathBuf;
use std::sync::{Arc, PoisonError, RwLock};

use tokio_util::sync::CancellationToken;

use crate::catalog::{Catalog, FileLookup};
use crate::live::Live;
use crate::notices::Notices;
use crate::prepare::Prepares;
use crate::repair_hook::{NoopRepair, RepairLookup};
use crate::stream::Streams;
use crate::types::Config;
use crate::usenet::Usenet;

/// Where the program keeps its files.
#[derive(Clone, Debug)]
pub struct Dirs {
    /// The catalog: outlives a restart.
    pub data: PathBuf,
    /// The disk cache: may be deleted at any time.
    pub cache: PathBuf,
}

pub struct Shared {
    pub dirs: Dirs,
    pub usenet: Usenet,
    pub repairs: Arc<dyn RepairLookup>,
    pub catalog: Arc<Catalog>,
    /// The catalog, as the streamer reads it.
    pub files: Arc<dyn FileLookup>,
    pub prepares: Prepares,
    pub streams: Streams,
    pub notices: Notices,
    pub live: Live,
    /// Cancelled when the program stops: every open answer ends.
    pub stop: CancellationToken,
    config: RwLock<Arc<Config>>,
    pub(crate) configuring: tokio::sync::Mutex<()>,
}

#[derive(Clone)]
pub struct AppState(Arc<Shared>);

impl Deref for AppState {
    type Target = Shared;
    fn deref(&self) -> &Shared {
        &self.0
    }
}

impl AppState {
    #[must_use]
    pub fn new(dirs: Dirs) -> Self {
        Self::with(dirs, None, Arc::new(NoopRepair))
    }

    /// `files`: a stand-in for the catalog, for a test of the streamer.
    #[must_use]
    pub fn with(
        dirs: Dirs,
        files: Option<Arc<dyn FileLookup>>,
        repairs: Arc<dyn RepairLookup>,
    ) -> Self {
        let catalog = Arc::new(Catalog::new(&dirs));
        Self(Arc::new(Shared {
            usenet: Usenet::new(Arc::clone(&repairs)),
            repairs,
            files: files.unwrap_or_else(|| Arc::<Catalog>::clone(&catalog)),
            catalog,
            prepares: Prepares::new(&dirs),
            streams: Streams::new(&dirs),
            notices: Notices::default(),
            live: Live::default(),
            stop: CancellationToken::new(),
            config: RwLock::default(),
            configuring: tokio::sync::Mutex::default(),
            dirs,
        }))
    }

    /// The config taken last; without a provider until there was one.
    #[must_use]
    pub fn config(&self) -> Arc<Config> {
        Arc::clone(&self.config.read().unwrap_or_else(PoisonError::into_inner))
    }

    pub(crate) fn set_config(&self, config: Config) {
        *self.config.write().unwrap_or_else(PoisonError::into_inner) = Arc::new(config);
    }
}
