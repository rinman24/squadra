"""Provider-neutral domain types for the fleet supervisor.

Pure data, no I/O and no provider specifics. The supervisor and the pure
engines speak this vocabulary; the ``BoardAccess`` adapter translates it to and
from a concrete board's native semantics at the boundary:

- :class:`Lifecycle` — the 4-bucket state model (QUEUED/ACTIVE/DONE/WITHDRAWN)
  that replaces board-native state strings everywhere in core.
- :class:`WorkItem` / :class:`WorkItemLinks` — the work-item DTOs the passes
  operate on (were ``IssueRef`` / ``IssueLinks``).
- the :data:`CommentEvent` union — structured discussion events the adapter
  renders to native markup (ADO→HTML, GitHub→Markdown); core emits no markup.
- :class:`Tags` — the fleet's tag vocabulary under one configurable namespace
  prefix; the five suffixes are fixed canonical vocabulary.
- the per-pass outcome records returned for logging and tests.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum, StrEnum
from pathlib import Path
import re
from typing import Literal, cast

from squadra.constants import (
    DEFAULT_TAG_PREFIX,
    PARKED_TAG_SUFFIXES,
    TAG_SUFFIX_AWAITING_PR_APPROVAL,
    TAG_SUFFIX_CLAIMED,
    TAG_SUFFIX_FAILED,
    TAG_SUFFIX_NEEDS_DECISION,
    TAG_SUFFIX_QA_READY,
)


class Lifecycle(Enum):
    """The neutral 4-bucket state a board column maps onto (ADR-0004).

    Every native state maps to exactly one bucket, and many native states may
    map to one bucket (e.g. ADO ``Approved`` + ``Done`` both → ``DONE``); the
    adapter owns that translation and an unmapped native state is a
    configuration error, never a default. No board-native state string ever
    appears in the supervisor or the engines.

    ``WITHDRAWN`` is terminal: the increment will never be delivered. It is
    reachable only before delivery, is never claimed and never counts as done,
    so a successor of a withdrawn increment can never become claimable. The
    permitted transitions into and out of it are
    :func:`squadra.engines.check_transition`.
    """

    QUEUED = "queued"  # claimable / not started
    ACTIVE = "active"  # claimed / in-flight
    DONE = "done"  # finalize-eligible
    WITHDRAWN = "withdrawn"  # terminal: never delivered, not claimable, never done


@dataclass(frozen=True, slots=True)
class WorkItem:
    """A board work item as returned by a state query (was ``IssueRef``)."""

    item_id: int
    title: str
    tags: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class WorkItemLinks:
    """The relations of one work item that the claim pass cares about."""

    parent_id: int | None
    predecessor_ids: tuple[int, ...]


# --- the increment verbs (board-writes; squadra.increments) -------------------


@dataclass(frozen=True, slots=True)
class IncrementRequest:
    """The arguments of one ``queue_increment`` call: what an outside caller asks for.

    ``origin`` is opaque (glossary: Origin): squadra stores it and compares it
    for equality, never parses it. ``parent`` is required under either claim
    scope (claude-skills DB-D5).
    """

    origin: str
    parent: int
    predecessors: tuple[int, ...]
    title: str
    body: str


@dataclass(frozen=True, slots=True)
class OriginRecord:
    """One board item that carries an Origin, as a ``BoardAccess`` adapter reads it.

    Unkeyed on purpose: two items with one Origin are two records, so the
    duplicate is visible to :func:`squadra.engines.index_by_origin`. ``parent``
    is ``None`` only if the item was unparented by hand after it was queued, or
    if it is a partial item whose parent link is not written yet.

    ``lifecycle`` is ``None`` for a partial item: ``create_increment`` has
    stamped its Origin but not yet made the final write that puts it in
    QUEUED, so it is in no bucket (SQ2c, ledger N8). A partial item is not an
    Increment. Its links may be missing, and a ``queue_increment`` retry
    finishes it.
    """

    item_id: int
    origin: str
    parent: int | None
    predecessors: tuple[int, ...]
    title: str
    body: str
    lifecycle: Lifecycle | None

    @property
    def partial(self) -> bool:
        """Whether this is a partial item: its create has not committed it, so it is in no bucket."""
        return self.lifecycle is None


RequestField = Literal["parent", "predecessors", "title", "body"]
"""The compared fields of an :class:`IncrementRequest`; Origin is the key, not a field."""


@dataclass(frozen=True, slots=True)
class ProposedRequest:
    """An :class:`IncrementRequest` the planner has not made yet.

    Its predecessors are named by Origin, because some have no item id until
    this run queues them (SQ8, ledger N31).
    """

    origin: str
    parent: int
    predecessor_origins: tuple[str, ...]
    title: str
    body: str


@dataclass(frozen=True, slots=True)
class PartialItemReport:
    """One partial item and ``queue_increment``'s verdict on the request naming its Origin.

    ``requested`` and ``refusal`` are stored; :attr:`queue` derives from them,
    as :attr:`OriginRecord.partial` derives from ``lifecycle``. ``refusal`` is
    byte for byte the :class:`~squadra.engines.QueueRefusedError` message
    ``queue`` would raise; ``disagrees_on`` names its fields, in its order.
    """

    item_id: int
    origin: str
    requested: bool
    disagrees_on: tuple[RequestField, ...]
    refusal: str | None

    @property
    def queue(self) -> Literal["finishes", "refuses"] | None:
        """What ``queue`` would do with the request: ``None`` when no request names the item."""
        if not self.requested:
            return None
        return "refuses" if self.refusal is not None else "finishes"


@dataclass(frozen=True, slots=True)
class Increment:
    """One Origin's item as ``increments_by_origin`` reports it (claude-skills DB-D4).

    ``in_claim_scope`` is reported, not applied: the query returns every Origin
    on the board, in every lifecycle bucket, whatever the claim scope.
    """

    item_id: int
    parent: int | None
    lifecycle: Lifecycle
    in_claim_scope: bool


class FailureEdge(Enum):
    """A classified failure of a contained run, each with a distinct policy.

    The classification is the security-sensitive heart of the FSM (ADR-0002
    decision 6 / plan §7). Three edges are *transient* and retry under the
    attempt budget; one is a *security signal* that escalates immediately:

    - :attr:`BUILD_FAILED` — the sandbox image build failed (often transient: a
      cold pull or a flaky registry). Retry under ``max_attempts``.
    - :attr:`AGENT_CRASH` — the container exited non-zero, or exited zero without
      a present-and-valid manifest (crashed, OOM, or died mid-write). Retry under
      ``max_attempts``.
    - :attr:`AGENT_TIMEOUT` — the container is alive but its heartbeat is stale; a
      hung run. Torn down by the exit, then retried under ``max_attempts``.
    - :attr:`EGRESS_DENIED` — the egress proxy refused a ``CONNECT`` to a
      non-allowlisted host. A security signal, likely deterministic — **escalate
      immediately**; never retried. The denied host is logged, never put on the
      board: the agent chose it.
    """

    BUILD_FAILED = "build-failed"
    AGENT_CRASH = "agent-crash"
    AGENT_TIMEOUT = "agent-timeout"
    EGRESS_DENIED = "egress-denied"


# Failure edges that retry under the attempt budget (escalate only on exhaustion)
# vs. the edge that escalates on first sight. A teardown that fails is not an
# edge: the exit stays pending and resumes next tick (SQ7g2b).
RETRYABLE_FAILURE_EDGES: tuple[FailureEdge, ...] = (
    FailureEdge.BUILD_FAILED,
    FailureEdge.AGENT_CRASH,
    FailureEdge.AGENT_TIMEOUT,
)
IMMEDIATE_ESCALATION_EDGES: tuple[FailureEdge, ...] = (FailureEdge.EGRESS_DENIED,)


# --- what an Attempt's exit kept, and why (SQ7g2a's import, SQ7g2b's endings) ---

_FULL_SHA: re.Pattern[str] = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")


@dataclass(frozen=True, slots=True)
class QuarantinedTip:
    """An Attempt's commits, kept: the tip its import wrote to its quarantine ref.

    A Whole Value: ``attempt`` is the Attempt's number, ``ref`` its quarantine ref
    in ``FLEET_HOME`` (built by :func:`squadra.workspace.quarantine_ref`, never by
    hand) and ``sha`` the full object name the ref held when the import read it
    back. Kept is not verified: whether these are the Attempt's commits is
    decided from the recorded base commit
    (:func:`squadra.engines.verify_quarantined_tip`).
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
# Every ending an Attempt reaches (Reaped, Relinquished, Escalated) requires one,
# so a record written where no Attempt ran has nothing to pass (Juval, N50).
CommitsKept = QuarantinedTip | NoCommitsKept


