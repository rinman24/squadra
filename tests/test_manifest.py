"""Unit tests for the host-side manifest/context I/O (F4, Task #167).

The supervisor injects a read-only ``increment.json`` (the **increment context**: Issue +
Tasks + predecessor states it read host-side) into the bind-mounted ``/work``
before launch, and reads + validates the agent's ``outcome.json`` (the **outcome
manifest**) after exit. The ``(container_exit, manifest_valid, commits)`` triple
the :class:`~squadra.engines.LifecycleEngine` keys on consumes
:func:`~squadra.manifest.read_manifest`'s ``present`` / ``valid`` /
``needs_decision`` projection; the contract here is what G2 produces.
"""

from collections.abc import Callable
import json
import os
from pathlib import Path

import pytest

from squadra import manifest as manifest_module
from squadra.constants import MANIFEST_SIZE_CAP_BYTES
from squadra.domain import IncrementContext, IncrementTask
from squadra.manifest import (
    INCREMENT_CONTEXT_FILENAME,
    MANIFEST_FILENAME,
    ManifestRead,
    read_manifest,
    write_increment_context,
)


@pytest.fixture
def worktree(tmp_path: Path) -> Path:
    """An isolated bind-mount worktree root with its ``.squadra/`` directory."""
    root: Path = tmp_path / "work"
    (root / ".squadra").mkdir(parents=True)
    return root


def _write_manifest(worktree: Path, payload: object) -> None:
    """Write a raw ``outcome.json`` payload (valid JSON) into ``.squadra/``."""
    (worktree / ".squadra" / MANIFEST_FILENAME).write_text(json.dumps(payload), encoding="utf-8")


# --- increment context (host -> agent) --------------------------------------------


def test_write_increment_context_lands_readable_json(worktree: Path) -> None:
    context = IncrementContext(
        issue_id=143,
        title="feat: orchestration cutover",
        tasks=(IncrementTask(task_id=163, title="rewrite run_tick", state="Doing"),),
        predecessor_states={140: "Done", 141: "Done"},
    )
    path: Path = write_increment_context(worktree, context)
    assert path == worktree / ".squadra" / INCREMENT_CONTEXT_FILENAME
    data: dict[str, object] = json.loads(path.read_text(encoding="utf-8"))
    assert data["issue_id"] == 143
    assert data["title"] == "feat: orchestration cutover"
    assert data["tasks"] == [{"task_id": 163, "title": "rewrite run_tick", "state": "Doing"}]
    assert data["predecessor_states"] == {"140": "Done", "141": "Done"}


def test_write_increment_context_creates_the_squadra_dir(tmp_path: Path) -> None:
    worktree: Path = tmp_path / "fresh"
    worktree.mkdir()
    context = IncrementContext(issue_id=1, title="t", tasks=(), predecessor_states={})
    path: Path = write_increment_context(worktree, context)
    assert path.is_file()


# --- outcome manifest (agent -> host) -----------------------------------------


def test_read_manifest_absent_is_not_present(worktree: Path) -> None:
    read: ManifestRead = read_manifest(worktree)
    assert read == ManifestRead(present=False, valid=False, needs_decision=False, manifest=None)


def test_read_manifest_valid_handoff(worktree: Path) -> None:
    _write_manifest(
        worktree,
        {
            "parked_state": "awaiting-pr-approval",
            "pr_title": "feat: cutover",
            "pr_body": "## Summary\nwires the engine",
        },
    )
    read: ManifestRead = read_manifest(worktree)
    assert read.present is True
    assert read.valid is True
    assert read.needs_decision is False
    assert read.manifest is not None
    assert read.manifest.parked_state == "awaiting-pr-approval"
    assert read.manifest.pr_title == "feat: cutover"
    assert read.manifest.pr_body == "## Summary\nwires the engine"


def test_read_manifest_needs_decision_flag(worktree: Path) -> None:
    _write_manifest(worktree, {"parked_state": "needs-decision"})
    read: ManifestRead = read_manifest(worktree)
    assert read.present is True
    assert read.valid is True
    assert read.needs_decision is True
    assert read.manifest is not None
    assert read.manifest.pr_title is None


def test_read_manifest_malformed_json_is_present_but_invalid(worktree: Path) -> None:
    (worktree / ".squadra" / MANIFEST_FILENAME).write_text("{not json", encoding="utf-8")
    read: ManifestRead = read_manifest(worktree)
    assert read.present is True
    assert read.valid is False
    assert read.needs_decision is False
    assert read.manifest is None


def test_read_manifest_missing_parked_state_is_invalid(worktree: Path) -> None:
    _write_manifest(worktree, {"pr_title": "no parked_state"})
    read: ManifestRead = read_manifest(worktree)
    assert read.present is True
    assert read.valid is False
    assert read.manifest is None


def test_read_manifest_unknown_parked_state_is_invalid(worktree: Path) -> None:
    _write_manifest(worktree, {"parked_state": "banana"})
    read: ManifestRead = read_manifest(worktree)
    assert read.present is True
    assert read.valid is False


def test_read_manifest_refuses_the_fleet_only_withdrawn_park(worktree: Path) -> None:
    # The fleet parks a relinquished claim's status as withdrawn; an agent that
    # declares it must not get the clean handoff (a PR) for it.
    _write_manifest(worktree, {"parked_state": "withdrawn", "pr_title": "feat: x"})
    read: ManifestRead = read_manifest(worktree)
    assert read.present is True
    assert read.valid is False


