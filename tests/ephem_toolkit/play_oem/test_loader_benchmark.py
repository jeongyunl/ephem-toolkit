"""Checks for the headless direct-store loader benchmarks."""

import json
import subprocess
import sys
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import numpy as np
import pytest

from ephem_toolkit.play_oem import time_range
from ephem_toolkit.play_oem.oem_data_store import OemDataStore
from ephem_toolkit.play_oem.streaming_oem import read_oem_into_store
from scripts.bench_play_oem import (
    _ground_track_ready,
    _percentile,
    _plot_range_for_coverage,
    _store_memory_diagnostics,
    measure_store_ingest,
    measure_store_session,
    run_batch_size_benchmarks,
    run_gui_stall_probe,
    run_parser_benchmarks,
    run_vectorization_benchmarks,
)


def test_gui_probe_selects_only_speed_altitude(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    pytest.importorskip("wx")
    from ephem_toolkit.play_oem import app

    class PlayerCreated(Exception):
        pass

    def create_player(*args, **kwargs):
        assert kwargs["data_views"] == ("speed-altitude",)
        raise PlayerCreated()

    monkeypatch.setattr(app, "PlayerApp", create_player)
    with pytest.raises(PlayerCreated):
        run_gui_stall_probe(tmp_path / "input.oem")


def test_ground_track_ready_requires_matching_complete_nonempty_query() -> None:
    coverage = SimpleNamespace(requested_s=(1.0, 2.0), complete=True)
    query = SimpleNamespace(coverage=coverage, value=[object()])
    view = SimpleNamespace(
        _store_track_query=query,
        _effective_plot_range=(1.0, 2.0),
        _track_artists=[object()],
    )
    assert _ground_track_ready(view, (1.0, 2.0))
    assert not _ground_track_ready(view, (2.0, 3.0))
    assert not _ground_track_ready(view, None)
    coverage.complete = False
    assert not _ground_track_ready(view, (1.0, 2.0))
    coverage.complete = True
    coverage.requested_s = (2.0, 3.0)
    assert not _ground_track_ready(view, (1.0, 2.0))
    coverage.requested_s = (1.0, 2.0)
    query.value = []
    assert not _ground_track_ready(view, (1.0, 2.0))
    query.value = [object()]
    view._track_artists = []
    assert not _ground_track_ready(view, (1.0, 2.0))
    view._effective_plot_range = None
    assert not _ground_track_ready(view, (1.0, 2.0))


def test_direct_store_benchmarks_measure_real_session(tmp_path: Path) -> None:
    source = tmp_path / "small.oem"
    source.write_text(
        "CCSDS_OEM_VERS = 2.0\n"
        "META_START\n"
        "OBJECT_NAME = TEST\n"
        "CENTER_NAME = EARTH\n"
        "REF_FRAME = GCRF\n"
        "TIME_SYSTEM = UTC\n"
        "META_STOP\n"
        "2026-01-01T00:00:00 7000 0 0 0 7.5 0\n"
        "2026-01-01T00:00:10 7000 1 0 0 7.5 0\n"
        "2026-01-01T00:00:20 7000 2 0 0 7.5 0\n",
        encoding="utf-8",
    )
    first, completion, count = measure_store_ingest(source, 3)
    assert 0 < first <= completion
    assert count == 3
    with pytest.raises(OverflowError, match="capacity"):
        measure_store_ingest(source, 2)

    first, completion, count, notices, capacity = measure_store_session(source, 3)
    assert 0 < first <= completion
    assert count == 3
    assert notices == 1
    assert capacity == 3
    _, _, auto_count, _, auto_capacity = measure_store_session(source, None)
    assert auto_count == 3
    assert auto_capacity == OemDataStore.capacity_for_file(source)
    with pytest.raises(RuntimeError, match="direct store session failed"):
        measure_store_session(source, 2)


def test_parser_benchmark_reports_direct_store_time(tmp_path: Path, capsys) -> None:
    source = tmp_path / "small.oem"
    source.write_text(
        "CCSDS_OEM_VERS = 2.0\n"
        "META_START\n"
        "OBJECT_NAME = TEST\n"
        "CENTER_NAME = EARTH\n"
        "REF_FRAME = GCRF\n"
        "TIME_SYSTEM = UTC\n"
        "META_STOP\n"
        "2026-01-01T00:00:00 7000 0 0 0 7.5 0\n",
        encoding="utf-8",
    )
    run_parser_benchmarks(source, repeats=2)
    assert "Direct raw-store parsing: median=" in capsys.readouterr().out


def test_batch_size_benchmark_reports_comparable_loads(
    tmp_path: Path,
    capsys,
) -> None:
    source = tmp_path / "small.oem"
    source.write_text(
        "CCSDS_OEM_VERS = 2.0\n"
        "META_START\n"
        "OBJECT_NAME = TEST\n"
        "CENTER_NAME = EARTH\n"
        "REF_FRAME = GCRF\n"
        "TIME_SYSTEM = UTC\n"
        "META_STOP\n"
        "2026-01-01T00:00:00 7000 0 0 0 7.5 0\n"
        "2026-01-01T00:00:10 7000 1 0 0 7.5 0\n"
        "2026-01-01T00:00:20 7000 2 0 0 7.5 0\n",
        encoding="utf-8",
    )
    run_batch_size_benchmarks(
        source,
        3,
        repeats=2,
        batch_sizes=(1, 64, 512),
    )
    output = capsys.readouterr().out
    assert "Batch-size benchmark input:" in output
    assert "Batch 1:" in output
    assert "Batch 64:" in output
    assert "Batch 512:" in output


def test_percentile_interpolates_and_rejects_invalid_input() -> None:
    assert _percentile([3.0, 1.0, 2.0], 95) == pytest.approx(2.9)
    assert _percentile([4.0], 99) == 4.0
    with pytest.raises(ValueError):
        _percentile([], 95)
    with pytest.raises(ValueError):
        _percentile([1.0], 101)


def test_plot_range_probe_tracks_current_coverage_tail() -> None:
    rule = _plot_range_for_coverage((100.0, 43_300.0))
    assert rule == time_range.PlotTimeRange(
        enabled=True,
        start=time_range.TimeRangeEndpoint("fixed", 100.0),
        end=time_range.TimeRangeEndpoint("fixed", 43_300.0),
    )
    assert _plot_range_for_coverage((100.0, 100.0)) is None


def test_store_memory_diagnostics_match_derived_cache_accounting(
    tmp_path: Path,
) -> None:
    source = tmp_path / "small.oem"
    source.write_text(
        "CCSDS_OEM_VERS = 2.0\n"
        "META_START\n"
        "OBJECT_NAME = TEST\n"
        "CENTER_NAME = EARTH\n"
        "REF_FRAME = GCRF\n"
        "TIME_SYSTEM = UTC\n"
        "META_STOP\n"
        "2026-01-01T00:00:00 7000 0 0 0 7.5 0\n"
        "2026-01-01T00:00:10 7000 1 0 0 7.5 0\n"
        "2026-01-01T00:00:20 7000 2 0 0 7.5 0\n",
        encoding="utf-8",
    )
    store = OemDataStore(derived_memory_budget_bytes=1024 * 1024)
    try:
        store.begin(3)
        read_oem_into_store(
            source,
            store,
            batch_size=3,
            on_append=lambda _notice: None,
            cancel_event=Event(),
        )
        snapshot = store.snapshot()
        store.ground_track(
            snapshot,
            (float(snapshot.raw[0, 0]), float(snapshot.raw[-1, 0])),
            wait=True,
        )
        series_query = store.series(
            snapshot,
            (float(snapshot.raw[0, 0]), float(snapshot.raw[-1, 0])),
            groups=("kinematics",),
            wait=True,
        )

        diagnostics = _store_memory_diagnostics(store)

        assert series_query.value
        assert diagnostics["budget_accounted_derived_bytes"] > 0
        assert diagnostics["ground_track_cache_bytes"] > 0
        assert diagnostics["pinned_chunk_references"] > 0
        assert diagnostics["derived_memory_budget_bytes"] == 1024 * 1024
    finally:
        store.close()


def test_vectorization_benchmark_reports_series_and_station_profiles(
    tmp_path: Path,
    capsys,
) -> None:
    source = tmp_path / "small.oem"
    source.write_text(
        "CCSDS_OEM_VERS = 2.0\n"
        "META_START\n"
        "OBJECT_NAME = TEST\n"
        "CENTER_NAME = EARTH\n"
        "REF_FRAME = ITRF1993\n"
        "TIME_SYSTEM = UTC\n"
        "META_STOP\n"
        "2026-01-01T00:00:00 7000 0 0 0 7.5 0\n"
        "2026-01-01T00:00:10 7000 1 0 0 7.5 0\n"
        "2026-01-01T00:00:20 7000 2 0 0 7.5 0\n",
        encoding="utf-8",
    )

    run_vectorization_benchmarks(source, repeats=2, range_days=0.001)

    output = capsys.readouterr().out
    assert "synthetic rows=200000" in output
    assert "Vectorized series kinematics:" in output
    assert "Cold station access (0.001 days):" in output


def test_backend_benchmark_profiles_and_checks_worker(tmp_path: Path) -> None:
    source = tmp_path / "inertial.oem"
    source.write_text(
        "CCSDS_OEM_VERS = 2.0\n"
        "META_START\n"
        "OBJECT_NAME = TEST\n"
        "CENTER_NAME = EARTH\n"
        "REF_FRAME = GCRF\n"
        "TIME_SYSTEM = UTC\n"
        "META_STOP\n"
        + "".join(
            f"2026-01-01T00:0{minute}:00 7000 {minute} 0 0 7.5 0\n"
            for minute in range(8)
        ),
        encoding="utf-8",
    )
    profile = tmp_path / "track.prof"
    arrays = tmp_path / "earth.npz"
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "scripts.bench_play_oem_backends",
            str(source),
            "--backend",
            "astropy",
            "--range-days",
            str(1 / 1440),
            "--profile",
            str(profile),
            "--arrays",
            str(arrays),
            "--verify-worker",
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    result_line = next(
        line
        for line in completed.stdout.splitlines()
        if line.startswith("BENCH_RESULT ")
    )
    result = json.loads(result_line.removeprefix("BENCH_RESULT "))
    assert result["sample_count"] == result["session_state_count"] == 8
    assert result["requested_rows"] == result["second_requested_rows"] == 2
    assert result["earth_rows"] == 2
    assert len(result["cached_track_s"]) == 5
    assert result["second_query_profiled"] is True
    assert result["worker_provider_observations"][0][0].startswith("oem-derived")
    assert ".astropy." in result["worker_provider_observations"][0][1]
    assert profile.is_file()
    assert profile.with_name(f"{profile.name}.txt").is_file()
    with np.load(arrays) as saved:
        assert saved["earth"].shape == (2, 4)
        assert np.isfinite(saved["earth"]).all()


@pytest.mark.parametrize("range_days", ["nan", "0"])
def test_backend_benchmark_rejects_invalid_range(range_days: str) -> None:
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "scripts.bench_play_oem_backends",
            "tests/data/JPSS-1_small.oem",
            "--backend",
            "astropy",
            "--range-days",
            range_days,
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert completed.returncode != 0
    assert "--range-days must be finite and positive" in completed.stderr


def test_backend_benchmark_rejects_insufficient_coverage() -> None:
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "scripts.bench_play_oem_backends",
            "tests/data/JPSS-1_small.oem",
            "--backend",
            "astropy",
            "--range-days",
            "1",
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert completed.returncode != 0
    assert "the OEM does not contain two non-overlapping ranges" in completed.stderr
