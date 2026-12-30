"""squadra — the unified ``squadra`` CLI (the API / composition root).

This is the single argparse-native entry point that folds every fleet operation
into one surface (ADR-0001 decision 3), superseding the earlier thin
``fleetctl.sh``-execing shim and the retired ``squadra-supervisor`` /
``squadra-status`` console scripts:

- ``squadra init`` — scaffold an annotated ``squadra.toml`` plus the
  consumer-owned runner/cleanup skill templates (via :mod:`squadra.scaffold`),
  and optionally validate the config against the live board (``--check``).
- ``squadra tick`` — run one supervisor tick in-process (no shell). The
  supervisor (and, transitively, the board adapter) is imported lazily inside
  the handler so importing this module for ``squadra init`` / ``squadra increment``
  stays lean and free of the heavyweight tick dependencies.
- ``squadra fleet-tick`` — the fleet-host tick entry (ADR-0002 §11): fetch the
  PAT + ``ANTHROPIC_API_KEY`` from Key Vault via the VM managed identity and
  apply them to this process's env, ensure ``FLEET_HOME`` is a current checkout,
  then run one tick in-process. This is the ``ExecStart`` of the systemd
  ``squadra-<name>.service``.
- ``squadra install-units`` — render the packaged systemd unit templates against
  the host's paths/vault/cadence and write them to the systemd unit directory
  (does **not** enable the timer — fleet activation stays a deliberate step).
- ``squadra start | stop | status | log`` — tmux ticker control for hands-on
  local/dev runs; these shell to the packaged ``fleetctl.sh`` resolved from the
  installed package data, with ``FLEET_PYTHON`` defaulted to this interpreter so
  each tick / runner reaches ``squadra.*`` regardless of what ``python3``
  resolves to on PATH. (The fleet-host uses systemd, not this.)
- ``squadra increment {init|update|heartbeat|show}`` — the per-increment
  ``status.json`` ops (the new noun replacing the retired ``squadra-status``
  console script).
- ``squadra board {queue|withdraw|origins|scope|partial-items}`` — the increment verbs
  an outside planner calls (board-writes SQ4, SQ5e, SQ8,
  ``docs/board-writes/verb-contract.md``): thin
  Clients over :class:`squadra.increments.IncrementBoard`, which holds every
  rule. stdout is one JSON document; an error is one stderr line prefixed
  ``squadra board <verb>:``; exit ``0`` done, ``2`` usage or configuration,
  ``3`` refused by a rule (nothing written), ``1`` anything else.
"""

import argparse
from collections.abc import Sequence
import json
import os
from pathlib import Path
import sys
from typing import TYPE_CHECKING, NoReturn, cast
from urllib.parse import unquote, urlsplit

from squadra import scaffold, status
from squadra._resources import resolve_script
from squadra.config import (
    CONFIG_FILENAME,
    DEFAULT_PROVIDER,
    FLEET_NAME_PATTERN,
    ConfigError,
    load_config,
    load_fleet_name,
    require_one_trust_domain,
)
from squadra.domain import Lifecycle, PartialItemReport, ProposedRequest

if TYPE_CHECKING:
    from squadra.increments import IncrementBoard

_FLEETCTL_SUBCOMMANDS: tuple[str, ...] = ("start", "stop", "status", "log")
_INCREMENT_SUBCOMMANDS: tuple[str, ...] = ("init", "update", "heartbeat", "show")
_REQUEST_KEYS: tuple[str, ...] = ("origin", "parent", "predecessor_origins", "title", "body")


def main(argv: Sequence[str] | None = None) -> int:
    """Dispatch the ``squadra`` CLI; return a process exit code.

    Parameters
    ----------
    argv
        The argument vector to parse (defaults to ``sys.argv[1:]``).

    Returns
    -------
    int
        The exit code. The ``start``/``stop``/``status``/``log`` path may
        replace this process via :func:`os.execvpe` and not return at all.
    """
    args: list[str] = list(sys.argv[1:] if argv is None else argv)
    parser, known = _build_parser()
    namespace, extra = parser.parse_known_args(args)
    command: str | None = namespace.command
    if command is None:
        parser.print_help(sys.stderr)
        return 2
    # Dispatch tables keep this within the return-count budget: namespace-driven
    # handlers vs pass-through (`extra`) handlers, then the special cases.
    namespace_handlers = {"init": _cmd_init, "install-units": _cmd_install_units}
    extra_handlers = {"tick": _cmd_tick, "fleet-tick": _cmd_fleet_tick, "board": _cmd_board}
    if command in namespace_handlers:
        return namespace_handlers[command](namespace)
    if command in extra_handlers:
        return extra_handlers[command](extra)
    if command in known:
        return _cmd_fleetctl(command, extra)
    if command == "increment":
        return _cmd_increment(namespace, extra)
    parser.print_help(sys.stderr)
    return 2