def commits_clause(kept: CommitsKept) -> str:
    """Word what an Attempt kept, in plain text: the commits clause.

    The import's log line and ``last_error`` state it in these words; the board
    dialects render the same clause with their own markup for the ref (Eric,
    ``2026-12-14-eric-sq7g2-names-and-texts``).
    """
    if isinstance(kept, NoCommitsKept):
        return f"no commits kept: {kept.cause}"
    return f"commits kept in quarantine ref {kept.ref}"


def commits_kept_as_json(kept: CommitsKept) -> dict[str, object]:
    """Return what an Attempt kept as structured JSON data, never the rendered clause.

    A quarantined tip's attempt, ref and sha, or no commits kept with its cause
    as the enum's value, so the phrase stays greppable in the record (Juval,
    ``2026-12-17-juval-sq7g2b-exit-record``).
    """
    if isinstance(kept, NoCommitsKept):
        return {"kept": False, "cause": kept.cause.value}
    return {"kept": True, "attempt": kept.attempt, "ref": kept.ref, "sha": kept.sha}


def commits_kept_from_json(data: object) -> CommitsKept:
    """Parse :func:`commits_kept_as_json`'s output back; raise ``ValueError`` on anything else."""
    if not isinstance(data, dict):
        raise ValueError("commits kept: not an object")
    fields: dict[str, object] = {str(k): v for k, v in cast(dict[object, object], data).items()}
    kept: object = fields.get("kept")
    if kept is False:
        cause: object = fields.get("cause")
        if not isinstance(cause, str):
            raise ValueError("commits kept: no cause")
        return NoCommitsKept(NoCommitsCause(cause))
    if kept is True:
        attempt: object = fields.get("attempt")
        ref: object = fields.get("ref")
        sha: object = fields.get("sha")
        if type(attempt) is not int or not isinstance(ref, str) or not isinstance(sha, str):
            raise ValueError("commits kept: a quarantined tip needs attempt, ref and sha")
        return QuarantinedTip(attempt=attempt, ref=ref, sha=sha)
    raise ValueError("commits kept: 'kept' is neither true nor false")


