//! The catalog over restarts: each `Catalog::new` on one folder is one.

use std::fs;
use std::path::Path;

use infinidysk_core::{FileMeta, NzbFile, Segment, Segments};
use reactor::catalog::{Catalog, FileLookup};
use reactor::state::Dirs;
use reactor::types::{ArchiveKind, CatalogFile, Prepared, Timings};

fn open(dir: &Path) -> Catalog {
    Catalog::new(&Dirs {
        data: dir.to_owned(),
        cache: dir.join("cache"),
    })
}

fn film(id: &str, key: &str) -> CatalogFile {
    let items = vec![Segment {
        id: "a@b".into(),
        size: 5,
        fallbacks: Vec::new(),
    }];
    let segments = Segments {
        items,
        sizes_trusted: true,
        ..Segments::default()
    };
    CatalogFile {
        prepared: Prepared {
            file_id: id.into(),
            key: key.into(),
            name: "a.mkv".into(),
            size: 5,
            mime: "video/x-matroska".into(),
            duration_sec: Some(1.5),
            archive_kind: ArchiveKind::None,
            library_hit: false,
            timings: Timings::default(),
        },
        meta: FileMeta::Nzb(NzbFile {
            segments,
            proof: None,
        }),
    }
}

fn names(dir: &Path) -> Vec<String> {
    let read = fs::read_dir(dir).expect("the folder").flatten();
    let mut all: Vec<_> = read
        .map(|e| e.file_name().to_string_lossy().into_owned())
        .collect();
    all.sort();
    all
}

#[test]
fn a_prepared_file_is_a_library_hit_after_a_restart() {
    let dir = tempfile::tempdir().expect("a folder");
    let first = open(dir.path());
    first.keep(film("one", "k")).expect("written");
    let again = open(dir.path());
    assert!(
        again
            .prepared("k")
            .is_some_and(|p| p.library_hit && p.file_id == "one")
    );
    assert_eq!(
        again.file("one").map(|f| f.meta.clone()),
        Some(film("one", "k").meta)
    );
    assert!(again.file("../one").is_none() && again.prepared("other").is_none());

    again.keep(film("two", "k")).expect("written");
    assert_eq!(names(dir.path()), ["two.film"], "a key has one file");
    again.clear();
    assert!(names(dir.path()).is_empty() && again.prepared("k").is_none());
}

#[test]
fn a_broken_file_is_dropped_and_the_others_stay() {
    let dir = tempfile::tempdir().expect("a folder");
    let first = open(dir.path());
    for id in ["good", "tail", "head"] {
        first.keep(film(id, id)).expect("written");
    }
    for (name, cut) in [("tail.film", 3), ("head.film", usize::MAX)] {
        let path = dir.path().join(name);
        let all = fs::read(&path).expect("the file");
        fs::write(&path, &all[..all.len().saturating_sub(cut).max(6)]).expect("cut");
    }
    fs::write(dir.path().join("x.y.film.tmp"), "half").expect("written");
    let again = open(dir.path());
    assert!(again.prepared("good").is_some());
    assert!(again.prepared("tail").is_none() && again.prepared("head").is_none());
    assert_eq!(names(dir.path()), ["good.film"]);
}
