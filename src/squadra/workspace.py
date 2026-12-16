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

Once the Attempt's container has exited, :meth:`~WorkspaceAccess.import_commits`
brings its commits to the host: the agent hands them over as a bundle,
``.squadra/commits.bundle`` (:func:`squadra.manifest.bundle_path`), and the host
imports that bundle's one branch into the Attempt's **quarantine ref** in
``FLEET_HOME``, by way of a **scratch repository** it makes for that one import, so
a bundle git rejects leaves nothing in ``FLEET_HOME``. The host reads the bundle as
a file, without following symlinks, and never opens the workspace as a
repository: no git runs with the workspace as its working directory or as a
repository argument after launch (ADR-0002 §3, SQ7g addendum). The result is a :data:`CommitsKept`: a :class:`QuarantinedTip`,
or :class:`NoCommitsKept` with its :class:`NoCommitsCause`. Whether the kept
commits count is decided in ``FLEET_HOME`` from the recorded base commit
(:func:`squadra.engines.verify_quarantined_tip`).

``BundleWorkspaceAccess`` is the concrete adapter, named for 2b's transport (the
agent hands its commits over as a bundle, ledger N43). Its git runner is injected
(mirroring ``AzCliAdo.run``) so unit and contract tests drive it against fakes.
Its fetch authenticates through :mod:`squadra.remote_auth` with the credential
the supervisor's preflight probes (:class:`squadra.repo.TargetRemote`). The
dry-run wrapper lives in :mod:`squadra.dry_run`.

The quarantine ref is built by one function, :func:`quarantine_ref`, and the
Increment's refs are found under :func:`quarantine_prefix`. The import only adds
to a quarantine ref: deleting whatever an earlier claim left under an attempt
number is the claim's (:meth:`squadra.cleanup.CleanupAccess.delete_quarantine_ref`,
Juval, ledger N52), so a later tick's import can never destroy a ref an earlier
tick kept.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
import os
from pathlib import Path
import re
import shutil
import subprocess
from typing import BinaryIO, Final, Protocol

from squadra.constants import BUNDLE_SIZE_CAP_BYTES
from squadra.git_host import host_git_argv
from squadra.manifest import BUNDLE_FILENAME, OverSizeCapError, open_agent_written_file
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


def quarantine_prefix(item_id: int) -> str:
    """Return the prefix every quarantine ref of the Increment ``item_id`` sits under.

    ``refs/squadra/quarantine/<item>/``, with the trailing slash, so item 7's
    prefix never matches item 70's refs. Finalize deletes everything under it.
    """
    return f"refs/squadra/quarantine/{item_id}/"


def quarantine_ref(item_id: int, attempt: int) -> str:
    """Return the Attempt's quarantine ref in ``FLEET_HOME``.

    ``refs/squadra/quarantine/<item>/<attempt>``: keyed by Attempt, not
    Increment, so a stale ref from Attempt n can't pass Attempt n+1's
    verification. Commits are pushed from it, never "released" or "promoted".
    """
    return f"{quarantine_prefix(item_id)}{attempt}"


def import_scratch_ref(item_id: int, attempt: int) -> str:
    """Return the scratch ref an Attempt's import fetches into before keeping the tip.

    ``refs/squadra/import/<item>/<attempt>``: outside the quarantine prefix, so
    nothing reads it as kept commits. The import fetches the bundle's branch
    here, checks it names a commit, and only then points the quarantine ref at
    that commit, so a failed fetch never touches the quarantine ref. The import
    deletes it again whatever happened.
    """
    return f"refs/squadra/import/{item_id}/{attempt}"


def import_scratch_repository_path(fleet_root: Path, item_id: int) -> Path:
    """Return where an import makes its scratch repository, as an absolute path.

    ``fleet_root/<item>/import-scratch.git``, beside the bundle's copy: a bare
    repository the host makes for one import and deletes whatever happened. The
    bundle is checked and fetched there first, so whatever git leaves behind when
    it rejects one is deleted with it and never reaches ``FLEET_HOME``. Not a
    Workspace: no agent ever sees it.
    """
    return (fleet_root / str(item_id) / "import-scratch.git").absolute()