def evidence_of(edge: FailureEdge) -> str:
    """Word what happened to an Attempt on ``edge``, following "Attempt n".

    One wording per edge, shared by both board dialects and ``last_error``
    (Eric, N50). ``AGENT_CRASH`` covers a non-zero exit, a missing or invalid
    manifest and no commits alike.
    """
    match edge:
        case FailureEdge.BUILD_FAILED:
            return "failed to build its sandbox image"
        case FailureEdge.AGENT_CRASH:
            return "exited without completing"
        case FailureEdge.AGENT_TIMEOUT:
            return "timed out (its heartbeat went stale)"
        case FailureEdge.EGRESS_DENIED:
            return "was denied egress"


class Ending(Enum):
    """How a claim ends: N47's closed set of five, and nothing else.

    The pending exit stores the one an exit decided, and :func:`squadra.supervisor`'s
    ``_end_claim`` writes it last; SQ14's ``end_claim(…, ending)`` takes the
    same type. Reaped and Escalated are charged to the attempt budget;
    Finalized, Relinquished and Rehosted are not. A declined claim
    (:class:`AttemptBudgetExhausted`) and a rolled-back claim are not endings.
    """

    FINALIZED = "finalized"
    REAPED = "reaped"
    ESCALATED = "escalated"
    RELINQUISHED = "relinquished"
    REHOSTED = "rehosted"


class ExitStep(Enum):
    """One step of an Attempt's exit, named for the seam it calls, in order.

    Each runs only after the one before it worked; the pending exit records
    each completed step, so a resumed exit starts at the first incomplete one.
    ``IMPORT_COMMITS`` calls no seam when the pending exit already carries a
    kept tip; the step is marked done and records that tip (Juval, Eric, N57).
    """

    TEAR_DOWN = "tear-down"
    IMPORT_COMMITS = "import-commits"
    WRITE_EXIT_RECORD = "write-exit-record"
    REMOVE_WORKSPACE = "remove-workspace"


# Endings an exit writes in this unit. Finalized has its own path (finalize) and
# Rehosted is SQ14's, so a pending exit naming either is refused, not resumed.
EXIT_ENDINGS: tuple[Ending, ...] = (Ending.REAPED, Ending.ESCALATED, Ending.RELINQUISHED)


class PendingExitError(ValueError):
    """A pending exit on disk that the tick can't read: its Increment is set aside."""


@dataclass(frozen=True, slots=True)
class PendingExit:
    """An exit decided and not yet finished: ``fleet_root/<item>/pending-exit.json``.

    It stores the decision, not a flag (Juval, N50): the ending as decided,
    Attempt n, the failure edge (``None`` for Relinquished), the attempt budget
    at the decision, each :class:`ExitStep` already done, and what is kept: a
    quarantined tip from the start, when the gather's import kept one in the
    tick that decided the exit, or else the exit's import's result once that
    step has run. What it records as kept only grows, like the quarantine ref:
    once a tip is kept, nothing later in the exit records less (Juval, N57). A
    resume replays it from the first step not in
    ``completed``, with this n, never a recomputed one, and writes this ending
    even if the board changed meanwhile. It holds no path: the workspace to
    remove is recomputed from ``workspace_dir`` and the branch. It holds nothing
    the agent wrote. The file exists while the exit is pending, and until its
    deletion works. The ending is written at least once: every write in it is
    idempotent except the comment, which repeats once per tick in which the
    delete failed. SQ14 makes it once (Juval, N57, round three).
    """

    ending: Ending
    attempt: int
    edge: FailureEdge | None
    attempt_budget: int
    completed: tuple[ExitStep, ...] = ()
    commits_kept: CommitsKept | None = None


def pending_exit_as_json(pending: PendingExit) -> dict[str, object]:
    """Return a pending exit as the JSON data its file holds."""
    return {
        "ending": pending.ending.value,
        "attempt": pending.attempt,
        "edge": pending.edge.value if pending.edge is not None else None,
        "attempt_budget": pending.attempt_budget,
        "completed": [step.value for step in pending.completed],
        "commits_kept": (
            commits_kept_as_json(pending.commits_kept) if pending.commits_kept is not None else None
        ),
    }


def pending_exit_from_json(data: object) -> PendingExit:
    """Parse a pending exit's JSON data; raise :class:`PendingExitError` on anything else.

    Strict: unknown or missing keys, an ending this unit doesn't write, a step
    out of order, a missing import result after its step, or a no-commits
    result before it, and a kept tip of another Attempt are all refused, so a
    resume never acts on a record it can't fully account for.
    """
    try:
        return _pending_exit_from_json(data)
    except (ValueError, TypeError) as exc:
        raise PendingExitError(str(exc)) from exc


_PENDING_EXIT_KEYS: frozenset[str] = frozenset(
    {"ending", "attempt", "edge", "attempt_budget", "completed", "commits_kept"}
)