def test_read_manifest_non_object_payload_is_invalid(worktree: Path) -> None:
    _write_manifest(worktree, ["not", "an", "object"])
    read: ManifestRead = read_manifest(worktree)
    assert read.present is True
    assert read.valid is False


# --- what the agent can write there (SQ21, ledger N53) -------------------------

_INVALID = ManifestRead(present=True, valid=False, needs_decision=False, manifest=None)
_VALID_BYTES: bytes = b'{"parked_state": "qa-ready"}'


def _manifest_file(worktree: Path) -> Path:
    """Where the agent's ``outcome.json`` goes."""
    return worktree / ".squadra" / MANIFEST_FILENAME


@pytest.mark.parametrize(
    "raw",
    [
        pytest.param(b'{"parked_state": "qa-ready\xff"}', id="invalid-utf-8"),
        pytest.param(b"[" * 200_000, id="deeply-nested"),
        pytest.param(b'{"parked_state": ' + b"9" * 5_000 + b"}", id="5000-digit-integer"),
        pytest.param(b"", id="empty"),
    ],
)
def test_a_manifest_python_cannot_parse_is_present_but_invalid(worktree: Path, raw: bytes) -> None:
    _manifest_file(worktree).write_bytes(raw)
    assert read_manifest(worktree) == _INVALID


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads a mode-0 file")
def test_a_manifest_the_host_cannot_read_is_present_but_invalid(worktree: Path) -> None:
    _manifest_file(worktree).write_bytes(_VALID_BYTES)
    _manifest_file(worktree).chmod(0)
    assert read_manifest(worktree) == _INVALID


def test_a_manifest_over_its_size_cap_is_present_but_invalid(worktree: Path) -> None:
    # Valid JSON padded with whitespace: only its size is wrong.
    path: Path = _manifest_file(worktree)
    path.write_bytes(_VALID_BYTES.ljust(MANIFEST_SIZE_CAP_BYTES))
    assert read_manifest(worktree).valid is True  # exactly at the size cap

    path.write_bytes(_VALID_BYTES.ljust(MANIFEST_SIZE_CAP_BYTES + 1))
    assert read_manifest(worktree) == _INVALID


def test_a_manifest_that_grows_past_its_size_cap_is_present_but_invalid(
    worktree: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path: Path = _manifest_file(worktree)
    path.write_bytes(_VALID_BYTES)
    real_open: Callable[[Path, str, int], int] = manifest_module.open_agent_written_file

    def _then_grow(workspace: Path, filename: str, size_cap: int) -> int:
        source: int = real_open(workspace, filename, size_cap)
        path.write_bytes(_VALID_BYTES.ljust(size_cap + 1))  # same inode, after the check
        return source

    monkeypatch.setattr(manifest_module, "open_agent_written_file", _then_grow)
    assert read_manifest(worktree) == _INVALID


def test_a_file_swapped_between_the_check_and_the_open_is_refused(
    worktree: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Both files are regular, so the refusal is for the swap, not the file's kind.
    path: Path = _manifest_file(worktree)
    path.write_bytes(_VALID_BYTES)
    other: Path = worktree / "other.json"
    other.write_bytes(_VALID_BYTES)
    real_stat: Callable[..., os.stat_result] = os.stat

    def _then_swap(
        target: str | Path | int, *, dir_fd: int | None = None, follow_symlinks: bool = True
    ) -> os.stat_result:
        seen: os.stat_result = real_stat(target, dir_fd=dir_fd, follow_symlinks=follow_symlinks)
        if target == MANIFEST_FILENAME and other.exists():
            other.replace(path)
        return seen

    monkeypatch.setattr(manifest_module.os, "stat", _then_swap)
    with pytest.raises(OSError, match="changed between the check and the open") as refused:
        manifest_module.open_agent_written_file(worktree, MANIFEST_FILENAME, 1000)
    assert not isinstance(refused.value, manifest_module.NotRegularFileError)


def test_a_manifest_that_is_a_symlink_is_present_but_invalid(
    worktree: Path, tmp_path: Path
) -> None:
    # The link points at a valid manifest on the host: followed, it would be valid.
    bait: Path = tmp_path / "bait" / MANIFEST_FILENAME
    bait.parent.mkdir()
    bait.write_bytes(_VALID_BYTES)
    _manifest_file(worktree).symlink_to(bait)
    assert read_manifest(worktree) == _INVALID


def test_a_manifest_behind_a_symlinked_squadra_dir_is_present_but_invalid(tmp_path: Path) -> None:
    bait: Path = tmp_path / "bait"
    bait.mkdir()
    (bait / MANIFEST_FILENAME).write_bytes(_VALID_BYTES)
    workspace: Path = tmp_path / "linked"
    workspace.mkdir()
    (workspace / ".squadra").symlink_to(bait, target_is_directory=True)
    assert read_manifest(workspace) == _INVALID


def test_a_manifest_that_is_a_fifo_is_present_but_invalid_without_blocking(worktree: Path) -> None:
    os.mkfifo(_manifest_file(worktree))
    assert read_manifest(worktree) == _INVALID


def test_a_manifest_in_a_workspace_that_is_gone_is_absent(tmp_path: Path) -> None:
    assert read_manifest(tmp_path / "gone").present is False
