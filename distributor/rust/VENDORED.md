# Vendored source

Other people's code, MIT, copied at a fixed commit. Each folder keeps its `LICENSE`.

| Folder | From | Commit |
|---|---|---|
| `vendor/simd-yenc/` | github.com/infinidysk/simd-yenc v0.2.0 | `a6dfceebe189a8980ffb4769546b981b09854870` |
| `crates/core/`, `crates/archive/`, `crates/nntp/`, `crates/stream/`, `providers/` | github.com/infinidysk/infinidysk v2.3.0 | `5d8f8f339d1a8ca3b5ca3a3df049cb6e9f5dfe8a` |

`providers/` is the list of known providers that `crates/nntp/build.rs` reads.

What differs from upstream, all of it:

- `crates/nntp/Cargo.toml` and `crates/stream/Cargo.toml`: the `infinidysk-testkit` dev-dependency is gone and `[lib] test = false`
  is added. The crates' own tests need that test crate, which is not vendored; their `tests/` folders are left out with it.
- `vendor/simd-yenc/`: its `Cargo.lock`, `fuzz/`, `CHANGELOG.md` and `rust-toolchain.toml` are left out.
- The workspace's own `Cargo.toml` is ours. Its `Cargo.lock` began as upstream's, so shared packages have the versions upstream tests.

Never edit a `.rs` file here: change it upstream, or wrap it in `crates/reactor/`. Not vendored on purpose: `allocator`, `db`, `vfs`,
`webdav`, `mount`, `arr`, `queue`, `health` (no database, no FUSE, no glibc calls: the image is Alpine).
