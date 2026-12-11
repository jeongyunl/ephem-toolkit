"""Backend-neutral transformations of Cartesian state vectors."""

from __future__ import annotations

from enum import Enum
from typing import Callable

import numpy as np

from .backend import load_backend, use_backend


class Frame(Enum):
    """Supported geocentric reference-frame names."""

    TEME = "TEME"
    J2000 = "J2000"
    EME2000 = "EME2000"
    ICRF = "ICRF"
    GCRF = "GCRF"
    ITRF = "ITRF"


class FrameConversionMethod(Enum):
    """Implementation used for inertial/Earth-fixed frame conversions."""

    AUTO = "auto"
    TUDATPY_SPICE = "tudatpy-spice"
    TUDATPY_IAU2006 = "tudatpy-iau2006"
    ASTROPY = "astropy"


def normalize_frame(frame: Frame | str) -> Frame:
    """Normalize supported frame names, including the legacy ITRF1993 label."""
    if isinstance(frame, Frame):
        return frame
    if not isinstance(frame, str):
        raise ValueError(f"Unsupported reference frame: {frame!r}")
    normalized_frame = frame.strip().upper()
    if normalized_frame in {"ITRF1993", "ITRF93"}:
        normalized_frame = "ITRF"
    try:
        return Frame(normalized_frame)
    except ValueError as error:
        raise ValueError(f"Unsupported reference frame: {frame!r}") from error


def bind_frame_conversion(
    base_frame: Frame | str,
    target_frame: Frame | str,
    method: FrameConversionMethod | str = FrameConversionMethod.AUTO,
) -> Callable[[float, np.ndarray], np.ndarray]:
    """Bind a frame conversion once for repeated six-component SI states.

    J2000, EME2000, ICRF and GCRF retain the toolkit's existing inertial
    alias convention. ``method`` selects the Earth-rotation model; ``auto``
    uses the configured backend. Legacy ITRF1993 frame names are normalized
    to ITRF.
    """
    base_frame = normalize_frame(base_frame)
    target_frame = normalize_frame(target_frame)
    try:
        method = FrameConversionMethod(method)
    except ValueError as error:
        choices = ", ".join(candidate.value for candidate in FrameConversionMethod)
        raise ValueError(
            f"Unsupported frame conversion method {method!r}; choose {choices}"
        ) from error

    if method == FrameConversionMethod.AUTO:
        implementation = load_backend("frames")
    else:
        backend_name = (
            "astropy"
            if method == FrameConversionMethod.ASTROPY
            else "tudatpy"
        )
        with use_backend(backend_name):
            implementation = load_backend("frames")

    def convert(epoch_tt_s: float, input_state_m: np.ndarray) -> np.ndarray:
        state = np.asarray(input_state_m, dtype=float)
        if state.shape != (6,) or not np.all(np.isfinite(state)):
            raise ValueError("Frame conversion requires a finite six-component state")
        if not np.isfinite(epoch_tt_s):
            raise ValueError("Frame conversion requires a finite TT epoch")
        return implementation.convert_frame(
            base_frame.value, target_frame.value, epoch_tt_s, state, method.value
        )

    return convert
