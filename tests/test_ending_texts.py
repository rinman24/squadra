"""The ending records and their texts (SQ7g2b; Eric, N50), pinned word for word.

Every board text has the shape ``fleet: <ending> — Attempt n <what happened>.
<host facts>. <commits clause>.``, in both dialects, with a kept ref and without.
Also pinned here: the evidence wording per edge, Escalated's derived cause, the
``last_error`` lines, and the pending exit's JSON (strict, refusing anything it
can't fully account for).
"""

import json

import pytest

from squadra.board import render_ado_html, render_github_markdown
from squadra.domain import (
    RETRYABLE_FAILURE_EDGES,
    AttemptBudgetExhausted,
    CommitsKept,
    Ending,
    Escalated,
    EscalationCause,
    ExitStep,
    FailureEdge,
    NoCommitsCause,
    NoCommitsKept,
    PendingExit,
    PendingExitError,
    QuarantinedTip,
    Reaped,
    Relinquished,
    Tags,
    commits_kept_as_json,
    commits_kept_from_json,
    evidence_of,
    pending_exit_as_json,
    pending_exit_from_json,
)
from squadra.supervisor import last_error_of

_TAGS: Tags = Tags("fleet:")
_ITEM: int = 42
_REF: str = "refs/squadra/quarantine/42/2"
_KEPT: QuarantinedTip = QuarantinedTip(attempt=2, ref=_REF, sha="b" * 40)
_NONE: NoCommitsKept = NoCommitsKept(NoCommitsCause.NO_BUNDLE)


# --- evidence and cause -------------------------------------------------------


@pytest.mark.parametrize(
    ("edge", "phrase"),
    [
        (FailureEdge.BUILD_FAILED, "failed to build its sandbox image"),
        (FailureEdge.AGENT_CRASH, "exited without completing"),
        (FailureEdge.AGENT_TIMEOUT, "timed out (its heartbeat went stale)"),
        (FailureEdge.EGRESS_DENIED, "was denied egress"),
    ],
)
def test_evidence_of_words_each_edge(edge: FailureEdge, phrase: str) -> None:
    assert evidence_of(edge) == phrase


@pytest.mark.parametrize("edge", list(FailureEdge))
def test_escalation_cause_is_exhausted_exactly_for_a_retryable_edge(edge: FailureEdge) -> None:
    cause: EscalationCause = Escalated(2, edge, 3, _NONE).cause
    assert (cause is EscalationCause.ATTEMPT_BUDGET_EXHAUSTED) == (edge in RETRYABLE_FAILURE_EDGES)


# --- the texts, both dialects ---------------------------------------------------


def test_reaped_texts() -> None:
    event = Reaped(attempt=2, edge=FailureEdge.AGENT_CRASH, commits_kept=_KEPT)
    assert render_ado_html(event, _TAGS, _ITEM) == (
        "<p>fleet: reaped — Attempt 2 exited without completing. Sandbox torn down, "
        f"workspace removed, commits kept in quarantine ref <code>{_REF}</code>. Requeued.</p>"
    )
    assert render_github_markdown(event, _TAGS, _ITEM) == (
        "**fleet: reaped** — Attempt 2 exited without completing. Sandbox torn down, "
        f"workspace removed, commits kept in quarantine ref `{_REF}`. Requeued."
    )


def test_reaped_texts_with_no_commits_kept() -> None:
    event = Reaped(attempt=1, edge=FailureEdge.AGENT_TIMEOUT, commits_kept=_NONE)
    assert render_ado_html(event, _TAGS, _ITEM) == (
        "<p>fleet: reaped — Attempt 1 timed out (its heartbeat went stale). Sandbox torn "
        "down, workspace removed, no commits kept: no bundle handed over. Requeued.</p>"
    )
    assert render_github_markdown(event, _TAGS, _ITEM) == (
        "**fleet: reaped** — Attempt 1 timed out (its heartbeat went stale). Sandbox torn "
        "down, workspace removed, no commits kept: no bundle handed over. Requeued."
    )


