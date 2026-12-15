"""The ``CleanupAccess`` conformance suite (deterministic, LLM-free).

Runs against BOTH the real :class:`squadra.cleanup.DeterministicCleanup` (driven
by a recording command runner — no live git/docker) and an in-memory
:class:`tests.helpers.cleanup_fakes.FakeCleanup`, via the parametrized ``cleanup``
fixture. Any implementation that passes this suite satisfies the seam contract:
finalize is a deterministic, best-effort sequence of git/docker/disk operations
with a per-step result, and never an LLM call.
"""

from pathlib import Path

from squadra.cleanup import CleanupAccess, CleanupResult

# cleanup is provided by tests/contract/conftest.py (parametrized over the real
# DeterministicCleanup and FakeCleanup)


def test_finalize_reports_all_steps_succeeding(cleanup: CleanupAccess) -> None:
    result: CleanupResult = cleanup.finalize(
        item_id=1, workspace=Path("/ws/increment-1"), project="increment-1"
    )
    assert result == CleanupResult(
        quarantine_deleted=True, workspace_removed=True, compose_down=True
    )


def test_delete_quarantine_roundtrips_success(cleanup: CleanupAccess) -> None:
    assert cleanup.delete_quarantine(2) is True


def test_remove_workspace_roundtrips_success(cleanup: CleanupAccess) -> None:
    assert cleanup.remove_workspace(Path("/ws/increment-2")) is True


def test_compose_down_roundtrips_success(cleanup: CleanupAccess) -> None:
    assert cleanup.compose_down("increment-2") is True


def test_delete_quarantine_ref_roundtrips_success(cleanup: CleanupAccess) -> None:
    assert cleanup.delete_quarantine_ref(2, 1) is True
