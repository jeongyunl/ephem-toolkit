"""Read individual JPL SPK segments from an explicitly supplied local file."""

from __future__ import annotations

from pathlib import Path
from types import TracebackType

import numpy as np
from jplephem.spk import SPK

from .consts import J2000_JULIAN_DAY, METERS_PER_KILOMETER, SECONDS_PER_DAY


class LocalSpk:
    """Read geometric J2000 states from a local type-2 SPK kernel.

    The reader owns its file and must be closed, preferably with a ``with``
    statement. It does not load kernels into SPICE's process-global pool.
    """

    def __init__(self, path: str | Path) -> None:
        kernel_path = Path(path).expanduser().resolve(strict=True)
        if not kernel_path.is_file():
            raise ValueError(f"SPK path is not a file: {kernel_path}")
        self._kernel = SPK.open(str(kernel_path))
        self._closed = False

    def state(self, center: int, target: int, epoch_tdb_s: float) -> np.ndarray:
        """Return target relative to center, in meters and meters per second.

        ``center`` and ``target`` are NAIF integer IDs. ``epoch_tdb_s`` is
        TDB seconds since J2000. This method reads a single direct segment;
        it does not resolve chains or apply aberration corrections.
        """
        if self._closed:
            raise ValueError("SPK reader is closed")
        if not np.isfinite(epoch_tdb_s):
            raise ValueError("SPK epoch must be finite")

        candidates = [
            segment
            for segment in self._kernel.segments
            if segment.center == center and segment.target == target
        ]
        if not candidates:
            raise LookupError(f"SPK has no segment from {center} to {target}")
        for segment in reversed(candidates):
            if segment.start_second <= epoch_tdb_s <= segment.end_second:
                if segment.frame != 1:
                    raise ValueError(f"SPK segment frame {segment.frame} is not J2000")
                if segment.data_type != 2:
                    raise ValueError(
                        f"SPK segment type {segment.data_type} is not supported"
                    )
                position, velocity = segment.compute_and_differentiate(
                    J2000_JULIAN_DAY, epoch_tdb_s / SECONDS_PER_DAY
                )
                return np.concatenate(
                    (
                        position * METERS_PER_KILOMETER,
                        velocity * (METERS_PER_KILOMETER / SECONDS_PER_DAY),
                    )
                )
        raise ValueError(
            f"SPK segment from {center} to {target} does not cover "
            f"TDB epoch {epoch_tdb_s}"
        )

    def close(self) -> None:
        """Close the kernel and release its file."""
        if not self._closed:
            self._kernel.close()
            self._closed = True

    def __enter__(self) -> LocalSpk:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()