def _build_parser() -> tuple[argparse.ArgumentParser, frozenset[str]]:
    """Build the top-level argparse tree and the set of fleetctl subcommands."""
    parser = argparse.ArgumentParser(
        prog="squadra",
        description="Drive the board-driven Claude implementation fleet (ADR-0001).",
    )
    subparsers = parser.add_subparsers(dest="command")

    init_parser = subparsers.add_parser(
        "init", help="scaffold squadra.toml + the runner/cleanup skill templates"
    )
    init_parser.add_argument(
        "--provider",
        default=None,
        help=(
            f"board provider to scaffold for (default: {DEFAULT_PROVIDER}); with --check, "
            "overrides the provider squadra.toml / FLEET_PROVIDER resolve to"
        ),
    )
    init_parser.add_argument(
        "--fleet-home",
        type=Path,
        default=None,
        help="repo squadra operates on; squadra.toml is written here (default: cwd)",
    )
    init_parser.add_argument(
        "--force", action="store_true", help="overwrite existing files instead of skipping them"
    )
    init_parser.add_argument(
        "--check",
        action="store_true",
        help="validate the scaffolded config against the live board",
    )

    subparsers.add_parser("tick", help="run one supervisor tick in-process (flags pass through)")
    subparsers.add_parser(
        "fleet-tick",
        help="fleet-host tick: fetch KV secrets + sync the app repo, then tick (flags pass through)",
    )

    install = subparsers.add_parser(
        "install-units",
        help="render + install the fleet-host systemd units (does not enable the timer)",
    )
    install.add_argument("--key-vault", required=True, help="Key Vault name fleet-tick reads from")
    install.add_argument(
        "--fleet-name",
        required=True,
        help="the fleet's [fleet] name (units install as squadra-<name>.*); must match "
        "<fleet-home>/squadra.toml when the checkout exists",
    )
    install.add_argument(
        "--fleet-home",
        type=Path,
        required=True,
        help="the app-repo checkout the supervisor operates on (WorkingDirectory)",
    )
    install.add_argument(
        "--venv-bin",
        type=Path,
        default=None,
        help="the fleet venv bin dir (default: this interpreter's directory)",
    )
    install.add_argument(
        "--fleet-root",
        type=Path,
        default=None,
        help="fleet state dir (default: <fleet-home>/.claude/fleet)",
    )
    install.add_argument(
        "--app-repo-url",
        default="",
        help="remote fleet-tick keeps fleet-home synced to; also names the fleet's "
        "repository while fleet-home has no origin (one fleet per repository on a host)",
    )
    install.add_argument(
        "--docker-env-passthrough",
        default="",
        help="FLEET_DOCKER_ENV_PASSTHROUGH for the unit: extra non-secret host variables "
        "docker calls inherit, comma-separated (default: none)",
    )
    install.add_argument(
        "--docker-env",
        action="append",
        default=[],
        metavar="NAME=VALUE",
        help="the value the unit gives one --docker-env-passthrough name (repeatable; "
        "required for each name: the unit is the tick's only environment, so a name "
        "without one never reaches docker). Never a secret: the unit file is on disk",
    )
    install.add_argument(
        "--interval-seconds", type=int, default=None, help="timer cadence (default: 180)"
    )
    install.add_argument("--user", default=None, help="service account (default: azureuser)")
    install.add_argument(
        "--dest",
        type=Path,
        default=None,
        help="systemd unit directory to write into (default: /etc/systemd/system)",
    )

    for name in _FLEETCTL_SUBCOMMANDS:
        subparsers.add_parser(name, help=f"ticker control: {name} (shells to fleetctl.sh)")
    subparsers.add_parser(
        "increment", help="per-increment status.json ops {init|update|heartbeat|show}"
    )
    # add_help=False: `squadra board <verb> --help` passes through to _board_parser.
    subparsers.add_parser(
        "board",
        add_help=False,
        help="increment verbs on the board {queue|withdraw|origins|scope}",
    )

    return parser, frozenset(_FLEETCTL_SUBCOMMANDS)


def _cmd_init(args: argparse.Namespace) -> int:
    """Scaffold ``squadra.toml`` + skill templates and, with ``--check``, validate.

    Delegates the scaffolding to :func:`squadra.scaffold.init_project` (the
    additive module that owns the annotated ``squadra.toml`` + the consumer-owned
    runner/cleanup skill templates). Existing files are skipped (re-runnable),
    not an error, unless ``--force`` overwrites them.

    Parameters
    ----------
    args
        The parsed ``init`` namespace (``provider``/``fleet_home``/``force``/
        ``check``).

    Returns
    -------
    int
        ``0`` on success; non-zero only on a failed ``--check``.
    """
    # ``--provider`` is the flag layer: ``None`` when not passed, so the check
    # resolves the provider through ``load_config`` (toml < env < flag) rather
    # than pinning the scaffold's default at the highest layer.
    provider: str | None = args.provider
    fleet_home: Path = args.fleet_home if args.fleet_home is not None else Path.cwd()

    results: dict[str, bool] = scaffold.init_project(
        fleet_home, provider=provider or DEFAULT_PROVIDER, force=args.force
    )
    for name, written in results.items():
        status_word: str = "wrote" if written else "skipped (exists; use --force)"
        print(f"squadra: {status_word} {fleet_home / name}")
    print(
        "next steps: review squadra.toml + the scaffolded skill templates (set "
        "provider / [board.states] / claim_scope), then run `squadra init "
        "--check` to validate against your board and `squadra start` to run the ticker."
    )

    if args.check:
        return _check_config(fleet_home, provider)
    return 0