def _pending_exit_from_json(data: object) -> PendingExit:
    """Parse without wrapping errors (see :func:`pending_exit_from_json`)."""
    if not isinstance(data, dict):
        raise ValueError("not a JSON object")
    fields: dict[str, object] = {str(k): v for k, v in cast(dict[object, object], data).items()}
    if frozenset(fields) != _PENDING_EXIT_KEYS:
        raise ValueError(f"keys {sorted(fields)} are not {sorted(_PENDING_EXIT_KEYS)}")
    ending: Ending = Ending(fields["ending"])
    if ending not in EXIT_ENDINGS:
        raise ValueError(f"an exit never writes the ending {ending.value!r}")
    attempt: object = fields["attempt"]
    budget: object = fields["attempt_budget"]
    if type(attempt) is not int or attempt < 1:
        raise ValueError("attempt is not a positive integer")
    if type(budget) is not int or budget < 1:
        raise ValueError("attempt_budget is not a positive integer")
    raw_edge: object = fields["edge"]
    edge: FailureEdge | None = None if raw_edge is None else FailureEdge(raw_edge)
    if (edge is None) != (ending is Ending.RELINQUISHED):
        raise ValueError("an edge is required exactly when the ending is not relinquished")
    raw_steps: object = fields["completed"]
    if not isinstance(raw_steps, list):
        raise ValueError("completed is not a list")
    completed: tuple[ExitStep, ...] = tuple(
        ExitStep(step) for step in cast(list[object], raw_steps)
    )
    if completed != tuple(ExitStep)[: len(completed)]:
        raise ValueError("completed steps are not a prefix of the exit's steps")
    raw_kept: object = fields["commits_kept"]
    kept: CommitsKept | None = None if raw_kept is None else commits_kept_from_json(raw_kept)
    if kept is None and ExitStep.IMPORT_COMMITS in completed:
        raise ValueError("commits_kept is missing though the import step is done")
    if isinstance(kept, NoCommitsKept) and ExitStep.IMPORT_COMMITS not in completed:
        raise ValueError(
            "before the import step only a kept tip is carried; no commits kept is the "
            "import's own result"
        )
    if isinstance(kept, QuarantinedTip) and kept.attempt != attempt:
        raise ValueError(f"the kept tip is Attempt {kept.attempt}'s, not Attempt {attempt}'s")
    return PendingExit(
        ending=ending,
        attempt=attempt,
        edge=edge,
        attempt_budget=budget,
        completed=completed,
        commits_kept=kept,
    )


# --- structured comment events (the adapter renders these to native markup) ---


@dataclass(frozen=True, slots=True)
class Claimed:
    """The supervisor claimed an item and launched its runner."""

    runner_id: str
    branch: str
    when: str


@dataclass(frozen=True, slots=True)
class RolledBack:
    """A claim was rolled back (e.g. the runner launch failed)."""

    reason: str


@dataclass(frozen=True, slots=True)
class Finalized:
    """A merged increment was retired: its PR completed and its branch cleaned up."""

    pr_url: str
    branch: str


@dataclass(frozen=True, slots=True)
class Reaped:
    """Attempt ``attempt`` ended Reaped: it failed on ``edge`` and the item was requeued.

    Charged to the attempt budget. ``edge`` is the model fact; the renderer words
    it through :func:`evidence_of`.
    """

    attempt: int
    edge: FailureEdge
    commits_kept: CommitsKept


@dataclass(frozen=True, slots=True)
class Relinquished:
    """Attempt ``attempt`` ended Relinquished: withdrawn in flight; its branch and any PR stay.

    Not charged to the attempt budget.
    """

    attempt: int
    branch: str
    commits_kept: CommitsKept


class EscalationCause(StrEnum):
    """Why an Attempt was escalated: a closed set, derived from its failure edge."""

    ATTEMPT_BUDGET_EXHAUSTED = "attempt budget exhausted"
    EGRESS_DENIED = "egress denied"


@dataclass(frozen=True, slots=True)
class Escalated:
    """Attempt ``attempt`` ended Escalated: tagged failed for a human, never retried.

    Charged to the attempt budget. Its cause is derived from ``edge``, never
    stored beside it (Eric, N50): a retryable edge escalates only once the
    attempt budget is exhausted, and an immediate edge (egress denied) on first
    sight. ``attempt_budget`` is the budget as the exit decided it, so a config
    change between ticks can't alter the text.
    """

    attempt: int
    edge: FailureEdge
    attempt_budget: int
    commits_kept: CommitsKept

    @property
    def cause(self) -> EscalationCause:
        """The escalation's cause, derived from ``edge``, as the headword and ``last_error`` name it.

        An exhaustive match, so a new edge fails pyright until its cause is worded.
        """
        match self.edge:
            case FailureEdge.BUILD_FAILED | FailureEdge.AGENT_CRASH | FailureEdge.AGENT_TIMEOUT:
                return EscalationCause.ATTEMPT_BUDGET_EXHAUSTED
            case FailureEdge.EGRESS_DENIED:
                return EscalationCause.EGRESS_DENIED


@dataclass(frozen=True, slots=True)
class AttemptBudgetExhausted:
    """The fleet declined a claim: ``charged`` Attempts have used the attempt budget.

    Not an ending and not an Attempt (N47): no Attempt started, so it names
    none and carries no commits. ``charged`` is the number of Attempts charged
    to the attempt budget (until SQ14, the status file's attempt number).
    """

    charged: int
    attempt_budget: int


