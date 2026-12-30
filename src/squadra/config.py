"""The fleet's effective run configuration — layered, validate-against-board.

``SquadraConfig`` is the frozen, per-tick configuration the supervisor, the
engines, and the composition root consume. It is assembled with modern layered
precedence::

    built-in defaults  <  squadra.toml  <  FLEET_* env  <  CLI flag

Only the un-defaultable is required: the ``provider`` (defaulted to ``ado`` for
minimum adoption friction), ``[board.states]`` *unless* the provider's
process is inferable (``ado`` defaults to ADO-Basic's ``To Do/Doing/Done``;
other providers must declare their states), ``[board].claim_scope``,
``[fleet] name``, and, for ``provider = "github"`` only, ``[board.github]``
(repository and project). Everything else has a default.

Claim scope and the fleet name are the deliberate exceptions to "default
everything": neither has a default or an env layer, and loading fails closed
(``ConfigError``) until the operator declares them. Claim scope says what on the
board is claimable (WSQ1): a board pointed at by a forgotten config line must
stop at this check, not reach every queued item. The fleet name is the fleet's
identity (N34): every host-global name (systemd units, sandbox compose projects,
the tmux ticker, the default ``tag_prefix``) derives from it, so two fleets on
one host cannot collide, and a default would recreate the collision.

Safety is **validate-against-board**, not mandatory typing: ``BoardAccess.
validate_config()`` resolves the configured state names / base branch against
the live board at ``squadra init --check`` and at each tick's startup, and
fails loud — see :mod:`squadra.board`. Operational/secret knobs
(``FLEET_MAX_RUNNERS``, the intervals, ``FLEET_MAX_ATTEMPTS``, ``FLEET_MODEL``/
``FLEET_EFFORT``, ``FLEET_HOME``/``FLEET_ROOT``/``FLEET_PYTHON``, the PAT) stay
env-only with today's defaults (resolved in :mod:`squadra.constants`).
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import Enum
import os
from pathlib import Path
import re
import tomllib
from typing import Final, cast

from squadra.constants import (
    FLEET_EFFORT,
    FLEET_MAX_RUNNERS,
    FLEET_MODEL,
    FLEET_ROOT,
    HEARTBEAT_INTERVAL_SECONDS,
    MAX_ATTEMPTS,
    STALENESS_THRESHOLD_SECONDS,
)
from squadra.domain import Lifecycle, Tags
from squadra.git_host import FleetHome

CONFIG_FILENAME: Final[str] = "squadra.toml"
DEFAULT_PROVIDER: Final[str] = "ado"
GITHUB_PROVIDER: Final[str] = "github"
DEFAULT_BASE_BRANCH: Final[str] = "main"
DEFAULT_BRANCH_TEMPLATE: Final[str] = "feat/increment-{id}-{slug}"
# Workspaces live outside FLEET_HOME, by default in its sibling
# ``<FLEET_HOME>.workspaces`` (fleet-host: /opt/squadra/app-backend.workspaces).
WORKSPACE_DIR_SUFFIX: Final[str] = ".workspaces"
# The retired key: refused wherever it appears, never silently ignored.
_RETIRED_WORKTREE_DIR_KEY: Final[str] = "worktree_dir"
DEFAULT_RUNNER_SKILL: Final[str] = "/afk-increment-runner"
DEFAULT_TDD_SKILL: Final[str] = "/tdd"
DEFAULT_QA_SKILL: Final[str] = "/qa"
DEFAULT_CLEANUP_SKILL: Final[str] = "/cleanup-merged-branches"

# ``[fleet] name``: lowercase letters, digits and hyphens, starting with a letter
# or digit, at most 24 characters. Every derived name stays valid: a compose
# project (lowercase alphanumerics, ``-``, ``_``; alphanumeric first), a systemd
# unit name, a tmux session (no ``.`` or ``:``), and ``<name>:<suffix>`` within
# GitHub's 50-character label limit for the longest tag suffix.
FLEET_NAME_PATTERN: Final[re.Pattern[str]] = re.compile(r"[a-z0-9][a-z0-9-]{0,23}")

# ADO's Basic process is the one provider whose states are inferable, so it is
# the only one that may omit ``[board.states]`` (design note, Configuration §).
ADO_BASIC_STATES: Final[Mapping[Lifecycle, tuple[str, ...]]] = {
    Lifecycle.QUEUED: ("To Do",),
    Lifecycle.ACTIVE: ("Doing",),
    Lifecycle.DONE: ("Done",),
}

_LIFECYCLE_BY_TOML_KEY: Final[Mapping[str, Lifecycle]] = {
    "queued": Lifecycle.QUEUED,
    "active": Lifecycle.ACTIVE,
    "done": Lifecycle.DONE,
    "withdrawn": Lifecycle.WITHDRAWN,
}
# A board need not have a withdrawn column (ADO-Basic has none), so that bucket
# may be omitted; every other bucket must be declared.
_OPTIONAL_STATE_KEYS: Final[frozenset[str]] = frozenset({"withdrawn"})


class ConfigError(ValueError):
    """Raised when squadra.toml or the resolved configuration is malformed."""


class ClaimScope(Enum):
    """What on the board the fleet may claim (``[board].claim_scope``, required).

    - :attr:`PARENTS` — only queued items whose parent is in ``parent_scope_ids``.
    - :attr:`WHOLE_BOARD` — every queued item; ``parent_scope_ids`` must be empty.
    """

    PARENTS = "parents"
    WHOLE_BOARD = "whole-board"


def parent_in_claim_scope(
    parent: int | None, claim_scope: ClaimScope, parent_scope_ids: tuple[int, ...]
) -> bool:
    """Whether an item under ``parent`` is inside ``[board].claim_scope``.

    The one definition of claim scope: the adapters' ``in_claim_scope`` (the
    tick's claim gate), the increment query and the increment writes all use
    it, so they cannot disagree. It lives beside :class:`ClaimScope` so the
    board adapters reach it without calling up into :mod:`squadra.engines`,
    which re-exports it (SQ5f).
    """
    return claim_scope is ClaimScope.WHOLE_BOARD or parent in parent_scope_ids


def item_in_claim_scope(
    read_parent: Callable[[], int | None],
    claim_scope: ClaimScope,
    parent_scope_ids: tuple[int, ...],
) -> bool:
    """:func:`parent_in_claim_scope` for an item, reading its parent only when the answer needs it.

    The adapters' ``BoardAccess.in_claim_scope`` (SQ5f). Under ``"whole-board"``
    the answer does not depend on the parent, so ``read_parent`` (a board read)
    is not called.
    """
    parent: int | None = None if claim_scope is ClaimScope.WHOLE_BOARD else read_parent()
    return parent_in_claim_scope(parent, claim_scope, parent_scope_ids)


@dataclass(frozen=True, slots=True)
class GitHubBoardConfig:
    """``[board.github]``: the one repository and one Projects v2 board a GitHub board is.

    ``repository`` must be ``FLEET_HOME``'s ``origin``, checked by the adapter's
    ``validate_config()`` (N34): a fleet is one repository.
    """

    repository: str  # "owner/name": the issues the board's items are
    project_owner: str  # the user or organization that owns the project
    project_number: int  # the project's number under that owner

    @property
    def repository_owner(self) -> str:
        """The owner half of :attr:`repository`."""
        return self.repository.split("/", 1)[0]

    @property
    def repository_name(self) -> str:
        """The name half of :attr:`repository`."""
        return self.repository.split("/", 1)[1]


@dataclass(frozen=True, slots=True)
class SquadraConfig:
    """One tick's effective configuration (defaults < toml < env < flag, frozen)."""

    # [fleet]
    fleet_name: str
    # [board]
    provider: str
    base_branch: str
    tag_prefix: str
    tag_prefix_explicit: bool  # set in toml or env, not defaulted from the name
    claim_scope: ClaimScope
    parent_scope_ids: tuple[int, ...]
    states: Mapping[Lifecycle, tuple[str, ...]]
    # [pipeline]
    branch_template: str
    workspace_dir: Path  # absolute; disjoint from fleet_home and fleet_root
    runner_skill: str
    tdd_skill: str
    qa_skill: str
    cleanup_skill: str
    # operational (env-only knobs, resolved in squadra.constants)
    fleet_root: Path
    fleet_home: Path
    cap: int
    max_attempts: int
    model: str
    effort: str
    heartbeat_interval_seconds: int
    staleness_threshold_seconds: int
    # [board.github], resolved only when provider = "github"
    github: GitHubBoardConfig | None = None

    @property
    def tags(self) -> Tags:
        """The fleet tag vocabulary under this config's prefix."""
        return Tags(self.tag_prefix)

    def trust_domain_refusal(self) -> str | None:
        """Why this fleet's repository and board are in different trust domains, or ``None``.

        Loading does not refuse it: an upgraded fleet already in that state must
        still reap, finalize and tear down its in-flight work. The supervisor
        refuses claims on it (``pure_claim_refusals``); the operator commands
        (``squadra init --check``, ``squadra board``) refuse outright with
        :func:`require_one_trust_domain`.
        """
        if self.github is None:
            return None
        refusal: str | None = trust_domain_refusal(
            self.github.repository_owner, self.github.project_owner
        )
        return None if refusal is None else f"[board.github]: {refusal}"