def _check_config(fleet_home: Path, provider: str | None) -> int:
    """Build the provider and validate the resolved config against the board."""
    # Imported here (not at module top) so this remains the only place that
    # pulls in the board adapter; keeps `squadra increment` / `init` lean and lets
    # tests stub the seam without a live az CLI.
    from squadra.board import BoardValidationError, build_board  # noqa: PLC0415

    try:
        board = build_board(
            require_one_trust_domain(load_config(fleet_home=fleet_home, provider=provider))
        )
        board.validate_config()
    except (BoardValidationError, ConfigError) as exc:
        print(f"squadra: {exc}", file=sys.stderr)
        return 1
    print("squadra: config OK")
    return 0


def _cmd_tick(extra: Sequence[str]) -> int:
    """Run one supervisor tick in-process, forwarding ``extra`` to the supervisor.

    The supervisor is imported lazily here (never at module load) so importing
    :mod:`squadra.cli` for ``init``/``increment`` stays free of the tick's board
    adapter + tmux dependencies.
    """
    from squadra import supervisor  # noqa: PLC0415

    return supervisor.main(list(extra))


def _cmd_fleet_tick(extra: Sequence[str]) -> int:
    """Run one fleet-host tick: bootstrap KV secrets + sync the app repo, then tick.

    This is the systemd ``squadra-<name>.service`` ``ExecStart`` (ADR-0002 §11): it
    authenticates as the VM managed identity, reads the PAT + ``ANTHROPIC_API_KEY``
    from Key Vault, applies them to *this* process's environment (never to disk),
    ensures ``FLEET_HOME`` is a current checkout, and then runs the same in-process
    tick as ``squadra tick`` (``extra`` flags — e.g. ``--dry-run`` — pass through).

    A ``--dry-run`` (or ``FLEET_DRY_RUN``) tick still fetches secrets and clones a
    missing checkout (so the smoke proves Key Vault reachability) but does not
    ``reset --hard`` an existing one.

    The remote is certified by exactly one network op on ``TargetRemote``'s
    path: the sync's fetch, and nothing else (N58, Juval). Unset
    ``FLEET_HOME``, or an unset ``FLEET_APP_REPO_URL`` with no checkout,
    refuses (exit 2). An unset URL on an existing checkout (a unit rendered
    before ``install-units`` filled it in) refuses claims only, so the install
    gate still can't pass without the fetch (a dry run exits 3) while an
    upgraded host keeps reaping and finalizing. No checkout, or a failed
    reset, exits 1. An unavailable remote refuses claims only: the tick runs
    its non-claim duties, which need no remote, and a dry run exits 3. Revisit
    this if the host-side push is wired: a duty that pushes then needs the
    remote too.
    """
    from squadra import repo, secrets  # noqa: PLC0415

    vault: str = os.environ.get(secrets.KEY_VAULT_ENV, "").strip()
    if not vault:
        print(
            f"squadra fleet-tick: {secrets.KEY_VAULT_ENV} is not set; cannot fetch "
            "secrets (this entry is for the Key-Vault-backed fleet-host).",
            file=sys.stderr,
        )
        return 2

    try:
        access = secrets.AzKeyVaultSecrets(vault)
        fleet_secrets = secrets.load_fleet_secrets(access, secrets.secret_names_from_env())
    except secrets.SecretFetchError as exc:
        print(f"squadra fleet-tick: {exc}", file=sys.stderr)
        return 1
    secrets.apply_supervisor_environ(fleet_secrets)

    dry_run: bool = "--dry-run" in extra or _env_truthy("FLEET_DRY_RUN")
    synced: repo.SyncOutcome = repo.ensure_app_repo_from_env(mutate=not dry_run)
    if synced.result is repo.SyncResult.UNCONFIGURED:
        print(f"squadra fleet-tick: {synced.reason}", file=sys.stderr)
        return 2
    if synced.result in (repo.SyncResult.NO_CHECKOUT, repo.SyncResult.LOCAL_FAILED):
        print(
            f"squadra fleet-tick: failed to sync the app repo (FLEET_HOME): {synced.reason}",
            file=sys.stderr,
        )
        return 1
    remote_refusal: str | None = None
    if synced.result is repo.SyncResult.REMOTE_UNAVAILABLE:
        remote_refusal = f"FLEET_HOME's remote is unavailable ({synced.reason})"
    elif synced.result is repo.SyncResult.URL_UNSET:
        remote_refusal = synced.reason
    refusal: str | None = _installed_name_refusal()
    if refusal is not None:
        print(f"squadra fleet-tick: {refusal}", file=sys.stderr)
        return 2

    from squadra import supervisor  # noqa: PLC0415

    # The agent's secrets come from the fetch, not from this process's
    # environment: the sandbox gets ``agent_environ``'s projection (ADR-0002 §11).
    return supervisor.main(
        list(extra),
        agent_env=secrets.agent_environ(fleet_secrets),
        remote_refusal=remote_refusal,
    )


