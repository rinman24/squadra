"""Host-side manifest/context I/O for the commit-only handoff (ADR-0002 §§1–2).

Two bind-mounted JSON files under the workspace's ``.squadra/`` carry the
host↔agent exchange the credential-free agent cannot perform over the board:

- **increment context** (``increment.json``) — written host-side *before* launch
  (:func:`write_increment_context`): the increment's Issue + Tasks + predecessor states
  the supervisor read for the agent, since the contained agent has no board.
- **outcome manifest** (``outcome.json``) — written by the agent as its final
  act, read + validated host-side *after* exit (:func:`read_manifest`). It is the
  *intent* half of the ``(container_exit, manifest_valid, commits)`` completion
  triple the :class:`~squadra.engines.LifecycleEngine` keys on.

A third file, the **bundle** (``commits.bundle``, :func:`bundle_path`), is how the
agent hands its commits over (2b, ledger N43): the host never reads it here, only
copies it without following symlinks and imports it into the Attempt's quarantine
ref (:meth:`squadra.workspace.BundleWorkspaceAccess.import_commits`).

The agent owns ``.squadra/``, so the host trusts neither the kind nor the size of
the two files it reads there: both are opened by :func:`open_agent_written_file`, which
follows no symlink, takes only a regular file and refuses one over its size cap.

This module owns only the file I/O + schema validation; the orchestration that
turns a :class:`ManifestRead` into engine facts (F4 ``run_tick``) lives in
:mod:`squadra.supervisor`. Manifest reads never raise — a missing, refused,
malformed, or schema-invalid manifest is *information* (a crash edge), not an exception, so the
result distinguishes ``present`` from ``valid`` for the triple.
"""

from collections.abc import Mapping
from dataclasses import dataclass
import json
import os
from pathlib import Path
import stat
from typing import Final, cast

from squadra.constants import MANIFEST_SIZE_CAP_BYTES
from squadra.domain import IncrementContext, OutcomeManifest

MANIFEST_FILENAME: Final[str] = "outcome.json"
INCREMENT_CONTEXT_FILENAME: Final[str] = "increment.json"
# ``.squadra/commits.bundle``: the agent's git bundle of the Attempt's branch from
# its base commit, the only way its commits reach the host (2b, ledger N43; name
# by Eric, N50). The host's copy in ``fleet_root/<item>/`` keeps the same name.
BUNDLE_FILENAME: Final[str] = "commits.bundle"
_SQUADRA_DIR: Final[str] = ".squadra"

# The parked states a valid manifest may declare; ``needs-decision`` is the one
# that routes to the no-PR decision park. Its own tuple, not an alias of
# ``status.PARKED_STATES``: ``withdrawn`` is a park only the fleet sets (when it
# relinquishes a claim), so it is not an outcome an agent can declare.
MANIFEST_PARKED_STATES: Final[tuple[str, ...]] = (
    "needs-decision",
    "qa-ready",
    "awaiting-pr-approval",
    "failed",
)
_NEEDS_DECISION: Final[str] = "needs-decision"

_DIR_FLAGS: Final[int] = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
# O_NONBLOCK: opening a FIFO the agent planted must never block the tick.
_FILE_FLAGS: Final[int] = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
_READ_CHUNK: Final[int] = 1 << 16


@dataclass(frozen=True, slots=True)
class ManifestRead:
    """The host's projection of an ``outcome.json`` read — the triple's intent half.

    ``present`` — false only when the file is absent; a refused or unreadable one
    counts as present; ``valid`` — it parses and satisfies the
    schema; ``needs_decision`` — a valid manifest whose ``parked_state`` is
    ``needs-decision``. ``manifest`` is the parsed :class:`OutcomeManifest` when
    ``valid`` (else ``None``). A present-but-invalid read (a refused or unreadable
    file, malformed JSON, missing or unknown ``parked_state``) is a crash edge,
    never an exception.
    """

    present: bool
    valid: bool
    needs_decision: bool
    manifest: OutcomeManifest | None


def manifest_read_as_json(read: ManifestRead) -> dict[str, object]:
    """Return what the host read of an ``outcome.json`` as JSON data, for the exit record.

    Owned here so a change to the agent's outcome contract stops at this module
    (Juval, ``2026-12-17-juval-sq7g2b-exit-record``). The agent's text is carried
    as data, JSON-escaped and within the manifest's size cap; the tick never
    reads it back.
    """
    manifest: OutcomeManifest | None = read.manifest
    return {
        "present": read.present,
        "valid": read.valid,
        "needs_decision": read.needs_decision,
        "manifest": (
            None
            if manifest is None
            else {
                "parked_state": manifest.parked_state,
                "pr_title": manifest.pr_title,
                "pr_body": manifest.pr_body,
                "qa_path": manifest.qa_path,
            }
        ),
    }


def manifest_path(workspace: Path) -> Path:
    """Return the Attempt's workspace's ``.squadra/outcome.json`` path."""
    return workspace / _SQUADRA_DIR / MANIFEST_FILENAME


def increment_context_path(workspace: Path) -> Path:
    """Return the Attempt's workspace's ``.squadra/increment.json`` path."""
    return workspace / _SQUADRA_DIR / INCREMENT_CONTEXT_FILENAME


def bundle_path(workspace: Path) -> Path:
    """Return the Attempt's workspace's ``.squadra/commits.bundle`` path."""
    return workspace / _SQUADRA_DIR / BUNDLE_FILENAME


