"""Unit tests for the host-side app-repo bootstrap (``squadra.repo``).

Drives :func:`ensure_app_repo` against a canned git runner (no live git) and a
temp ``fleet_home`` to cover the clone-if-absent / fetch-(reset)-if-present
branches, the dry-run no-clobber path, and the load-bearing security properties:
the PAT never appears in argv, and every host-side op pins ``core.hooksPath``.
Also covers the remote auth probe (:func:`target_remote_url` / :func:`remote_auth_ok`)
the supervisor's claim-only preflight depends on. The per-host credential
boundary itself is covered in ``tests/test_remote_auth.py``.
"""

from collections.abc import Sequence
from pathlib import Path
import subprocess
import sys
import time

import pytest

from squadra import repo as repo_module
from squadra.repo import (
    FETCH_TIMEOUT_SECONDS,
    SyncResult,
    ensure_app_repo,
    ensure_app_repo_from_env,
    remote_auth_ok,
    target_remote_url,
)

_REPO_URL = "https://dev.azure.com/your-org/example-project/_git/app-backend"


class _CannedGit:
    """Records argv and returns a configurable exit per matched argv substring."""

    def __init__(self, *, results: dict[str, int] | None = None) -> None:
        self._results = results or {}
        self.calls: list[list[str]] = []

    def __call__(self, args: Sequence[str]) -> subprocess.CompletedProcess[str]:
        arglist: list[str] = list(args)
        self.calls.append(arglist)
        joined: str = " ".join(arglist)
        for key, code in self._results.items():
            if key in joined:
                return subprocess.CompletedProcess(arglist, code, "", "")
        return subprocess.CompletedProcess(arglist, 0, "", "")

    @property
    def verbs(self) -> list[str]:
        # The remote ops only; ``remote get-url`` (resolving origin's credential) is a read.
        ops: set[str] = {"clone", "fetch", "reset"}
        return [verb for c in self.calls for verb in c if verb in ops]


def test_clones_when_absent(tmp_path: Path) -> None:
    git = _CannedGit()
    home: Path = tmp_path / "app-backend"

    assert ensure_app_repo(repo_url=_REPO_URL, fleet_home=home, run=git).result is SyncResult.SYNCED

    assert git.verbs == ["clone"]
    clone: list[str] = git.calls[0]
    assert _REPO_URL in clone
    assert str(home) in clone


def test_fetch_and_reset_when_present(tmp_path: Path) -> None:
    git = _CannedGit()
    (tmp_path / ".git").mkdir()

    assert (
        ensure_app_repo(repo_url=_REPO_URL, fleet_home=tmp_path, run=git).result
        is SyncResult.SYNCED
    )

    assert git.verbs == ["fetch", "reset"]
    assert git.calls[-1][-1] == "origin/main"


def test_dry_run_fetches_but_does_not_reset(tmp_path: Path) -> None:
    git = _CannedGit()
    (tmp_path / ".git").mkdir()

    outcome = ensure_app_repo(repo_url=_REPO_URL, fleet_home=tmp_path, mutate=False, run=git)
    assert outcome.result is SyncResult.SYNCED

    assert git.verbs == ["fetch"]  # no reset --hard in a dry-run


def test_failed_fetch_short_circuits(tmp_path: Path) -> None:
    git = _CannedGit(results={"fetch": 1})
    (tmp_path / ".git").mkdir()

    outcome = ensure_app_repo(repo_url=_REPO_URL, fleet_home=tmp_path, run=git)
    assert outcome.result is SyncResult.REMOTE_UNAVAILABLE
    assert outcome.reason == "git fetch origin failed (exit 1)"
    assert git.verbs == ["fetch"]  # reset never attempted off a stale base


def test_a_failed_reset_after_a_fetch_is_local(tmp_path: Path) -> None:
    git = _CannedGit(results={"reset --hard": 1})
    (tmp_path / ".git").mkdir()

    outcome = ensure_app_repo(repo_url=_REPO_URL, fleet_home=tmp_path, run=git)
    assert outcome.result is SyncResult.LOCAL_FAILED
    assert git.verbs == ["fetch", "reset"]


def test_a_failed_clone_is_no_checkout(tmp_path: Path) -> None:
    git = _CannedGit(results={"clone": 128})
    outcome = ensure_app_repo(repo_url=_REPO_URL, fleet_home=tmp_path / "app", run=git)
    assert outcome.result is SyncResult.NO_CHECKOUT


def test_a_stalled_fetch_is_remote_unavailable(tmp_path: Path) -> None:
    # A stalled remote degrades the tick instead of hanging the oneshot service.
    (tmp_path / ".git").mkdir()

    def _stalls(args: Sequence[str]) -> subprocess.CompletedProcess[str]:
        if "fetch" in args:
            raise subprocess.TimeoutExpired(list(args), FETCH_TIMEOUT_SECONDS)
        return subprocess.CompletedProcess(list(args), 0, "", "")

    outcome = ensure_app_repo(repo_url=_REPO_URL, fleet_home=tmp_path, run=_stalls)
    assert outcome.result is SyncResult.REMOTE_UNAVAILABLE
    assert "timed out after 120s" in outcome.reason


