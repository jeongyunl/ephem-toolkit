"""Backend-neutral transformations of Cartesian state vectors."""

from __future__ import annotations

from enum import Enum
from typing import Callable

import numpy as np

from .backend import load_backend


class Frame(Enum):
    """Supported geocentric reference-frame names."""

    TEME = "TEME"
    J2000 = "J2000"
    EME2000 = "EME2000"
    ICRF = "ICRF"
    GCRF = "GCRF"
    ITRF1993 = "ITRF1993"
    ITRF = "ITRF"


def bind_frame_conversion(
    base_frame: Frame, target_frame: Frame
) -> Callable[[float, np.ndarray], np.ndarray]:
    """Bind a frame conversion once for repeated six-component SI states.

    J2000, EME2000, ICRF and GCRF retain the toolkit's existing inertial
    alias convention. ITRF1993 requires the TudatPy SPICE implementation.
    """
    if not isinstance(base_frame, Frame) or not isinstance(target_frame, Frame):
        raise ValueError("Source and target must be Frame values")
    if Frame.ITRF1993 in (base_frame, target_frame):
        implementation = load_backend("spice-frames")
    else:
        implementation = load_backend("frames")

    def convert(epoch_tt_s: float, input_state_m: np.ndarray) -> np.ndarray:
        state = np.asarray(input_state_m, dtype=float)
        if state.shape != (6,) or not np.all(np.isfinite(state)):
            raise ValueError("Frame conversion requires a finite six-component state")
        if not np.isfinite(epoch_tt_s):
            raise ValueError("Frame conversion requires a finite TT epoch")
        return implementation.convert_frame(
            base_frame.value, target_frame.value, epoch_tt_s, state
        )

    return convert