def test_relinquished_texts() -> None:
    event = Relinquished(attempt=2, branch="feat/increment-42-x-a2", commits_kept=_KEPT)
    assert render_ado_html(event, _TAGS, _ITEM) == (
        "<p>fleet: relinquished — withdrawn in flight during Attempt 2. Sandbox torn down, "
        f"workspace removed, commits kept in quarantine ref <code>{_REF}</code>. "
        "<code>feat/increment-42-x-a2</code> and any PR, if pushed, are left as they are.</p>"
    )
    assert render_github_markdown(event, _TAGS, _ITEM) == (
        "**fleet: relinquished** — withdrawn in flight during Attempt 2. Sandbox torn down, "
        f"workspace removed, commits kept in quarantine ref `{_REF}`. "
        "`feat/increment-42-x-a2` and any PR, if pushed, are left as they are."
    )


def test_escalated_exhausted_texts() -> None:
    event = Escalated(
        attempt=3, edge=FailureEdge.BUILD_FAILED, attempt_budget=3, commits_kept=_NONE
    )
    assert render_ado_html(event, _TAGS, _ITEM) == (
        "<p>fleet: escalated, attempt budget exhausted — Attempt 3 failed to build its "
        "sandbox image; the attempt budget of 3 is exhausted. Tagged <code>fleet:failed</code> "
        "for a human. Sandbox torn down, workspace removed, no commits kept: no bundle handed "
        "over. To triage, inspect or delete <code>refs/squadra/quarantine/42/*</code> in "
        "<code>FLEET_HOME</code>.</p>"
    )
    assert render_github_markdown(event, _TAGS, _ITEM) == (
        "**fleet: escalated, attempt budget exhausted** — Attempt 3 failed to build its "
        "sandbox image; the attempt budget of 3 is exhausted. Tagged `fleet:failed` for a "
        "human. Sandbox torn down, workspace removed, no commits kept: no bundle handed over. "
        "To triage, inspect or delete `refs/squadra/quarantine/42/*` in `FLEET_HOME`."
    )


def test_escalated_egress_denied_texts_name_no_host() -> None:
    event = Escalated(
        attempt=2, edge=FailureEdge.EGRESS_DENIED, attempt_budget=3, commits_kept=_KEPT
    )
    assert render_ado_html(event, _TAGS, _ITEM) == (
        "<p>fleet: escalated, egress denied — Attempt 2 was denied egress, a security "
        "signal, so it is not retried. Tagged <code>fleet:failed</code> for a human. Sandbox "
        f"torn down, workspace removed, commits kept in quarantine ref <code>{_REF}</code>. "
        "To triage, inspect or delete <code>refs/squadra/quarantine/42/*</code> in "
        "<code>FLEET_HOME</code>.</p>"
    )
    assert render_github_markdown(event, _TAGS, _ITEM) == (
        "**fleet: escalated, egress denied** — Attempt 2 was denied egress, a security "
        "signal, so it is not retried. Tagged `fleet:failed` for a human. Sandbox torn down, "
        f"workspace removed, commits kept in quarantine ref `{_REF}`. To triage, inspect or "
        "delete `refs/squadra/quarantine/42/*` in `FLEET_HOME`."
    )


def test_declined_claim_texts() -> None:
    event = AttemptBudgetExhausted(charged=3, attempt_budget=3)
    assert render_ado_html(event, _TAGS, _ITEM) == (
        "<p>fleet: claim declined, attempt budget exhausted — 3 of 3 Attempts charged, so "
        "no Attempt was started. Tagged <code>fleet:failed</code> for a human. Commits kept "
        "by earlier Attempts are under <code>refs/squadra/quarantine/42/*</code> in "
        "<code>FLEET_HOME</code>.</p>"
    )
    assert render_github_markdown(event, _TAGS, _ITEM) == (
        "**fleet: claim declined, attempt budget exhausted** — 3 of 3 Attempts charged, so "
        "no Attempt was started. Tagged `fleet:failed` for a human. Commits kept by earlier "
        "Attempts are under `refs/squadra/quarantine/42/*` in `FLEET_HOME`."
    )


@pytest.mark.parametrize("render", [render_ado_html, render_github_markdown])
def test_no_ending_text_says_retry_cap_or_next_attempt(render: object) -> None:
    events = (
        Reaped(2, FailureEdge.AGENT_CRASH, _NONE),
        Relinquished(2, "b", _NONE),
        Escalated(2, FailureEdge.AGENT_CRASH, 2, _NONE),
        AttemptBudgetExhausted(2, 2),
    )
    for event in events:
        text: str = render(event, _TAGS, _ITEM)  # type: ignore[operator]
        assert "retry cap" not in text
        assert "next attempt" not in text
        assert "status file" not in text
        assert "clean restart" not in text