def require_one_trust_domain(config: SquadraConfig) -> SquadraConfig:
    """Return ``config``, or raise :class:`ConfigError` when its repository and board differ in owner."""
    refusal: str | None = config.trust_domain_refusal()
    if refusal is not None:
        raise ConfigError(refusal)
    return config


def load_config(
    *,
    fleet_root: Path | None = None,
    fleet_home: Path | None = None,
    config_path: Path | None = None,
    provider: str | None = None,
) -> SquadraConfig:
    """Assemble the effective configuration with layered precedence.

    ``fleet_root`` / ``fleet_home`` / ``provider`` are the CLI-flag layer (the
    highest); ``config_path`` overrides where ``squadra.toml`` is read from
    (default: ``<fleet_home>/squadra.toml`` then ``./squadra.toml``).
    """
    home: Path = fleet_home if fleet_home is not None else _env_fleet_home()
    root: Path = fleet_root if fleet_root is not None else FLEET_ROOT
    raw: Mapping[str, object] = _read_toml(config_path, home)
    _refuse_worktree_dir(raw, home)
    board: Mapping[str, object] = _section(raw, "board")
    pipeline: Mapping[str, object] = _section(raw, "pipeline")

    resolved_provider: str = (
        provider or os.environ.get("FLEET_PROVIDER") or _str(board, "provider") or DEFAULT_PROVIDER
    )
    claim_scope: ClaimScope = _resolve_claim_scope(board)
    fleet_name: str = _resolve_fleet_name(_section(raw, "fleet"))
    explicit_tag_prefix: str | None = os.environ.get("FLEET_TAG_PREFIX") or _str(
        board, "tag_prefix"
    )
    return SquadraConfig(
        fleet_name=fleet_name,
        provider=resolved_provider,
        base_branch=os.environ.get("FLEET_BASE_BRANCH")
        or _str(board, "base_branch")
        or DEFAULT_BASE_BRANCH,
        tag_prefix=explicit_tag_prefix or f"{fleet_name}:",
        tag_prefix_explicit=explicit_tag_prefix is not None,
        claim_scope=claim_scope,
        parent_scope_ids=_resolve_parent_scope_ids(board, claim_scope),
        states=_resolve_states(board, resolved_provider),
        branch_template=_str(pipeline, "branch_template") or DEFAULT_BRANCH_TEMPLATE,
        workspace_dir=_resolve_workspace_dir(pipeline, home, root),
        runner_skill=_str(pipeline, "runner_skill") or DEFAULT_RUNNER_SKILL,
        tdd_skill=_str(pipeline, "tdd_skill") or DEFAULT_TDD_SKILL,
        qa_skill=_str(pipeline, "qa_skill") or DEFAULT_QA_SKILL,
        cleanup_skill=_str(pipeline, "cleanup_skill") or DEFAULT_CLEANUP_SKILL,
        fleet_root=root,
        fleet_home=home,
        cap=FLEET_MAX_RUNNERS,
        max_attempts=MAX_ATTEMPTS,
        model=FLEET_MODEL,
        effort=FLEET_EFFORT,
        heartbeat_interval_seconds=HEARTBEAT_INTERVAL_SECONDS,
        staleness_threshold_seconds=STALENESS_THRESHOLD_SECONDS,
        github=_resolve_github(board, resolved_provider),
    )