def _installed_name_refusal() -> str | None:
    """Why the checkout's ``[fleet] name`` contradicts the unit's, or ``None`` if it agrees.

    ``install-units`` runs before the first tick clones ``FLEET_HOME``, so its
    ``--fleet-name`` can disagree with the ``squadra.toml`` cloned later. The
    service carries the name it was installed for as ``FLEET_INSTALLED_NAME``;
    this checks it after the sync and never sets the name (N35). Unset (a tick
    outside the installed unit) checks nothing.
    """
    installed: str = os.environ.get("FLEET_INSTALLED_NAME", "").strip()
    if not installed:
        return None
    raw_home: str = os.environ.get("FLEET_HOME", "").strip()
    fleet_home: Path = Path(raw_home) if raw_home else Path.cwd()
    try:
        configured: str = load_fleet_name(fleet_home)
    except ConfigError as exc:
        return str(exc)
    if configured == installed:
        return None
    return (
        f"the units were installed for fleet {installed!r} but {fleet_home}'s squadra.toml "
        f"names [fleet] name {configured!r}; re-run install-units with --fleet-name "
        f"{configured!r} and remove the {installed!r} units"
    )


def _cmd_install_units(args: argparse.Namespace) -> int:
    """Render the packaged systemd units against the host and write them to disk.

    Writing the units neither reloads systemd nor enables the timer — those stay
    deliberate operator steps (``systemctl daemon-reload``; then, only when
    activating the fleet, ``systemctl enable --now squadra-<name>.timer``).

    The name comes from ``--fleet-name`` because a fresh host installs its
    units before the first tick clones ``FLEET_HOME``. When the checkout's
    ``squadra.toml`` exists, its ``[fleet] name`` must agree; that file is the
    name's one source (N34), so the flag only says which fleet is meant.
    Another fleet's units already serving this fleet's repository, or a
    repository that can't be resolved while another fleet is installed, refuse
    the install (exit 1, nothing written). A clone URL that could hold a
    credential, a refused ``--docker-env-passthrough`` list, a passthrough name
    without its ``--docker-env`` value (or a value that could be a credential),
    or a value a unit can't carry refuses it too (exit 2, nothing written).
    """
    from squadra import repo  # noqa: PLC0415
    from squadra.units import (  # noqa: PLC0415
        DEFAULT_INTERVAL_SECONDS,
        DEFAULT_SYSTEMD_DIR,
        DEFAULT_USER,
        UnitConflictError,
        UnitContext,
        UnitValueError,
        install_units,
        unit_filename,
    )

    fleet_home: Path = args.fleet_home
    fleet_name: str = args.fleet_name
    try:
        app_repo_url, passthrough, docker_env = _install_inputs(args)
    except ConfigError as exc:
        print(f"squadra install-units: {exc}", file=sys.stderr)
        return 2
    venv_bin: Path = args.venv_bin if args.venv_bin is not None else Path(sys.executable).parent
    fleet_root: Path = (
        args.fleet_root if args.fleet_root is not None else fleet_home / ".claude" / "fleet"
    )
    ctx = UnitContext(
        fleet_name=fleet_name,
        venv_bin=venv_bin,
        fleet_home=fleet_home,
        fleet_root=fleet_root,
        key_vault=args.key_vault,
        app_repo_url=app_repo_url,
        docker_env_passthrough=",".join(passthrough),
        docker_env=docker_env,
        interval_seconds=(
            args.interval_seconds if args.interval_seconds is not None else DEFAULT_INTERVAL_SECONDS
        ),
        user=args.user if args.user is not None else DEFAULT_USER,
    )
    dest: Path = args.dest if args.dest is not None else DEFAULT_SYSTEMD_DIR
    try:
        written: list[Path] = install_units(ctx, repository_of=repo.fleet_repository, dest=dest)
    except UnitValueError as exc:
        print(f"squadra install-units: {exc}", file=sys.stderr)
        return 2
    except UnitConflictError as exc:
        print(f"squadra install-units: {exc}", file=sys.stderr)
        return 1
    for path in written:
        print(f"squadra: wrote {path}")
    print(
        "next steps: `sudo systemctl daemon-reload`, smoke a dry-run "
        "(`systemd-run --wait --pipe squadra fleet-tick --dry-run`), then activate "
        f"with `sudo systemctl enable --now {unit_filename('squadra.timer', fleet_name)}`."
    )
    return 0


