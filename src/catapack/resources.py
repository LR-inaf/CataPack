"""Working memory and block sizes.

One setting, the working memory in MiB, sizes the blocks of every phase:
reading, matching, registration and combination. Left empty it is automatic:
one eighth of the memory this process may use, at least 256 MiB. That memory is
the physical RAM or, on a shared server, the limit of the job (Linux cgroups,
as set by SLURM or containers), whichever is smaller. A number of rows per
block, when given, takes precedence over the memory.

Block sizes change speed and peak memory only, never the results.
"""
from __future__ import annotations

import os
import sys
from functools import lru_cache
from pathlib import Path

from .parameters import parameter

AUTOMATIC_FRACTION = 8
MINIMUM_AUTOMATIC_MB = 256.0
_MIB = 1024**2


def _physical_bytes():
    if sys.platform == "win32":
        import ctypes

        class MemoryStatus(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

        status = MemoryStatus()
        status.dwLength = ctypes.sizeof(MemoryStatus)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return int(status.ullTotalPhys)
        return None
    try:
        return int(os.sysconf("SC_PAGE_SIZE"))*int(os.sysconf("SC_PHYS_PAGES"))
    except (AttributeError, ValueError, OSError):
        return None


def _cgroup_bytes(root=Path("/sys/fs/cgroup"), membership=Path("/proc/self/cgroup")):
    """Memory limit of this process's cgroup (v2 memory.max or v1 memory.limit_in_bytes); None when unlimited."""
    candidates = []
    try:
        for line in membership.read_text().splitlines():
            _, controllers, path = line.split(":", 2)
            path = path.lstrip("/")
            if controllers == "":
                candidates.append(root/path/"memory.max")
            elif "memory" in controllers.split(","):
                candidates.append(root/"memory"/path/"memory.limit_in_bytes")
    except (OSError, ValueError):
        pass
    candidates += [root/"memory.max", root/"memory"/"memory.limit_in_bytes"]
    for file in candidates:
        try:
            text = file.read_text().strip()
        except OSError:
            continue
        if text == "max":
            return None
        try:
            value = int(text)
        except ValueError:
            continue
        # cgroup v1 reports "unlimited" as a huge page-rounded number.
        return value if 0 < value < 2**60 else None
    return None


@lru_cache(maxsize=1)
def available_memory_mb():
    """Memory this process may use, in MiB: physical RAM or the job's limit, whichever is smaller; None if unknown."""
    sizes = [size for size in (_physical_bytes(), _cgroup_bytes() if sys.platform.startswith("linux") else None)
             if size]
    return min(sizes)/_MIB if sizes else None


def automatic_working_memory_mb():
    """One eighth of the available memory, at least 256 MiB (256 MiB when the memory is unknown)."""
    available = available_memory_mb()
    if available is None:
        return MINIMUM_AUTOMATIC_MB
    return float(max(MINIMUM_AUTOMATIC_MB, round(available/AUTOMATIC_FRACTION)))


_SETTINGS = {"working_memory_mb": None, "rows_per_block": None}


def set_working_memory(working_memory_mb=None, *, rows_per_block=None):
    """Set this process's working memory (MiB) and, optionally, a fixed number of rows per block.

    ``None`` restores the automatic memory and memory-derived blocks. Values given
    directly to a function take precedence. The command line and the GUI call this
    once with the user's setting; in a notebook, call it before large operations.
    """
    memory = None if working_memory_mb is None else parameter("performance.working_memory_mb").validate(working_memory_mb)
    rows = None if rows_per_block is None else parameter("performance.rows_per_block").validate(rows_per_block)
    _SETTINGS.update(working_memory_mb=memory, rows_per_block=rows)


def working_memory_settings():
    """The process settings: {"working_memory_mb": MiB or None (automatic), "rows_per_block": rows or None}."""
    return dict(_SETTINGS)


def resolve_working_memory(value=None):
    """Working memory in MiB: ``value``, else the process setting, else the automatic value."""
    if value is not None:
        return parameter("performance.working_memory_mb").validate(value)
    return _SETTINGS["working_memory_mb"] or automatic_working_memory_mb()


def rows_per_block(bytes_per_row, *, working_memory_mb=None, rows=None, minimum=128):
    """Rows per block: ``rows``, else the process setting, else the working memory divided by ``bytes_per_row``."""
    rows = rows if rows is not None else _SETTINGS["rows_per_block"]
    if rows is not None:
        return parameter("performance.rows_per_block").validate(rows)
    memory = resolve_working_memory(working_memory_mb)
    return max(minimum, int(memory*_MIB//max(1, int(bytes_per_row))))


def reading_rows(columns, **options):
    """Rows per block when reading a table of ``columns`` columns (about 64 bytes per value while parsing)."""
    return rows_per_block(64*(max(1, int(columns))+1), **options)


#: Approximate bytes per row of a matching block (coordinates, tree queries, candidate lists).
MATCH_BYTES_PER_ROW = 1024
