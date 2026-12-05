"""Dry-run wrappers for the deterministic F3 ResourceAccess seams.

``DryRunCleanup`` / ``DryRunWorkspace`` give :class:`squadra.cleanup.CleanupAccess`
and :class:`squadra.workspace.WorkspaceAccess` the same ``ReadOnlyBoard`` treatment
the board seam gets (ADR-0002 decision 8): every mutation on these seams
(deleting a quarantine ref, removing a workspace, tearing a project down,
fetching the target remote, making a workspace) is absorbed — it logs a
``[dry-run] WOULD …`` line and performs no side effect, returning the optimistic
"it would have worked" result. The one read, ``WorkspaceAccess.read_base``,
passes through, so a dry-run claim reports the base commit ``FLEET_HOME`` holds
now (without the fetch a real claim runs first). A dry-run tick therefore
physically cannot mutate git, docker, or the filesystem through these seams.
"""

from datetime import UTC, datetime
from pathlib import Path

from squadra.cleanup import CleanupAccess, CleanupResult
from squadra.workspace import BaseCommit, WorkspaceAccess, WorkspaceCreateResult, quarantine_ref

# git's null object id: a dry run's stand-in base when nothing was fetched yet.
_NULL_BASE: BaseCommit = BaseCommit("0" * 40)


def _log(message: str) -> None:
    """Emit one timestamped supervisor log line (matches ``supervisor._log``)."""
    stamp: str = datetime.now(UTC).isoformat(timespec="seconds")
    print(f"[{stamp}] supervisor: {message}")


class DryRunCleanup:
    """``CleanupAccess`` decorator that physically cannot mutate git, docker or the disk.

    Every operation logs the action a real finalize WOULD have performed and
    does nothing — dry-run safety is this boundary, not a flag threaded through
    finalize. The wrapped ``inner`` is never called, so a write cannot leak past
    this class while dry-run is active.
    """

    def __init__(self, inner: CleanupAccess) -> None:
        """Wrap ``inner``, absorbing every cleanup mutation."""
        self._inner = inner

    def delete_quarantine(self, item_id: int, attempt: int) -> bool:
        """Absorb the ref deletion, logging the would-be ``git update-ref -d``."""
        _log(f"[dry-run] WOULD delete quarantine ref {quarantine_ref(item_id, attempt)}")
        return True

    def remove_workspace(self, workspace: Path) -> bool:
        """Absorb the workspace removal, logging it."""
        _log(f"[dry-run] WOULD remove workspace {workspace}")
        return True

    def compose_down(self, project: str) -> bool:
        """Absorb the teardown, logging the would-be ``docker compose down -v``."""
        _log(f"[dry-run] WOULD compose down -v project '{project}'")
        return True

    def finalize(self, item_id: int, attempt: int, workspace: Path, project: str) -> CleanupResult:
        """Absorb the full cleanup sequence, logging each would-be step."""
        return CleanupResult(
            quarantine_deleted=self.delete_quarantine(item_id, attempt),
            workspace_removed=self.remove_workspace(workspace),
            compose_down=self.compose_down(project),
        )


class DryRunWorkspace:
    """``WorkspaceAccess`` decorator that physically cannot mutate git or the disk.

    ``read_base`` passes through (a ``rev-parse`` in ``FLEET_HOME``); ``fetch_base``
    logs the would-be fetch and answers with that read; ``create`` logs the
    would-be clone and makes nothing.
    """

    def __init__(self, inner: WorkspaceAccess) -> None:
        """Wrap ``inner``, passing its read through and absorbing its mutations."""
        self._inner = inner

    def read_base(self, base_branch: str) -> BaseCommit | None:
        """Pass the read through to the wrapped adapter."""
        return self._inner.read_base(base_branch)

    def fetch_base(self, base_branch: str) -> BaseCommit | None:
        """Absorb the fetch, logging it; return the base commit ``FLEET_HOME`` holds now.

        When ``FLEET_HOME`` has never fetched ``origin/<base_branch>``, the plan
        goes on with git's null object id as a stand-in, so a dry run still
        reports the claim it would make. Nothing persists it: every write a
        dry run would make with it is absorbed too.
        """
        _log(f"[dry-run] WOULD fetch origin; reading origin/{base_branch} as it stands")
        base: BaseCommit | None = self._inner.read_base(base_branch)
        if base is None:
            _log(f"[dry-run] origin/{base_branch} not fetched yet; planning with a null base")
            return _NULL_BASE
        return base

    def create(self, branch: str, workspace: Path, base: BaseCommit) -> WorkspaceCreateResult:
        """Absorb the create, logging the would-be clone."""
        _log(f"[dry-run] WOULD create workspace {workspace} on branch '{branch}' at {base.sha}")
        return WorkspaceCreateResult(created=True, branch=branch)
