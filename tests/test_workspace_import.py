"""The import of an Attempt's handed-over bundle, and its verification (SQ7g2a).

The agent hands its commits over as ``.squadra/commits.bundle`` in its workspace
(2b, ledger N43). The host copies that file without following symlinks into
``fleet_root/<item>/``, fetches the one branch from the copy into the Attempt's
quarantine ref in ``FLEET_HOME`` and verifies it there against the recorded base
commit. It never opens the workspace as a repository.

Every test here runs with fleet root **outside** ``FLEET_HOME`` (the fleet-host
case, ``/opt/squadra/fleets/<name>.fleet-root``, N49). Real git, local repos only;
no network, no container. The agent's moves are made only inside its workspace.
"""

from collections.abc import Callable, Sequence
from datetime import UTC, datetime
import os
from pathlib import Path
import re
import shutil
import subprocess
from typing import BinaryIO

import pytest

from squadra import workspace as workspace_module
from squadra.cleanup import DeterministicCleanup
from squadra.config import SquadraConfig, default_workspace_dir
from squadra.constants import BUNDLE_SIZE_CAP_BYTES
from squadra.domain import Lifecycle, Reaped, SandboxExited
from squadra.dry_run import DryRunWorkspace
from squadra.engines import increment_branch
from squadra.git_host import FleetHome
from squadra.manifest import MANIFEST_FILENAME, ManifestRead
from squadra.remote_auth import CredentialKind, RemoteCredential
from squadra.status import FleetStatus, load, write
from squadra.supervisor import (
    TickSeams,
    _read_commits_present,  # pyright: ignore[reportPrivateUsage]
    dry_run_seams,
    run_tick,
)
from squadra.workspace import (
    BaseCommit,
    BundleWorkspaceAccess,
    CommitsKept,
    GitRun,
    NoCommitsCause,
    NoCommitsKept,
    QuarantinedTip,
    copy_bundle,
    import_scratch_ref,
    import_scratch_repository_path,
    quarantine_ref,
    run_git,
    run_git_fed,
)
from tests.helpers.fleet_fakes import FakeBoard, FakeIssue
from tests.helpers.sandbox_fakes import FakeSandbox

_ITEM: int = 7
_BRANCH: str = "feat/increment-7-x-a1"
_LOCAL = RemoteCredential(CredentialKind.SSH, "localhost", ())
_MARKER_KEYS: tuple[str, ...] = (
    "core.fsmonitor",
    "core.sshCommand",
    "uploadpack.packObjectsHook",
    "core.pager",
    "diff.external",
)