def default_workspace_dir(fleet_home: FleetHome) -> Path:
    """Return the default directory of workspaces: ``<name>.workspaces`` beside ``FLEET_HOME``.

    Beside ``FLEET_HOME``'s resolved path: a symlinked ``FLEET_HOME`` puts the
    workspaces beside its target, on its volume, where each Attempt's full copy
    of the objects belongs (Juval, ledger N45). Absolute. The disjointness
    check in ``_resolve_workspace_dir`` keeps it out of ``FLEET_HOME``. The
    one place the default is derived; every consumer gets the per-Attempt path
    from the supervisor.
    """
    home: Path = fleet_home.resolve()
    return home.parent / f"{home.name}{WORKSPACE_DIR_SUFFIX}"


def _refuse_worktree_dir(raw: Mapping[str, object], fleet_home: Path) -> None:
    """Refuse a toml that sets the retired ``worktree_dir``, in any table.

    A straight rename would carry ``.claude/worktrees``, which ``workspace_dir``
    refuses twice (relative, and inside ``FLEET_HOME``), so the message says to
    delete the line.
    """
    where: str | None = _find_key(raw, _RETIRED_WORKTREE_DIR_KEY, ())
    if where is None:
        return
    raise ConfigError(
        f"{where} is no longer read: workspaces now live outside FLEET_HOME, by default "
        f"in {default_workspace_dir(FleetHome(fleet_home))}. Delete the line from "
        "squadra.toml; don't rename it to workspace_dir (an override must be an "
        "absolute path outside FLEET_HOME and fleet_root)"
    )