# The closed set of discussion events core emits. The adapter pattern-matches
# this union to render native markup — a cleaner surface than inline f-strings.
CommentEvent = (
    Claimed | RolledBack | Finalized | Reaped | Relinquished | Escalated | AttemptBudgetExhausted
)


@dataclass(frozen=True, slots=True)
class Tags:
    """The fleet's tag vocabulary under one configurable namespace ``prefix``.

    The five suffixes are fixed canonical vocabulary; only the prefix is
    configurable. Detection of "a fleet tag" is prefix-based so an adopter's
    custom prefix still partitions fleet-owned tags from the board's own.
    """

    prefix: str = DEFAULT_TAG_PREFIX

    @property
    def claimed(self) -> str:
        """The tag a fleet-claimed item carries (vs a human's manual move)."""
        return f"{self.prefix}{TAG_SUFFIX_CLAIMED}"

    @property
    def failed(self) -> str:
        """The escalation tag for an increment whose retries are exhausted."""
        return f"{self.prefix}{TAG_SUFFIX_FAILED}"

    @property
    def needs_decision(self) -> str:
        """The deliberate-park tag for an increment awaiting a human decision."""
        return f"{self.prefix}{TAG_SUFFIX_NEEDS_DECISION}"

    @property
    def qa_ready(self) -> str:
        """The deliberate-park tag for an increment parked at QA."""
        return f"{self.prefix}{TAG_SUFFIX_QA_READY}"

    @property
    def awaiting_pr_approval(self) -> str:
        """The deliberate-park tag for an increment whose PR awaits approval."""
        return f"{self.prefix}{TAG_SUFFIX_AWAITING_PR_APPROVAL}"

    @property
    def parked(self) -> tuple[str, ...]:
        """The fully-qualified tags marking a deliberate park (never reaped)."""
        return tuple(f"{self.prefix}{suffix}" for suffix in PARKED_TAG_SUFFIXES)

    def is_fleet_tag(self, tag: str) -> bool:
        """Report whether ``tag`` is in the fleet's namespace (prefix-based)."""
        return tag.startswith(self.prefix)


# --- per-pass outcome records (returned for logging and tests) ----------------


@dataclass(frozen=True, slots=True)
class ClaimOutcome:
    """What one claim pass did — returned for logging and tests."""

    inflight: tuple[int, ...]
    claimed: tuple[int, ...]
    skipped_blocked: tuple[int, ...]
    escalated: tuple[int, ...]
    rolled_back: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class FinalizeOutcome:
    """What one finalize pass did."""

    finalized: tuple[int, ...]
    awaiting_merge: tuple[int, ...]
    cleanup_failed: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class ReapOutcome:
    """What one reap (watchdog) pass did."""

    reaped: tuple[int, ...]
    escalated: tuple[int, ...]
    skipped_alive: tuple[int, ...]
    skipped_parked: tuple[int, ...]


# --- LifecycleEngine: derived-state FSM vocabulary (ADR-0002 decision 3) ------
#
# The :class:`LifecycleEngine` (in :mod:`squadra.engines`) is a pure, zero-I/O,
# *derived-state* FSM: each tick it projects one increment's observed reality
# (:class:`LifecycleFacts`) onto exactly one :class:`State` and the closed set of
# :data:`LifecycleAction` intents the orchestrator must execute. ``State`` is
# never persisted — it is recomputed from facts every tick, which preserves the
# crash-only idempotence of the original finalize/reap/claim passes (no drift
# between a stored state and board/container reality). These types are the FSM's
# vocabulary; the engine that consumes them is wired into the live tick in a
# later increment (F4), not here.