def _install_inputs(
    args: argparse.Namespace,
) -> tuple[str, tuple[str, ...], tuple[tuple[str, str], ...]]:
    """Check ``install-units``' flags; return the clone URL, passthrough names and values.

    Raises :class:`ConfigError` for a bad ``--fleet-name`` (:func:`_check_install_name`),
    an ``--app-repo-url`` that could hold a credential, a refused
    ``--docker-env-passthrough`` list or ``--docker-env`` value
    (:func:`_install_docker_env`), or no clone URL at all.
    """
    from squadra.sandbox import (  # noqa: PLC0415
        DOCKER_ENV_PASSTHROUGH_ENV,
        DockerEnvConfigError,
        docker_passthrough,
    )

    fleet_home: Path = args.fleet_home
    _check_install_name(fleet_home, args.fleet_name)
    given_url: str = args.app_repo_url.strip()
    if given_url and _url_may_hold_credential(given_url):
        raise ConfigError(
            "--app-repo-url has userinfo that could be a credential (a password, or a user "
            "on an HTTP(S) remote other than an Azure DevOps organization name); the unit "
            "file is on disk, so pass a remote with none. "
            "fleet-tick supplies the credential at tick time"
        )
    try:
        passthrough: tuple[str, ...] = docker_passthrough(
            {DOCKER_ENV_PASSTHROUGH_ENV: args.docker_env_passthrough}
        )
    except DockerEnvConfigError as exc:
        raise ConfigError(str(exc)) from exc
    docker_env: tuple[tuple[str, str], ...] = _install_docker_env(passthrough, args.docker_env)
    return _install_app_repo_url(fleet_home, given_url), passthrough, docker_env


def _install_docker_env(
    passthrough: tuple[str, ...], given: Sequence[str]
) -> tuple[tuple[str, str], ...]:
    """Pair each passthrough name with its ``--docker-env NAME=VALUE``, in list order.

    The unit is the tick's only environment, and docker forwards a passthrough
    name only when the tick has it (under :func:`squadra.sandbox.docker_env_value_name`),
    so every name needs a value here; without one, a compose file's
    ``${AGENT_UID:-1000}`` falls back without an error. Raises
    :class:`ConfigError`, never echoing a value, for a malformed entry (named
    by its position among the ``--docker-env`` flags, since any of it may be the value),
    a name not on the passthrough list or given twice, a name the tick itself
    owns (:func:`squadra.units.tick_owned_refusal`), a passthrough name with no
    value, or a value holding ``@`` (a URL's ``user:password@`` could sit
    there, and the unit file is on disk).
    """
    from squadra.units import tick_owned_refusal  # noqa: PLC0415

    values: dict[str, str] = {}
    problems: list[str] = []
    for position, entry in enumerate(given, start=1):
        name, eq, value = entry.partition("=")
        name = name.strip()
        if not eq or not name:
            # Named by position only: without an ``=`` or a name, any of the
            # entry could be the value.
            problems.append(f"--docker-env #{position} is not NAME=VALUE")
        elif name not in passthrough:
            problems.append(f"--docker-env {name} is not on --docker-env-passthrough")
        elif name in values:
            problems.append(f"--docker-env {name} is given twice")
        elif "@" in value:
            problems.append(
                f"--docker-env {name}'s value holds '@', which could be a URL's "
                "user:password; the unit file is on disk, so pass none"
            )
        else:
            values[name] = value
    for name in passthrough:
        refusal: str | None = tick_owned_refusal(name)
        if refusal is not None:
            problems.append(refusal)
    missing: list[str] = [
        name for name in passthrough if name not in values and tick_owned_refusal(name) is None
    ]
    if missing:
        problems.append(
            f"no --docker-env value for {', '.join(missing)}: the unit is the tick's only "
            "environment, so a passthrough name without one never reaches docker"
        )
    if problems:
        raise ConfigError("; ".join(problems))
    return tuple((name, values[name]) for name in passthrough)


def _install_app_repo_url(fleet_home: Path, given: str) -> str:
    """Return the clone URL the units carry: ``--app-repo-url``, else the fleet home's origin.

    Raises :class:`ConfigError` when neither is available, so the unit isn't
    rendered with an empty URL that ``fleet-tick`` would refuse on its first
    tick (N58), and when the origin is one :func:`_url_may_hold_credential`
    flags: the unit file is on disk. The caller has already refused such a
    ``given``.
    """
    from squadra import repo  # noqa: PLC0415

    if given.strip():
        return given.strip()
    origin: str | None = repo.target_remote_url(fleet_home, environ={})
    if origin is None:
        raise ConfigError(
            f"no --app-repo-url, and {fleet_home} has no origin; fleet-tick keeps the "
            "fleet home synced to that remote and refuses to tick without one. Pass "
            "--app-repo-url (a remote with no password in it)"
        )
    if _url_may_hold_credential(origin):
        raise ConfigError(
            f"no --app-repo-url, and {fleet_home}'s origin has userinfo that could be a "
            "credential (a password, or a user on an HTTP(S) remote other than an Azure "
            "DevOps organization name); the unit file is on disk, so squadra won't adopt "
            "it. Pass --app-repo-url (a remote with no credential in it)"
        )
    return origin