def _find_key(table: Mapping[str, object], key: str, path: tuple[str, ...]) -> str | None:
    """Return the dotted name of the first ``key`` in ``table`` or its sub-tables."""
    for name, value in table.items():
        if name == key:
            return ".".join((*path, name)) if path else name
        if isinstance(value, Mapping):
            found: str | None = _find_key(cast("Mapping[str, object]", value), key, (*path, name))
            if found is not None:
                return found
        if isinstance(value, list):
            for entry in cast("list[object]", value):
                if isinstance(entry, Mapping):
                    nested: Mapping[str, object] = cast("Mapping[str, object]", entry)
                    found = _find_key(nested, key, (*path, name))
                    if found is not None:
                        return found
    return None


def _resolve_workspace_dir(
    pipeline: Mapping[str, object], fleet_home: Path, fleet_root: Path
) -> Path:
    """Resolve ``[pipeline] workspace_dir``: absolute, disjoint from ``FLEET_HOME`` and ``fleet_root``.

    No env or flag layer. A relative value is refused, not read relative to
    anything: it used to mean relative to ``FLEET_HOME``, and changing what the
    same text means is the silent broadening the invariant forbids. After
    resolving symlinks, the directory may neither contain nor sit inside
    ``FLEET_HOME`` or ``fleet_root``; the default is held to the same rule (a
    ``FLEET_ROOT`` inside it is refused too).
    """
    default: Path = default_workspace_dir(FleetHome(fleet_home))
    raw: str | None = _str(pipeline, "workspace_dir")
    if raw is None:
        chosen: Path = default
        named: str = f"the default workspace_dir {default}"
        fix: str = (
            "set [pipeline] workspace_dir to an absolute path outside both, or move FLEET_ROOT"
        )
    else:
        if not Path(raw).is_absolute():
            raise ConfigError(
                f"[pipeline] workspace_dir must be an absolute path, got {raw!r}; a relative "
                "value is refused, not read relative to FLEET_HOME. Set an absolute path "
                f"outside FLEET_HOME and fleet_root, or delete the line to use {default}"
            )
        chosen = Path(raw).resolve()
        named = f"[pipeline] workspace_dir {chosen}"
        fix = f"set an absolute path outside both, or delete the line to use {default}"
    for label, other in (
        ("FLEET_HOME", fleet_home.resolve()),
        ("fleet_root", fleet_root.resolve()),
    ):
        if _overlaps(chosen, other):
            raise ConfigError(
                f"{named} overlaps {label} {other}: workspaces must live outside "
                f"FLEET_HOME and fleet_root, neither inside the other; {fix}"
            )
    return chosen


