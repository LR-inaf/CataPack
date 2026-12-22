"""The results folder of a job: one folder per step, resumable and protected.

Each step folder holds ``step.json``: what was done for every catalog, with which
inputs and settings, and the list of the files written. A later step uses those
results only if the inputs are still the same; only listed files are ever removed.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import asdict
from functools import lru_cache
from pathlib import Path, PurePosixPath
from uuid import uuid4

import numpy as np
import pandas as pd

from .config_schema import STEP_FOLDERS, ConfigError
from .disk import remove_folder, remove_tree
from .loading import column_roles, sky_columns

RECORD = "step.json"


def fingerprint(entry, catalog=None):
    """What decides rows, IDs and positions of a catalog: its file (or table, for one in memory) and how it is read."""
    roles, sky = column_roles(entry), sky_columns(entry)
    positions = {"spatial": roles.spatial, "x": roles.x, "y": roles.y, "unit": roles.unit,
                 "sky": asdict(sky) if sky else None}
    columns = {roles.x, roles.y} | ({sky.ra, sky.dec} if sky else set())
    reading = {k: v for k, v in entry.read.items() if k != "null_values" and v is not None}
    nulls = {c: v for c, v in (entry.read.get("null_values") or {}).items() if c in columns}
    if catalog is not None:
        digest = _table_digest(catalog)
    else:
        stat = entry.path.stat()
        digest = _digest(str(entry.path), stat.st_size, stat.st_mtime_ns)
    # Through JSON, so that it compares equal to a fingerprint read back from step.json.
    return json.loads(json.dumps({"sha256": digest,
                                  "reading": {**reading, "null_values": nulls}, "positions": positions}))


@lru_cache(maxsize=1024)
def _digest(path, size, mtime_ns):
    with open(path, "rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def _table_digest(catalog):
    digest = hashlib.sha256(json.dumps([str(c) for c in catalog.table]).encode())
    digest.update(pd.util.hash_pandas_object(catalog.table, index=False).to_numpy().tobytes())
    return digest.hexdigest()


def _patiently(action, *args):
    """File moves on Windows fail for a moment while a backup, sync or antivirus program holds the file."""
    for wait in (.05, .1, .2, .4, .8):
        try:
            return action(*args)
        except PermissionError:
            time.sleep(wait)
    return action(*args)


class Results:
    """Results folder of a job. Nothing is written before begin()."""

    def __init__(self, directory):
        self.directory = Path(directory)

    def folder(self, step, alias=None):
        folder = self.directory/STEP_FOLDERS[step]
        return folder if alias is None else folder/alias

    # -- step.json ---------------------------------------------------------------------------

    def _load(self, step):
        """The record of a step, or None when it was never run."""
        path = self.folder(step)/RECORD
        if not path.exists():
            return None
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
            files = [PurePosixPath(f) for f in state["files"]]
            ok = (state["schema_version"] == 1 and isinstance(state["catalogs"], dict)
                  and all(f.parts and ".." not in f.parts and not Path(str(f)).is_absolute() and not Path(str(f)).drive
                          for f in files))
        except (OSError, ValueError, KeyError, TypeError):
            ok = False
        if not ok:
            raise ConfigError(f"{path} is not a valid CataPack record: move this folder away, or choose another "
                              "output folder.")
        return state

    def _save(self, step, state):
        path = self.folder(step)/RECORD
        temporary = path.with_name(f".{RECORD}-{uuid4().hex}")
        try:
            temporary.write_bytes(json.dumps(state, indent=2, ensure_ascii=False).encode())
            _patiently(os.replace, temporary, path)
        finally:
            temporary.unlink(missing_ok=True)

    # -- writing -----------------------------------------------------------------------------

    def protect(self, step, *, overwrite):
        """ConfigError if the step has results that may not be replaced."""
        state = self._load(step)
        if state is not None and (state["catalogs"] or state["files"]) and not overwrite:
            raise ConfigError(f"The {step} step was already run in {self.folder(step)}: use overwrite = true or "
                              "--overwrite to replace it, or another output folder.")
        return state

    def files(self, step):
        """Paths of the files written by a step, which begin() removes."""
        state = self._load(step)
        return [self.folder(step)/name for name in state["files"]] if state else []

    def order(self):
        """Steps that have results, in the order in which they were started."""
        states = {step: self._load(step) for step in STEP_FOLDERS}
        found = {step: state.get("started", 0) for step, state in states.items() if state and state["catalogs"]}
        return sorted(found, key=found.get)

    def changed_after(self, moment):
        """True when a step was started after this time (time.time())."""
        return any((self._load(step) or {}).get("started", 0) > moment for step in STEP_FOLDERS)

    def begin(self, step, *, overwrite):
        """Start a step: refuse existing results, or remove the files of the earlier run."""
        state = self.protect(step, overwrite=overwrite)
        root = self.folder(step)
        root.mkdir(parents=True, exist_ok=True)
        for name in state["files"] if state else ():
            file = root/name
            file.unlink(missing_ok=True)
            for parent in file.parents:
                if parent == root or not parent.is_dir() or any(parent.iterdir()):
                    break
                try:
                    _patiently(remove_folder, parent)
                except OSError:  # open in another program: left empty, publish() fills it again
                    break
        self._save(step, {"schema_version": 1, "step": step, "started": time.time(), "files": [], "catalogs": {}})

    def publish(self, step, alias, write):
        """Call write(empty folder), then move what it wrote in place at once; return the final folder.

        alias names the folder of one catalog; None writes in the folder of the step.
        """
        root, target = self.folder(step), self.folder(step, alias)
        stage = root/f".writing-{uuid4().hex}"
        stage.mkdir()  # not mkdtemp: its folders are private to the user on shared servers
        try:
            write(stage)
            files = sorted(p.relative_to(stage) for p in stage.rglob("*") if p.is_file())
            taken = next((target/f for f in files if (target/f).exists()), None)
            if taken is not None:
                raise ConfigError(f"{taken} exists and was not written by CataPack in this step: move it away, or "
                                  "choose another output folder.")
            # Listed before they are moved: an interruption leaves no file that CataPack does not know.
            state = self._load(step)
            state["files"] += [(target/f).relative_to(root).as_posix() for f in files]
            self._save(step, state)
            if target.exists():
                for f in files:
                    (target/f).parent.mkdir(parents=True, exist_ok=True)
                    _patiently(os.replace, stage/f, target/f)
            else:
                _patiently(os.replace, stage, target)
        finally:
            remove_tree(stage, ignore_errors=True)
        return target

    def record(self, step, alias, *, status, message="", inputs, settings, upstream=None, storage="memory", **details):
        """Write the outcome of one catalog; return its token, which later steps cite as upstream."""
        state, token = self._load(step), uuid4().hex
        state["catalogs"][alias] = {"status": status, "message": message, "token": token, "storage": storage,
                                    "inputs": inputs, "settings": settings, "upstream": upstream or {}, **details}
        self._save(step, state)
        return token

    # -- reading -----------------------------------------------------------------------------

    def done(self, step):
        """{alias: record} of every catalog of a step, or None when it was never run."""
        state = self._load(step)
        return None if state is None else state["catalogs"]

    def links(self, step, alias):
        """(N, 2) row numbers of the pairs saved for one catalog: reference row, comparison row."""
        folder = self.folder(step, alias)
        if step == "align":
            return pd.read_csv(folder/"pairs.csv", usecols=["reference_index", "moving_index"])[
                ["reference_index", "moving_index"]].to_numpy(np.int64)
        columns = ["left_index", "right_index"]
        if (folder/"results.sqlite").exists():  # matched in blocks
            from .disk import DiskMatchResult
            blocks = [b[columns].to_numpy(np.int64) for b in DiskMatchResult(folder).iter_batches()]
            return np.concatenate(blocks) if blocks else np.empty((0, 2), np.int64)
        if (folder/"matches.txt").exists():
            from .io import read_text_table
            return read_text_table(folder/"matches.txt")[columns].to_numpy(np.int64)
        return pd.read_csv(folder/"matches.csv", usecols=columns)[columns].to_numpy(np.int64)

    def failed(self, step):
        """{alias: message} of the catalogs that did not complete a step."""
        return {alias: record["message"] for alias, record in (self.done(step) or {}).items()
                if record["status"] != "done"}

    def usable(self, step, alias, inputs):
        """Record of a completed catalog. ConfigError if it is missing, or if an input or an earlier step changed.

        inputs is {catalog name: fingerprint} for the catalogs the results come from.
        """
        records = self.done(step)
        if records is None:
            raise ConfigError(f"There are no {step} results in {self.directory}: run {step} first.")
        record = records.get(alias)
        if record is None:
            raise ConfigError(f"{alias} has no results in the {step} step of {self.directory}: run {step} again.")
        if record["status"] != "done":
            raise ConfigError(f"{alias}: {step} {record['status']} ({record['message']}).")
        for name, now in inputs.items():
            before = record["inputs"].get(name)
            if before == now:
                continue
            if before is None:
                why = f"{name} was not an input of the {step} step"
            elif before["sha256"] != now["sha256"]:
                why = f"{name} changed after the {step} step"
            else:
                why = f"{name} is read differently from the {step} step (read, id or position roles changed)"
            raise ConfigError(f"{why}: run {step} again.")
        for earlier, token in record["upstream"].items():
            current = (self.done(earlier) or {}).get(alias)
            if current is None or current["token"] != token:
                raise ConfigError(f"{alias}: the {earlier} step was done again after {step}: run {step} again.")
        return record