def _url_may_hold_credential(url: str) -> bool:
    """Whether ``url``'s userinfo could be a credential that must stay out of a unit file.

    Any password, or any user on an HTTP(S) remote (an Azure DevOps PAT can sit
    in the user part), except the organization name Azure DevOps puts in its
    own clone URLs (:func:`_is_ado_org_user`). An ``ssh://git@`` or scp-like
    ``git@host:`` user names no secret.
    """
    if "://" not in url:
        return False
    parts = urlsplit(url)
    if parts.password is not None:
        return True
    if parts.scheme.lower() not in ("http", "https") or parts.username is None:
        return False
    return not _is_ado_org_user(parts.username, parts.hostname or "", parts.path)


def _is_ado_org_user(user: str, host: str, path: str) -> bool:
    """Whether ``user`` is the organization an Azure DevOps HTTPS remote names.

    Azure DevOps' clone URL is ``https://<org>@dev.azure.com/<org>/…`` (the
    legacy ``https://<org>@<org>.visualstudio.com/…``): a user equal to the
    organization in the path or the subdomain is a name, not a credential.
    """
    host = host.lower()
    if host == "dev.azure.com":
        org: str = path.lstrip("/").partition("/")[0]
    elif host.endswith(".visualstudio.com"):
        org = host.removesuffix(".visualstudio.com")
    else:
        return False
    return bool(org) and unquote(user).lower() == unquote(org).lower()


def _check_install_name(fleet_home: Path, fleet_name: str) -> None:
    """Refuse an invalid ``--fleet-name``, or one the checkout's ``squadra.toml`` contradicts."""
    if FLEET_NAME_PATTERN.fullmatch(fleet_name) is None:
        raise ConfigError(
            "--fleet-name must be 1-24 lowercase letters, digits or hyphens, starting "
            f"with a letter or digit, got {fleet_name!r}"
        )
    config_path: Path = fleet_home / CONFIG_FILENAME
    if not config_path.is_file():
        return
    configured: str = load_fleet_name(fleet_home, config_path=config_path)
    if configured != fleet_name:
        raise ConfigError(
            f"--fleet-name {fleet_name!r} differs from {config_path}'s [fleet] name "
            f"{configured!r}; install the units under the configured name"
        )


def _env_truthy(name: str) -> bool:
    """Return whether env var ``name`` is set to a truthy value (1/true/yes/on)."""
    raw: str = os.environ.get(name, "").strip().lower()
    return raw in ("1", "true", "yes", "on")


def _cmd_fleetctl(command: str, extra: Sequence[str]) -> int:
    """Shell to the packaged ``fleetctl.sh`` for a ticker control subcommand.

    Resolves the script from the installed package data and execs ``bash`` with
    ``FLEET_PYTHON`` defaulted to this interpreter (so each tick / runner reaches
    ``squadra.*``). On success ``os.execvpe`` replaces this process and does not
    return; a missing ``bash`` returns exit code ``127``.
    """
    script: str = str(resolve_script("fleetctl.sh"))
    env: dict[str, str] = dict(os.environ)
    env.setdefault("FLEET_PYTHON", sys.executable)
    if "FLEET_TICKER_SESSION" not in env:
        # The tmux ticker is host-global, so its session derives from the
        # fleet's name (N34): two fleets on one dev box run two tickers.
        fleet_home_raw: str = env.get("FLEET_HOME", "").strip()
        fleet_home: Path = Path(fleet_home_raw) if fleet_home_raw else Path.cwd()
        try:
            env["FLEET_TICKER_SESSION"] = f"squadra-{load_fleet_name(fleet_home)}-ticker"
        except ConfigError as exc:
            print(f"squadra {command}: {exc}", file=sys.stderr)
            return 2
    try:
        os.execvpe("bash", ["bash", script, command, *extra], env)
    except OSError as exc:  # bash missing / not runnable
        print(f"squadra: failed to run {script}: {exc}", file=sys.stderr)
        return 127


def _cmd_increment(args: argparse.Namespace, extra: Sequence[str]) -> int:
    """Delegate an ``increment`` subcommand to the per-increment ``status.json`` CLI.

    The first positional after ``increment`` is the status subcommand
    (``init``/``update``/``heartbeat``/``show``); everything else passes through
    to :func:`squadra.status.main` unchanged.
    """
    if not extra:
        print(
            f"squadra increment: expected a subcommand {list(_INCREMENT_SUBCOMMANDS)}",
            file=sys.stderr,
        )
        return 2
    return status.main(list(extra))


class _BoardUsageError(Exception):
    """An argparse error under ``squadra board``, already prefixed with its prog."""


class _BoardArgumentParser(argparse.ArgumentParser):
    """An argparse parser whose usage errors are one ``squadra board <verb>:`` line.

    argparse prints the usage block and exits; the verb contract wants one
    stderr line and exit ``2``, so :meth:`error` raises for
    :func:`_cmd_board` to report. Subparsers inherit the class.
    """

    def error(self, message: str) -> NoReturn:
        """Raise the usage error instead of printing usage and exiting."""
        raise _BoardUsageError(f"{self.prog}: {message}")


