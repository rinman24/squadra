"""An in-memory ``WorkspaceAccess`` fake for the workspace contract suite.

:class:`FakeWorkspace` conforms structurally to
:class:`squadra.workspace.WorkspaceAccess` and records what it was asked to do,
so the contract and supervisor suites can assert the claim's fetch and create
without a live git checkout. A failed fetch and a failed create are seedable.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
import subprocess

from squadra.workspace import (
    BaseCommit,
    CommitsKept,
    NoCommitsCause,
    NoCommitsKept,
    WorkspaceCreateResult,
)

FAKE_BASE: BaseCommit = BaseCommit("b" * 40)


@dataclass
class FakeWorkspace:
    """``WorkspaceAccess`` fake: records operations, seedable failures.

    ``kept`` is what every import returns (default: no bundle handed over).
    """

    base: BaseCommit | None = FAKE_BASE
    fail_branches: set[str] = field(default_factory=set[str])
    kept: CommitsKept = NoCommitsKept(NoCommitsCause.NO_BUNDLE)

    fetched: list[str] = field(default_factory=list[str])
    created: list[tuple[str, Path, BaseCommit]] = field(
        default_factory=list[tuple[str, Path, BaseCommit]]
    )
    imported: list[tuple[int, int, str, Path]] = field(
        default_factory=list[tuple[int, int, str, Path]]
    )

    def read_base(self, base_branch: str) -> BaseCommit | None:
        """Return the seeded base commit (no fetch)."""
        return self.base

    def fetch_base(self, base_branch: str) -> BaseCommit | None:
        """Record the fetch; return the seeded base commit (``None``: a failed fetch)."""
        self.fetched.append(base_branch)
        return self.base

    def create(self, branch: str, workspace: Path, base: BaseCommit) -> WorkspaceCreateResult:
        """Record the create; honor a seeded branch failure."""
        self.created.append((branch, workspace, base))
        return WorkspaceCreateResult(created=branch not in self.fail_branches, branch=branch)

    def import_commits(
        self, item_id: int, attempt: int, branch: str, workspace: Path
    ) -> CommitsKept:
        """Record the import; return the seeded result."""
        self.imported.append((item_id, attempt, branch, workspace))
        return self.kept


def _verb(argv: Sequence[str]) -> tuple[str, ...]:
    """The tokens after the hardening and ``-C <dir>``: the verb and its args."""
    tokens: list[str] = list(argv)
    if "-C" in tokens:
        return tuple(tokens[tokens.index("-C") + 2 :])
    while tokens and tokens[0] in ("git", "-c"):
        tokens = tokens[2:] if tokens[0] == "-c" else tokens[1:]
    return tuple(tokens)


@dataclass
class ScriptedGit:
    """A git runner for :class:`squadra.workspace.BundleWorkspaceAccess` with no live git.

    Answers ``rev-parse`` with ``base`` (the base commit, and ``HEAD`` once
    checked out), ``remote`` with ``remotes``, and ``for-each-ref`` with the
    branch a ``checkout -b`` made plus ``extra_refs``; exits non-zero for any
    verb listed in ``fail``. Records every argv.
    """

    base: str = FAKE_BASE.sha
    remotes: list[str] = field(default_factory=list[str])
    extra_refs: list[str] = field(default_factory=list[str])
    fail: set[str] = field(default_factory=set[str])
    calls: list[list[str]] = field(default_factory=list[list[str]])
    _branch: str | None = None

    def __call__(self, args: Sequence[str]) -> "subprocess.CompletedProcess[str]":
        """Record ``args``; answer as the scripted repository would."""
        argv: list[str] = list(args)
        self.calls.append(argv)
        verb: tuple[str, ...] = _verb(argv)
        stdout: str = ""
        if verb[0] in self.fail:
            return subprocess.CompletedProcess(argv, 1, "", "scripted failure")
        if verb[0] == "rev-parse":
            stdout = self.base + "\n"
        elif verb[:3] == ("checkout", "--quiet", "-b"):
            self._branch = verb[3]
        elif verb == ("remote",):
            stdout = "".join(f"{name}\n" for name in self.remotes)
        elif verb[0] == "for-each-ref":
            refs: list[str] = [f"refs/heads/{self._branch}"] if self._branch else []
            stdout = "".join(f"{ref}\n" for ref in [*refs, *self.extra_refs])
        return subprocess.CompletedProcess(argv, 0, stdout, "")

    def verbs(self) -> list[tuple[str, ...]]:
        """Every recorded call's verb and args, in order."""
        return [_verb(call) for call in self.calls]