@dataclass(frozen=True, slots=True)
class QuarantinedTip:
    """An Attempt's commits, kept: the tip its import wrote to its quarantine ref.

    A Whole Value: ``attempt`` is the Attempt's number, ``ref`` its quarantine ref
    in ``FLEET_HOME`` (built by :func:`quarantine_ref`, never by hand) and ``sha``
    the full object name the ref held when the import read it back. Kept is not
    verified: whether these are the Attempt's commits is decided from the
    recorded base commit (:func:`squadra.engines.verify_quarantined_tip`).
    """

    attempt: int
    ref: str
    sha: str

    def __post_init__(self) -> None:
        """Refuse anything but a full, lowercase object name."""
        if _FULL_SHA.fullmatch(self.sha) is None:
            raise ValueError(f"a quarantined tip is a full object name, got {self.sha!r}")


class NoCommitsCause(StrEnum):
    """Why an Attempt kept no commits: a closed set of host-written phrases.

    A ``cause``, not a ``reason``: each value is fixed text the host writes, so
    nothing the agent controls ever reaches the board through it (Eric, N50).
    ``NO_BUNDLE``'s phrase is N43's search string for the in-run checkpoint's
    trigger; it is never reworded.
    """

    NO_BUNDLE = "no bundle handed over"
    BUNDLE_REFUSED = "bundle refused: not a regular file the host could open"
    BUNDLE_TOO_LARGE = "bundle too large: over the size cap"
    IMPORT_REFUSED = "import refused: running as root"
    IMPORT_FAILED = "import failed: the bundle could not be fetched"


@dataclass(frozen=True, slots=True)
class NoCommitsKept:
    """An Attempt's import kept no commits, for a ``cause`` the host names."""

    cause: NoCommitsCause


# What an Attempt's import kept: the quarantined tip, or no commits and why.
CommitsKept = QuarantinedTip | NoCommitsKept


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

    def import_commits(
        self, item_id: int, attempt: int, branch: str, workspace: Path
    ) -> CommitsKept:
        """Import the Attempt's handed-over bundle into its quarantine ref (a write)."""
        ...


GitRun = Callable[[Sequence[str]], "subprocess.CompletedProcess[str]"]


def run_git(args: Sequence[str]) -> "subprocess.CompletedProcess[str]":
    """Run a git argv, capturing output; never raises on a non-zero exit."""
    return subprocess.run(list(args), capture_output=True, text=True, check=False)


def run_git_fed(args: Sequence[str], source: BinaryIO) -> "subprocess.CompletedProcess[str]":
    """Run a git argv as :func:`run_git` does, with ``source`` as its standard input.

    git reads from the file descriptor's own offset, not from ``source``'s buffer.
    """
    return subprocess.run(
        list(args), stdin=source, capture_output=True, text=True, errors="replace", check=False
    )


_COPY_FLAGS: Final[int] = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
_COPY_CHUNK: Final[int] = 1 << 20