class State(Enum):
    """The derived lifecycle state of one increment, projected from observed facts.

    Subsumes the implicit states of today's finalize/reap/claim passes plus the
    new contained-runner states. A *projection of reality each tick*, never an
    independently persisted source of truth (ADR-0002 decision 3):

    - :attr:`BLOCKED` — predecessors not all done; not yet claimable.
    - :attr:`PREDECESSOR_WITHDRAWN` — blocked for good: a predecessor was
      withdrawn, so it will never be done. Distinct from :attr:`BLOCKED` ("still
      in flight, wait") because no tick can unblock it; only re-planning on the
      board can.
    - :attr:`OUT_OF_SCOPE` — terminal for the fleet: a queued item outside the
      declared ``[board].claim_scope``. "Not mine", as distinct from
      :attr:`BLOCKED` ("not yet"); never claimed, whatever its predecessors.
    - :attr:`CLAIMABLE` — unblocked, unclaimed, queued; the engine emits the
      per-increment signal and the orchestrator claims up to the cross-increment cap.
    - :attr:`PROVISIONING` — claimed, runner not yet observed running (no
      container / no liveness evidence yet).
    - :attr:`RUNNING` — the contained agent is alive and heartbeating.
    - :attr:`AGENT_DONE` — clean handoff: container exited 0, a valid manifest is
      present with a non-``needs-decision`` park, and commits exist. Triggers the
      push + PR + QA + park + teardown handoff the agent used to do itself.
    - :attr:`AGENT_DECISION` — exited 0 with a valid ``needs-decision`` manifest:
      push the WIP, open no PR, tag needs-decision (a dependency-change park).
    - :attr:`AGENT_FAILED` — a retry-eligible failure edge fired (build-failed,
      agent-crash, or a timed-out container) within the attempt budget.
    - :attr:`AGENT_TIMEOUT` — the container is still alive but its heartbeat is
      stale; the exit's teardown is the only one, then it is treated as failed.
    - :attr:`AWAITING_PR` — the increment handed off and now waits for its PR to
      complete (a deliberate park, never reaped).
    - :attr:`FINALIZING` — the increment's PR has completed; deterministic cleanup
      (quarantine ref delete + workspace removal + ``compose down -v``) runs.
    - :attr:`DONE` — terminal: finalized and retired.
    - :attr:`WITHDRAWN` — terminal: the increment itself was withdrawn and is
      not held by the fleet: never claimed, or its claim relinquished; never
      finalized.
    - :attr:`WITHDRAWN_IN_FLIGHT` — someone else (a human, or a withdrawal
      racing a claim) withdrew an increment the fleet holds in flight; the fleet
      relinquishes the claim and writes no lifecycle state. Reported for one
      tick: once the claim is dropped the item is not gathered, and reads
      :attr:`WITHDRAWN` (ADR-0004 decision 1).
    - :attr:`ESCALATED` — terminal: the attempt budget exhausted, or an immediate-escalation
      edge (egress-denied) fired; tagged failed for a human.
    - :attr:`PARKED_DECISION` — terminal-for-the-fleet: parked awaiting a human
      decision (the ``needs-decision`` park persisted on the board).
    - :attr:`PENDING_EXIT` — an exit decided on an earlier tick has not finished:
      its pending exit is on disk. The item stays claimed and counts against the
      runner cap; the only action is :class:`ResumeExit`, from the exit's first
      incomplete step. Never reported on the tick that decides an exit, which
      reports the state that decided it.
    """

    BLOCKED = "blocked"
    PREDECESSOR_WITHDRAWN = "predecessor-withdrawn"
    OUT_OF_SCOPE = "out-of-scope"
    CLAIMABLE = "claimable"
    PROVISIONING = "provisioning"
    RUNNING = "running"
    AGENT_DONE = "agent-done"
    AGENT_DECISION = "agent-decision"
    AGENT_FAILED = "agent-failed"
    AGENT_TIMEOUT = "agent-timeout"
    AWAITING_PR = "awaiting-pr"
    FINALIZING = "finalizing"
    DONE = "done"
    WITHDRAWN = "withdrawn"
    WITHDRAWN_IN_FLIGHT = "withdrawn-in-flight"
    ESCALATED = "escalated"
    PARKED_DECISION = "parked-decision"
    PENDING_EXIT = "pending-exit"


@dataclass(frozen=True, slots=True)
class LifecycleFacts:  # noqa: PLR0902 - a fact projection is intentionally wide
    """The observed reality of one increment this tick — the FSM's sole input.

    A pure projection assembled host-side by the orchestrator (F4) from board
    truth, the fleet tag set, the increment ``status.json`` breadcrumb, ``docker
    inspect``, the bind-mounted outcome manifest, the Attempt's commits counted in
    ``FLEET_HOME`` from its quarantine ref, the egress-proxy deny log, and the
    completed-PR query. The
    engine reads *only* these fields — it performs no I/O and derives ``State``
    solely from them, so the same facts always yield the same decision.

    Fields, grouped by source:

    - ``lifecycle`` / ``is_fleet_claimed`` / ``predecessors_done`` /
      ``predecessor_withdrawn`` / ``in_claim_scope`` — board truth: the neutral
      bucket, whether the fleet (not a human) claimed it, whether every
      predecessor increment is done, whether any predecessor was withdrawn, and
      whether the item falls inside the declared claim scope. The last three
      gate the queued bucket only and are moot elsewhere.
    - ``parked_tagged`` / ``failed_tagged`` / ``needs_decision_tagged`` — fleet
      tags already on the item (a deliberate park, an escalation, a decision
      park). ``parked_tagged`` is the prefix-based "carries any parked tag".
    - ``phase`` / ``parked_state`` — the runner's ``status.json`` breadcrumb (a
      *fact*, not authority); ``None`` when no status file exists yet.
    - ``container_present`` / ``container_running`` / ``container_exit_code`` —
      ``docker inspect``: whether the sandbox exists, is running, and (if exited)
      its exit code. ``container_exit_code`` is ``None`` while running or absent.
    - ``heartbeat_stale`` — liveness: the heartbeat is older than the staleness
      threshold (the orchestrator compares timestamps; the engine reads the bool).
    - ``manifest_present`` / ``manifest_valid`` / ``manifest_needs_decision`` —
      the outcome manifest: present at all, schema-valid, and whether it parks
      ``needs-decision``.
    - ``commits_present`` — the Attempt's imported quarantine ref descends from
      its recorded base commit and ``base_commit..tip`` holds at least one commit,
      counted in ``FLEET_HOME`` (the substance half of the completion triple).
    - ``completed_pr_url`` — the increment branch's completed-PR url, or ``None``.
    - ``build_failed`` / ``egress_denied_host`` — the classified failure inputs:
      an image build that failed, and the host named in an egress-proxy denial
      (``None`` when none).
    - ``pending_exit`` — an exit was decided on an earlier tick and has not
      finished (its pending exit is on disk). It outranks every other fact: the
      only action is to resume that exit.
    - ``attempt`` / ``max_attempts`` — the attempt-budget bookkeeping the engine
      reads to decide retry-vs-escalate on exhaustion.
    """

    # board truth
    lifecycle: Lifecycle
    is_fleet_claimed: bool
    predecessors_done: bool
    predecessor_withdrawn: bool
    in_claim_scope: bool
    # fleet tags
    parked_tagged: bool
    failed_tagged: bool
    needs_decision_tagged: bool
    # status.json breadcrumb
    phase: str | None
    parked_state: str | None
    # docker inspect
    container_present: bool
    container_running: bool
    container_exit_code: int | None
    # liveness
    heartbeat_stale: bool
    # outcome manifest
    manifest_present: bool
    manifest_valid: bool
    manifest_needs_decision: bool
    # substance
    commits_present: bool
    # PR completion
    completed_pr_url: str | None
    # failure inputs
    build_failed: bool
    egress_denied_host: str | None
    # a decided exit not yet finished
    pending_exit: bool
    # attempt accounting
    attempt: int
    max_attempts: int