@pytest.fixture(autouse=True)
def isolated_git(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the host's own git config, identity and prompts out of every git run."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_TERMINAL_PROMPT", "0")
    for role in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{role}_NAME", "t")
        monkeypatch.setenv(f"GIT_{role}_EMAIL", "t@t")


def _git(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    """Run git, capturing output; never raises on a non-zero exit."""
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=False)


def _out(*args: str, cwd: Path | None = None) -> str:
    """Run git and return its stripped stdout, asserting success."""
    completed = _git(*args, cwd=cwd)
    assert completed.returncode == 0, completed.stderr
    return completed.stdout.strip()


class _Fleet:
    """``FLEET_HOME`` (origin: a local bare repo), a fleet root beside it, one workspace."""

    def __init__(self, tmp_path: Path) -> None:
        self.tmp: Path = tmp_path
        origin: Path = tmp_path / "origin.git"
        self.home: Path = tmp_path / "home"
        self.fleet_root: Path = tmp_path / "home.fleet-root"
        _git("init", "-q", "--bare", "-b", "main", str(origin))
        _git("init", "-q", "-b", "main", str(self.home))
        (self.home / "app.txt").write_text("app\n")
        _git("-C", str(self.home), "add", "app.txt")
        _git("-C", str(self.home), "commit", "-q", "-m", "app")
        _git("-C", str(self.home), "remote", "add", "origin", str(origin))
        _git("-C", str(self.home), "push", "-q", "origin", "main")
        self.workspace: Path = default_workspace_dir(FleetHome(self.home)) / _BRANCH.replace(
            "/", "+"
        )
        base: BaseCommit | None = self.access().fetch_base("main")
        assert base is not None
        self.base: BaseCommit = base
        assert self.access().create(_BRANCH, self.workspace, base).created
        assert not self.fleet_root.is_relative_to(self.home)

    def access(
        self, *, euid: int = 1000, fleet_root: Path | None = None, run: GitRun = run_git
    ) -> BundleWorkspaceAccess:
        """The claim's adapter, as the supervisor builds it (a non-root uid by default)."""
        return BundleWorkspaceAccess(
            self.home,
            run,
            credential=lambda: _LOCAL,
            fleet_root=fleet_root if fleet_root is not None else self.fleet_root,
            geteuid=lambda: euid,
        )

    def commit(self, message: str = "agent") -> str:
        """As the agent: commit once in the workspace; return the new tip."""
        _git("commit", "-q", "--allow-empty", "-m", message, cwd=self.workspace)
        return _out("rev-parse", "HEAD", cwd=self.workspace)

    def hand_over(self, *revs: str) -> None:
        """As the agent: write ``.squadra/commits.bundle`` of ``revs`` (default: base..branch)."""
        (self.workspace / ".squadra").mkdir(exist_ok=True)
        wanted: tuple[str, ...] = revs or (f"{self.base.sha}..{_BRANCH}",)
        made = _git("bundle", "create", ".squadra/commits.bundle", *wanted, cwd=self.workspace)
        assert made.returncode == 0, made.stderr

    def import_commits(
        self, attempt: int = 1, *, euid: int = 1000, fleet_root: Path | None = None
    ) -> CommitsKept:
        """As the supervisor: import the exited Attempt's bundle."""
        access = self.access(euid=euid, fleet_root=fleet_root)
        return access.import_commits(_ITEM, attempt, _BRANCH, self.workspace)

    def verified(self, kept: CommitsKept) -> bool:
        """The commits verdict, counted in ``FLEET_HOME`` from the recorded base commit."""
        return _read_commits_present(FleetHome(self.home), self.base, kept)

    def refs(self) -> list[str]:
        """Every ref in ``FLEET_HOME``."""
        return _out("for-each-ref", "--format=%(refname)", cwd=self.home).split()

    def resolves(self, ref: str) -> bool:
        """Whether ``ref`` resolves in ``FLEET_HOME``."""
        return _git("rev-parse", "-q", "--verify", ref, cwd=self.home).returncode == 0


@pytest.fixture
def fleet(tmp_path: Path) -> _Fleet:
    """A fresh fleet with an Attempt's workspace made by the claim's own adapter."""
    return _Fleet(tmp_path)


# --- the import, and the verdict counted in FLEET_HOME -------------------------


def test_a_handed_over_branch_imports_into_the_attempts_quarantine_ref(fleet: _Fleet) -> None:
    tip: str = fleet.commit()
    fleet.hand_over()
    fetch_head: bytes = (fleet.home / ".git" / "FETCH_HEAD").read_bytes()  # the claim's fetch

    kept: CommitsKept = fleet.import_commits()

    assert kept == QuarantinedTip(attempt=1, ref=quarantine_ref(_ITEM, 1), sha=tip)
    assert _out("rev-parse", quarantine_ref(_ITEM, 1), cwd=fleet.home) == tip
    assert fleet.verified(kept) is True
    assert not fleet.resolves(import_scratch_ref(_ITEM, 1))  # the scratch ref is gone
    # The host's copy is gone once the import is done; FETCH_HEAD was not rewritten.
    assert not (fleet.fleet_root / str(_ITEM) / "commits.bundle").exists()
    assert (fleet.home / ".git" / "FETCH_HEAD").read_bytes() == fetch_head


def test_the_copy_is_passed_to_git_as_an_absolute_path(
    fleet: _Fleet, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Fleet root may sit outside FLEET_HOME and git runs with -C FLEET_HOME, so a
    # relative copy path would resolve against FLEET_HOME and miss the copy.
    fleet.commit()
    fleet.hand_over()
    monkeypatch.chdir(fleet.tmp)
    kept: CommitsKept = fleet.import_commits(fleet_root=Path("home.fleet-root"))
    assert isinstance(kept, QuarantinedTip)


def test_the_import_refuses_to_run_as_root(fleet: _Fleet) -> None:
    # Squadra never writes FLEET_HOME as root: refused before any git runs, so not
    # even the Attempt's quarantine ref is touched.
    fleet.commit()
    fleet.hand_over()
    planted: str = quarantine_ref(_ITEM, 1)
    _git("update-ref", planted, fleet.base.sha, cwd=fleet.home)

    kept: CommitsKept = fleet.import_commits(euid=0)

    assert kept == NoCommitsKept(NoCommitsCause.IMPORT_REFUSED)
    assert _out("rev-parse", planted, cwd=fleet.home) == fleet.base.sha
    assert not (fleet.fleet_root / str(_ITEM)).exists()
    assert fleet.verified(kept) is False


def test_a_missing_bundle_reads_as_no_commits(fleet: _Fleet) -> None:
    fleet.commit()  # commits in the workspace, but none handed over
    kept: CommitsKept = fleet.import_commits()
    assert kept == NoCommitsKept(NoCommitsCause.NO_BUNDLE)
    assert str(NoCommitsCause.NO_BUNDLE) == "no bundle handed over"  # N43's search string
    assert fleet.verified(kept) is False
    assert not fleet.resolves(quarantine_ref(_ITEM, 1))


def test_a_stale_ref_from_attempt_n_never_passes_attempt_n_plus_1(fleet: _Fleet) -> None:
    # The key: verification reads only this Attempt's ref, whatever the numbering.
    fleet.commit()
    fleet.hand_over()
    first: CommitsKept = fleet.import_commits(attempt=1)
    assert fleet.verified(first) is True
    (fleet.workspace / ".squadra" / "commits.bundle").unlink()

    second: CommitsKept = fleet.import_commits(attempt=2)

    assert second == NoCommitsKept(NoCommitsCause.NO_BUNDLE)
    assert fleet.verified(second) is False
    assert fleet.resolves(quarantine_ref(_ITEM, 1))  # Attempt 1's commits stay kept
    assert not fleet.resolves(quarantine_ref(_ITEM, 2))


def test_the_bundle_lands_only_the_attempts_branch(fleet: _Fleet) -> None:
    # Whatever else the bundle lists (another branch, a refs/squadra/* ref, even
    # one aimed at another Attempt's quarantine ref), only refs/heads/<branch>
    # lands, and only in this Attempt's quarantine ref.
    tip: str = fleet.commit()
    _git("branch", "other", cwd=fleet.workspace)
    _git("update-ref", "refs/squadra/quarantine/7/9", "HEAD", cwd=fleet.workspace)
    _git("update-ref", "refs/squadra/evil", "HEAD", cwd=fleet.workspace)
    before: list[str] = fleet.refs()
    base_range: str = f"{fleet.base.sha}..{_BRANCH}"
    fleet.hand_over(base_range, "other", "refs/squadra/quarantine/7/9", "refs/squadra/evil")

    kept: CommitsKept = fleet.import_commits()

    assert kept == QuarantinedTip(attempt=1, ref=quarantine_ref(_ITEM, 1), sha=tip)
    assert sorted(fleet.refs()) == sorted([*before, quarantine_ref(_ITEM, 1)])


def test_a_bundle_whose_prerequisite_fleet_home_lacks_imports_nothing(fleet: _Fleet) -> None:
    # The agent bundles from a commit of its own, which FLEET_HOME doesn't hold.
    own: str = fleet.commit("agent's own base")
    fleet.commit()
    fleet.hand_over(f"{own}..{_BRANCH}")

    kept: CommitsKept = fleet.import_commits()

    assert kept == NoCommitsKept(NoCommitsCause.IMPORT_FAILED)
    assert not fleet.resolves(quarantine_ref(_ITEM, 1))
    assert fleet.verified(kept) is False


def test_a_tip_that_does_not_descend_from_the_base_commit_never_verifies(fleet: _Fleet) -> None:
    # An unrelated history on the Attempt's branch imports (git can't tell), but
    # base..tip is not the Attempt's work: the verdict is no commits.
    _git("checkout", "-q", "--orphan", "unrelated", cwd=fleet.workspace)
    _git("commit", "-q", "--allow-empty", "-m", "unrelated", cwd=fleet.workspace)
    _git("branch", "-M", "unrelated", _BRANCH, cwd=fleet.workspace)
    fleet.hand_over(_BRANCH)

    kept: CommitsKept = fleet.import_commits()

    assert isinstance(kept, QuarantinedTip)
    assert _git("merge-base", "--is-ancestor", fleet.base.sha, kept.sha, cwd=fleet.home).returncode
    assert fleet.verified(kept) is False


def test_a_bundle_missing_the_attempts_branch_imports_nothing(fleet: _Fleet) -> None:
    fleet.commit()
    _git("branch", "other", cwd=fleet.workspace)
    fleet.hand_over(f"{fleet.base.sha}..other")
    kept: CommitsKept = fleet.import_commits()
    assert kept == NoCommitsKept(NoCommitsCause.IMPORT_FAILED)
    assert not any(ref.startswith("refs/squadra/") for ref in fleet.refs())


# --- what the import refuses to read ---------------------------------------------


def _host_bundle(fleet: _Fleet) -> Path:
    """A valid bundle of a commit on the host, outside the workspace (the bait)."""
    host_repo: Path = fleet.tmp / "host-secret"
    _git("clone", "-q", str(fleet.home), str(host_repo))
    _git("checkout", "-q", "-b", _BRANCH, cwd=host_repo)
    _git("commit", "-q", "--allow-empty", "-m", "host's", cwd=host_repo)
    bait: Path = fleet.tmp / "bait" / "commits.bundle"
    bait.parent.mkdir()
    made = _git("bundle", "create", str(bait), f"{fleet.base.sha}..{_BRANCH}", cwd=host_repo)
    assert made.returncode == 0, made.stderr
    return bait


def test_a_bundle_that_is_a_symlink_is_refused_and_its_target_never_read(fleet: _Fleet) -> None:
    # The link points at a valid bundle on the host: followed, it would import.
    bait: Path = _host_bundle(fleet)
    (fleet.workspace / ".squadra").mkdir()
    (fleet.workspace / ".squadra" / "commits.bundle").symlink_to(bait)

    kept: CommitsKept = fleet.import_commits()

    assert kept == NoCommitsKept(NoCommitsCause.BUNDLE_REFUSED)
    assert not fleet.resolves(quarantine_ref(_ITEM, 1))
    assert bait.is_file()


def test_a_squadra_dir_that_is_a_symlink_is_refused(fleet: _Fleet) -> None:
    # A link one level up, at .squadra itself, is refused the same way.
    bait: Path = _host_bundle(fleet)
    (fleet.workspace / ".squadra").symlink_to(bait.parent, target_is_directory=True)

    kept: CommitsKept = fleet.import_commits()

    assert kept == NoCommitsKept(NoCommitsCause.BUNDLE_REFUSED)
    assert not fleet.resolves(quarantine_ref(_ITEM, 1))


def test_a_bundle_that_is_a_directory_is_refused(fleet: _Fleet) -> None:
    (fleet.workspace / ".squadra" / "commits.bundle").mkdir(parents=True)
    assert fleet.import_commits() == NoCommitsKept(NoCommitsCause.BUNDLE_REFUSED)


def test_a_bundle_that_is_a_fifo_is_refused_without_blocking(fleet: _Fleet) -> None:
    (fleet.workspace / ".squadra").mkdir()
    os.mkfifo(fleet.workspace / ".squadra" / "commits.bundle")
    assert fleet.import_commits() == NoCommitsKept(NoCommitsCause.BUNDLE_REFUSED)


def test_no_marker_in_the_workspace_config_fires_during_the_import(fleet: _Fleet) -> None:
    # The workspace's config sets every key N41 checked to a command that drops a
    # marker. The import reads only the bundle file, so none runs.
    fleet.commit()
    fleet.hand_over()
    markers: dict[str, Path] = {}
    for key in _MARKER_KEYS:
        markers[key] = fleet.tmp / f"ran-{key}"
        _git("config", key, f"touch {markers[key]}", cwd=fleet.workspace)

    kept: CommitsKept = fleet.import_commits()

    assert isinstance(kept, QuarantinedTip)
    assert fleet.verified(kept) is True
    assert [key for key, marker in markers.items() if marker.exists()] == []


# --- the import only adds; the claim deletes (Juval, ledger N52) -------------------


def test_the_import_never_deletes_the_quarantine_ref(fleet: _Fleet) -> None:
    # A re-import with the bundle gone (or refused, or failing) leaves the tip an
    # earlier import kept under this number: only the claim deletes a ref.
    tip: str = fleet.commit()
    fleet.hand_over()
    assert isinstance(fleet.import_commits(), QuarantinedTip)
    (fleet.workspace / ".squadra" / "commits.bundle").unlink()

    assert fleet.import_commits() == NoCommitsKept(NoCommitsCause.NO_BUNDLE)

    assert _out("rev-parse", quarantine_ref(_ITEM, 1), cwd=fleet.home) == tip


def test_a_fetch_that_fails_leaves_the_quarantine_refs_prior_value(fleet: _Fleet) -> None:
    # Pins the git assumption option 2 rests on: the fetch targets only the scratch
    # ref, so a failed one never touches the quarantine ref.
    kept_before: str = fleet.base.sha
    _git("update-ref", quarantine_ref(_ITEM, 1), kept_before, cwd=fleet.home)
    own: str = fleet.commit("agent's own base")
    fleet.commit()
    fleet.hand_over(f"{own}..{_BRANCH}")  # a prerequisite FLEET_HOME lacks

    assert fleet.import_commits() == NoCommitsKept(NoCommitsCause.IMPORT_FAILED)

    assert _out("rev-parse", quarantine_ref(_ITEM, 1), cwd=fleet.home) == kept_before
    assert not fleet.resolves(import_scratch_ref(_ITEM, 1))


def test_a_tip_that_is_not_a_commit_never_reaches_the_quarantine_ref(fleet: _Fleet) -> None:
    # The bundle lists the Attempt's branch at a tree, not a commit (a header the
    # agent rewrote: git won't put a tree on refs/heads/ itself).
    tree: str = _out("rev-parse", "HEAD^{tree}", cwd=fleet.workspace)
    _git("tag", "a-tree", tree, cwd=fleet.workspace)
    bundle: Path = fleet.workspace / ".squadra" / "commits.bundle"
    bundle.parent.mkdir()
    made = _git(
        "bundle", "create", ".squadra/commits.bundle", "refs/tags/a-tree", cwd=fleet.workspace
    )
    assert made.returncode == 0, made.stderr
    raw: bytes = bundle.read_bytes()
    bundle.write_bytes(raw.replace(b" refs/tags/a-tree\n", f" refs/heads/{_BRANCH}\n".encode(), 1))

    assert fleet.import_commits() == NoCommitsKept(NoCommitsCause.IMPORT_FAILED)

    assert not fleet.resolves(quarantine_ref(_ITEM, 1))
    assert not any(ref.startswith("refs/squadra/") for ref in fleet.refs())


def test_the_import_logs_what_it_kept(fleet: _Fleet, capsys: pytest.CaptureFixture[str]) -> None:
    # The only record of a no-bundle exit until SQ7g2b's board texts: the access
    # that knows whether the ref is real states it, in the same words as before.
    assert fleet.import_commits() == NoCommitsKept(NoCommitsCause.NO_BUNDLE)
    fleet.commit()
    fleet.hand_over()
    assert isinstance(fleet.import_commits(), QuarantinedTip)

    lines: list[str] = capsys.readouterr().out.splitlines()
    assert [_untimed(line) for line in lines] == [
        f"supervisor: import: #{_ITEM} Attempt 1: no commits kept: no bundle handed over",
        f"supervisor: import: #{_ITEM} Attempt 1: commits kept in quarantine ref "
        f"{quarantine_ref(_ITEM, 1)}",
    ]


def _untimed(line: str) -> str:
    """A log line without its leading ``[<timestamp>] ``."""
    return re.sub(r"^\[[^\]]+\] ", "", line)


# --- the bundle copy survives short writes ------------------------------------------


def _bundle_bytes(fleet: _Fleet, size: int) -> bytes:
    """Write a ``size``-byte file where the bundle goes; return its contents."""
    payload: bytes = bytes(range(256)) * (size // 256 + 1)
    payload = payload[:size]
    (fleet.workspace / ".squadra").mkdir()
    (fleet.workspace / ".squadra" / "commits.bundle").write_bytes(payload)
    return payload


def test_a_short_write_still_copies_every_byte(
    fleet: _Fleet, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload: bytes = _bundle_bytes(fleet, 5000)
    real_write: Callable[[int, bytes | memoryview], int] = os.write

    def _few_bytes(fd: int, data: bytes | memoryview) -> int:
        return real_write(fd, data[:7])

    monkeypatch.setattr(workspace_module.os, "write", _few_bytes)
    copy: Path = fleet.tmp / "copy" / "commits.bundle"

    assert copy_bundle(fleet.workspace, copy) is None

    assert copy.read_bytes() == payload


def test_a_write_that_writes_nothing_fails_the_copy_and_leaves_nothing(
    fleet: _Fleet, monkeypatch: pytest.MonkeyPatch
) -> None:
    _bundle_bytes(fleet, 5000)

    def _nothing(_fd: int, _data: bytes | memoryview) -> int:
        return 0

    monkeypatch.setattr(workspace_module.os, "write", _nothing)
    copy: Path = fleet.tmp / "copy" / "commits.bundle"

    assert copy_bundle(fleet.workspace, copy) == NoCommitsCause.IMPORT_FAILED

    assert not copy.exists()


# --- the bundle's size cap (SQ21, ledger N53) ---------------------------------------


def _sparse_bundle(fleet: _Fleet, size: int) -> None:
    """As the agent: ``truncate -s <size> .squadra/commits.bundle``, which costs it nothing."""
    (fleet.workspace / ".squadra").mkdir(exist_ok=True)
    with (fleet.workspace / ".squadra" / "commits.bundle").open("wb") as bundle:
        bundle.truncate(size)


def test_a_sparse_bundle_over_the_size_cap_is_refused_before_it_is_copied(
    fleet: _Fleet, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _sparse_bundle(fleet, BUNDLE_SIZE_CAP_BYTES + 1)

    def _never(_source: int, _destination: Path) -> NoCommitsCause | None:
        raise AssertionError("an over-size bundle was copied")

    monkeypatch.setattr(workspace_module, "_copy_out", _never)

    assert fleet.import_commits() == NoCommitsKept(NoCommitsCause.BUNDLE_TOO_LARGE)

    assert str(NoCommitsCause.BUNDLE_TOO_LARGE) == "bundle too large: over the size cap"
    assert not (fleet.fleet_root / str(_ITEM) / "commits.bundle").exists()
    out: str = capsys.readouterr().out
    assert f"bundle of {BUNDLE_SIZE_CAP_BYTES + 1} bytes is over the size cap of " in out
    assert f"size cap of {BUNDLE_SIZE_CAP_BYTES} bytes" in out


def test_a_bundle_exactly_at_the_size_cap_imports(
    fleet: _Fleet, monkeypatch: pytest.MonkeyPatch
) -> None:
    tip: str = fleet.commit()
    fleet.hand_over()
    size: int = (fleet.workspace / ".squadra" / "commits.bundle").stat().st_size
    monkeypatch.setattr(workspace_module, "BUNDLE_SIZE_CAP_BYTES", size - 1)
    assert fleet.import_commits() == NoCommitsKept(NoCommitsCause.BUNDLE_TOO_LARGE)

    monkeypatch.setattr(workspace_module, "BUNDLE_SIZE_CAP_BYTES", size)

    assert fleet.import_commits() == QuarantinedTip(1, quarantine_ref(_ITEM, 1), tip)


def test_a_bundle_that_grows_while_copied_is_stopped_at_the_size_cap(
    fleet: _Fleet, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The size reported at the open is under the size cap; the source then yields more.
    size_cap: int = 5000
    _bundle_bytes(fleet, 100)
    bundle: Path = fleet.workspace / ".squadra" / "commits.bundle"
    real_open: Callable[[Path, str, int], int] = workspace_module.open_agent_written_file
    real_write: Callable[[int, bytes | memoryview], int] = os.write
    written: list[int] = []

    def _then_grow(workspace: Path, filename: str, size_cap: int) -> int:
        source: int = real_open(workspace, filename, size_cap)
        bundle.write_bytes(b"x" * (size_cap * 10))  # same inode, after the check
        return source

    def _counted(fd: int, data: bytes | memoryview) -> int:
        written.append(len(data))
        return real_write(fd, data)

    monkeypatch.setattr(workspace_module, "BUNDLE_SIZE_CAP_BYTES", size_cap)
    monkeypatch.setattr(workspace_module, "_COPY_CHUNK", 1000)
    monkeypatch.setattr(workspace_module, "open_agent_written_file", _then_grow)
    monkeypatch.setattr(workspace_module.os, "write", _counted)
    copy: Path = fleet.tmp / "copy" / "commits.bundle"

    assert copy_bundle(fleet.workspace, copy) == NoCommitsCause.BUNDLE_TOO_LARGE

    assert sum(written) == size_cap  # never a byte past it
    assert not copy.exists()


# --- git checks the objects an agent bundled (SQ21, ledger N53) ---------------------


def _hand_over_a_dotdot_tree(fleet: _Fleet) -> tuple[str, str]:
    """As the agent: bundle a commit whose tree has a ``..`` entry; return (tree, commit)."""
    blob: str = _out("rev-parse", "HEAD:app.txt", cwd=fleet.workspace)
    written = subprocess.run(
        ["git", "hash-object", "-t", "tree", "--literally", "-w", "--stdin"],
        cwd=fleet.workspace,
        input=b"100644 ..\0" + bytes.fromhex(blob),
        capture_output=True,
        check=True,
    )
    tree: str = written.stdout.decode().strip()
    commit: str = _out("commit-tree", "-p", fleet.base.sha, "-m", "bad", tree, cwd=fleet.workspace)
    _out("update-ref", f"refs/heads/{_BRANCH}", commit, cwd=fleet.workspace)
    fleet.hand_over()
    return tree, commit


def test_a_bundle_with_a_malformed_tree_is_refused(fleet: _Fleet) -> None:
    # On any git: one before 2.46 ignores fetch.fsckObjects on a bundle, but its
    # index-pack still checks the objects (ledger N54, N55).
    tree, commit = _hand_over_a_dotdot_tree(fleet)

    assert fleet.import_commits() == NoCommitsKept(NoCommitsCause.IMPORT_FAILED)

    assert not any(ref.startswith("refs/squadra/") for ref in fleet.refs())
    for name in (tree, commit):
        assert _git("cat-file", "-e", name, cwd=fleet.home).returncode != 0


def test_the_same_bundle_imports_without_the_checks(
    fleet: _Fleet, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The control: the fsck checks, and nothing else about the bundle, is what fails it.
    tree, commit = _hand_over_a_dotdot_tree(fleet)
    stripped: list[str] = []

    def _without_the_flag(argv: Sequence[str]) -> subprocess.CompletedProcess[str]:
        args: list[str] = list(argv)
        if "fetch.fsckObjects=true" in args:
            at: int = args.index("fetch.fsckObjects=true")
            del args[at - 1 : at + 1]
            stripped.append("fetch")
        return run_git(args)

    def _without_the_check(
        argv: Sequence[str], source: BinaryIO
    ) -> subprocess.CompletedProcess[str]:
        stripped.append("index-pack")
        return run_git_fed([arg for arg in argv if arg != "--fsck-objects"], source)

    monkeypatch.setattr(workspace_module, "run_git_fed", _without_the_check)
    access: BundleWorkspaceAccess = fleet.access(run=_without_the_flag)
    kept: CommitsKept = access.import_commits(_ITEM, 1, _BRANCH, fleet.workspace)

    assert stripped == ["index-pack", "fetch", "fetch"]
    assert kept == QuarantinedTip(1, quarantine_ref(_ITEM, 1), commit)
    assert _git("cat-file", "-e", tree, cwd=fleet.home).returncode == 0


# --- a failed import leaves nothing in FLEET_HOME (SQ22) ------------------------------


def _hand_over_a_corrupt_pack(fleet: _Fleet) -> None:
    """As the agent: hand over a good bundle with one byte of its pack flipped."""
    (fleet.workspace / "app.txt").write_text("changed\n" * 100)
    _out("commit", "-q", "-a", "-m", "agent", cwd=fleet.workspace)
    fleet.hand_over()
    bundle: Path = fleet.workspace / ".squadra" / "commits.bundle"
    raw: bytearray = bytearray(bundle.read_bytes())
    raw[-30] ^= 0xFF  # inside the last object, before the pack's 20-byte checksum
    bundle.write_bytes(raw)


def _hand_over_a_malformed_tree(fleet: _Fleet) -> None:
    """As the agent: hand over the ``..`` tree, for its effect only."""
    _hand_over_a_dotdot_tree(fleet)


_HandOver = Callable[[_Fleet], None]
_failed_imports = pytest.mark.parametrize(
    "hand_over",
    [
        pytest.param(_hand_over_a_malformed_tree, id="malformed-tree"),
        pytest.param(_hand_over_a_corrupt_pack, id="corrupt-pack"),
    ],
)


def _object_files(fleet: _Fleet) -> dict[str, int]:
    """Every file under ``FLEET_HOME``'s ``objects/``, with its size."""
    objects: Path = fleet.home / ".git" / "objects"
    return {
        str(path.relative_to(objects)): path.stat().st_size
        for path in objects.rglob("*")
        if path.is_file()
    }


def _scratch_repository(fleet: _Fleet) -> Path:
    """Where the import makes its scratch repository."""
    return import_scratch_repository_path(fleet.fleet_root, _ITEM)


@_failed_imports
def test_a_failed_import_leaves_fleet_homes_objects_as_they_were(
    fleet: _Fleet, hand_over: _HandOver
) -> None:
    hand_over(fleet)
    before: dict[str, int] = _object_files(fleet)

    assert fleet.import_commits() == NoCommitsKept(NoCommitsCause.IMPORT_FAILED)

    assert _object_files(fleet) == before  # no temporary pack, and no object


@_failed_imports
def test_a_re_import_every_tick_leaves_nothing_more(
    fleet: _Fleet,
    fleet_root: Path,
    fake_sandbox: FakeSandbox,
    make_issue: Callable[..., FakeIssue],
    make_status: Callable[..., FleetStatus],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
    monkeypatch: pytest.MonkeyPatch,
    hand_over: _HandOver,
) -> None:
    # A failed import runs twice in the exit's tick (the gather's, then the
    # exit's own) and never again while the exit is pending: the removal fails
    # here, so the second tick resumes at the removal and imports nothing.
    hand_over(fleet)
    _seed_exited_attempt(fleet, fleet_root, fake_sandbox, make_issue, make_status, exit_code=1)
    config: SquadraConfig = make_config(fleet_home=fleet.home, workspace_dir=fleet.workspace.parent)
    access: BundleWorkspaceAccess = fleet.access(fleet_root=fleet_root)
    causes: list[CommitsKept] = []
    real_import: Callable[[int, int, str, Path], CommitsKept] = access.import_commits

    def _recorded(item_id: int, attempt: int, branch: str, workspace: Path) -> CommitsKept:
        causes.append(real_import(item_id, attempt, branch, workspace))
        return causes[-1]

    def _kept(_workspace: Path) -> bool:
        return False

    monkeypatch.setattr(access, "import_commits", _recorded)
    cleanup = DeterministicCleanup(fleet.home, remove_tree=_kept, teardown=lambda _project: False)
    seams: TickSeams = make_seams(workspace=access, cleanup=cleanup)
    before: dict[str, int] = _object_files(fleet)

    for _ in range(2):
        assert run_tick(seams, config) == 0

    assert causes == [NoCommitsKept(NoCommitsCause.IMPORT_FAILED)] * 2
    assert _object_files(fleet) == before


def test_kept_commits_borrow_nothing_from_the_scratch_repository(fleet: _Fleet) -> None:
    (fleet.workspace / "new.txt").write_text("new\n")
    _out("add", "new.txt", cwd=fleet.workspace)
    tip: str = fleet.commit()
    fleet.hand_over()

    kept: CommitsKept = fleet.import_commits()

    assert kept == QuarantinedTip(1, quarantine_ref(_ITEM, 1), tip)
    assert not _scratch_repository(fleet).exists()
    assert _out("show", f"{tip}:new.txt", cwd=fleet.home) == "new"
    _out("fsck", "--full", "--strict", cwd=fleet.home)
    assert not (fleet.home / ".git" / "objects" / "info" / "alternates").exists()


def test_the_scratch_repository_is_gone_after_a_success_a_failure_and_an_exception(
    fleet: _Fleet,
) -> None:
    fleet.commit()
    fleet.hand_over()
    assert isinstance(fleet.import_commits(), QuarantinedTip)
    assert list((fleet.fleet_root / str(_ITEM)).iterdir()) == []

    made: list[bool] = []

    def _raise_at_the_fetch(argv: Sequence[str]) -> subprocess.CompletedProcess[str]:
        if "fetch" in argv:
            made.append(_scratch_repository(fleet).is_dir())
            raise RuntimeError("git runner died")
        return run_git(argv)

    with pytest.raises(RuntimeError, match="git runner died"):
        fleet.access(run=_raise_at_the_fetch).import_commits(_ITEM, 1, _BRANCH, fleet.workspace)
    assert made == [True]
    assert list((fleet.fleet_root / str(_ITEM)).iterdir()) == []

    _hand_over_a_corrupt_pack(fleet)
    assert fleet.import_commits() == NoCommitsKept(NoCommitsCause.IMPORT_FAILED)
    assert list((fleet.fleet_root / str(_ITEM)).iterdir()) == []


@pytest.mark.parametrize("leftover", ["repository", "file", "symlink"])
def test_a_scratch_repository_a_crash_left_never_stops_the_next_import(
    fleet: _Fleet, leftover: str
) -> None:
    tip: str = fleet.commit()
    fleet.hand_over()
    path: Path = _scratch_repository(fleet)
    path.parent.mkdir(parents=True)
    elsewhere: Path = fleet.tmp / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "keep").write_text("x")
    if leftover == "repository":
        _out("init", "-q", "--bare", str(path))
        (path / "HEAD").write_text("half-written")
        (path / "objects" / "info" / "alternates").write_text("/nowhere\n")
    elif leftover == "file":
        path.write_text("x")
    else:
        path.symlink_to(elsewhere, target_is_directory=True)

    assert fleet.import_commits() == QuarantinedTip(1, quarantine_ref(_ITEM, 1), tip)

    assert not path.exists()
    assert (elsewhere / "keep").read_text() == "x"  # a link is removed, never followed


def test_kept_commits_stay_one_pack_so_the_size_cap_bounds_them(fleet: _Fleet) -> None:
    # 40 versions of one incompressible file are small as deltas in the bundle's
    # pack. Unpacked into loose objects (git's default under 100 objects), each
    # would cost its full size in FLEET_HOME, far past the bundle's own.
    data: bytearray = bytearray(os.urandom(200_000))
    for n in range(40):
        data[n] ^= 0xFF
        (fleet.workspace / "big.bin").write_bytes(data)
        _out("add", "big.bin", cwd=fleet.workspace)
        fleet.commit(f"version {n}")
    fleet.hand_over()
    bundle_size: int = (fleet.workspace / ".squadra" / "commits.bundle").stat().st_size
    before: dict[str, int] = _object_files(fleet)

    assert isinstance(fleet.import_commits(), QuarantinedTip)

    added: dict[str, int] = {
        name: size for name, size in _object_files(fleet).items() if name not in before
    }
    assert all(name.startswith("pack/") for name in added)
    assert sum(added.values()) < bundle_size * 1.5


# --- the host's own git policy (PR #95's review; Juval, ledger N55) ---------------------


def _set_host_policy(fleet: _Fleet, monkeypatch: pytest.MonkeyPatch, policy: str) -> None:
    """Make ``policy`` the host's global git config from here on."""
    config: Path = fleet.tmp / "host-gitconfig"
    config.write_text(policy)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))


@pytest.mark.parametrize(
    ("policy", "works"),
    [
        pytest.param("[safe]\n\tbareRepository = explicit\n", True, id="bare-explicit"),
        # squadra can't run here and never overrides it: the claim's create already
        # fails, so no agent runs and no commits are lost.
        pytest.param('[protocol "file"]\n\tallow = never\n', False, id="file-never"),
    ],
)
def test_the_import_under_a_host_git_policy(
    fleet: _Fleet, monkeypatch: pytest.MonkeyPatch, policy: str, works: bool
) -> None:
    # One row per policy squadra has met: whether a claim and its import work there.
    # Either way, a failed import leaves FLEET_HOME's objects as they were.
    tip: str = fleet.commit()
    fleet.hand_over()
    _set_host_policy(fleet, monkeypatch, policy)
    before: dict[str, int] = _object_files(fleet)

    created: bool = (
        fleet.access().create("feat/other", fleet.workspace.parent / "other", fleet.base).created
    )
    kept: CommitsKept = fleet.import_commits()

    assert created is works
    if works:
        assert kept == QuarantinedTip(1, quarantine_ref(_ITEM, 1), tip)
    else:
        assert kept == NoCommitsKept(NoCommitsCause.IMPORT_FAILED)
        assert _object_files(fleet) == before

    _hand_over_a_dotdot_tree(fleet)
    before = _object_files(fleet)
    assert fleet.import_commits() == NoCommitsKept(NoCommitsCause.IMPORT_FAILED)
    assert _object_files(fleet) == before


@pytest.mark.parametrize("malformed", [False, True], ids=["good-bundle", "malformed-tree"])
def test_a_broken_scratch_repository_never_sends_git_up_into_fleet_home(
    fleet: _Fleet, malformed: bool
) -> None:
    # By default fleet root sits inside FLEET_HOME. A scratch repository git can't
    # recognise must fail the import, not have git find FLEET_HOME above it.
    if malformed:
        _hand_over_a_dotdot_tree(fleet)
    else:
        fleet.commit()
        fleet.hand_over()
    inside: Path = fleet.home / ".claude" / "fleet"
    broken: list[bool] = []

    def _break_after_init(argv: Sequence[str]) -> subprocess.CompletedProcess[str]:
        completed = run_git(argv)
        if "init" in argv:
            (import_scratch_repository_path(inside, _ITEM) / "HEAD").unlink()
            broken.append(True)
        return completed

    before: dict[str, int] = _object_files(fleet)

    kept: CommitsKept = fleet.access(fleet_root=inside, run=_break_after_init).import_commits(
        _ITEM, 1, _BRANCH, fleet.workspace
    )

    assert broken == [True]
    assert kept == NoCommitsKept(NoCommitsCause.IMPORT_FAILED)
    assert _object_files(fleet) == before


# --- through a real tick ------------------------------------------------------------


def _tick_seams(
    fleet: _Fleet, fleet_root: Path, make_seams: Callable[..., TickSeams], **overrides: object
) -> TickSeams:
    """Tick seams over the real workspace access and the real cleanup's git."""
    return make_seams(
        workspace=fleet.access(fleet_root=fleet_root),
        cleanup=DeterministicCleanup(fleet.home, teardown=lambda _project: True),
        **overrides,
    )


def _seed_exited_attempt(
    fleet: _Fleet,
    fleet_root: Path,
    fake_sandbox: FakeSandbox,
    make_issue: Callable[..., FakeIssue],
    make_status: Callable[..., FleetStatus],
    *,
    exit_code: int,
) -> None:
    """Attempt 1 of #7 claimed, its runner's status written, its container exited."""
    make_issue(_ITEM, title="x", state=Lifecycle.ACTIVE, tags=["fleet:claimed"])
    write(
        make_status(
            issue_id=_ITEM,
            runner_id=f"runner-{_ITEM}-a1",
            branch=_BRANCH,
            workspace=str(fleet.workspace),
            phase="tdd",
            attempt=1,
            last_heartbeat=datetime.now(UTC).isoformat(timespec="seconds"),
        ),
        fleet_root,
    )
    (fleet_root / str(_ITEM) / "base-commit").write_text(fleet.base.sha + "\n")
    fake_sandbox.seed(f"squadra-test-fleet-increment-{_ITEM}", SandboxExited(exit_code=exit_code))


def test_a_ref_an_earlier_claim_left_is_deleted_by_the_next_claim(
    fleet: _Fleet,
    fleet_root: Path,
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    make_issue: Callable[..., FakeIssue],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
) -> None:
    # Today's normal case, not an edge: in the contained flow every Attempt is 1,
    # so a requeued Increment's next claim reuses `<item>/1`. An earlier claim's
    # tip sits there, descends from the base commit and would verify. A real claim
    # of Attempt 1 deletes it; the Attempt then exits with a valid manifest and no
    # bundle, and reads as no commits. (An import that only reordered its delete
    # would leave the stale ref, and fail this test.)
    planted: str = fleet.commit("an earlier claim's")
    _git(
        "fetch", "-q", str(fleet.workspace), f"{_BRANCH}:{quarantine_ref(_ITEM, 1)}", cwd=fleet.home
    )
    assert _out("rev-parse", quarantine_ref(_ITEM, 1), cwd=fleet.home) == planted
    config: SquadraConfig = make_config(fleet_home=fleet.home, workspace_dir=fleet.workspace.parent)
    make_issue(_ITEM, title="x")
    seams: TickSeams = _tick_seams(fleet, fleet_root, make_seams, read_manifest=_valid_manifest)

    assert run_tick(seams, config) == 0  # the claim

    assert fake_board.item_state(_ITEM) == Lifecycle.ACTIVE
    assert not fleet.resolves(quarantine_ref(_ITEM, 1))
    claimed: Path = config.workspace_dir / increment_branch(_ITEM, "x", 1).replace("/", "+")
    assert claimed.is_dir()
    fake_sandbox.seed(f"squadra-test-fleet-increment-{_ITEM}", SandboxExited(exit_code=0))

    assert run_tick(seams, config) == 0  # the exit: valid manifest, no bundle

    assert not fleet.resolves(quarantine_ref(_ITEM, 1))
    assert "fleet:awaiting-pr-approval" not in fake_board.issues[_ITEM].tags


_Plant = Callable[[Path], None]


def _plant_bytes(filename: str, raw: bytes) -> _Plant:
    """An agent's move: write ``raw`` to ``.squadra/<filename>``."""

    def _plant(squadra_dir: Path) -> None:
        (squadra_dir / filename).write_bytes(raw)

    return _plant


def _plant_sparse_bundle(squadra_dir: Path) -> None:
    """An agent's move: a sparse bundle over the size cap."""
    with (squadra_dir / "commits.bundle").open("wb") as bundle:
        bundle.truncate(BUNDLE_SIZE_CAP_BYTES + 1)


def _plant_sparse_manifest(squadra_dir: Path) -> None:
    """An agent's move: a sparse terabyte manifest."""
    with (squadra_dir / MANIFEST_FILENAME).open("wb") as manifest:
        manifest.truncate(1 << 40)


def _plant_unreadable_manifest(squadra_dir: Path) -> None:
    """An agent's move: a manifest the host may not read."""
    (squadra_dir / MANIFEST_FILENAME).write_bytes(b'{"parked_state": "qa-ready"}')
    (squadra_dir / MANIFEST_FILENAME).chmod(0)


def _plant_manifest_symlink(squadra_dir: Path) -> None:
    """An agent's move: a manifest linking to a host file."""
    (squadra_dir / MANIFEST_FILENAME).symlink_to("/etc/hosts")


@pytest.mark.parametrize(
    "plant",
    [
        pytest.param(_plant_sparse_bundle, id="sparse-bundle"),
        pytest.param(_plant_bytes(MANIFEST_FILENAME, b"\xff"), id="manifest-invalid-utf-8"),
        pytest.param(_plant_bytes(MANIFEST_FILENAME, b"[" * 200_000), id="manifest-nested"),
        pytest.param(_plant_bytes(MANIFEST_FILENAME, b"9" * 5_000), id="manifest-long-integer"),
        pytest.param(_plant_unreadable_manifest, id="manifest-unreadable"),
        pytest.param(_plant_sparse_manifest, id="manifest-over-size-cap"),
        pytest.param(_plant_manifest_symlink, id="manifest-symlink"),
    ],
)
def test_one_agents_file_never_stops_another_increments_finalize(
    plant: _Plant,
    fleet: _Fleet,
    fleet_root: Path,
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    make_issue: Callable[..., FakeIssue],
    make_status: Callable[..., FleetStatus],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
) -> None:
    # The tick is shared: #7's agent hands over a hostile file and exits 0, and #41,
    # gathered after it, is merged and must still finalize in the same tick.
    (fleet.workspace / ".squadra").mkdir()
    plant(fleet.workspace / ".squadra")
    _seed_exited_attempt(fleet, fleet_root, fake_sandbox, make_issue, make_status, exit_code=0)
    make_issue(41, state=Lifecycle.DONE, tags=["fleet:claimed"])
    merged: Path = fleet.workspace.parent / "feat+increment-41-example"
    write(
        make_status(phase="parked", parked_state="awaiting-pr-approval", workspace=str(merged)),
        fleet_root,
    )
    fake_board.completed_prs["feat/increment-41-example"] = "https://pr/41"
    config: SquadraConfig = make_config(fleet_home=fleet.home, workspace_dir=fleet.workspace.parent)

    assert run_tick(_tick_seams(fleet, fleet_root, make_seams), config) == 0

    assert "fleet:claimed" not in fake_board.issues[41].tags
    assert load(41, fleet_root).phase == "done"
    assert "fleet:awaiting-pr-approval" not in fake_board.issues[_ITEM].tags
    assert not fleet.resolves(quarantine_ref(_ITEM, 1))
    assert not (fleet_root / str(_ITEM) / "commits.bundle").exists()


class _BoardError(RuntimeError):
    """A board error that ends the tick (not a refused state write)."""


def test_an_ending_written_after_the_workspace_is_gone_keeps_what_the_import_kept(
    fleet: _Fleet,
    fleet_root: Path,
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    make_issue: Callable[..., FakeIssue],
    make_status: Callable[..., FleetStatus],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Review item 3, under the resumable exit (Juval, N52's residual): tick N
    # tears down, imports, writes the exit record and removes the workspace,
    # then the board's remove_tag raises and ends the tick before the ending.
    # Tick N+1 resumes from the pending exit: it never re-imports (no bundle is
    # left to read), and the ending states what tick N's import kept.
    tip: str = fleet.commit()
    fleet.hand_over()
    _seed_exited_attempt(fleet, fleet_root, fake_sandbox, make_issue, make_status, exit_code=1)
    config: SquadraConfig = make_config(fleet_home=fleet.home, workspace_dir=fleet.workspace.parent)
    seams: TickSeams = _tick_seams(fleet, fleet_root, make_seams)

    def _raise(_item_id: int, _tag: str) -> None:
        raise _BoardError("board unavailable")

    with monkeypatch.context() as patch:
        patch.setattr(fake_board, "remove_tag", _raise)
        with pytest.raises(_BoardError):
            run_tick(seams, config)  # tick N

    assert not fleet.workspace.exists()
    assert "fleet:claimed" in fake_board.issues[_ITEM].tags
    assert (fleet_root / str(_ITEM) / "pending-exit.json").is_file()
    assert _out("rev-parse", quarantine_ref(_ITEM, 1), cwd=fleet.home) == tip

    assert run_tick(seams, config) == 0  # tick N+1: resumes at the ending

    assert _out("rev-parse", quarantine_ref(_ITEM, 1), cwd=fleet.home) == tip
    assert not (fleet_root / str(_ITEM) / "pending-exit.json").exists()
    [reaped] = fake_board.comments[_ITEM]
    assert isinstance(reaped, Reaped)
    assert reaped.commits_kept == QuarantinedTip(attempt=1, ref=quarantine_ref(_ITEM, 1), sha=tip)


def test_a_stale_status_never_destroys_the_earlier_attempts_ref(
    fleet: _Fleet,
    fleet_root: Path,
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    make_issue: Callable[..., FakeIssue],
    make_status: Callable[..., FleetStatus],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Review item 1: `<item>/1` was imported and the retry removed Attempt 1's
    # workspace. Attempt 2 was claimed, and its runner exited 70 before writing a
    # status, so the gather still reads status.attempt=1 and Attempt 1's branch.
    tip: str = fleet.commit()
    fleet.hand_over()
    assert isinstance(fleet.import_commits(attempt=1), QuarantinedTip)
    shutil.rmtree(fleet.workspace)
    _seed_exited_attempt(fleet, fleet_root, fake_sandbox, make_issue, make_status, exit_code=70)
    config: SquadraConfig = make_config(fleet_home=fleet.home, workspace_dir=fleet.workspace.parent)
    capsys.readouterr()

    assert run_tick(_tick_seams(fleet, fleet_root, make_seams), config) == 0

    assert _out("rev-parse", quarantine_ref(_ITEM, 1), cwd=fleet.home) == tip
    assert "no commits kept: no bundle handed over" in capsys.readouterr().out
    assert "fleet:awaiting-pr-approval" not in fake_board.issues[_ITEM].tags


def test_under_dry_run_no_unprefixed_line_names_a_quarantine_ref(
    fleet: _Fleet,
    fleet_root: Path,
    fake_sandbox: FakeSandbox,
    make_issue: Callable[..., FakeIssue],
    make_status: Callable[..., FleetStatus],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Review nit 6: a dry run writes no ref, so no line may claim one as kept. The
    # tick names no ref itself; the dry-run access says WOULD.
    fleet.commit()
    fleet.hand_over()
    _seed_exited_attempt(fleet, fleet_root, fake_sandbox, make_issue, make_status, exit_code=0)
    make_issue(8, title="y")  # a claim too, so the dry-run ref delete is planned
    config: SquadraConfig = make_config(fleet_home=fleet.home, workspace_dir=fleet.workspace.parent)
    before: list[str] = fleet.refs()
    capsys.readouterr()

    seams: TickSeams = dry_run_seams(
        _tick_seams(fleet, fleet_root, make_seams, read_manifest=_valid_manifest)
    )
    assert run_tick(seams, config) == 0

    lines: list[str] = capsys.readouterr().out.splitlines()
    naming: list[str] = [line for line in lines if "refs/squadra/quarantine/" in line]
    assert any(f"WOULD import refs/heads/{_BRANCH}" in line for line in naming)
    assert any("WOULD delete quarantine ref refs/squadra/quarantine/8/1" in line for line in naming)
    assert [line for line in naming if "[dry-run]" not in line] == []
    assert fleet.refs() == before


def _valid_manifest(_workspace: Path) -> ManifestRead:
    """A valid ``outcome.json`` read: the intent half of the triple is met."""
    return ManifestRead(present=True, valid=True, needs_decision=False, manifest=None)


# --- the dry-run import ------------------------------------------------------------


def test_the_dry_run_import_writes_no_ref_and_approximates_the_tip(
    fleet: _Fleet, capsys: pytest.CaptureFixture[str]
) -> None:
    tip: str = fleet.commit()
    fleet.hand_over()
    planted: str = quarantine_ref(_ITEM, 1)
    _git("update-ref", planted, fleet.base.sha, cwd=fleet.home)
    before: list[str] = fleet.refs()

    kept: CommitsKept = DryRunWorkspace(fleet.access()).import_commits(
        _ITEM, 1, _BRANCH, fleet.workspace
    )

    assert kept == QuarantinedTip(attempt=1, ref=planted, sha=tip)
    assert fleet.refs() == before
    assert _out("rev-parse", planted, cwd=fleet.home) == fleet.base.sha  # not even deleted
    assert not (fleet.fleet_root / str(_ITEM)).exists()
    assert (
        f"WOULD import refs/heads/{_BRANCH} of #{_ITEM} into {planted}" in capsys.readouterr().out
    )


def test_the_dry_run_import_refuses_what_the_real_one_refuses(fleet: _Fleet) -> None:
    bait: Path = _host_bundle(fleet)
    (fleet.workspace / ".squadra").mkdir()
    (fleet.workspace / ".squadra" / "commits.bundle").symlink_to(bait)
    dry = DryRunWorkspace(fleet.access())
    assert dry.import_commits(_ITEM, 1, _BRANCH, fleet.workspace) == NoCommitsKept(
        NoCommitsCause.BUNDLE_REFUSED
    )
    (fleet.workspace / ".squadra" / "commits.bundle").unlink()
    assert dry.import_commits(_ITEM, 1, _BRANCH, fleet.workspace) == NoCommitsKept(
        NoCommitsCause.NO_BUNDLE
    )


def test_the_dry_run_import_refuses_a_bundle_over_the_size_cap(fleet: _Fleet) -> None:
    _sparse_bundle(fleet, BUNDLE_SIZE_CAP_BYTES + 1)
    dry = DryRunWorkspace(fleet.access())
    assert dry.import_commits(_ITEM, 1, _BRANCH, fleet.workspace) == NoCommitsKept(
        NoCommitsCause.BUNDLE_TOO_LARGE
    )