def test_the_default_fetch_runner_is_non_interactive() -> None:
    script: str = "import os; print(os.environ['GIT_TERMINAL_PROMPT'])"
    done = repo_module._run_git_fetch([sys.executable, "-c", script])  # pyright: ignore[reportPrivateUsage]
    assert done.returncode == 0
    assert done.stdout.strip() == "0"
    assert FETCH_TIMEOUT_SECONDS == 120.0


def test_a_timed_out_fetch_gets_sigterm_before_sigkill(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # git removes its .lock files on SIGTERM; SIGKILL at once would strand them.
    marker: Path = tmp_path / "terminated"
    script: str = (
        "import signal, sys, time\n"
        "def _term(*_):\n"
        f"    open({str(marker)!r}, 'w').close()\n"
        "    sys.exit(143)\n"
        "signal.signal(signal.SIGTERM, _term)\n"
        "print('ready', flush=True)\n"
        "time.sleep(60)\n"
    )
    monkeypatch.setattr(repo_module, "FETCH_TIMEOUT_SECONDS", 1.0)
    with pytest.raises(subprocess.TimeoutExpired):
        repo_module._run_git_fetch([sys.executable, "-c", script])  # pyright: ignore[reportPrivateUsage]
    assert marker.exists()


def test_a_fetch_that_ignores_sigterm_is_killed_after_the_grace(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    script: str = (
        "import signal, time\nsignal.signal(signal.SIGTERM, signal.SIG_IGN)\ntime.sleep(60)\n"
    )
    monkeypatch.setattr(repo_module, "FETCH_TIMEOUT_SECONDS", 0.5)
    monkeypatch.setattr(repo_module, "FETCH_TERM_GRACE_SECONDS", 0.5)
    started: float = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        repo_module._run_git_fetch([sys.executable, "-c", script])  # pyright: ignore[reportPrivateUsage]
    assert time.monotonic() - started < 30


def test_a_stale_lock_names_its_file_in_the_reason(tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    lock: str = f"{tmp_path}/.git/refs/remotes/origin/main.lock"
    stderr: str = (
        "error: cannot lock ref 'refs/remotes/origin/main': "
        f"Unable to create '{lock}': File exists.\n"
    )

    def _git(args: Sequence[str]) -> subprocess.CompletedProcess[str]:
        code: int = 1 if "fetch" in args else 0
        out: str = _REPO_URL if "get-url" in args else ""
        return subprocess.CompletedProcess(list(args), code, out, stderr if code else "")

    outcome = ensure_app_repo(repo_url=_REPO_URL, fleet_home=tmp_path, run=_git)
    assert outcome.result is SyncResult.REMOTE_UNAVAILABLE
    assert lock in outcome.reason
    assert "remove the stale lock" in outcome.reason


def test_from_env_with_a_checkout_but_no_url_refuses_claims_only(tmp_path: Path) -> None:
    # A unit rendered before install-units filled the URL in: the host keeps
    # reaping and finalizing; nothing is fetched.
    (tmp_path / ".git").mkdir()
    git = _CannedGit()
    outcome = ensure_app_repo_from_env(run=git, environ={"FLEET_HOME": str(tmp_path)})
    assert outcome.result is SyncResult.URL_UNSET
    assert "re-run install-units" in outcome.reason
    assert git.calls == []


def test_from_env_names_the_one_unset_variable(tmp_path: Path) -> None:
    outcome = ensure_app_repo_from_env(run=_CannedGit(), environ={"FLEET_HOME": str(tmp_path)})
    assert outcome.result is SyncResult.UNCONFIGURED
    assert outcome.reason.startswith("FLEET_APP_REPO_URL not set")


def test_base_branch_override(tmp_path: Path) -> None:
    git = _CannedGit()
    (tmp_path / ".git").mkdir()

    ensure_app_repo(repo_url=_REPO_URL, fleet_home=tmp_path, base_branch="develop", run=git)

    assert git.calls[-1][-1] == "origin/develop"


def test_pat_never_in_argv_and_hooks_pinned(tmp_path: Path) -> None:
    git = _CannedGit()
    home: Path = tmp_path / "app-backend"

    ensure_app_repo(repo_url=_REPO_URL, fleet_home=home, run=git)

    for call in git.calls:
        joined: str = " ".join(call)
        if "get-url" in call:
            continue  # a local read, not a remote op
        # The credential helper carries only the *variable reference*, never a value.
        assert "$AZURE_DEVOPS_EXT_PAT" in joined
        assert "credential.helper=" in joined
        # Every host-side git op defeats checkout-planted hooks (#193).
        assert "core.hooksPath=/dev/null" in call


def test_from_env_skips_when_unconfigured() -> None:
    git = _CannedGit()
    outcome = ensure_app_repo_from_env(run=git, environ={})
    assert outcome.result is SyncResult.UNCONFIGURED
    assert "FLEET_APP_REPO_URL and FLEET_HOME not set" in outcome.reason
    assert git.calls == []


def test_from_env_resolves_url_and_home(tmp_path: Path) -> None:
    git = _CannedGit()
    home: Path = tmp_path / "checkout"
    result = ensure_app_repo_from_env(
        run=git,
        environ={"FLEET_APP_REPO_URL": _REPO_URL, "FLEET_HOME": str(home)},
    )
    assert result.result is SyncResult.SYNCED
    assert git.verbs == ["clone"]


def test_unknown_host_clone_fails_closed(tmp_path: Path) -> None:
    git = _CannedGit()
    url: str = "https://gitlab.example.com/owner/app.git"
    outcome = ensure_app_repo(repo_url=url, fleet_home=tmp_path / "app", run=git)
    assert outcome.result is SyncResult.NO_CHECKOUT
    assert git.calls == []  # no credential, so no remote op at all


def test_unknown_host_fetch_fails_closed(tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    git = _CannedGit()
    url: str = "https://gitlab.example.com/owner/app.git"
    outcome = ensure_app_repo(repo_url=url, fleet_home=tmp_path, run=git)
    assert outcome.result is SyncResult.REMOTE_UNAVAILABLE
    assert git.verbs == []  # resolved origin (a read), then no fetch


# --- remote auth probe (target_remote_url / remote_auth_ok) -------------------


class _StubGit:
    """Git runner returning a fixed (returncode, stdout); records argv."""

    def __init__(
        self, *, returncode: int = 0, stdout: str = "", raises: Exception | None = None
    ) -> None:
        self._returncode = returncode
        self._stdout = stdout
        self._raises = raises
        self.calls: list[list[str]] = []

    def __call__(self, args: Sequence[str]) -> subprocess.CompletedProcess[str]:
        self.calls.append(list(args))
        if self._raises is not None:
            raise self._raises
        return subprocess.CompletedProcess(list(args), self._returncode, self._stdout, "")


def test_target_remote_url_prefers_fleet_home_origin(tmp_path: Path) -> None:
    git = _StubGit(returncode=0, stdout=_REPO_URL + "\n")
    # origin resolves -> the env fallback is never consulted.
    url = target_remote_url(tmp_path, run=git, environ={"FLEET_APP_REPO_URL": "https://other"})
    assert url == _REPO_URL
    call: list[str] = git.calls[0]
    # full host-side argv: hooks guard + narrow safe.directory + -C <path> + verb.
    assert call[0] == "git"
    assert "core.hooksPath=/dev/null" in call
    assert f"safe.directory={tmp_path}" in call
    assert "safe.directory=*" not in call
    ci: int = call.index("-C")
    assert call[ci : ci + 5] == ["-C", str(tmp_path), "remote", "get-url", "origin"]


def test_target_remote_url_falls_back_to_app_repo_url_env(tmp_path: Path) -> None:
    git = _StubGit(returncode=2, stdout="")  # no origin configured
    url = target_remote_url(tmp_path, run=git, environ={"FLEET_APP_REPO_URL": _REPO_URL})
    assert url == _REPO_URL


def test_target_remote_url_none_when_unresolved(tmp_path: Path) -> None:
    git = _StubGit(returncode=2, stdout="")
    assert target_remote_url(tmp_path, run=git, environ={}) is None


def test_remote_auth_ok_true_on_rc_zero() -> None:
    git = _StubGit(returncode=0)
    assert remote_auth_ok(_REPO_URL, run=git) is True
    call: list[str] = git.calls[0]
    assert call[-2:] == ["ls-remote", _REPO_URL]
    joined: str = " ".join(call)
    # The PAT travels via the credential helper's *variable reference*, never a value,
    # and the host-side hooks guard is pinned (matching ensure_app_repo).
    assert "$AZURE_DEVOPS_EXT_PAT" in joined
    assert "credential.helper=" in joined
    assert "core.hooksPath=/dev/null" in call


def test_remote_auth_ok_false_on_rejected_pat() -> None:
    git = _StubGit(returncode=128)  # git ls-remote auth failure
    assert remote_auth_ok(_REPO_URL, run=git) is False


def test_remote_auth_ok_false_on_timeout() -> None:
    git = _StubGit(raises=subprocess.TimeoutExpired(cmd="git", timeout=30))
    assert remote_auth_ok(_REPO_URL, run=git) is False


def test_remote_auth_ok_false_when_git_missing() -> None:
    git = _StubGit(raises=FileNotFoundError("git"))
    assert remote_auth_ok(_REPO_URL, run=git) is False


def test_remote_auth_ok_unknown_host_fails_closed_without_git() -> None:
    git = _StubGit(returncode=0)
    assert remote_auth_ok("https://gitlab.example.com/owner/app.git", run=git) is False
    assert git.calls == []