def write_increment_context(workspace: Path, context: IncrementContext) -> Path:
    """Write the read-only host→agent ``increment.json`` into the workspace's ``.squadra/``.

    Creates the ``.squadra/`` directory if needed and returns the written path.
    Predecessor-state map keys are serialized as strings (JSON object keys).
    """
    path: Path = increment_context_path(workspace)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload: dict[str, object] = {
        "issue_id": context.issue_id,
        "title": context.title,
        "tasks": [
            {"task_id": task.task_id, "title": task.title, "state": task.state}
            for task in context.tasks
        ],
        "predecessor_states": {
            str(item_id): state for item_id, state in context.predecessor_states.items()
        },
    }
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path


class NotRegularFileError(OSError):
    """What an agent left at a file's path in ``.squadra/`` is not a regular file."""


class OverSizeCapError(Exception):
    """A file in ``.squadra/`` is over its size cap; ``size`` is its reported size.

    Not an ``OSError``, so a caller names it apart from every other refusal.
    """

    def __init__(self, size: int) -> None:
        """Record the size the file reported."""
        super().__init__(f"{size} bytes is over the size cap")
        self.size = size


def open_agent_written_file(workspace: Path, filename: str, size_cap: int) -> int:
    """Open ``.squadra/<filename>`` in ``workspace`` for reading, following no link.

    Returns a descriptor the caller closes. Every component under the host-made
    ``workspace`` (the workspace itself, ``.squadra``, the file) is opened
    relative to its parent with ``O_NOFOLLOW``, so a symlink the agent planted at
    any of them is refused and its target never opened. The file must be a
    regular file, checked before it is opened and again on the open descriptor
    (the same inode both times), so a FIFO, a device or a swapped file is refused
    too.

    Raises ``FileNotFoundError`` when it is absent anywhere along the path,
    :class:`OverSizeCapError` when its reported size is over ``size_cap`` (exactly
    at it is accepted; a sparse file reports its full size), and any other
    ``OSError`` when it is refused or can't be opened. A file can still grow after
    this check, so a caller also counts what it reads.
    """
    opened: list[int] = []
    try:
        opened.append(os.open(workspace, _DIR_FLAGS))
        opened.append(os.open(_SQUADRA_DIR, _DIR_FLAGS, dir_fd=opened[-1]))
        seen: os.stat_result = os.stat(filename, dir_fd=opened[-1], follow_symlinks=False)
        if not stat.S_ISREG(seen.st_mode):
            raise NotRegularFileError(filename)
        opened.append(os.open(filename, _FILE_FLAGS, dir_fd=opened[-1]))
        held: os.stat_result = os.fstat(opened[-1])
        if (held.st_dev, held.st_ino) != (seen.st_dev, seen.st_ino):
            raise OSError(f"{filename} changed between the check and the open")
        if not stat.S_ISREG(held.st_mode):
            raise NotRegularFileError(filename)
        if held.st_size > size_cap:
            raise OverSizeCapError(held.st_size)
        return opened.pop()
    finally:
        for descriptor in reversed(opened):
            os.close(descriptor)


def read_manifest(workspace: Path) -> ManifestRead:
    """Read + validate the agent's ``outcome.json``; never raises.

    Distinguishes the triple's intent states: absent (``present=False``),
    present-but-invalid (a symlink or anything but a regular file, a file over
    :data:`~squadra.constants.MANIFEST_SIZE_CAP_BYTES`, one the host can't read,
    invalid UTF-8, malformed JSON or JSON Python won't parse, a non-object
    payload, a missing or unknown ``parked_state``), and valid (a known
    ``parked_state``, with ``needs_decision`` set when it is ``needs-decision``).
    """
    try:
        # ValueError covers JSONDecodeError, UnicodeDecodeError and an integer
        # over Python's digit limit; RecursionError, deeply nested JSON.
        data: object = json.loads(_read_manifest_bytes(workspace).decode("utf-8"))
    except FileNotFoundError:
        return ManifestRead(present=False, valid=False, needs_decision=False, manifest=None)
    except (OSError, OverSizeCapError, ValueError, RecursionError):
        return ManifestRead(present=True, valid=False, needs_decision=False, manifest=None)
    if not isinstance(data, dict):
        return ManifestRead(present=True, valid=False, needs_decision=False, manifest=None)
    return _validate(cast("Mapping[str, object]", data))


def _read_manifest_bytes(workspace: Path) -> bytes:
    """Read ``outcome.json`` up to its size cap; raises as :func:`open_agent_written_file` does."""
    source: int = open_agent_written_file(workspace, MANIFEST_FILENAME, MANIFEST_SIZE_CAP_BYTES)
    try:
        raw: bytearray = bytearray()
        while chunk := os.read(source, _READ_CHUNK):
            raw += chunk
            if len(raw) > MANIFEST_SIZE_CAP_BYTES:
                raise OverSizeCapError(len(raw))
        return bytes(raw)
    finally:
        os.close(source)


def _validate(data: Mapping[str, object]) -> ManifestRead:
    """Project a parsed JSON object onto a present, schema-checked manifest read."""
    parked_state: object = data.get("parked_state")
    if not isinstance(parked_state, str) or parked_state not in MANIFEST_PARKED_STATES:
        return ManifestRead(present=True, valid=False, needs_decision=False, manifest=None)
    manifest = OutcomeManifest(
        parked_state=parked_state,
        pr_title=_optional_str(data, "pr_title"),
        pr_body=_optional_str(data, "pr_body"),
        qa_path=_optional_str(data, "qa_path"),
    )
    return ManifestRead(
        present=True,
        valid=True,
        needs_decision=parked_state == _NEEDS_DECISION,
        manifest=manifest,
    )


def _optional_str(data: Mapping[str, object], key: str) -> str | None:
    """Return a string field, or ``None`` when absent/null/not-a-string."""
    value: object = data.get(key)
    return value if isinstance(value, str) else None