def copy_bundle(workspace: Path, destination: Path) -> NoCommitsCause | None:
    """Copy the workspace's ``.squadra/commits.bundle`` to ``destination``, following no link.

    Returns ``None`` once ``destination`` holds a byte-for-byte copy, else the
    cause. The bundle is opened by :func:`squadra.manifest.open_agent_written_file`: no
    symlink is followed at the workspace, ``.squadra`` or the bundle, and only a
    regular file is taken. Absent anywhere along the path:
    :attr:`NoCommitsCause.NO_BUNDLE`. Over
    :data:`~squadra.constants.BUNDLE_SIZE_CAP_BYTES`, by its reported size or by
    the bytes read from it: :attr:`~NoCommitsCause.BUNDLE_TOO_LARGE`, with the
    size and the size cap logged. Refused for anything else (a link, not a
    regular file, one the host can't open):
    :attr:`~NoCommitsCause.BUNDLE_REFUSED`. A failed copy (the host's own disk):
    :attr:`~NoCommitsCause.IMPORT_FAILED`. A copy that stops part-way leaves
    nothing behind.

    ``destination`` is replaced: an earlier copy there is unlinked first, then
    the copy is created exclusively. The copy is what git reads, so the agent
    can't change the bundle between the check and the fetch.
    """
    try:
        source: int = open_agent_written_file(workspace, BUNDLE_FILENAME, BUNDLE_SIZE_CAP_BYTES)
    except FileNotFoundError:
        return NoCommitsCause.NO_BUNDLE
    except OverSizeCapError as over:
        _log(f"bundle of {over.size} bytes is over the size cap of {BUNDLE_SIZE_CAP_BYTES} bytes")
        return NoCommitsCause.BUNDLE_TOO_LARGE
    except OSError:
        return NoCommitsCause.BUNDLE_REFUSED
    try:
        return _copy_out(source, destination)
    finally:
        os.close(source)


def _copy_out(source: int, destination: Path) -> NoCommitsCause | None:
    """Write everything readable from ``source``, up to the size cap, to a fresh ``destination``."""
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.unlink(missing_ok=True)
        target: int = os.open(destination, _COPY_FLAGS, 0o600)
    except OSError:
        return NoCommitsCause.IMPORT_FAILED
    failed: NoCommitsCause | None
    try:
        failed = _copy_within_size_cap(source, target)
    except OSError:
        failed = NoCommitsCause.IMPORT_FAILED
    os.close(target)
    if failed is not None:
        _unlink_quietly(destination)
    return failed


def _copy_within_size_cap(source: int, target: int) -> NoCommitsCause | None:
    """Copy ``source`` to ``target``, counting what is read; stop once over the size cap.

    The count holds whatever size the source reported when it was opened: a file
    that grows during the copy is stopped before the chunk that takes it over the
    size cap is written.
    """
    count: int = 0
    while chunk := os.read(source, _COPY_CHUNK):
        count += len(chunk)
        if count > BUNDLE_SIZE_CAP_BYTES:
            _log(
                f"bundle grew while copied: {count} bytes read, over the size cap of "
                f"{BUNDLE_SIZE_CAP_BYTES} bytes"
            )
            return NoCommitsCause.BUNDLE_TOO_LARGE
        if not _write_all(target, chunk):
            return NoCommitsCause.IMPORT_FAILED
    return None


def _write_all(target: int, chunk: bytes) -> bool:
    """Write all of ``chunk`` to ``target``, through short writes; ``False`` on a zero write.

    ``os.write`` may write less than it was given (a nearly full disk), so the
    rest is written on, advancing by what each call returned. A call that writes
    nothing is a failure, never retried, so the loop can't spin. An ``OSError``
    (a full disk) propagates to the caller.
    """
    rest: memoryview = memoryview(chunk)
    while rest:
        written: int = os.write(target, rest)
        if written <= 0:
            return False
        rest = rest[written:]
    return True


def _unlink_quietly(path: Path) -> None:
    """Remove a host-side copy; a failure is left for the next import's unlink."""
    try:
        path.unlink(missing_ok=True)
    except OSError:
        return


def _remove_repository_quietly(repository: Path) -> None:
    """Remove a repository only the host has had: a half-made workspace, a scratch repository.

    Best-effort, and a link is removed, never followed. An ``OSError`` is
    swallowed, since a leftover fails closed later: the next create refuses an
    existing path, and the next import one it can't clear.
    """
    try:
        if repository.is_symlink() or repository.is_file():
            repository.unlink()
        elif repository.is_dir():
            shutil.rmtree(repository)
    except OSError:
        return