def _board_parser() -> _BoardArgumentParser:
    """Build the ``squadra board`` tree exactly as ``verb-contract.md`` specifies."""
    parser = _BoardArgumentParser(
        prog="squadra board",
        description="Queue, withdraw and list increments by Origin (verb-contract.md).",
    )
    verbs = parser.add_subparsers(dest="verb", required=True)
    queue = verbs.add_parser("queue", help="queue one increment under --parent")
    queue.add_argument("--origin", required=True, help="the planner's opaque Origin")
    queue.add_argument("--parent", type=int, required=True, help="parent item id (in scope)")
    queue.add_argument(
        "--predecessor",
        type=int,
        action="append",
        default=[],
        help="predecessor item id (repeatable)",
    )
    queue.add_argument("--title", required=True, help="the item's title")
    queue.add_argument(
        "--body-file", required=True, help="file holding the item's body, or - for stdin"
    )
    withdraw = verbs.add_parser("withdraw", help="withdraw the QUEUED increment carrying --origin")
    withdraw.add_argument("--origin", required=True, help="the Origin to withdraw")
    verbs.add_parser("origins", help="every Origin on the board, as JSON")
    scope = verbs.add_parser("scope", help="whether --parent is inside the claim scope (a read)")
    scope.add_argument("--parent", type=int, required=True, help="parent item id to ask about")
    partial = verbs.add_parser(
        "partial-items", help="every partial item, with queue's verdict on each request (a read)"
    )
    partial.add_argument(
        "--requests-file",
        required=True,
        help="file holding a JSON list of proposed requests, or - for stdin",
    )
    return parser


def _cmd_board(extra: Sequence[str]) -> int:
    """Run one ``squadra board`` verb over :class:`~squadra.increments.IncrementBoard`.

    Composes ``load_config`` → ``build_board`` → ``validate_config()`` →
    ``IncrementBoard``; no rule lives here. Prints one JSON document on success
    and one prefixed stderr line on failure, returning the contract's exit code.
    """
    # Imported here, as in _check_config, so `squadra init` / `increment` never
    # load a board adapter.
    from squadra.board import BoardValidationError, build_board  # noqa: PLC0415
    from squadra.engines import (  # noqa: PLC0415
        ClaimScopeRefusedError,
        DuplicateOriginError,
        QueueRefusedError,
        TransitionRefusedError,
        UnknownOriginError,
    )
    from squadra.increments import IncrementBoard  # noqa: PLC0415

    try:
        args, body, requests = _parse_board_args(extra)
    except _BoardUsageError as exc:
        print(_one_line(str(exc)), file=sys.stderr)
        return 2
    verb: str = args.verb
    prefix: str = f"squadra board {verb}:"
    try:
        config = require_one_trust_domain(load_config())
        board = build_board(config)
        board.validate_config()
        increments = IncrementBoard(board, config.claim_scope, config.parent_scope_ids)
        result: dict[str, object] = _run_board_verb(args, body, requests, increments, prefix)
    except (ConfigError, BoardValidationError) as exc:
        print(_one_line(f"{prefix} {exc}"), file=sys.stderr)
        return 2
    except (
        ClaimScopeRefusedError,
        QueueRefusedError,
        TransitionRefusedError,
        DuplicateOriginError,
        UnknownOriginError,
    ) as exc:
        print(_one_line(f"{prefix} {exc}"), file=sys.stderr)
        return 3
    except Exception as exc:  # noqa: BLE001 - the contract's exit 1: any provider failure
        print(_one_line(f"{prefix} {type(exc).__name__}: {exc}"), file=sys.stderr)
        return 1
    print(json.dumps(result))
    return 0


def _parse_board_args(
    extra: Sequence[str],
) -> tuple[argparse.Namespace, str, tuple[ProposedRequest, ...]]:
    """Parse one ``squadra board`` verb and read its input file, before any board read.

    Returns the arguments, ``queue``'s body and ``partial-items``' requests.
    Raises :class:`_BoardUsageError` for every usage error, each naming the verb
    once it is known: argparse's own, an unrecognized argument (argparse would
    name the top-level prog), an unreadable ``--body-file`` or
    ``--requests-file``, and a malformed request list.
    """
    unknown: list[str]
    args, unknown = _board_parser().parse_known_args(list(extra))
    prefix: str = f"squadra board {args.verb}:"
    if unknown:
        raise _BoardUsageError(f"{prefix} unrecognized arguments: {' '.join(unknown)}")
    if args.verb == "queue":
        try:
            return args, _read_input(args.body_file), ()
        except (OSError, UnicodeDecodeError) as exc:
            raise _BoardUsageError(f"{prefix} cannot read --body-file: {exc}") from exc
    if args.verb == "partial-items":
        try:
            return args, "", _parse_requests(_read_input(args.requests_file))
        except OSError as exc:
            raise _BoardUsageError(f"{prefix} cannot read --requests-file: {exc}") from exc
        except ValueError as exc:
            raise _BoardUsageError(f"{prefix} --requests-file: {exc}") from exc
    return args, "", ()


