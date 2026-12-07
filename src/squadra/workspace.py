"""The Workspace ResourceAccess seam (Resource = an Attempt's Workspace).

A **Workspace** is the git repository an Attempt's agent works in, mounted in its
sandbox as ``/work`` (GLOSSARY). The host makes it at the claim and the agent
owns it from launch on: no host-side git op runs in it after that (ADR-0002 §2,
SQ7g addendum). It is a standalone repository, never a linked worktree of
``FLEET_HOME``: a linked worktree shares ``FLEET_HOME``'s config, refs and
objects, so under the agent's mount git either cannot find its git dir or, with
``FLEET_HOME/.git`` mounted, writes ``FLEET_HOME``'s config (ledger N41).

``WorkspaceAccess`` is the contract the supervisor uses at the claim, in a fixed
order: :meth:`~WorkspaceAccess.fetch_base` fetches the target remote and resolves
the Attempt's **base commit**, the supervisor records that base commit host-side
(``TickSeams.write_base_commit``), and only then :meth:`~WorkspaceAccess.create`
makes the workspace at it. So a workspace exists only if its Attempt's base
commit was recorded first. Removing a workspace is cleanup's
(:meth:`squadra.cleanup.CleanupAccess.remove_workspace`).

``BundleWorkspaceAccess`` is the concrete adapter, named for 2b's transport (the
agent hands its commits over as a bundle, ledger N43); the import itself arrives
with SQ7g2. Its git runner is injected (mirroring ``AzCliAdo.run``) so unit and
contract tests drive it against fakes. Its fetch authenticates through
:mod:`squadra.remote_auth` with the credential the supervisor's preflight probes
(:class:`squadra.repo.TargetRemote`). The dry-run wrapper lives in
:mod:`squadra.dry_run`.

The **quarantine ref** that will hold an Attempt's imported commits in
``FLEET_HOME`` is built by one function, :func:`quarantine_ref`.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
import re
import shutil
import subprocess
from typing import Final, Protocol

from squadra.git_host import host_git_argv
from squadra.remote_auth import RemoteCredential, remote_git_argv

# A full object name: SHA-1 (40 hex) or SHA-256 (64 hex), lowercase as git prints it.
_FULL_SHA: Final[re.Pattern[str]] = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")


@dataclass(frozen=True, slots=True)
class BaseCommit:
    """The base commit: a Whole Value, never a ref name.

    The commit ``origin/<base_branch>`` resolved to in ``FLEET_HOME`` at the
    claim's fetch. The Attempt's workspace is made at it, and the Attempt's
    commits are ``base_commit..tip``. One per Attempt; each claim records its
    own. Not the base ref, which is a name that moves. Construction refuses
    anything but a full object name, so a ref name such as ``origin/main`` can
    never stand in for it.
    """

    sha: str

    def __post_init__(self) -> None:
        """Refuse anything but a full, lowercase object name."""
        if _FULL_SHA.fullmatch(self.sha) is None:
            raise ValueError(f"a base commit is a full object name, got {self.sha!r}")


def quarantine_ref(item_id: int, attempt: int) -> str:
    """Return the Attempt's quarantine ref in ``FLEET_HOME``.

    ``refs/squadra/quarantine/<item>/<attempt>``: keyed by Attempt, not
    Increment, so a stale ref from Attempt n can't pass Attempt n+1's
    verification. Commits are pushed from it, never "released" or "promoted".
    """
    return f"refs/squadra/quarantine/{item_id}/{attempt}"


@dataclass(frozen=True, slots=True)
class WorkspaceCreateResult:
    """The outcome of one workspace creation.

    ``created`` reports whether the workspace now exists on ``branch`` at the
    base commit with no remotes; ``branch`` echoes the Attempt's branch for the
    orchestrator's bookkeeping.
    """

    created: bool
    branch: str


class WorkspaceAccess(Protocol):
    """Resolve an Attempt's base commit, and make its workspace at it."""

    def read_base(self, base_branch: str) -> BaseCommit | None:
        """Read what ``origin/<base_branch>`` resolves to in ``FLEET_HOME`` now (no fetch)."""
        ...

    def fetch_base(self, base_branch: str) -> BaseCommit | None:
        """Fetch the target remote, then return ``origin/<base_branch>``'s commit."""
        ...

    def create(self, branch: str, workspace: Path, base: BaseCommit) -> WorkspaceCreateResult:
        """Make the Attempt's workspace at ``workspace``, on ``branch`` at ``base``."""
        ...


GitRun = Callable[[Sequence[str]], "subprocess.CompletedProcess[str]"]


def _run_git(args: Sequence[str]) -> "subprocess.CompletedProcess[str]":
    """Run a git argv, capturing output; never raises on a non-zero exit."""
    return subprocess.run(list(args), capture_output=True, text=True, check=False)


def _remove_partial(workspace: Path) -> None:
    """Remove a workspace the create itself half-made (before any agent had it).

    Best-effort: an ``OSError`` is swallowed, since the create is already
    failing closed; the leftover is reported by the next create's refusal of an
    existing path.
    """
    try:
        if workspace.is_symlink() or workspace.is_file():
            workspace.unlink()
        elif workspace.is_dir():
            shutil.rmtree(workspace)
    except OSError:
        return


