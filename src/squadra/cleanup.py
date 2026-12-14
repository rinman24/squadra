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
Finalize deletes every quarantine ref of the Increment instead, one ``update-ref
-d`` per Attempt's ref under :func:`~squadra.workspace.quarantine_prefix`: the
Increment's PR has merged, so no Attempt's kept commits are needed any more.
Otherwise quarantine refs stay until a human deletes them (SQ7g0's ruling), with
one exception: the claim retires the one ref an earlier claim left under the
attempt number it is about to use (:meth:`CleanupAccess.retire_quarantine_ref`),
since that ref would otherwise be read as the new Attempt's. The import never
deletes one (Juval, ledger N52).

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
from squadra.workspace import GitRun, quarantine_prefix, quarantine_ref, run_git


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
    """Deterministic retirement of an Increment's quarantine refs / workspace / sandbox."""

    def delete_quarantine(self, item_id: int) -> bool:
        """Delete every quarantine ref of the Increment in ``FLEET_HOME``; ``False`` on failure."""
        ...

    def retire_quarantine_ref(self, item_id: int, attempt: int) -> bool:
        """Delete the one quarantine ref ``(item_id, attempt)`` at a claim; ``False`` on failure."""
        ...

    def remove_workspace(self, workspace: Path) -> bool:
        """Remove the Attempt's workspace without following symlinks; ``False`` on failure."""
        ...

    def compose_down(self, project: str) -> bool:
        """``docker compose down -v`` the leftover project; ``False`` on failure."""
        ...

    def finalize(self, item_id: int, workspace: Path, project: str) -> CleanupResult:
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
    :func:`_run_quiet`. ``list_refs`` is the git runner whose output is read
    (listing the Increment's quarantine refs). ``fleet_home`` is the repo
    squadra operates on (the ``git -C`` target for the quarantine refs).
    ``remove_tree`` is the disk seam.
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
        list_refs: GitRun = run_git,
    ) -> None:
        """Bind the cleaner to its repo root, command runners, a disk remover and a teardown."""
        self._fleet_home = str(fleet_home)
        self._run = run
        self._remove_tree = remove_tree
        self._teardown: Callable[[str], bool] = teardown
        self._list_refs = list_refs

    def delete_quarantine(self, item_id: int) -> bool:
        """Delete every ``refs/squadra/quarantine/<item>/*`` with ``git update-ref -d``.

        Lists the refs under the Increment's prefix (the trailing slash keeps
        item 70's refs out of item 7's), then deletes each. None at all is a
        success; a failed listing or any failed delete is ``False``, and every
        ref is still tried.
        """
        listed = self._list_refs(
            host_git_argv(
                "for-each-ref",
                "--format=%(refname)",
                quarantine_prefix(item_id),
                work_dir=self._fleet_home,
            )
        )
        if listed.returncode != 0:
            return False
        deleted: list[bool] = [
            self._run(host_git_argv("update-ref", "-d", ref, work_dir=self._fleet_home)) == 0
            for ref in listed.stdout.split()
        ]
        return all(deleted)

    def retire_quarantine_ref(self, item_id: int, attempt: int) -> bool:
        """``update-ref -d`` the Attempt's quarantine ref before its claim (absent: a success).

        The claim's, not the import's: an attempt number can be claimed more
        than once, and the claim is the one moment the host knows which number
        it uses, so a ref an earlier claim left under it is never read as the
        new Attempt's, and a later tick's import never destroys a kept ref.
        """
        ref: str = quarantine_ref(item_id, attempt)
        return self._run(host_git_argv("update-ref", "-d", ref, work_dir=self._fleet_home)) == 0

    def remove_workspace(self, workspace: Path) -> bool:
        """Remove the workspace directory, never following a symlink."""
        return self._remove_tree(workspace)

    def compose_down(self, project: str) -> bool:
        """Tear the leftover compose project down with volumes, through the shared verb."""
        return self._teardown(project)

    def finalize(self, item_id: int, workspace: Path, project: str) -> CleanupResult:
        """Run delete-quarantine → remove-workspace → compose-down, best-effort.

        The steps run unconditionally and independently (a failure in one does
        not abort the rest) so a single stuck artifact cannot strand the others;
        the per-step booleans let the orchestrator retry only what failed.
        """
        quarantine_deleted: bool = self.delete_quarantine(item_id)
        workspace_removed: bool = self.remove_workspace(workspace)
        compose_down: bool = self.compose_down(project)
        return CleanupResult(
            quarantine_deleted=quarantine_deleted,
            workspace_removed=workspace_removed,
            compose_down=compose_down,
        )