def _overlaps(a: Path, b: Path) -> bool:
    """Whether one of two resolved paths is the other or contains it."""
    return a == b or a.is_relative_to(b) or b.is_relative_to(a)


def load_fleet_name(fleet_home: Path, *, config_path: Path | None = None) -> str:
    """Read only ``[fleet] name`` from ``squadra.toml``, failing as :func:`load_config` does.

    For callers that need the fleet's identity but not a whole tick's
    configuration (the ``squadra start | stop | status | log`` ticker, and
    ``install-units`` checking its ``--fleet-name`` against the checkout).
    """
    return _resolve_fleet_name(_section(_read_toml(config_path, fleet_home), "fleet"))


def _resolve_fleet_name(fleet: Mapping[str, object]) -> str:
    """Resolve the required ``[fleet] name`` (toml only, no default, no env layer).

    The name is the fleet's identity, so an env or flag override would be a
    rename (N34). Missing and empty (the ``squadra init`` scaffold) both fail.
    """
    name: str | None = _str(fleet, "name")
    if not name:
        raise ConfigError(
            "[fleet] name is required: name this fleet (lowercase letters, digits and "
            "hyphens); its systemd units, sandbox projects, tmux ticker and default "
            "[board].tag_prefix derive from it"
        )
    if FLEET_NAME_PATTERN.fullmatch(name) is None:
        raise ConfigError(
            f"[fleet] name must be 1-24 lowercase letters, digits or hyphens, starting "
            f"with a letter or digit, got {name!r}"
        )
    return name


def _env_fleet_home() -> Path:
    """Resolve ``FLEET_HOME`` (the repo squadra operates on), default cwd."""
    raw: str | None = os.environ.get("FLEET_HOME")
    return Path(raw) if raw is not None and raw.strip() else Path.cwd()


def _read_toml(config_path: Path | None, fleet_home: Path) -> Mapping[str, object]:
    """Read ``squadra.toml`` from the explicit path, the fleet home, or cwd."""
    candidates: list[Path] = (
        [config_path]
        if config_path is not None
        else [fleet_home / CONFIG_FILENAME, Path.cwd() / CONFIG_FILENAME]
    )
    for candidate in candidates:
        if candidate.is_file():
            with candidate.open("rb") as handle:
                try:
                    return cast("dict[str, object]", tomllib.load(handle))
                except tomllib.TOMLDecodeError as exc:
                    raise ConfigError(f"{candidate} is not valid TOML: {exc}") from exc
    return {}


def _section(raw: Mapping[str, object], name: str) -> Mapping[str, object]:
    """Return a top-level table from the parsed TOML, or an empty mapping."""
    value: object = raw.get(name)
    return cast("Mapping[str, object]", value) if isinstance(value, dict) else {}


def _str(section: Mapping[str, object], key: str) -> str | None:
    """Return a string scalar from a TOML section, or ``None`` when absent."""
    value: object = section.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise ConfigError(f"config key {key!r} must be a string, got {value!r}")
    return value