class BundleWorkspaceAccess:
    """``WorkspaceAccess`` that makes each workspace from ``FLEET_HOME`` at the base commit.

    ``fleet_home`` is the repo squadra operates on. ``credential`` resolves the
    credential for its target remote at fetch time (in production
    :meth:`squadra.repo.TargetRemote.credential`); it is required, so no fetch
    can fall back to ambient credentials. ``run`` is the git runner (the test seam).
    """

    def __init__(
        self,
        fleet_home: str | Path,
        run: GitRun = _run_git,
        *,
        credential: Callable[[], RemoteCredential | None],
    ) -> None:
        """Bind the access to its repo root, a git runner and a credential."""
        self._fleet_home = Path(fleet_home)
        self._run = run
        self._credential = credential

    def read_base(self, base_branch: str) -> BaseCommit | None:
        """``rev-parse`` ``origin/<base_branch>`` to a commit in ``FLEET_HOME``; ``None`` on failure."""
        completed = self._run(
            host_git_argv(
                "rev-parse",
                "--verify",
                "--quiet",
                f"refs/remotes/origin/{base_branch}^{{commit}}",
                work_dir=self._fleet_home,
            )
        )
        sha: str = completed.stdout.strip()
        if completed.returncode != 0 or _FULL_SHA.fullmatch(sha) is None:
            return None
        return BaseCommit(sha)

    def fetch_base(self, base_branch: str) -> BaseCommit | None:
        """Fetch ``origin`` with the remote's credential, then read the base commit.

        A remote with no credential, or a failed fetch, returns ``None``: the
        base is never read off a stale ``origin/<base_branch>``.
        """
        credential: RemoteCredential | None = self._credential()
        if credential is None:
            return None
        fetch: list[str] = remote_git_argv(credential, "fetch", "origin", work_dir=self._fleet_home)
        if self._run(fetch).returncode != 0:
            return None
        return self.read_base(base_branch)

    def create(self, branch: str, workspace: Path, base: BaseCommit) -> WorkspaceCreateResult:
        """Make ``workspace`` a new repository holding only ``base``'s history, on ``branch``.

        Precondition: the caller recorded ``base`` before calling, so a
        workspace exists only if its Attempt's base commit was recorded first.

        ``init``, then a fetch of the one commit ``base`` from ``FLEET_HOME``
        (no tags, no ``FETCH_HEAD``), then a checkout of ``branch`` at it. No
        remote is ever added, and nothing else of ``FLEET_HOME`` crosses over:
        not its local branches or tags (a human's unpushed commits on a local
        ``main`` would pass the import's verification as the agent's own,
        Juval, ledger N45), and not their objects. The fetch copies objects
        through git's transport, so no file shares an inode with ``FLEET_HOME``
        (a shared inode would let the agent, as the file's owner, rewrite an
        object there). These are the only host-side git ops ever run with the
        workspace as the working directory: here, before the agent has it, on
        a repository the host just made.

        An existing path is refused, never written into; a create that fails
        after ``init`` removes what it made. A filesystem ``OSError`` (a
        ``workspace_dir`` that can't be searched or made, a full disk) fails the
        create closed, and a path the create can't see is never removed, since
        it may be someone else's. A missing ``git`` binary still raises: the
        claim's ``fetch_base`` runs git first, so the tick stops before any
        write, which is the fleet-wide failure it is (N45).
        """
        refused: WorkspaceCreateResult = WorkspaceCreateResult(created=False, branch=branch)
        try:
            if workspace.exists() or workspace.is_symlink():
                return refused
            workspace.parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            return refused
        initialised = self._run(host_git_argv("init", "--quiet", "--", str(workspace)))
        if initialised.returncode != 0:
            _remove_partial(workspace)
            return refused
        if not self._prepare(branch, workspace, base):
            _remove_partial(workspace)
            return refused
        return WorkspaceCreateResult(created=True, branch=branch)

    def _prepare(self, branch: str, workspace: Path, base: BaseCommit) -> bool:
        """Fill the fresh repository: fetch ``base`` from ``FLEET_HOME``, branch at it.

        Each step's result is checked, then the post-condition: ``HEAD`` is
        ``base``, ``git remote`` lists nothing and the only ref is
        ``refs/heads/<branch>``, or the create fails closed.
        """
        fetched = self._run(
            host_git_argv(
                "fetch",
                "--quiet",
                "--no-tags",
                "--no-write-fetch-head",
                "--",
                str(self._fleet_home),
                base.sha,
                work_dir=workspace,
            )
        )
        if fetched.returncode != 0:
            return False
        checkout = self._run(
            host_git_argv("checkout", "--quiet", "-b", branch, base.sha, work_dir=workspace)
        )
        if checkout.returncode != 0:
            return False
        if self._remotes(workspace) != ():
            return False
        if self._refs(workspace) != (f"refs/heads/{branch}",):
            return False
        head = self._run(host_git_argv("rev-parse", "HEAD", work_dir=workspace))
        return head.returncode == 0 and head.stdout.strip() == base.sha

    def _remotes(self, workspace: Path) -> tuple[str, ...] | None:
        """Return the workspace's remote names, or ``None`` when ``git remote`` fails."""
        listed = self._run(host_git_argv("remote", work_dir=workspace))
        if listed.returncode != 0:
            return None
        return tuple(name for name in listed.stdout.split() if name)

    def _refs(self, workspace: Path) -> tuple[str, ...] | None:
        """Return every ref in the workspace, or ``None`` when ``for-each-ref`` fails."""
        listed = self._run(host_git_argv("for-each-ref", "--format=%(refname)", work_dir=workspace))
        if listed.returncode != 0:
            return None
        return tuple(name for name in listed.stdout.split() if name)
