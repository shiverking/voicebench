from __future__ import annotations

import ctypes
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any


def _is_windows() -> bool:
    return sys.platform == "win32"


def _load_winmm() -> Any:
    api = ctypes.WinDLL("winmm", use_last_error=True)
    api.timeBeginPeriod.argtypes = (ctypes.c_uint,)
    api.timeBeginPeriod.restype = ctypes.c_uint
    api.timeEndPeriod.argtypes = (ctypes.c_uint,)
    api.timeEndPeriod.restype = ctypes.c_uint
    return api


@contextmanager
def high_resolution_timer() -> Iterator[None]:
    if not _is_windows():
        yield
        return

    period_ms = 1
    api = _load_winmm()
    result = api.timeBeginPeriod(period_ms)
    if result != 0:
        raise OSError(
            f"timeBeginPeriod({period_ms}) failed with MMRESULT {result}"
        )
    try:
        yield
    finally:
        api.timeEndPeriod(period_ms)