def _resolve_claim_scope(board: Mapping[str, object]) -> ClaimScope:
    """Resolve the required ``[board].claim_scope`` (toml only, no default).

    Missing and empty (the ``squadra init`` scaffold) both fail, naming the two
    options, so scope cannot be skipped without making a choice.
    """
    declared: str | None = _str(board, "claim_scope")
    options: str = " or ".join(f'"{scope.value}"' for scope in ClaimScope)
    if not declared:
        raise ConfigError(
            f"[board].claim_scope is required: set it to {options} "
            '("parents" claims only items under [board].parent_scope_ids; '
            '"whole-board" claims every queued item on the board)'
        )
    try:
        return ClaimScope(declared)
    except ValueError:
        raise ConfigError(f"[board].claim_scope must be {options}, got {declared!r}") from None


def _resolve_parent_scope_ids(
    board: Mapping[str, object], claim_scope: ClaimScope
) -> tuple[int, ...]:
    """Resolve the parent-link claim filter and check it agrees with ``claim_scope``.

    ``"parents"`` needs at least one id; ``"whole-board"`` takes none (ids there
    would be ambiguous). There is no env layer: the toml is the only way in.
    """
    declared: object = board.get("parent_scope_ids")
    ids: tuple[int, ...] = ()
    if declared is not None:
        if not isinstance(declared, list):
            raise ConfigError(f"[board].parent_scope_ids must be a list of ints, got {declared!r}")
        items: list[object] = cast("list[object]", declared)
        if not all(isinstance(item, int) and not isinstance(item, bool) for item in items):
            raise ConfigError(f"[board].parent_scope_ids must be a list of ints, got {declared!r}")
        ids = tuple(cast("list[int]", items))
    if claim_scope is ClaimScope.PARENTS and not ids:
        raise ConfigError(
            '[board].claim_scope = "parents" needs a non-empty [board].parent_scope_ids'
        )
    if claim_scope is ClaimScope.WHOLE_BOARD and ids:
        raise ConfigError(
            '[board].claim_scope = "whole-board" takes no [board].parent_scope_ids '
            f'(got {list(ids)}); use "parents" to claim only under those ids'
        )
    return ids


def _resolve_states(
    board: Mapping[str, object], provider: str
) -> Mapping[Lifecycle, tuple[str, ...]]:
    """Resolve the Lifecycle→native-state mapping (declared, or inferred for ADO).

    ``[board.states]`` declares ``queued``/``active``/``done`` and, optionally,
    ``withdrawn`` as lists of native state names (many-native→one-neutral
    allowed; one native name in two buckets is refused, since it would make an
    item's bucket ambiguous). It is required unless the provider's process is
    inferable (only ADO-Basic today, which has no withdrawn state).
    """
    raw_states: object = board.get("states")
    if raw_states is None:
        if provider == DEFAULT_PROVIDER:
            return ADO_BASIC_STATES
        raise ConfigError(
            f"[board.states] is required for provider {provider!r}: its statuses are "
            "user-defined and cannot be inferred (only ADO-Basic defaults To Do/Doing/Done)"
        )
    if not isinstance(raw_states, dict):
        raise ConfigError(f"[board.states] must be a table, got {raw_states!r}")
    section: Mapping[str, object] = cast("Mapping[str, object]", raw_states)
    resolved: dict[Lifecycle, tuple[str, ...]] = {}
    bucket_of: dict[str, str] = {}
    for key, lifecycle in _LIFECYCLE_BY_TOML_KEY.items():
        names: object = section.get(key)
        if names is None:
            if key in _OPTIONAL_STATE_KEYS:
                continue
            raise ConfigError(f"[board.states] is missing required bucket {key!r}")
        resolved[lifecycle] = _state_names(key, names)
        for name in resolved[lifecycle]:
            if bucket_of.get(name, key) != key:
                raise ConfigError(
                    f"[board.states] maps native state {name!r} to both "
                    f"{bucket_of[name]!r} and {key!r}; each native state belongs to one bucket"
                )
            bucket_of[name] = key
    return resolved


