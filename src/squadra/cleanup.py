"""The deterministic cleanup ResourceAccess seam (Resource = git + docker compose + disk).

``CleanupAccess`` is the contract finalize depends on to retire a merged increment:
the supervisor already knows the merged Attempt (it opened the PR;
``completed_pr_url`` returned a URL), so cleanup is a pure, deterministic
sequence of git/compose/disk steps — **no LLM** (ADR-0002 decision 4). This
replaces the headless ``/cleanup-merged-branches`` claude call (``ClaudeCleanup``),
removing the ``finalize → claude`` coupling so the auth-probe guards the claim
path only and the fleet makes exactly one claude call (the contained runner).

``remove_workspace`` is also the only end-of-Attempt disposal for the exits short
of finalize (retry, escalate, relinquish): a workspace is removed, never archived
(SQ7g0's ruling, ledger N42). It removes the directory without following
symlinks, so a link the agent planted pointing out of the workspace removes the
link, never its target. The Attempt's branch never exists in ``FLEET_HOME`` (the
workspace is a standalone repository), so cleanup never runs ``git branch -D``
there: that would fail every tick, or delete a human's branch of the same name.
It deletes the Attempt's quarantine ref instead (``update-ref -d``, which exits
0 on an absent ref).

The compose project is torn down through the one teardown verb,
:meth:`squadra.sandbox.SandboxAccess.teardown` (``teardown(project)``), shared
with the sandbox exits, so how a project is torn down is decided in one place
(Juval, ledger N45).

``DeterministicCleanup`` is the concrete adapter. The git command runner
is injected as a constructor seam (mirroring ``AzCliAdo.run`` in
:mod:`squadra.board`), so unit and contract tests drive it against a fake — no
live git or docker daemon is required. The dry-run wrapper lives alongside in
:mod:`squadra.dry_run` so a finalize tick physically cannot mutate.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
import shutil
import subprocess
from typing import Protocol

from squadra.git_host import host_git_argv
from squadra.workspace import quarantine_ref


@dataclass(frozen=True, slots=True)
class CleanupResult:
    """The per-step outcome of one deterministic finalize cleanup.

    Each field reports whether that step succeeded. The steps are best-effort
    and independent: a failed workspace removal does not abort the rest of the
    sequence (a leftover workspace must not block tearing the project down), so a
    partial-failure result is normal — the orchestrator retries on a later tick.
    """

    quarantine_deleted: bool
    workspace_removed: bool
    compose_down: bool


class CleanupAccess(Protocol):
    """Deterministic retirement of an Attempt's quarantine ref / workspace / sandbox."""

    def delete_quarantine(self, item_id: int, attempt: int) -> bool:
        """Delete the Attempt's quarantine ref in ``FLEET_HOME``; ``False`` on failure."""
        ...

    def remove_workspace(self, workspace: Path) -> bool:
        """Remove the Attempt's workspace without following symlinks; ``False`` on failure."""
        ...

    def compose_down(self, project: str) -> bool:
        """``docker compose down -v`` the leftover project; ``False`` on failure."""
        ...

    def finalize(self, item_id: int, attempt: int, workspace: Path, project: str) -> CleanupResult:
        """Run the full deterministic cleanup sequence, returning per-step outcomes."""
        ...


def _run_quiet(args: Sequence[str], cwd: Path | None = None) -> int:
    """Run a command, discarding output; return its exit code."""
    completed: subprocess.CompletedProcess[bytes] = subprocess.run(
        list(args), capture_output=True, check=False, cwd=cwd
    )
    return completed.returncode


def remove_tree_no_follow(path: Path) -> bool:
    """Remove ``path`` without following symlinks; ``True`` when nothing is left.

    A symlink (``path`` itself or anything inside it) is unlinked, never
    followed, so its target is untouched; ``shutil.rmtree`` refuses a symlinked
    root and uses its fd-based walk inside. An absent path is already removed.
    """
    try:
        if path.is_symlink() or path.is_file():
            path.unlink()
        elif path.is_dir():
            shutil.rmtree(path)
    except OSError:
        return False
    return not (path.exists() or path.is_symlink())


class DeterministicCleanup:
    """``CleanupAccess`` backed by git + ``docker compose`` + the disk, no LLM.

    The command runner is injected so tests drive a fake; in production it is
    :func:`_run_quiet`. ``fleet_home`` is the repo squadra operates on (the
    ``git -C`` target for the quarantine ref). ``remove_tree`` is the disk seam.
    ``teardown`` is the shared project teardown verb, required so no default
    can drift from it: in production the tick's
    :class:`~squadra.sandbox.ComposeSandbox`'s ``teardown``.
    """

    def __init__(
        self,
        fleet_home: str | Path,
        run: Callable[[Sequence[str]], int] = _run_quiet,
        remove_tree: Callable[[Path], bool] = remove_tree_no_follow,
        *,
        teardown: Callable[[str], bool],
    ) -> None:
        """Bind the cleaner to its repo root, a command runner, a disk remover and a teardown."""
        self._fleet_home = str(fleet_home)
        self._run = run
        self._remove_tree = remove_tree
        self._teardown: Callable[[str], bool] = teardown

    def delete_quarantine(self, item_id: int, attempt: int) -> bool:
        """Delete the Attempt's quarantine ref with ``git update-ref -d`` (absent: exit 0)."""
        ref: str = quarantine_ref(item_id, attempt)
        return self._run(host_git_argv("update-ref", "-d", ref, work_dir=self._fleet_home)) == 0

    def remove_workspace(self, workspace: Path) -> bool:
        """Remove the workspace directory, never following a symlink."""
        return self._remove_tree(workspace)

    def compose_down(self, project: str) -> bool:
        """Tear the leftover compose project down with volumes, through the shared verb."""
        return self._teardown(project)

    def finalize(self, item_id: int, attempt: int, workspace: Path, project: str) -> CleanupResult:
        """Run delete-quarantine → remove-workspace → compose-down, best-effort.

        The steps run unconditionally and independently (a failure in one does
        not abort the rest) so a single stuck artifact cannot strand the others;
        the per-step booleans let the orchestrator retry only what failed.
        """
        quarantine_deleted: bool = self.delete_quarantine(item_id, attempt)
        workspace_removed: bool = self.remove_workspace(workspace)
        compose_down: bool = self.compose_down(project)
        return CleanupResult(
            quarantine_deleted=quarantine_deleted,
            workspace_removed=workspace_removed,
            compose_down=compose_down,
        )