# --- LifecycleEngine actions (the closed set of orchestrator intents) ---------
#
# The engine emits *intents*, not effects — it performs no I/O. Each action is a
# frozen record the orchestrator (F4) translates into Access-seam calls. The
# union is closed so a future state cannot smuggle in an un-routed side effect
# (the same discipline ``CommentEvent`` and ``TickSeams`` enforce elsewhere).


@dataclass(frozen=True, slots=True)
class SignalClaimable:
    """Emit the per-increment claimable signal; the orchestrator claims up to the cap."""


@dataclass(frozen=True, slots=True)
class LaunchSandbox:
    """Build + launch the increment's sandbox (the provisioning step)."""


@dataclass(frozen=True, slots=True)
class AwaitAgent:
    """The agent is running and heartbeating — do nothing, observe next tick."""


@dataclass(frozen=True, slots=True)
class HandoffAgentDone:
    """Clean handoff: push, open the PR, run QA, park awaiting-PR, tear down."""


@dataclass(frozen=True, slots=True)
class ParkNeedsDecision:
    """Push the WIP, open no PR, tag/park ``needs-decision`` for a human."""


@dataclass(frozen=True, slots=True)
class StopContainer:
    """Stop the timed-out (hung-but-alive) container before treating it as failed."""


@dataclass(frozen=True, slots=True)
class RetryIncrement:
    """Requeue the increment for another attempt (under the attempt budget).

    ``attempt`` is the attempt number that just failed; the next claim runs
    ``attempt + 1`` from a fresh workspace.
    """

    edge: FailureEdge
    attempt: int


@dataclass(frozen=True, slots=True)
class EscalateExhausted:
    """Escalate: Attempt ``attempt`` failed and the attempt budget is exhausted.

    ``attempt`` is the Attempt that ended, n, never n + 1 (N47).
    """

    edge: FailureEdge
    attempt: int
    attempt_budget: int


@dataclass(frozen=True, slots=True)
class EscalateEgressDenied:
    """Escalate immediately on the egress-denied security signal, naming the host."""

    denied_host: str


@dataclass(frozen=True, slots=True)
class ResumeExit:
    """Resume the exit an earlier tick decided, from its first incomplete step."""


@dataclass(frozen=True, slots=True)
class FinalizeCleanup:
    """The PR completed — delete the quarantine ref, remove the workspace, compose down -v."""

    pr_url: str


@dataclass(frozen=True, slots=True)
class RelinquishClaim:
    """Give back what the fleet holds on an increment withdrawn in flight; write no state.

    Tears the sandbox down, removes the workspace, parks the status, drops the
    fleet tags and posts one comment, dropping ``claimed`` last. Keeps the
    branch, any PR and the status file (ADR-0004 decision 1).
    """


@dataclass(frozen=True, slots=True)
class NoAction:
    """A terminal or wait state with nothing for the orchestrator to do."""


# The closed set of intents the engine can emit. The orchestrator pattern-matches
# this union to drive the Access seams; adding a state that needs a new effect
# means adding a member here (and routing it), never an inline side effect.
LifecycleAction = (
    SignalClaimable
    | LaunchSandbox
    | AwaitAgent
    | HandoffAgentDone
    | ParkNeedsDecision
    | StopContainer
    | RetryIncrement
    | EscalateExhausted
    | EscalateEgressDenied
    | ResumeExit
    | FinalizeCleanup
    | RelinquishClaim
    | NoAction
)


@dataclass(frozen=True, slots=True)
class LifecycleDecision:
    """The engine's verdict for one increment this tick: a state and its actions.

    ``actions`` is ordered — the orchestrator executes them in sequence. It is
    never empty: a state with nothing to do emits a single :class:`NoAction`.
    """

    state: State
    actions: tuple[LifecycleAction, ...]


