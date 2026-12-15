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

from collections.abc import Callable
from datetime import UTC, datetime
import os
from pathlib import Path
import re
import shutil
import subprocess

import pytest

from squadra import workspace as workspace_module
from squadra.cleanup import DeterministicCleanup
from squadra.config import SquadraConfig, default_workspace_dir
from squadra.domain import Lifecycle, SandboxExited
from squadra.dry_run import DryRunWorkspace
from squadra.engines import increment_branch
from squadra.git_host import FleetHome
from squadra.manifest import ManifestRead
from squadra.remote_auth import CredentialKind, RemoteCredential
from squadra.status import FleetStatus, write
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
    NoCommitsCause,
    NoCommitsKept,
    QuarantinedTip,
    copy_bundle,
    import_scratch_ref,
    quarantine_ref,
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

    def access(self, *, euid: int = 1000, fleet_root: Path | None = None) -> BundleWorkspaceAccess:
        """The claim's adapter, as the supervisor builds it (a non-root uid by default)."""
        return BundleWorkspaceAccess(
            self.home,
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


class _BoardError(RuntimeError):
    """A board error that ends the tick (not a refused state write)."""


def test_a_re_import_after_the_workspace_is_gone_keeps_the_earlier_tip(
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
    # Review item 3: tick N imports and retries; the teardown fails, the workspace
    # is removed, then the board's remove_tag raises and ends the tick. Tick N+1
    # finds the item still ACTIVE, claimed and exited, with no workspace: its
    # re-import must not destroy what tick N kept.
    tip: str = fleet.commit()
    fleet.hand_over()
    _seed_exited_attempt(fleet, fleet_root, fake_sandbox, make_issue, make_status, exit_code=1)
    fake_sandbox.fail_teardown.add(f"squadra-test-fleet-increment-{_ITEM}")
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
    assert _out("rev-parse", quarantine_ref(_ITEM, 1), cwd=fleet.home) == tip

    assert run_tick(seams, config) == 0  # tick N+1: the re-import finds no bundle

    assert _out("rev-parse", quarantine_ref(_ITEM, 1), cwd=fleet.home) == tip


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