# --- last_error ----------------------------------------------------------------


def test_last_error_lines() -> None:
    assert last_error_of(Reaped(1, FailureEdge.AGENT_CRASH, _NONE)) == (
        "reaped: Attempt 1 exited without completing; no commits kept: no bundle handed over"
    )
    assert last_error_of(Escalated(3, FailureEdge.AGENT_CRASH, 3, _KEPT)) == (
        "escalated (attempt budget exhausted): Attempt 3 exited without completing; "
        f"commits kept in quarantine ref {_REF}"
    )
    assert last_error_of(Relinquished(2, "b", _NONE)) == (
        "relinquished: Attempt 2 withdrawn in flight; no commits kept: no bundle handed over"
    )


# --- commits_kept and the pending exit as JSON ------------------------------------


@pytest.mark.parametrize("kept", [_KEPT, *(NoCommitsKept(c) for c in NoCommitsCause)])
def test_commits_kept_round_trips_and_keeps_the_cause_greppable(kept: CommitsKept) -> None:
    data: dict[str, object] = commits_kept_as_json(kept)
    assert commits_kept_from_json(json.loads(json.dumps(data))) == kept
    if isinstance(kept, NoCommitsKept):
        assert kept.cause.value in json.dumps(data)


_PENDING: PendingExit = PendingExit(
    ending=Ending.REAPED,
    attempt=2,
    edge=FailureEdge.AGENT_CRASH,
    attempt_budget=3,
    completed=(ExitStep.TEAR_DOWN, ExitStep.IMPORT_COMMITS),
    commits_kept=_KEPT,
)


def test_pending_exit_round_trips() -> None:
    assert pending_exit_from_json(json.loads(json.dumps(pending_exit_as_json(_PENDING)))) == (
        _PENDING
    )


def _mutated(**changes: object) -> dict[str, object]:
    data: dict[str, object] = pending_exit_as_json(_PENDING)
    data.update(changes)
    return data


@pytest.mark.parametrize(
    "data",
    [
        [],
        _mutated(extra=1),
        {k: v for k, v in pending_exit_as_json(_PENDING).items() if k != "edge"},
        _mutated(ending="finalized"),
        _mutated(ending="rehosted"),
        _mutated(ending="nonsense"),
        _mutated(attempt=0),
        _mutated(attempt=True),
        _mutated(attempt="2"),
        _mutated(attempt_budget=0),
        _mutated(edge=None),
        _mutated(ending="relinquished"),
        _mutated(edge="teardown-failed"),
        _mutated(completed=["import-commits"]),
        # Before the import step only a kept tip may be carried (Juval, Eric, N57):
        _mutated(completed=["tear-down"], commits_kept=commits_kept_as_json(_NONE)),
        _mutated(
            completed=["tear-down"],
            commits_kept={"kept": True, "attempt": 1, "ref": _REF, "sha": "c" * 40},
        ),
        _mutated(completed="tear-down"),
        _mutated(commits_kept={"kept": True, "attempt": 2, "ref": _REF, "sha": "short"}),
        _mutated(commits_kept={"kept": False, "cause": "made up by the agent"}),
    ],
)
def test_pending_exit_refuses_anything_it_cannot_account_for(data: object) -> None:
    with pytest.raises(PendingExitError):
        pending_exit_from_json(data)


@pytest.mark.parametrize("completed", [(), (ExitStep.TEAR_DOWN,)])
def test_a_tip_the_gather_kept_is_carried_before_the_import_step(
    completed: tuple[ExitStep, ...],
) -> None:
    carried: PendingExit = PendingExit(
        ending=Ending.REAPED,
        attempt=2,
        edge=FailureEdge.AGENT_CRASH,
        attempt_budget=3,
        completed=completed,
        commits_kept=_KEPT,
    )
    assert pending_exit_from_json(json.loads(json.dumps(pending_exit_as_json(carried)))) == (
        carried
    )
