"""Serialize toolkit operations that temporarily alter Astropy IERS state."""

from contextlib import contextmanager
from threading import RLock
from typing import Iterator

from astropy.utils import iers

_lock = RLock()


@contextmanager
def offline_iers() -> Iterator[None]:
    """Disable downloads while a toolkit Astropy operation is active."""
    with _lock, iers.conf.set_temp("auto_download", False):
        yield