def _seek_to_pack(bundle: BinaryIO) -> None:
    """Move ``bundle``'s descriptor past its header, to the pack git will read from it.

    A bundle is a header of text lines, an empty line, then a pack. The lines are
    read through the buffer, so the descriptor's own offset is set afterwards.
    """
    while bundle.readline() not in (b"\n", b""):
        pass
    os.lseek(bundle.fileno(), bundle.tell(), os.SEEK_SET)


class BundleWorkspaceAccess:
    """``WorkspaceAccess`` that makes each workspace from ``FLEET_HOME`` at the base commit.

    ``fleet_home`` is the repo squadra operates on. ``credential`` resolves the
    credential for its target remote at fetch time (in production
    :meth:`squadra.repo.TargetRemote.credential`); it is required, so no fetch
    can fall back to ambient credentials. ``fleet_root`` is where the import
    copies a bundle before git reads it (``fleet_root/<item>/commits.bundle``)
    and makes its scratch repository (:func:`import_scratch_repository_path`);
    it is required too, since it may sit outside ``FLEET_HOME`` (N49). ``run``
    is the git runner and ``geteuid`` the effective uid (the test seams).
    """

    def __init__(
        self,
        fleet_home: str | Path,
        run: GitRun = run_git,
        *,
        credential: Callable[[], RemoteCredential | None],
        fleet_root: Path,
        geteuid: Callable[[], int] = os.geteuid,
    ) -> None:
        """Bind the access to its repo root, a git runner, a credential and a fleet root."""
        self._fleet_home = Path(fleet_home)
        self._run = run
        self._credential = credential
        self._fleet_root = fleet_root
        self._geteuid = geteuid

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
            _remove_repository_quietly(workspace)
            return refused
        if not self._prepare(branch, workspace, base):
            _remove_repository_quietly(workspace)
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

    def import_commits(
        self, item_id: int, attempt: int, branch: str, workspace: Path
    ) -> CommitsKept:
        """Import the Attempt's handed-over bundle into its quarantine ref in ``FLEET_HOME``.

        In order, each step only after the last one worked:

        1. Refuse to run as root (:attr:`NoCommitsCause.IMPORT_REFUSED`), so
           squadra never writes ``FLEET_HOME`` as root.
        2. Copy ``.squadra/commits.bundle`` to ``fleet_root/<item>/commits.bundle``
           without following symlinks (:func:`copy_bundle`; absent:
           ``NO_BUNDLE``, not a regular file: ``BUNDLE_REFUSED``, over the size
           cap: ``BUNDLE_TOO_LARGE``).
        3. Make the scratch repository (:func:`import_scratch_repository_path`),
           which borrows ``FLEET_HOME``'s objects so the bundle's prerequisites
           resolve. Check every object in the bundle there (``git index-pack
           --fsck-objects``), then fetch only ``refs/heads/<branch>`` into it
           from the copy, whatever else the bundle lists. A malformed object, a
           corrupt pack, a missing branch or a prerequisite ``FLEET_HOME`` lacks
           stops the import here: ``IMPORT_FAILED``, with nothing written to
           ``FLEET_HOME``.
        4. Fetch that branch on into the Attempt's scratch ref
           (:func:`import_scratch_ref`) in ``FLEET_HOME`` (no tags, no
           ``FETCH_HEAD``), as one pack of its own that borrows nothing.
        5. Resolve the scratch ref to a commit, then point the quarantine ref at
           that commit.
        6. Delete the scratch repository, the copy and the scratch ref (whatever
           happened).

        The import never deletes the quarantine ref: it only adds, replacing a
        ref only once a new tip is in hand. Deleting what an earlier claim left
        under this attempt number is the claim's
        (:meth:`squadra.cleanup.CleanupAccess.delete_quarantine_ref`), so a
        re-import on a later tick, with the bundle gone, leaves an earlier
        tick's tip kept (Juval, ledger N52).

        Logs one line naming what was kept (the only record of a no-bundle exit
        until SQ7g2b's board texts): this access knows whether the ref is real,
        so the claim is made here, not by the tick. No git runs with the
        workspace as its working directory or as a repository argument: the
        bundle is read as a file, so the workspace's config, hooks and
        alternates never come into play. Never raises.
        """
        kept: CommitsKept = self._import(item_id, attempt, branch, workspace)
        _log(f"import: #{item_id} Attempt {attempt}: {commits_clause(kept)}")
        return kept

    def _import(self, item_id: int, attempt: int, branch: str, workspace: Path) -> CommitsKept:
        """Run the import's steps; see :meth:`import_commits`."""
        if self._geteuid() == 0:
            return NoCommitsKept(NoCommitsCause.IMPORT_REFUSED)
        copy: Path = (self._fleet_root / str(item_id) / BUNDLE_FILENAME).absolute()
        scratch_repository: Path = import_scratch_repository_path(self._fleet_root, item_id)
        scratch_ref: str = import_scratch_ref(item_id, attempt)
        try:
            refused: NoCommitsCause | None = copy_bundle(workspace, copy)
            if refused is not None:
                return NoCommitsKept(refused)
            if not self._fill_scratch_repository(scratch_repository, branch, copy):
                return NoCommitsKept(NoCommitsCause.IMPORT_FAILED)
            return self._keep(item_id, attempt, branch, scratch_ref, scratch_repository)
        finally:
            _remove_repository_quietly(scratch_repository)
            _unlink_quietly(copy)
            self._delete_ref(scratch_ref)

    def _delete_ref(self, ref: str) -> bool:
        """``update-ref -d`` the ref in ``FLEET_HOME`` (an absent ref exits 0)."""
        deleted = self._run(host_git_argv("update-ref", "-d", ref, work_dir=self._fleet_home))
        return deleted.returncode == 0

    def _fill_scratch_repository(self, scratch_repository: Path, branch: str, copy: Path) -> bool:
        """Make the scratch repository, check the bundle's objects in it, fetch the branch.

        The check runs first because git applies ``fetch.fsckObjects`` to a fetch
        from a bundle only from 2.46, and an older git ignores it there, silently
        (ledger N54). Without it, an older git would reject a malformed object only
        at the fetch on into ``FLEET_HOME``, and leave its temporary pack there.
        """
        return (
            self._make_scratch_repository(scratch_repository)
            and self._objects_pass_fsck(scratch_repository, copy)
            and self._fetch_branch(copy, branch, f"refs/heads/{branch}", git_dir=scratch_repository)
        )

    def _make_scratch_repository(self, scratch_repository: Path) -> bool:
        """Make a bare repository that borrows ``FLEET_HOME``'s objects, replacing a leftover.

        ``False`` when what a crash left there can't be cleared: the import never
        runs in a repository it didn't just make.
        """
        read = self._run(
            host_git_argv(
                "rev-parse",
                "--path-format=absolute",
                "--show-object-format",
                "--git-path",
                "objects",
                work_dir=self._fleet_home,
            )
        )
        object_format, _, objects = read.stdout.rstrip("\n").partition("\n")
        if read.returncode != 0 or not objects:
            return False
        _remove_repository_quietly(scratch_repository)
        if os.path.lexists(scratch_repository):
            return False
        made = self._run(
            host_git_argv(
                "init",
                "--quiet",
                "--bare",
                "--template=",
                f"--object-format={object_format}",
                "--",
                str(scratch_repository),
            )
        )
        if made.returncode != 0:
            return False
        try:
            alternates: Path = scratch_repository / "objects" / "info" / "alternates"
            alternates.parent.mkdir(exist_ok=True)
            alternates.write_text(f"{objects}\n", encoding="utf-8")
        except OSError:
            return False
        return True

    def _objects_pass_fsck(self, scratch_repository: Path, copy: Path) -> bool:
        """Whether git finds every object in the bundle's pack well formed, on any git version.

        ``--fix-thin`` completes a pack whose deltas are against objects
        ``FLEET_HOME`` holds; only the bundle's own objects are checked.
        """
        argv: list[str] = host_git_argv(
            "index-pack", "--stdin", "--fix-thin", "--fsck-objects", git_dir=scratch_repository
        )
        try:
            with copy.open("rb") as bundle:
                _seek_to_pack(bundle)
                return run_git_fed(argv, bundle).returncode == 0
        except OSError:
            return False

    def _fetch_branch(
        self,
        source: Path,
        branch: str,
        ref: str,
        *,
        work_dir: Path | None = None,
        git_dir: Path | None = None,
    ) -> bool:
        """Fetch only ``refs/heads/<branch>`` from ``source`` into ``ref``.

        The caller says where, as :func:`~squadra.git_host.host_git_argv` takes it:
        ``work_dir`` for ``FLEET_HOME``, ``git_dir`` for the bare scratch repository.

        The forced refspec replaces a ref a failed delete left behind.

        ``fetch.fsckObjects`` is set here only, never in ``host_git_argv``: it
        guards what an agent wrote, and on ``fetch_base`` one old malformed
        object upstream could block every claim (Juval, ledger N53).
        It also makes git keep what arrives as one pack. Without it, a small one
        is unpacked into loose objects, each at its full size rather than as a
        delta, and the bundle's size cap would no longer bound what an import
        adds to ``FLEET_HOME``. ``--no-auto-maintenance``: no background
        maintenance may still be running in the scratch repository when it is
        deleted (``FLEET_HOME`` gets its own at each claim's fetch).
        """
        fetched = self._run(
            host_git_argv(
                "-c",
                "fetch.fsckObjects=true",
                "fetch",
                "--quiet",
                "--no-tags",
                "--no-write-fetch-head",
                "--no-recurse-submodules",
                "--no-auto-maintenance",
                "--",
                str(source),
                f"+refs/heads/{branch}:{ref}",
                work_dir=work_dir,
                git_dir=git_dir,
            )
        )
        return fetched.returncode == 0

    def _keep(
        self, item_id: int, attempt: int, branch: str, scratch_ref: str, scratch_repository: Path
    ) -> CommitsKept:
        """Fetch the branch on into ``scratch_ref``; keep its commit in the quarantine ref.

        The quarantine ref is written only by ``update-ref``, with a commit.
        """
        if not self._fetch_branch(
            scratch_repository, branch, scratch_ref, work_dir=self._fleet_home
        ):
            return NoCommitsKept(NoCommitsCause.IMPORT_FAILED)
        tip = self._run(
            host_git_argv(
                "rev-parse",
                "--verify",
                "--quiet",
                f"{scratch_ref}^{{commit}}",
                work_dir=self._fleet_home,
            )
        )
        sha: str = tip.stdout.strip()
        if tip.returncode != 0 or _FULL_SHA.fullmatch(sha) is None:
            return NoCommitsKept(NoCommitsCause.IMPORT_FAILED)
        ref: str = quarantine_ref(item_id, attempt)
        kept = self._run(host_git_argv("update-ref", ref, sha, work_dir=self._fleet_home))
        if kept.returncode != 0:
            return NoCommitsKept(NoCommitsCause.IMPORT_FAILED)
        return QuarantinedTip(attempt=attempt, ref=ref, sha=sha)


def commits_clause(kept: CommitsKept) -> str:
    """Word what an import kept, as the import's log line states it."""
    if isinstance(kept, NoCommitsKept):
        return f"no commits kept: {kept.cause}"
    return f"commits kept in quarantine ref {kept.ref}"


def _log(message: str) -> None:
    """Emit one timestamped log line (matches ``supervisor._log``, whose tick it runs in)."""
    stamp: str = datetime.now(UTC).isoformat(timespec="seconds")
    print(f"[{stamp}] supervisor: {message}")
