"""Unit tests for the F3 dry-run wrappers (write-blocking, log-only).

The ``DryRunCleanup`` / ``DryRunWorkspace`` wrappers mirror the supervisor's
``ReadOnlyBoard`` boundary: every mutating operation is absorbed — it logs a
``[dry-run] WOULD …`` line and performs no side effect — so a dry-run tick
physically cannot delete a quarantine ref, remove or make a workspace, fetch, or
tear a project down. These tests prove the wrappers never reach their wrapped
inner Access's mutations (a recording fake that would record any leak), that
each emits a ``[dry-run] WOULD`` line, and that the one read passes through.
"""

from pathlib import Path

import pytest

from squadra.cleanup import CleanupResult
from squadra.dry_run import DryRunCleanup, DryRunWorkspace
from squadra.workspace import WorkspaceCreateResult
from tests.helpers.cleanup_fakes import FakeCleanup
from tests.helpers.workspace_fakes import FAKE_BASE, FakeWorkspace

# --- DryRunCleanup ------------------------------------------------------------


def _assert_untouched(inner: FakeCleanup) -> None:
    assert inner.deleted_quarantines == []
    assert inner.removed_workspaces == []
    assert inner.composed_down == []
    assert inner.deleted_refs == []


def test_dry_run_cleanup_finalize_mutates_nothing(capsys: pytest.CaptureFixture[str]) -> None:
    inner = FakeCleanup()
    dry = DryRunCleanup(inner)
    result: CleanupResult = dry.finalize(1, Path("/ws/x"), "x")
    # reports a fully-successful would-be cleanup without touching the inner
    assert result == CleanupResult(
        quarantine_deleted=True, workspace_removed=True, compose_down=True
    )
    _assert_untouched(inner)
    out: str = capsys.readouterr().out
    assert "[dry-run] WOULD delete every quarantine ref under refs/squadra/quarantine/1/" in out


@pytest.mark.parametrize(
    ("op", "args"),
    [
        ("delete_quarantine", (1,)),
        ("remove_workspace", (Path("/ws/x"),)),
        ("compose_down", ("x",)),
        ("delete_quarantine_ref", (1, 2)),
    ],
)
def test_dry_run_cleanup_each_op_logs_and_returns_true(
    op: str, args: tuple[object, ...], capsys: pytest.CaptureFixture[str]
) -> None:
    inner = FakeCleanup()
    dry = DryRunCleanup(inner)
    assert getattr(dry, op)(*args) is True
    _assert_untouched(inner)
    assert "[dry-run] WOULD" in capsys.readouterr().out


def test_dry_run_cleanup_absorbs_the_claims_ref_delete(capsys: pytest.CaptureFixture[str]) -> None:
    inner = FakeCleanup()
    assert DryRunCleanup(inner).delete_quarantine_ref(7, 1) is True
    _assert_untouched(inner)
    assert "[dry-run] WOULD delete quarantine ref refs/squadra/quarantine/7/1" in (
        capsys.readouterr().out
    )


# --- DryRunWorkspace ------------------------------------------------------------


def test_dry_run_workspace_create_mutates_nothing(capsys: pytest.CaptureFixture[str]) -> None:
    inner = FakeWorkspace()
    dry = DryRunWorkspace(inner)
    result: WorkspaceCreateResult = dry.create("feat/x", Path("/ws/x"), FAKE_BASE)
    assert result == WorkspaceCreateResult(created=True, branch="feat/x")
    assert inner.created == []
    assert "[dry-run] WOULD create workspace /ws/x" in capsys.readouterr().out


def test_dry_run_workspace_fetch_is_absorbed_and_reads_the_base_as_it_stands(
    capsys: pytest.CaptureFixture[str],
) -> None:
    inner = FakeWorkspace()
    dry = DryRunWorkspace(inner)
    assert dry.fetch_base("main") == FAKE_BASE
    assert inner.fetched == []
    assert "[dry-run] WOULD fetch origin" in capsys.readouterr().out


def test_dry_run_workspace_read_base_passes_through() -> None:
    assert DryRunWorkspace(FakeWorkspace(base=None)).read_base("main") is None
    assert DryRunWorkspace(FakeWorkspace()).read_base("main") == FAKE_BASE