def _parse_requests(text: str) -> tuple[ProposedRequest, ...]:
    """Parse ``partial-items``' JSON list of proposed requests, each with exactly the five keys.

    Raises :class:`ValueError` for bad JSON, a non-list, a missing or extra key,
    a wrong type (a bool is not an int) or an Origin named twice.
    """
    document: object = json.loads(text)  # json.JSONDecodeError is a ValueError
    if not isinstance(document, list):
        raise ValueError("expected a JSON list of requests")
    requests: list[ProposedRequest] = []
    seen: set[str] = set()
    for index, entry in enumerate(cast("list[object]", document)):
        request: ProposedRequest = _parse_request(index, entry)
        if request.origin in seen:
            raise ValueError(f"origin {json.dumps(request.origin)} is requested twice")
        seen.add(request.origin)
        requests.append(request)
    return tuple(requests)


def _parse_request(index: int, entry: object) -> ProposedRequest:
    """Parse request ``index``: an object with exactly the keys of :class:`ProposedRequest`."""
    where: str = f"request {index}"
    if not isinstance(entry, dict):
        raise ValueError(f"{where} is not a JSON object")
    fields: dict[str, object] = cast("dict[str, object]", entry)
    missing: list[str] = [key for key in _REQUEST_KEYS if key not in fields]
    extra: list[str] = sorted(key for key in fields if key not in _REQUEST_KEYS)
    if missing or extra:
        raise ValueError(
            f"{where} must have exactly the keys {list(_REQUEST_KEYS)}: "
            f"missing {missing}, extra {extra}"
        )
    origin: object = fields["origin"]
    parent: object = fields["parent"]
    predecessor_origins: object = fields["predecessor_origins"]
    title: object = fields["title"]
    body: object = fields["body"]
    if not isinstance(origin, str):
        raise ValueError(f"{where}: origin must be a string")
    if isinstance(parent, bool) or not isinstance(parent, int):
        raise ValueError(f"{where}: parent must be an integer")
    if not isinstance(predecessor_origins, list) or not all(
        isinstance(item, str) for item in cast("list[object]", predecessor_origins)
    ):
        raise ValueError(f"{where}: predecessor_origins must be a list of strings")
    if not isinstance(title, str):
        raise ValueError(f"{where}: title must be a string")
    if not isinstance(body, str):
        raise ValueError(f"{where}: body must be a string")
    return ProposedRequest(
        origin=origin,
        parent=parent,
        predecessor_origins=tuple(cast("list[str]", predecessor_origins)),
        title=title,
        body=body,
    )


def _run_board_verb(
    args: argparse.Namespace,
    body: str,
    requests: tuple[ProposedRequest, ...],
    increments: "IncrementBoard",
    prefix: str,
) -> dict[str, object]:
    """Call one verb and shape its result as the contract's stdout document."""
    verb: str = args.verb
    if verb == "queue":
        predecessors: list[int] = args.predecessor
        item_id: int = increments.queue_increment(
            args.origin, args.parent, predecessors, args.title, body
        )
        return {"item_id": item_id}
    if verb == "withdraw":
        withdrawn: int = increments.withdraw_increment(args.origin)
        return {"item_id": withdrawn, "lifecycle": Lifecycle.WITHDRAWN.value}
    if verb == "scope":
        parent: int = args.parent
        return {"parent": parent, "in_claim_scope": increments.parent_in_claim_scope(parent)}
    if verb == "partial-items":
        reports: tuple[PartialItemReport, ...] = increments.partial_items(requests)
        return {
            "partial_items": [
                {
                    "item_id": report.item_id,
                    "origin": report.origin,
                    "queue": report.queue,
                    "disagrees_on": list(report.disagrees_on),
                    "refusal": report.refusal,
                }
                for report in reports
            ]
        }
    by_origin, partial_items = increments.increments_and_partial_items()
    for record in partial_items:
        print(
            f"{prefix} item {record.item_id} is partial, carrying origin "
            f"{json.dumps(record.origin)}: a create that did not finish; it is not "
            "in the output",
            file=sys.stderr,
        )
    return {
        origin: {
            "item_id": increment.item_id,
            "parent": increment.parent,
            "lifecycle": increment.lifecycle.value,
            "in_claim_scope": increment.in_claim_scope,
        }
        for origin, increment in by_origin.items()
    }


def _read_input(path: str) -> str:
    r"""Read a verb's input file (a body, a request list), or stdin for ``-``, exactly as given.

    Decoded from bytes, not read in text mode, whose universal newlines would
    turn ``\r\n`` into ``\n``: A3 and the partial-item finish compare the
    body exactly (ledger N14, N33).
    """
    if path == "-":
        return sys.stdin.read()
    return Path(path).read_bytes().decode("utf-8")


def _one_line(message: str) -> str:
    """Fold ``message`` onto one line: the contract's errors are one stderr line each."""
    return " ".join(message.splitlines())


if __name__ == "__main__":
    raise SystemExit(main())
