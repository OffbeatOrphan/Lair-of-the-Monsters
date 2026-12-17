#!/usr/bin/env python3
"""Write a complete made-up check to <folder>/live.jsonl for testing the live page.

Usage:
    python3 -I tools/brain/livepage/fake_check.py <folder> [--speed N] [--seed N]
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import random
import sys
import time
from typing import Any


def _iso_utc_ms(ts: float | None = None) -> str:
    dt = datetime.fromtimestamp(ts if ts is not None else time.time(), tz=timezone.utc)
    ms = dt.microsecond // 1000
    return dt.strftime("%Y-%m-%dT%H:%M:%S") + f".{ms:03d}Z"


def build_script(seed: int = 1) -> list[tuple[float, dict[str, Any]]]:
    """Build the ordered (delay_seconds, event_payload) list for a full made-up check.

    Matches #1009: 12 base titles + 3 viewer extras + 4 scene videos (19 planned),
    varied browse pause durations (0, 1000, 3000, 5000 ms), head_start=True,
    3-seek watch, and Scene 1's 10-minute Stress & Lag stage and summary line.
    All names, titles, releases, and indexers are invented. Every event type,
    stage, show role, show step, copy step (including a drop at each step),
    show ending, concurrent two-video overlap, Distributor stop/back cycle,
    feature result (including never came up), very long names, and a title
    containing </script> are covered.
    """
    rng = random.Random(seed)
    jitter = lambda base, spread=40: max(10, base + rng.randint(-spread, spread))

    alt_titles = [
        ("Harbor of Glass </script> (2024)", "Harbor.of.Glass.2024"),
        ("Signal at Dusk </script> (2025)", "Signal.at.Dusk.2025"),
        ("Paper Lanterns </script> (2023)", "Paper.Lanterns.2023"),
    ]
    t1_title, t1_slug = alt_titles[seed % len(alt_titles)]

    long_indexer = "NorthwindArchiveUltraLongCatalogServiceIndexerForWideColumnVerification"
    idx_a = "PineconeIndex"
    idx_b = "CopperIndex"
    idx_c = "KestrelIndex"

    long_release = (
        f"{t1_slug}.REMASTERED.EXTENDED.COLLECTORS.EDITION.2160p.UHD.BluRay."
        "REMUX.HDR10Plus.DV.TrueHD.7.1.Atmos.H265-"
        "UNUSUALLYVERYLONGRELEASEGROUPIDENTIFIERWITHNOHYPHENS2024"
    )
    long_film_title = (
        "The Extraordinarily Detailed Chronicle of the Lantern Keepers of the "
        "Northern Archipelago and Their Midnight Weather Stations (Festival Cut)"
    )

    plan_connections = 100
    send_threshold = 300
    gate_threshold = 750

    events: list[tuple[float, dict[str, Any]]] = []

    def add(delay: float, etype: str, **fields: Any) -> None:
        payload: dict[str, Any] = {"type": etype}
        payload.update(fields)
        events.append((delay, payload))

    def add_clean_show(
        show_id: str,
        title: str,
        kind: str,
        role: str,
        pause_ms: int,
        release: str,
        indexer: str,
        sources: int,
        conns: int,
    ) -> None:
        list_ms = jitter(310)
        start_ms = jitter(2050, 120)
        add(0.08, "show", show=show_id, title=title, kind=kind, role=role)
        add(0.08, "show_step", show=show_id, step="list", ms=list_ms, sources=sources)
        add(0.08, "show_step", show=show_id, step="pause", ms=pause_ms)
        add(0.08, "show_step", show=show_id, step="press", ms=35)
        add(0.08, "connections", total=conns, open=conns)
        cid = f"c-{show_id}-1"
        add(0.08, "copy", show=show_id, copy=cid, rank=1, name=release, indexer=indexer, step="nzb", state="ok", ms=jitter(200), why=None, yes=None)
        add(0.08, "copy", show=show_id, copy=cid, rank=1, name=release, indexer=indexer, step="health", state="ok", ms=jitter(42, 10), why=None, yes=None)
        add(0.08, "copy", show=show_id, copy=cid, rank=1, name=release, indexer=indexer, step="gate_send", state="ok", ms=jitter(430), why=None, yes=send_threshold)
        add(0.08, "copy", show=show_id, copy=cid, rank=1, name=release, indexer=indexer, step="altmount", state="ok", ms=jitter(740), why=None, yes=None)
        add(0.08, "copy", show=show_id, copy=cid, rank=1, name=release, indexer=indexer, step="gate_open", state="ok", ms=jitter(920), why=None, yes=gate_threshold)
        add(0.08, "copy", show=show_id, copy=cid, rank=1, name=release, indexer=indexer, step="playing", state="ok", ms=jitter(1150), why=None, yes=None)
        add(0.08, "show_step", show=show_id, step="video", ms=start_ms)
        add(0.08, "show_step", show=show_id, step="watch", ms=18000)
        add(0.08, "show_step", show=show_id, step="done", ms=start_ms + 18000)
        add(
            0.08,
            "show_end",
            show=show_id,
            result="right video",
            why=None,
            list_ms=list_ms,
            start_ms=start_ms,
            watched_s=18,
            freezes=0,
        )

    # 1. Check metadata (12 base titles + 3 viewer extras + 4 scene videos = 19 planned)
    add(
        0.0,
        "check",
        kind="full check",
        version=f"0.5.{seed % 9}-demo",
        planned=19,
        plan_connections=plan_connections,
        send_threshold=send_threshold,
        gate_threshold=gate_threshold,
        head_start=True,
        distributor_settings=[
            {"key": "kaiju_share_pct", "label": "Kaiju connection share (%)", "value": 60, "default": 60},
            {"key": "altmount_share_pct", "label": "AltMount connection share (%)", "value": 40, "default": 40},
            {"key": "piece_inflight", "label": "Body requests per connection", "value": 4, "default": 4},
            {"key": "stat_inflight", "label": "Stat requests per connection", "value": 10, "default": 10},
            {"key": "send_threshold", "label": "Send threshold (pieces)", "value": send_threshold, "default": 300},
            {"key": "gate_threshold", "label": "Gate threshold (pieces)", "value": gate_threshold, "default": 750},
            {"key": "slow_copy_sec", "label": "Slow copy timeout (seconds)", "value": 4.5, "default": 4.5},
            {"key": "gate_wait_sec", "label": "Gate wait timeout (seconds)", "value": 2, "default": 2},
            {"key": "retry_late_sec", "label": "Late check retry (seconds)", "value": 0.5, "default": 0.5},
            {"key": "silent_provider_sec", "label": "Silent provider timeout (seconds)", "value": 2, "default": 2},
            {"key": "quiet_zone_ms", "label": "Quiet zone (ms)", "value": 120, "default": 120},
            {"key": "check_ahead", "label": "Check ahead while playing", "value": True, "default": True},
            {"key": "big_hole_pieces", "label": "Big hole threshold (pieces)", "value": 5, "default": 5},
        ],
        features=[
            {
                "id": "head_start",
                "name": "Head start",
                "what": "Checks copies in the background as soon as a title's list opens",
            },
            {
                "id": "pulse_hunt",
                "name": "Pulse Hunt",
                "what": "Works down the list and plays the first copy that opens the gate",
            },
            {
                "id": "two_at_once",
                "name": "Two showings at once",
                "what": "Shares connections cleanly when two videos run together",
            },
            {
                "id": "distributor_recovery",
                "name": "Distributor restart",
                "what": "Recovers and plays cleanly after the Distributor stops and comes back",
            },
            {
                "id": "old_list_reuse",
                "name": "Old list showing",
                "what": "Starts a video from a stream list opened earlier in the check",
            },
            {
                "id": "scrambled_rar",
                "name": "Scrambled archive",
                "what": "Unscrambles and plays a scrambled archive copy when one turns up",
            },
        ],
    )

    # 2. Stage: reset
    add(0.1, "stage", name="reset", say="Resetting the check run and confirming the Distributor is up")
    add(0.1, "distributor", state="running", ms=jitter(140, 20))
    add(0.1, "connections", total=0, open=0)
    add(0.1, "viewer", say="Opened the catalog home screen")

    # 3. Stage: titles (12 base titles + 3 viewer extras = 15 shows)
    add(0.1, "stage", name="titles", say="Checking 12 everyday titles and 3 viewer extras with varied browse pauses and 3-seek watches")

    # --- Show 1 (base 1): contains </script>, very long release & indexer, drops at nzb/health/gate_send/altmount/gate_open, then winner ---
    add(0.1, "show", show="show-1", title=t1_title, kind="film", role="title")
    add(0.1, "show_step", show="show-1", step="list", ms=jitter(410), sources=14)
    add(0.08, "connections", total=18, open=18)
    add(0.1, "show_step", show="show-1", step="pause", ms=3000)

    # Copy 1: dropped at nzb
    add(0.08, "copy", show="show-1", copy="c-1-1", rank=1, name=long_release, indexer=long_indexer, step="nzb", state="now", ms=None, why=None, yes=None)
    add(0.1, "copy", show="show-1", copy="c-1-1", rank=1, name=long_release, indexer=long_indexer, step="nzb", state="no", ms=jitter(30120, 50), why="Indexer did not return the NZB within 30 s", yes=None)

    # Copy 2: dropped at health
    c12 = f"{t1_slug}.2160p.WEB-DL.DDP5.1.Atmos.H265-Sable"
    add(0.08, "copy", show="show-1", copy="c-1-2", rank=2, name=c12, indexer=idx_a, step="nzb", state="ok", ms=jitter(320), why=None, yes=None)
    add(0.08, "copy", show="show-1", copy="c-1-2", rank=2, name=c12, indexer=idx_a, step="health", state="now", ms=None, why=None, yes=None)
    add(0.08, "copy", show="show-1", copy="c-1-2", rank=2, name=c12, indexer=idx_a, step="health", state="no", ms=jitter(90, 15), why="Hole in NZB: missing article 412 of 980", yes=None)

    # Copy 3: dropped at gate_send
    c13 = f"{t1_slug}.2160p.BluRay.REMUX.H265-Driftwood"
    add(0.08, "copy", show="show-1", copy="c-1-3", rank=3, name=c13, indexer=idx_b, step="nzb", state="ok", ms=jitter(290), why=None, yes=None)
    add(0.08, "copy", show="show-1", copy="c-1-3", rank=3, name=c13, indexer=idx_b, step="health", state="ok", ms=jitter(65, 10), why=None, yes=None)
    add(0.08, "connections", total=44, open=44)
    add(0.08, "copy", show="show-1", copy="c-1-3", rank=3, name=c13, indexer=idx_b, step="gate_send", state="now", ms=jitter(400), why=None, yes=118)
    add(0.08, "copy", show="show-1", copy="c-1-3", rank=3, name=c13, indexer=idx_b, step="gate_send", state="no", ms=jitter(920), why="Only 184 of 300 pieces found on provider", yes=184)

    # Copy 4: dropped at altmount (while gate_open overlaps)
    c14 = f"{t1_slug}.1080p.BluRay.REMUX.AVC-Harborline"
    add(0.08, "copy", show="show-1", copy="c-1-4", rank=4, name=c14, indexer=idx_c, step="nzb", state="ok", ms=jitter(260), why=None, yes=None)
    add(0.06, "copy", show="show-1", copy="c-1-4", rank=4, name=c14, indexer=idx_c, step="health", state="ok", ms=jitter(55, 10), why=None, yes=None)
    add(0.06, "copy", show="show-1", copy="c-1-4", rank=4, name=c14, indexer=idx_c, step="gate_send", state="now", ms=jitter(310), why=None, yes=170)
    add(0.06, "copy", show="show-1", copy="c-1-4", rank=4, name=c14, indexer=idx_c, step="gate_send", state="ok", ms=jitter(610), why=None, yes=send_threshold)
    add(0.06, "copy", show="show-1", copy="c-1-4", rank=4, name=c14, indexer=idx_c, step="altmount", state="now", ms=None, why=None, yes=None)
    add(0.06, "copy", show="show-1", copy="c-1-4", rank=4, name=c14, indexer=idx_c, step="gate_open", state="now", ms=jitter(890), why=None, yes=435)
    add(0.08, "copy", show="show-1", copy="c-1-4", rank=4, name=c14, indexer=idx_c, step="altmount", state="no", ms=jitter(1340), why="AltMount reported corrupt archive volume 03", yes=None)

    # Copy 5: dropped at gate_open (after altmount ok)
    c15 = f"{t1_slug}.1080p.WEB-DL.DDP5.1.H264-Loom"
    add(0.06, "copy", show="show-1", copy="c-1-5", rank=5, name=c15, indexer=idx_a, step="nzb", state="ok", ms=jitter(240), why=None, yes=None)
    add(0.06, "copy", show="show-1", copy="c-1-5", rank=5, name=c15, indexer=idx_a, step="health", state="ok", ms=jitter(50, 10), why=None, yes=None)
    add(0.06, "copy", show="show-1", copy="c-1-5", rank=5, name=c15, indexer=idx_a, step="gate_send", state="ok", ms=jitter(540), why=None, yes=send_threshold)
    add(0.06, "copy", show="show-1", copy="c-1-5", rank=5, name=c15, indexer=idx_a, step="altmount", state="now", ms=None, why=None, yes=None)
    add(0.06, "copy", show="show-1", copy="c-1-5", rank=5, name=c15, indexer=idx_a, step="gate_open", state="now", ms=jitter(900), why=None, yes=520)
    add(0.06, "copy", show="show-1", copy="c-1-5", rank=5, name=c15, indexer=idx_a, step="altmount", state="ok", ms=jitter(1080), why=None, yes=None)
    add(0.08, "copy", show="show-1", copy="c-1-5", rank=5, name=c15, indexer=idx_a, step="gate_open", state="no", ms=jitter(1490), why="Stopped at 618 of 750 pieces; missing tail articles", yes=618)

    # Copy 6: passes all 6 steps and plays with 3-seek watch
    add(0.06, "show_step", show="show-1", step="press", ms=35)
    c16 = f"{t1_slug}.1080p.BluRay.x264-Beacon"
    add(0.06, "connections", total=58, open=58)
    add(0.06, "copy", show="show-1", copy="c-1-6", rank=6, name=c16, indexer=idx_c, step="nzb", state="ok", ms=jitter(210), why=None, yes=None)
    add(0.06, "copy", show="show-1", copy="c-1-6", rank=6, name=c16, indexer=idx_c, step="health", state="ok", ms=jitter(45, 10), why=None, yes=None)
    add(0.06, "copy", show="show-1", copy="c-1-6", rank=6, name=c16, indexer=idx_c, step="gate_send", state="now", ms=jitter(260), why=None, yes=162)
    add(0.06, "copy", show="show-1", copy="c-1-6", rank=6, name=c16, indexer=idx_c, step="gate_send", state="ok", ms=jitter(510), why=None, yes=send_threshold)
    add(0.06, "copy", show="show-1", copy="c-1-6", rank=6, name=c16, indexer=idx_c, step="altmount", state="now", ms=None, why=None, yes=None)
    add(0.06, "copy", show="show-1", copy="c-1-6", rank=6, name=c16, indexer=idx_c, step="gate_open", state="now", ms=jitter(830), why=None, yes=540)
    add(0.06, "copy", show="show-1", copy="c-1-6", rank=6, name=c16, indexer=idx_c, step="altmount", state="ok", ms=jitter(960), why=None, yes=None)
    add(0.06, "copy", show="show-1", copy="c-1-6", rank=6, name=c16, indexer=idx_c, step="gate_open", state="ok", ms=jitter(1210), why=None, yes=gate_threshold)
    add(0.06, "copy", show="show-1", copy="c-1-6", rank=6, name=c16, indexer=idx_c, step="playing", state="now", ms=jitter(1320), why=None, yes=None)
    add(0.06, "copy", show="show-1", copy="c-1-6", rank=6, name=c16, indexer=idx_c, step="playing", state="ok", ms=jitter(1480), why=None, yes=None)
    add(0.06, "show_step", show="show-1", step="video", ms=jitter(3420))
    add(0.06, "connections", total=36, open=36)
    add(0.06, "viewer", say="Completed 3-seek watch on first title (early, middle, late)")
    add(0.06, "show_step", show="show-1", step="watch", ms=18000)
    add(0.06, "show_step", show="show-1", step="done", ms=21420)
    add(
        0.06,
        "show_end",
        show="show-1",
        result="right video",
        why=None,
        list_ms=jitter(410),
        start_ms=jitter(3420),
        watched_s=18,
        freezes=0,
    )
    add(0.06, "feature", id="head_start", result="worked", say="Head start began checking before Pulse Hunt was pressed", show="show-1")
    add(0.06, "feature", id="pulse_hunt", result="worked", say="Dropped 5 bad copies across all earlier steps and played copy 6", show="show-1")

    # --- Show 2 (base 2, pause 0 ms) ---
    add_clean_show(
        "show-2",
        "Glass Meridian (2024)",
        "film",
        "title",
        0,
        "Glass.Meridian.2024.1080p.BluRay.x264-Loom",
        idx_a,
        10,
        42,
    )

    # --- Show 3 (base 3, pause 1000 ms) ---
    add_clean_show(
        "show-3",
        "Cedar Valley — S02E03: Quiet Crossing",
        "episode",
        "title",
        1000,
        "Cedar.Valley.S02E03.1080p.WEB-DL.DDP5.1.H264-Osprey",
        idx_c,
        9,
        46,
    )

    # --- Show 4 (viewer extra 1: next episode, pause 1000 ms, copy 1 dropped at playing, copy 2 plays) ---
    add(0.06, "viewer", say="Picked the next episode of Cedar Valley")
    add(0.06, "show", show="show-4", title="Cedar Valley — S02E04: The Ferryman's Ledger", kind="episode", role="next episode")
    add(0.06, "show_step", show="show-4", step="list", ms=jitter(360), sources=8)
    add(0.06, "show_step", show="show-4", step="pause", ms=1000)
    add(0.06, "show_step", show="show-4", step="press", ms=40)

    c41_ep = "Cedar.Valley.S02E04.1080p.WEB-DL.DDP5.1.H264-Tidepool"
    add(0.05, "copy", show="show-4", copy="c-4-1", rank=1, name=c41_ep, indexer=idx_b, step="nzb", state="ok", ms=jitter(230), why=None, yes=None)
    add(0.05, "copy", show="show-4", copy="c-4-1", rank=1, name=c41_ep, indexer=idx_b, step="health", state="ok", ms=jitter(48, 10), why=None, yes=None)
    add(0.05, "copy", show="show-4", copy="c-4-1", rank=1, name=c41_ep, indexer=idx_b, step="gate_send", state="ok", ms=jitter(490), why=None, yes=send_threshold)
    add(0.05, "copy", show="show-4", copy="c-4-1", rank=1, name=c41_ep, indexer=idx_b, step="altmount", state="ok", ms=jitter(880), why=None, yes=None)
    add(0.05, "copy", show="show-4", copy="c-4-1", rank=1, name=c41_ep, indexer=idx_b, step="gate_open", state="ok", ms=jitter(1050), why=None, yes=gate_threshold)
    add(0.05, "copy", show="show-4", copy="c-4-1", rank=1, name=c41_ep, indexer=idx_b, step="playing", state="now", ms=jitter(1150), why=None, yes=None)
    add(0.06, "copy", show="show-4", copy="c-4-1", rank=1, name=c41_ep, indexer=idx_b, step="playing", state="no", ms=jitter(2410), why="Stream stalled before first video frame arrived", yes=None)

    c42_ep = "Cedar.Valley.S02E04.1080p.AMZN.WEB-DL.DDP5.1.H264-Osprey"
    add(0.05, "connections", total=52, open=52)
    add(0.05, "copy", show="show-4", copy="c-4-2", rank=2, name=c42_ep, indexer=idx_a, step="nzb", state="ok", ms=jitter(200), why=None, yes=None)
    add(0.05, "copy", show="show-4", copy="c-4-2", rank=2, name=c42_ep, indexer=idx_a, step="health", state="ok", ms=jitter(40, 10), why=None, yes=None)
    add(0.05, "copy", show="show-4", copy="c-4-2", rank=2, name=c42_ep, indexer=idx_a, step="gate_send", state="ok", ms=jitter(440), why=None, yes=send_threshold)
    add(0.05, "copy", show="show-4", copy="c-4-2", rank=2, name=c42_ep, indexer=idx_a, step="altmount", state="ok", ms=jitter(760), why=None, yes=None)
    add(0.05, "copy", show="show-4", copy="c-4-2", rank=2, name=c42_ep, indexer=idx_a, step="gate_open", state="ok", ms=jitter(930), why=None, yes=gate_threshold)
    add(0.05, "copy", show="show-4", copy="c-4-2", rank=2, name=c42_ep, indexer=idx_a, step="playing", state="ok", ms=jitter(1120), why=None, yes=None)
    add(0.05, "show_step", show="show-4", step="video", ms=jitter(3850))
    add(0.05, "show_step", show="show-4", step="watch", ms=18000)
    add(0.05, "show_step", show="show-4", step="done", ms=21850)
    add(0.05, "show_end", show="show-4", result="right video", why=None, list_ms=jitter(360), start_ms=jitter(3850), watched_s=18, freezes=0)

    # --- Show 5 (base 4, pause 5000 ms) ---
    add_clean_show(
        "show-5",
        "Copper Bell Harbor (2023)",
        "film",
        "title",
        5000,
        "Copper.Bell.Harbor.2023.2160p.WEB-DL.H265-Sable",
        idx_b,
        12,
        48,
    )

    # --- Show 6 (base 5, pause 3000 ms) ---
    add_clean_show(
        "show-6",
        "Winter Trestle (2022)",
        "film",
        "title",
        3000,
        "Winter.Trestle.2022.1080p.BluRay.x264-Beacon",
        idx_a,
        11,
        44,
    )

    # --- Show 7 (viewer extra 2: stopped early, very long title, pause 0 ms, nothing to show, skip step) ---
    add(0.06, "show", show="show-7", title=long_film_title, kind="film", role="stopped early")
    add(0.05, "show_step", show="show-7", step="list", ms=jitter(310), sources=2)
    add(0.05, "show_step", show="show-7", step="pause", ms=0)
    add(0.05, "show_step", show="show-7", step="press", ms=30)
    c71_skip = "Lantern.Keepers.Northern.Archipelago.1080p.WEB-DL-Gull"
    add(0.05, "copy", show="show-7", copy="c-7-1", rank=1, name=c71_skip, indexer=idx_c, step="nzb", state="no", ms=jitter(290), why="Indexer reported release gone (404)", yes=None)
    c72_skip = "Lantern.Keepers.Northern.Archipelago.720p.HDTV-Tern"
    add(0.05, "copy", show="show-7", copy="c-7-2", rank=2, name=c72_skip, indexer=idx_b, step="nzb", state="ok", ms=jitter(220), why=None, yes=None)
    add(0.05, "copy", show="show-7", copy="c-7-2", rank=2, name=c72_skip, indexer=idx_b, step="health", state="no", ms=jitter(50, 10), why="Missing RAR volume 07 in NZB", yes=None)
    add(0.05, "show_step", show="show-7", step="skip", ms=jitter(890))
    add(0.05, "show_step", show="show-7", step="done", ms=jitter(920))
    add(0.05, "show_end", show="show-7", result="nothing to show", why="No healthy copy left in the list", list_ms=jitter(310), start_ms=None, watched_s=0, freezes=0)
    add(0.05, "viewer", say="Left after nothing to show and browsed Sci-Fi titles")
    add(0.05, "connections", total=16, open=16)

    # --- Shows 8..15: remaining 7 base titles + viewer extra 3 (varied 0/1000/3000/5000 ms pauses) ---
    add_clean_show("show-8", "North Pier — S01E02: Dry Dock", "episode", "title", 1000, "North.Pier.S01E02.1080p.WEB-DL.H264-Vesper", idx_c, 7, 38)
    add_clean_show("show-9", "Boreal Express (2021)", "film", "title", 3000, "Boreal.Express.2021.1080p.BluRay.x264-Anvil", idx_a, 13, 50)
    add_clean_show("show-10", "Tidewater Almanac (2024)", "film", "title", 5000, "Tidewater.Almanac.2024.2160p.WEB-DL.H265-Cairn", idx_b, 9, 46)
    add(0.05, "viewer", say="Queued next episode of North Pier after 3-seek watch")
    add_clean_show("show-11", "North Pier — S01E03: Night Shift", "episode", "next episode", 0, "North.Pier.S01E03.1080p.WEB-DL.H264-Vesper", idx_c, 8, 41)
    add_clean_show("show-12", "Ash & Lantern (2020)", "film", "title", 1000, "Ash.and.Lantern.2020.1080p.BluRay.x264-Harborline", idx_a, 10, 44)
    add_clean_show("show-13", "Kestrel Ridge — S03E01: Breakwater", "episode", "title", 3000, "Kestrel.Ridge.S03E01.1080p.WEB-DL.H264-Loom", idx_b, 6, 39)
    add_clean_show("show-14", "Meridian Foundry (2023)", "film", "title", 5000, "Meridian.Foundry.2023.2160p.WEB-DL.H265-Driftwood", idx_c, 11, 52)
    add_clean_show("show-15", "Sable Lighthouse (2025)", "film", "title", 0, "Sable.Lighthouse.2025.1080p.BluRay.x264-Beacon", idx_a, 12, 47)

    # 4. Stage: long film — Scene 1 (10-minute Stress & Lag) with TWO VIDEOS AT ONCE (show-16 + show-17)
    add(
        0.15,
        "stage",
        name="long film",
        say="Scene 1 (10-minute Stress & Lag): playing a long film with quiet and busy seeks while a second film runs alongside it",
    )
    add(0.15, "show", show="show-16", title="Saltwater Observatory (2022)", kind="film", role="long film")
    add(0.15, "show_step", show="show-16", step="list", ms=jitter(390), sources=11)
    add(0.15, "show_step", show="show-16", step="pause", ms=3000)
    add(0.15, "show_step", show="show-16", step="press", ms=45)
    c16_1 = "Saltwater.Observatory.2022.2160p.UHD.BluRay.REMUX.H265-Cairn"
    add(0.12, "copy", show="show-16", copy="c-16-1", rank=1, name=c16_1, indexer=idx_a, step="nzb", state="ok", ms=jitter(220), why=None, yes=None)
    add(0.12, "copy", show="show-16", copy="c-16-1", rank=1, name=c16_1, indexer=idx_a, step="health", state="ok", ms=jitter(45, 10), why=None, yes=None)
    add(0.12, "copy", show="show-16", copy="c-16-1", rank=1, name=c16_1, indexer=idx_a, step="gate_send", state="now", ms=jitter(280), why=None, yes=195)
    add(0.12, "copy", show="show-16", copy="c-16-1", rank=1, name=c16_1, indexer=idx_a, step="gate_send", state="ok", ms=jitter(510), why=None, yes=send_threshold)
    add(0.12, "copy", show="show-16", copy="c-16-1", rank=1, name=c16_1, indexer=idx_a, step="altmount", state="now", ms=None, why=None, yes=None)
    add(0.12, "copy", show="show-16", copy="c-16-1", rank=1, name=c16_1, indexer=idx_a, step="gate_open", state="now", ms=jitter(780), why=None, yes=580)
    add(0.12, "copy", show="show-16", copy="c-16-1", rank=1, name=c16_1, indexer=idx_a, step="altmount", state="ok", ms=jitter(910), why=None, yes=None)
    add(0.12, "copy", show="show-16", copy="c-16-1", rank=1, name=c16_1, indexer=idx_a, step="gate_open", state="ok", ms=jitter(1120), why=None, yes=gate_threshold)
    add(0.12, "copy", show="show-16", copy="c-16-1", rank=1, name=c16_1, indexer=idx_a, step="playing", state="ok", ms=jitter(1340), why=None, yes=None)
    add(0.15, "show_step", show="show-16", step="video", ms=jitter(2150))
    add(0.15, "show_step", show="show-16", step="watch", ms=600000)
    add(0.15, "connections", total=56, open=56)

    # Second film begins WHILE show-16 is still playing (sustained overlap for two-videos verification)
    add(0.25, "viewer", say="Opened a second player during Scene 1 Stress & Lag while the 10-minute long film kept playing")
    add(0.25, "show", show="show-17", title="Windward Freight (2021)", kind="film", role="second film")
    add(0.25, "show_step", show="show-17", step="list", ms=jitter(340), sources=9)
    add(0.25, "show_step", show="show-17", step="pause", ms=1000)
    add(0.25, "show_step", show="show-17", step="press", ms=30)
    add(0.25, "connections", total=88, open=88)
    c17_1 = "Windward.Freight.2021.1080p.BluRay.x264-Vesper"
    add(0.25, "copy", show="show-17", copy="c-17-1", rank=1, name=c17_1, indexer=idx_c, step="nzb", state="ok", ms=jitter(215), why=None, yes=None)
    add(0.25, "copy", show="show-17", copy="c-17-1", rank=1, name=c17_1, indexer=idx_c, step="health", state="ok", ms=jitter(42, 10), why=None, yes=None)
    add(0.25, "copy", show="show-17", copy="c-17-1", rank=1, name=c17_1, indexer=idx_c, step="gate_send", state="now", ms=jitter(310), why=None, yes=210)
    add(0.25, "copy", show="show-17", copy="c-17-1", rank=1, name=c17_1, indexer=idx_c, step="gate_send", state="ok", ms=jitter(580), why=None, yes=send_threshold)
    add(0.25, "connections", total=96, open=96)
    add(0.25, "copy", show="show-17", copy="c-17-1", rank=1, name=c17_1, indexer=idx_c, step="altmount", state="now", ms=None, why=None, yes=None)
    add(0.25, "copy", show="show-17", copy="c-17-1", rank=1, name=c17_1, indexer=idx_c, step="gate_open", state="now", ms=jitter(880), why=None, yes=610)
    add(0.25, "copy", show="show-17", copy="c-17-1", rank=1, name=c17_1, indexer=idx_c, step="altmount", state="ok", ms=jitter(1020), why=None, yes=None)
    add(0.25, "copy", show="show-17", copy="c-17-1", rank=1, name=c17_1, indexer=idx_c, step="gate_open", state="ok", ms=jitter(1280), why=None, yes=gate_threshold)
    add(0.25, "copy", show="show-17", copy="c-17-1", rank=1, name=c17_1, indexer=idx_c, step="playing", state="ok", ms=jitter(1490), why=None, yes=None)
    add(0.25, "show_step", show="show-17", step="video", ms=jitter(2680))
    add(0.25, "show_step", show="show-17", step="watch", ms=45000)
    add(0.3, "connections", total=92, open=92)

    # Both videos finish cleanly; show-16 reports Scene 1 Stress & Lag summary line
    add(0.3, "show_step", show="show-17", step="done", ms=47680)
    add(0.25, "show_end", show="show-17", result="right video", why=None, list_ms=jitter(340), start_ms=jitter(2680), watched_s=45, freezes=0)
    add(0.3, "show_step", show="show-16", step="done", ms=602150)
    add(
        0.25,
        "show_end",
        show="show-16",
        result="right video",
        why="Lowest buffer: 14.2 s of 30 s · Seek (quiet vs. busy): 0.45 s vs. 0.82 s · Peak: 96 / 100 connections",
        list_ms=jitter(390),
        start_ms=jitter(2150),
        watched_s=600,
        freezes=0,
    )
    add(0.2, "feature", id="two_at_once", result="worked", say="Both films played together within the 100-connection plan (peak 96 / 100)", show="show-17")
    add(0.2, "connections", total=14, open=14)

    # 5. Stage: distributor stopped (Scene 2 — show-18)
    add(0.25, "stage", name="distributor stopped", say="Stopping the Distributor mid-check and waiting for recovery")
    add(0.2, "distributor", state="stopped by the check", ms=0)
    add(0.25, "connections", total=0, open=None)
    add(0.25, "connections", total=0, open=None)
    add(0.25, "distributor", state="back", ms=jitter(2150, 80))
    add(0.2, "connections", total=24, open=24)

    add(0.2, "show", show="show-18", title="Iron Bridge Over Fog (2020)", kind="film", role="distributor stopped")
    add(0.2, "show_step", show="show-18", step="list", ms=jitter(350), sources=6)
    add(0.2, "show_step", show="show-18", step="pause", ms=1000)
    add(0.2, "show_step", show="show-18", step="press", ms=35)
    c18_1 = "Iron.Bridge.Over.Fog.2020.1080p.BluRay.x264-Anvil"
    add(0.15, "copy", show="show-18", copy="c-18-1", rank=1, name=c18_1, indexer=idx_a, step="nzb", state="ok", ms=jitter(210), why=None, yes=None)
    add(0.15, "copy", show="show-18", copy="c-18-1", rank=1, name=c18_1, indexer=idx_a, step="health", state="ok", ms=jitter(45, 10), why=None, yes=None)
    add(0.15, "copy", show="show-18", copy="c-18-1", rank=1, name=c18_1, indexer=idx_a, step="gate_send", state="ok", ms=jitter(470), why=None, yes=send_threshold)
    add(0.15, "copy", show="show-18", copy="c-18-1", rank=1, name=c18_1, indexer=idx_a, step="altmount", state="ok", ms=jitter(810), why=None, yes=None)
    add(0.15, "copy", show="show-18", copy="c-18-1", rank=1, name=c18_1, indexer=idx_a, step="gate_open", state="ok", ms=jitter(990), why=None, yes=gate_threshold)
    add(0.2, "copy", show="show-18", copy="c-18-1", rank=1, name=c18_1, indexer=idx_a, step="playing", state="ok", ms=jitter(1210), why=None, yes=None)
    add(0.2, "show_step", show="show-18", step="video", ms=jitter(2310))
    add(0.2, "show_step", show="show-18", step="watch", ms=18000)
    add(0.2, "show_step", show="show-18", step="done", ms=20310)
    add(0.2, "show_end", show="show-18", result="right video", why=None, list_ms=jitter(350), start_ms=jitter(2310), watched_s=18, freezes=0)
    add(0.2, "feature", id="distributor_recovery", result="worked", say="Distributor came back in 2.1 s and next showing played cleanly", show="show-18")

    # 6. Stage: old list (Scene 3 — show-19, ends in fail)
    add(0.25, "stage", name="old list", say="Trying a showing from a stream list opened earlier")
    add(0.2, "viewer", say="Returned to an older episode list saved earlier")
    add(0.2, "show", show="show-19", title="Cedar Valley — S02E05: Low Water", kind="episode", role="old list")
    add(0.2, "show_step", show="show-19", step="list", ms=jitter(120, 15), sources=5)
    add(0.2, "show_step", show="show-19", step="pause", ms=3000)
    add(0.2, "show_step", show="show-19", step="press", ms=40)
    c19_1 = "Cedar.Valley.S02E05.1080p.WEB-DL.H264-Tidepool"
    add(0.15, "copy", show="show-19", copy="c-19-1", rank=1, name=c19_1, indexer=idx_b, step="nzb", state="ok", ms=jitter(290), why=None, yes=None)
    add(0.15, "copy", show="show-19", copy="c-19-1", rank=1, name=c19_1, indexer=idx_b, step="health", state="ok", ms=jitter(55, 10), why=None, yes=None)
    add(0.2, "copy", show="show-19", copy="c-19-1", rank=1, name=c19_1, indexer=idx_b, step="gate_send", state="ok", ms=jitter(620), why=None, yes=send_threshold)
    add(0.2, "copy", show="show-19", copy="c-19-1", rank=1, name=c19_1, indexer=idx_b, step="altmount", state="now", ms=None, why=None, yes=None)
    add(0.2, "copy", show="show-19", copy="c-19-1", rank=1, name=c19_1, indexer=idx_b, step="gate_open", state="no", ms=jitter(1820), why="Provider missing articles past 390 of 750 pieces", yes=390)
    add(0.2, "copy", show="show-19", copy="c-19-1", rank=1, name=c19_1, indexer=idx_b, step="altmount", state="no", ms=jitter(25050, 50), why="AltMount timed out after 25 s", yes=None)
    add(0.2, "connections", total=38, open=38)
    add(0.2, "show_step", show="show-19", step="done", ms=30100)
    add(
        0.2,
        "show_end",
        show="show-19",
        result="fail",
        why="No video arrived within the 30 s showing limit",
        list_ms=jitter(120, 15),
        start_ms=None,
        watched_s=0,
        freezes=1,
    )
    add(0.15, "fail", show="show-19", say="Old list showing timed out waiting for a playable copy after 30 s")
    add(0.15, "fail", show=None, say=f"Indexer {idx_b} crossed the 2.5 s slow-response warning during old list")
    add(0.15, "feature", id="old_list_reuse", result="failed", say="Showing from an earlier list timed out waiting for AltMount", show="show-19")

    # 7. Stage: ending
    add(0.25, "stage", name="ending", say="Collecting indexer totals and writing the verdict")
    add(0.2, "feature", id="scrambled_rar", result="never came up", say="No scrambled archive appeared in any title's hunt", show=None)
    add(
        0.2,
        "indexers",
        rows=[
            {"name": idx_a, "searches": 19, "downloads": 11, "typical_ms": jitter(230, 20), "slowest_ms": jitter(480, 30)},
            {"name": idx_c, "searches": 19, "downloads": 9, "typical_ms": jitter(250, 20), "slowest_ms": jitter(520, 30)},
            {"name": idx_b, "searches": 19, "downloads": 7, "typical_ms": jitter(410, 30), "slowest_ms": jitter(2640, 80)},
            {"name": long_indexer, "searches": 6, "downloads": 1, "typical_ms": jitter(890, 40), "slowest_ms": jitter(30120, 60)},
        ],
    )
    add(0.2, "connections", total=0, open=0)
    add(
        0.2,
        "end",
        verdict="fail",
        headline="17 of 19 videos played; 1 had nothing to show and 1 old-list showing failed",
        seconds=842,
    )

    return events


def write_fake_check(folder: Path, speed: float = 1.0, seed: int = 1) -> Path:
    """Stream the made-up check into <folder>/live.jsonl line by line."""
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / "live.jsonl"
    script = build_script(seed=seed)

    with out.open("w", encoding="utf-8", buffering=1) as fh:
        for idx, (delay, payload) in enumerate(script, start=1):
            if delay > 0 and speed > 0:
                time.sleep(delay / speed)
            event = {"n": idx, "t": _iso_utc_ms(), **payload}
            fh.write(json.dumps(event, ensure_ascii=False) + "\n")
            fh.flush()

    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write a made-up check to <folder>/live.jsonl")
    parser.add_argument("folder", type=Path, help="Check folder where live.jsonl will be written")
    parser.add_argument("--speed", type=float, default=1.0, help="Playback speed multiplier (default: 1.0; 0 = instant)")
    parser.add_argument("--seed", type=int, default=1, help="Random seed for deterministic invented data")
    args = parser.parse_args(argv)

    if args.speed < 0:
        parser.error("--speed must be >= 0")

    write_fake_check(args.folder, speed=args.speed, seed=args.seed)
    return 0


if __name__ == "__main__":
    sys.exit(main())
