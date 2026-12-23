//! `GET /v1/health` and `GET /v1/live`: what the program is doing now, under the older program's names.

use std::collections::BTreeMap;
use std::sync::{Mutex, MutexGuard, PoisonError};

use axum::Json;
use axum::extract::State;
use infinidysk_nntp::ProviderStats;
use serde::Serialize;
use serde_json::{Value, json};

use crate::login_test::hide;
use crate::state::AppState;

/// One file's pieces, summed up. `buckets`: one sign for each part of it, `0` unchecked, `1` checked by the gate,
/// `2` checked ahead, `3` read, `4` missing.
#[derive(Clone, Debug, Default, Serialize)]
pub struct LiveCopy {
    pub id: String,
    pub backend: String,
    pub playing: bool,
    pub total: usize,
    pub checked: usize,
    pub ahead: usize,
    pub read: usize,
    pub missing: usize,
    pub play_bucket: usize,
    pub ahead_bucket: usize,
    pub buckets: String,
}

/// The files being prepared or played: whoever works on one keeps its row true and takes it out.
#[derive(Default)]
pub struct Live(Mutex<BTreeMap<String, LiveCopy>>);

impl Live {
    fn rows(&self) -> MutexGuard<'_, BTreeMap<String, LiveCopy>> {
        self.0.lock().unwrap_or_else(PoisonError::into_inner)
    }

    /// Changes the file's row, made when it has none.
    pub fn update(&self, file_id: &str, change: impl FnOnce(&mut LiveCopy)) {
        change(
            self.rows()
                .entry(file_id.to_owned())
                .or_insert_with(|| LiveCopy {
                    id: file_id.to_owned(),
                    backend: "kaiju".to_owned(),
                    ..LiveCopy::default()
                }),
        );
    }

    pub fn remove(&self, file_id: &str) {
        self.rows().remove(file_id);
    }
}

pub async fn get_health(State(app): State<AppState>) -> Json<Value> {
    let stats = app.usenet.client().stats();
    let config = app.config();
    let error = |s: &ProviderStats| {
        let said = s.connect_error.as_ref()?.to_string();
        Some(
            config
                .providers
                .iter()
                .fold(said, |said, p| hide(said, &p.login)),
        )
    };
    let providers: Vec<_> = stats
        .iter()
        .map(|s| {
            json!({"id": s.key, "plan": s.max_connections, "open": s.live, "busy": s.active, "priority": s.priority,
                   "login_error": error(s).unwrap_or_default()})
        })
        .collect();
    let mut pool = json!({"plan": sum(&stats, |s| s.max_connections), "open": sum(&stats, |s| s.live),
                          "busy": sum(&stats, |s| s.active)});
    if let Some(said) = stats.iter().find_map(error) {
        pool["login_error"] = said.into();
    }
    let rows = app.live.rows();
    Json(
        json!({"configured": !config.providers.is_empty(), "pool": pool, "providers": providers,
                "playing": rows.values().any(|c| c.playing), "copies": rows.len()}),
    )
}

pub async fn get_live(State(app): State<AppState>) -> Json<Value> {
    let stats = app.usenet.client().stats();
    let busy = sum(&stats, |s| s.active);
    let copies: Vec<_> = app.live.rows().values().cloned().collect();
    // The shared pool does not know which file a connection works for, so all of them are `other`.
    Json(
        json!({"plan": sum(&stats, |s| s.max_connections), "open": sum(&stats, |s| s.live), "busy": busy,
                "by_copy": {}, "other": busy, "copies": copies}),
    )
}

fn sum(stats: &[ProviderStats], of: impl Fn(&ProviderStats) -> usize) -> usize {
    stats.iter().map(of).sum()
}
