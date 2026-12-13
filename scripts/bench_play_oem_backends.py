"""Compare headless Play-OEM loading and Ground Track backend performance."""

from __future__ import annotations

import argparse
import cProfile
import json
import math
import os
import platform
import pstats
import time
from pathlib import Path
from threading import Event, current_thread
from unittest.mock import patch

import numpy as np

from ephem_toolkit.core import frame_utils
from ephem_toolkit.core.backend import BACKEND_ENVIRONMENT_VARIABLE
from ephem_toolkit.play_oem.oem_data_store import OemDataStore, QueryRequest
from ephem_toolkit.play_oem.streaming_oem import read_oem_into_store
from scripts.bench_play_oem import measure_store_session


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("oem", type=Path, help="Earth-centered inertial OEM file")
    parser.add_argument("--backend", choices=("astropy", "tudatpy"), required=True)
    parser.add_argument(
        "--range-days", type=float, default=0.0625, help="length of each query range"
    )
    parser.add_argument(
        "--profile", type=Path, help="write cProfile data for the second query"
    )
    parser.add_argument(
        "--arrays", type=Path, help="write first-range Earth-fixed positions as NPZ"
    )
    parser.add_argument(
        "--verify-worker",
        action="store_true",
        help="verify backend selection on an additional background prefetch",
    )
    args = parser.parse_args()
    if not args.oem.is_file():
        parser.error(f"OEM file does not exist: {args.oem}")
    if not math.isfinite(args.range_days) or args.range_days <= 0:
        parser.error("--range-days must be finite and positive")

    os.environ[BACKEND_ENVIRONMENT_VARIABLE] = args.backend
    observations: list[tuple[str, str]] = []
    load_backend = frame_utils.load_backend

    def observe_backend(capability: str) -> object:
        plugin = load_backend(capability)
        if capability == "frames":
            observations.append((current_thread().name, type(plugin).__module__))
        return plugin

    result: dict[str, object] = {
        "backend": args.backend,
        "input": str(args.oem),
        "input_bytes": args.oem.stat().st_size,
        "python": platform.python_version(),
        "platform": platform.platform(),
        "range_days": args.range_days,
    }
    session = measure_store_session(args.oem, None)
    result["session_first_append_s"] = session[0]
    result["session_completion_s"] = session[1]
    result["session_state_count"] = session[2]
    result["session_append_count"] = session[3]
    result["session_capacity"] = session[4]

    store = OemDataStore()
    try:
        started = time.perf_counter()
        store.begin(OemDataStore.capacity_for_file(args.oem))
        completion = read_oem_into_store(
            args.oem,
            store,
            batch_size=512,
            on_append=lambda _notice: None,
            cancel_event=Event(),
        )
        snapshot = store.snapshot()
        result["raw_ingest_s"] = time.perf_counter() - started
        if completion.state_count != snapshot.sample_count:
            raise RuntimeError("store and completion counts do not match")
        if snapshot.sample_count < 2:
            raise ValueError("the OEM must contain at least two states")

        times = snapshot.raw[:, 0]
        start = float(times[0])
        end = start + args.range_days * 86400.0
        next_index = int(np.searchsorted(times, end, side="right"))
        if next_index >= len(times):
            raise ValueError("the OEM does not contain two non-overlapping ranges")
        next_start = float(times[next_index])
        next_end = next_start + (end - start)
        if next_end > float(times[-1]):
            raise ValueError("the OEM does not contain two non-overlapping ranges")
        bounds = (start, end)
        next_bounds = (next_start, next_end)
        result["sample_count"] = snapshot.sample_count
        result["bounds_tt_s"] = bounds
        result["second_bounds_tt_s"] = next_bounds
        result["requested_rows"] = next_index
        result["second_requested_rows"] = int(
            np.searchsorted(times, next_end, side="right") - next_index
        )

        with patch.object(frame_utils, "load_backend", side_effect=observe_backend):
            started = time.perf_counter()
            first = store.ground_track(snapshot, bounds, wait=True)
            result["cold_track_s"] = time.perf_counter() - started
            if not first.coverage.complete or not first.value:
                raise RuntimeError("first Ground Track query is incomplete or empty")
            if any(not np.isfinite(group.values).all() for group in first.value):
                raise RuntimeError("Ground Track contains non-finite coordinates")
            result["track_groups"] = len(first.value)
            result["track_rows"] = sum(len(group.values) for group in first.value)

            cached_samples = []
            for _ in range(5):
                started = time.perf_counter()
                cached = store.ground_track(snapshot, bounds, wait=True)
                cached_samples.append(time.perf_counter() - started)
                if not cached.coverage.complete:
                    raise RuntimeError("cached Ground Track query is incomplete")
            result["cached_track_s"] = cached_samples

            profiler = cProfile.Profile() if args.profile else None
            started = time.perf_counter()
            if profiler is not None:
                profiler.enable()
            second = store.ground_track(snapshot, next_bounds, wait=True)
            if profiler is not None:
                profiler.disable()
            result["warm_backend_uncached_track_s"] = time.perf_counter() - started
            result["second_query_profiled"] = profiler is not None
            if not second.coverage.complete or not second.value:
                raise RuntimeError("second Ground Track query is incomplete or empty")
            if any(not np.isfinite(group.values).all() for group in second.value):
                raise RuntimeError("Ground Track contains non-finite coordinates")

            earth = store.earth_fixed_positions(snapshot, bounds, wait=True)
            if not earth.coverage.complete or not earth.value:
                raise RuntimeError("Earth-fixed positions are incomplete or empty")
            positions = np.concatenate([group.values for group in earth.value])
            if not np.isfinite(positions).all():
                raise RuntimeError("Earth-fixed positions contain non-finite values")
            result["earth_rows"] = len(positions)
            if args.arrays is not None:
                np.savez_compressed(args.arrays, earth=positions)

            if args.verify_worker:
                worker_index = int(np.searchsorted(times, next_end, side="right"))
                if worker_index + 1 >= len(times):
                    raise ValueError("the OEM does not contain a separate worker range")
                worker_bounds = (
                    float(times[worker_index]),
                    float(times[worker_index + 1]),
                )
                previous = len(observations)
                store.prefetch(
                    snapshot, QueryRequest("ground-track", worker_bounds)
                ).result(timeout=300)
                worker = store.ground_track(snapshot, worker_bounds, wait=False)
                worker_observations = observations[previous:]
                if not worker.coverage.complete or not worker.value:
                    raise RuntimeError(
                        "worker Ground Track query is incomplete or empty"
                    )
                if not worker_observations or any(
                    not thread.startswith("oem-derived")
                    or f".{args.backend}." not in module
                    for thread, module in worker_observations
                ):
                    raise RuntimeError(
                        f"unexpected worker frame provider: {worker_observations!r}"
                    )
                result["worker_provider_observations"] = worker_observations

        if not observations or any(
            f".{args.backend}." not in module for _, module in observations
        ):
            raise RuntimeError(f"unexpected frame providers: {observations!r}")
        result["provider_observations"] = observations
        if profiler is not None and args.profile is not None:
            profiler.dump_stats(str(args.profile))
            summary_path = Path(f"{args.profile}.txt")
            with summary_path.open("w", encoding="utf-8") as stream:
                pstats.Stats(profiler, stream=stream).strip_dirs().sort_stats(
                    "cumulative"
                ).print_stats(70)
        print("BENCH_RESULT " + json.dumps(result, sort_keys=True), flush=True)
    finally:
        store.close()


if __name__ == "__main__":
    main()