def _resolve_github(board: Mapping[str, object], provider: str) -> GitHubBoardConfig | None:
    """Resolve ``[board.github]``, required (every key) only when ``provider = "github"``.

    For any other provider the table is ignored, so a config can carry it
    while trying another provider without failing to load.
    """
    if provider != GITHUB_PROVIDER:
        return None
    raw: object = board.get("github")
    if raw is None:
        raise ConfigError(
            '[board.github] is required for provider "github": set repository = "owner/name", '
            "project_owner and project_number"
        )
    if not isinstance(raw, dict):
        raise ConfigError(f"[board.github] must be a table, got {raw!r}")
    table: Mapping[str, object] = cast("Mapping[str, object]", raw)
    repository: str = _required_str(table, "repository")
    owner, sep, name = repository.partition("/")
    if not (sep and owner and name) or "/" in name:
        raise ConfigError(f'[board.github].repository must be "owner/name", got {repository!r}')
    number: object = table.get("project_number")
    if number is None:
        raise ConfigError("[board.github] is missing required key 'project_number'")
    if not isinstance(number, int) or isinstance(number, bool) or number < 1:
        raise ConfigError(
            f"[board.github].project_number must be a positive integer, got {number!r}"
        )
    project_owner: str = _required_str(table, "project_owner")
    # A different owner is not refused here but where it matters (claims, and the
    # operator commands): SquadraConfig.trust_domain_refusal.
    return GitHubBoardConfig(
        repository=repository,
        project_owner=project_owner,
        project_number=number,
    )


def same_trust_domain(repository_owner: str, project_owner: str) -> bool:
    """Whether a repository and a board belong to one trust domain: one owner, case-folded.

    GitHub owner names are case-insensitive, so ``Acme`` and ``acme`` are one
    owner. A fleet serves one trust domain (ADR-0007), so its repository and its
    board must share an owner (SQ13 (e), claude-skills T2-D13 (1)).

    The remote the fleet pushes to is held to the same owner one step on: the
    GitHub adapter's ``validate_config()`` refuses any tick whose ``FLEET_HOME``
    ``origin`` is not ``[board.github].repository`` (N34), and refuses no
    ``origin`` at all, so ``FLEET_APP_REPO_URL`` never stands in for it. This
    check needs no git, so it runs at load; that one needs the checkout, so it
    runs each tick. Neither stops a tick: this one refuses claims
    (:meth:`SquadraConfig.trust_domain_refusal`), so in-flight work still drains.
    """
    return repository_owner.casefold() == project_owner.casefold()


def trust_domain_refusal(repository_owner: str, project_owner: str) -> str | None:
    """Why a repository and a board are in different trust domains, or ``None``."""
    if same_trust_domain(repository_owner, project_owner):
        return None
    return (
        f"the repository's owner {repository_owner!r} and project_owner {project_owner!r} "
        "differ; a fleet serves one trust domain, so its repository and its board "
        "must have the same owner"
    )


def _required_str(table: Mapping[str, object], key: str) -> str:
    """Return a required, non-empty string from ``[board.github]``."""
    value: str | None = _str(table, key)
    if not value:
        raise ConfigError(f"[board.github] is missing required key {key!r}")
    return value


def _state_names(key: str, names: object) -> tuple[str, ...]:
    """Coerce one ``[board.states]`` bucket to a non-empty tuple of names."""
    if isinstance(names, str):
        names = [names]
    if not isinstance(names, list) or not names:
        raise ConfigError(
            f"[board.states].{key} must be a non-empty list of state-name strings, got {names!r}"
        )
    items: list[object] = cast("list[object]", names)
    if not all(isinstance(name, str) and name for name in items):
        raise ConfigError(
            f"[board.states].{key} must be a non-empty list of state-name strings, got {names!r}"
        )
    return tuple(cast("list[str]", items))