# --- Sandbox vocabulary (the SandboxAccess seam — ADR-0002 decisions 1 & 5) ---
#
# The :class:`SandboxAccess` seam (in :mod:`squadra.sandbox`) runs one increment's
# Claude agent as a per-increment ephemeral Docker compose project. These types are
# the seam's neutral vocabulary: a :class:`SandboxSpec` names the project the
# orchestrator launches; :data:`SandboxStatus` is the observed container state
# the agent-as-command model derives the agent's liveness/exit from; and an
# :class:`ExecResult` is the captured outcome of a one-off ``exec`` into the
# running sandbox. The seam is provider-blind in shape (Docker is the only
# Resource today); none of these carry Docker-native strings.


@dataclass(frozen=True, slots=True)
class SandboxSpec:
    """The per-increment ephemeral sandbox a launch targets (a compose project).

    A neutral descriptor, not a Docker artifact: the adapter maps it to its own
    ``compose -p <project> -f <compose_file>`` invocation and bind-mounts
    ``workspace`` as the agent's ``/work``.

    - ``item_id`` — the increment's board work-item id (also the launch attempt's
      identity in logs).
    - ``project`` — the compose project name (the unit ``teardown`` removes
      wholesale; one project per increment attempt keeps concurrent increments isolated).
    - ``compose_file`` — the target-repo-owned ``.squadra/`` compose file the
      adapter runs (target repos own the compose by convention, ADR-0002 §15).
    - ``workspace`` — the host path bind-mounted as the agent's ``/work``: the
      Attempt's workspace, a standalone repository the supervisor makes at the
      base commit before launch (ADR-0002 §2). Passed to compose as
      ``FLEET_WORKSPACE``.
    - ``agent_service`` — the compose service whose command *is* the runner
      (``runner-wrap → claude``); the inspect/exec/logs target.
    """

    item_id: int
    project: str
    compose_file: Path
    workspace: Path
    agent_service: str = "agent"


@dataclass(frozen=True, slots=True)
class SandboxRunning:
    """The sandbox's agent container exists and is currently running."""


@dataclass(frozen=True, slots=True)
class SandboxExited:
    """The sandbox's agent container has exited (the agent-as-command finished).

    ``exit_code`` is the container's ``.State.ExitCode`` — in the agent-as-command
    model it *is* the agent's exit code (ADR-0002 §5): 0 is a clean run, non-zero
    is the agent-crash failure edge.
    """

    exit_code: int


@dataclass(frozen=True, slots=True)
class SandboxAbsent:
    """No agent container exists for the sandbox (never launched, or torn down)."""


# The closed set of observed sandbox states. ``inspect`` returns exactly one; the
# orchestrator (F4) projects it into the ``container_running`` / ``container_exit_code``
# facts the :class:`LifecycleEngine` reads. Modeled as a union (not an enum) so the
# exit code travels with the ``exited`` case — the agent-as-command exit signal.
SandboxStatus = SandboxRunning | SandboxExited | SandboxAbsent


@dataclass(frozen=True, slots=True)
class ExecResult:
    """The captured outcome of one ``exec`` into a running sandbox.

    ``exit_code`` is the exec'd command's exit status (not the container's);
    ``stdout`` is its captured standard output (the attach/inspect convenience
    path — ``squadra attach`` → ``docker exec``, ADR-0002 §5).
    """

    exit_code: int
    stdout: str


# --- manifest / increment-context vocabulary (the commit-only handoff, §§1–2) -----
#
# The commit-only agent and the host exchange two bind-mounted JSON files under
# the workspace's ``.squadra/`` (both uncommitted, gitignored): the supervisor
# injects a read-only :class:`IncrementContext` (``increment.json``) *before* launch —
# the board reads the agent no longer performs itself — and the agent writes an
# :class:`OutcomeManifest` (``outcome.json``) as its final act, which the
# supervisor reads + validates *after* exit. The manifest is the *intent* half of
# the ``(container_exit, manifest_valid, commits)`` completion triple; the
# read/validate I/O lives in :mod:`squadra.manifest`. These types are the
# neutral vocabulary G2's produce-artifacts mode consumes.


@dataclass(frozen=True, slots=True)
class IncrementTask:
    """One Task of the increment, as the host read it for the agent's context."""

    task_id: int
    title: str
    state: str


@dataclass(frozen=True, slots=True)
class IncrementContext:
    """The read-only host→agent input (``increment.json``).

    The supervisor reads the increment's Issue + Tasks + predecessor states host-side
    and injects them so the contained agent — which has no board access — has the
    context it would otherwise have queried itself.
    """

    issue_id: int
    title: str
    tasks: tuple[IncrementTask, ...]
    predecessor_states: Mapping[int, str]


@dataclass(frozen=True, slots=True)
class OutcomeManifest:
    """The agent→host handoff (``outcome.json``) — the *intent* of a finished run.

    ``parked_state`` is the deliberate park the run resolved to (one of
    :data:`MANIFEST_PARKED_STATES`); ``needs-decision`` routes to the no-PR
    decision park, every other state routes to the clean handoff (push + PR + QA +
    park). ``pr_title`` / ``pr_body`` carry the PR the supervisor opens host-side
    (the write-tail moved off the agent); ``qa_path`` is the in-workspace path of
    the QA plan the runner authored, recorded rather than turned into a board Task
    by the agent.
    """

    parked_state: str
    pr_title: str | None = None
    pr_body: str | None = None
    qa_path: str | None = None
