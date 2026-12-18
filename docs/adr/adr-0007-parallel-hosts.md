# ADR-0007 — Parallel hosts: one host at a time, through a fleet lease on the board

- Status: **Accepted** — 2026-12-16 (Rich). Partly built: board-writes SQ7g2b
  built the ending records (each names Attempt n, Escalated's cause, the declined
  claim's `AttemptBudgetExhausted`, `_end_claim`); SQ14 builds the rest (host ids,
  holders, the fleet lease, rehost, the claim contract and the charged count).
- Date: 2026-12-16
- Context origin: Rich's ruling (i′) of 2026-12-07 (ledger N47, claude-skills
  T2-D14), refined by N49 and N50 and by the sessions of 2026-12-16. Sources, in
  board-knowledge `sessions/`:
  `2026-12-07-juval-parallel-hosts-claim-contract.md`,
  `2026-12-07-eric-claim-lease-rehost-terms.md`,
  `2026-12-07-juval-escalated-charged-attempt-budget.md`,
  `2026-12-16-juval-parallel-hosts-text-conflicts.md`,
  `2026-12-16-eric-parallel-hosts-glossary-review.md`,
  `2026-12-16-juval-tick-takes-surrendered-lease.md`,
  `2026-12-16-eric-fleet-lease-verb-names.md`,
  `2026-12-16-juval-expired-holder-claim-unheld.md` and
  `2026-12-16-eric-sq12-glossary-drafts.md`.
- Terms: `GLOSSARY.md` defines Host, Fleet home, Fleet root, Holder, Claim, Fleet
  lease, Rehost, Attempt and Relinquish. A *trust domain* is the owner of a repository and its board.

## Context

A fleet will run on more than one host over its life: a laptop first, then a VM.
Nothing today stops two hosts from running the same fleet at once, and nothing
moves a fleet between them safely:

- A claim is three separate writes by the supervisor, with no check that another
  host made the same claim.
- An Engine infers ownership from the fleet's tag and an ACTIVE state. A second
  host would relinquish or finalize Increments that the first host is running.
- The attempt number comes from a status file on one host. A second host starts
  again at 1, and its branch names collide with the first host's.

## Decision

### 1. One host at a time

A fleet runs on exactly one host at a time. The fleet lease, a record on the
board, names that host. Only a rehost transfers it.

The board is the only shared state. Whatever another host needs in order to act
correctly is on the board. The fleet root is host-local, never shared, and never
copied by a rehost.

### 2. The fleet lease

A tick renews the fleet lease before it writes anything else to the board. It
renews only a lease that names its own holder, expired or not. If the lease names
another holder, or none, the tick writes nothing to the board and says why. A tick
never takes a lease.

A person takes the lease, by a command run on the host that will run the fleet:
once when the fleet is first installed, and again on the new host at each rehost.
The command takes a lease that names no holder, whether it was surrendered or never
taken. It refuses a lease that names another holder, unless the person forces the
rehost by naming that holder and the lease is still expired when the command writes.
The name comes from the person: the command never fills it in from the lease.
Starting or installing a ticker never takes the lease.

The expiry is longer than the longest tick plus several missed renewals. It is the
same on every host, so it is a constant or a `squadra.toml` value, never a host's
environment variable. SQ14 sets the renewal interval and the expiry.

### 3. Rehost

In a normal rehost the old host finishes its pending exits, ends every other
Attempt held on it as Rehosted and requeues its Increment, then surrenders the
lease. The new host takes the lease and claims afresh.

In a forced rehost the old host is asleep or gone. A person runs it on the new host,
and it is refused until the lease has expired. It takes the lease first, then ends
the old host's claims as Rehosted. Nothing on the old host is imported or removed.

Neither form ends a PR-stage Attempt, whose claim names no host. In a normal rehost
the old host removes that Attempt's sandbox and workspace before it surrenders the
lease.

A rehost leaves the old host's credential alone. The credential is per host: every
fleet on the host uses it, and so does `squadra board`. There is at most one live
key per host id. Revoking that key removes the host from its trust domain. The
trust domain's owner does this outside squadra, when the host is lost, compromised
or no longer used for that trust domain, and it stops every fleet on the host. This
replaces N47's "revokes A's live key in one operation".

### 4. The claim contract

The claim of an Increment is one verb on the board's ResourceAccess, not three
writes composed by the supervisor.

```
claim(increment, holder) -> Claimed | HeldBy(other_holder, renewed_at) | Unheld
                            | ClaimedBy(other_holder) | AttemptBudgetExhausted
end_claim(increment, holder, ending)
holder_of(increment) -> Holder | None

take_fleet_lease(holder, expired_holder=None) -> Taken | HeldBy(other_holder, renewed_at)
renew_fleet_lease(holder) -> Renewed | HeldBy(other_holder, renewed_at) | Unheld
surrender_fleet_lease(holder) -> Surrendered | HeldBy(other_holder, renewed_at) | Unheld
```

- Only the person-run command calls `take_fleet_lease`. Only the tick calls
  `renew_fleet_lease`. These two replace N47's `hold_fleet`, which covered both.
- A holder is (fleet name, host id). `holder_of` returns None when there is no
  claim. A holder with no host means the Attempt's PR has opened. `claim` and the
  three fleet lease verbs always name a holder with a host.
- `claim` and `end_claim` check the holder on the board when they write. They never
  rely on a check made earlier in the tick. If the lease names another holder, or
  none, `claim` makes no claim, and the tick writes nothing more to the board.
- `HeldBy` means only that the fleet lease names another holder, and `Unheld` that it
  names none. `ClaimedBy` means another holder's claim is on this Increment: the tick
  skips it and goes on. An old host that wakes during a forced rehost can cause that.
- `claim` checks the lease before the attempt budget, because `AttemptBudgetExhausted`
  writes a record to the board. It checks that the lease names its holder, not whether
  the lease has expired.
- `take_fleet_lease` returns `Taken` when the lease names no holder, already names this
  holder, or names `expired_holder` and is still expired. Otherwise it returns `HeldBy`.
  Taking it again keeps `taken_at` and updates `renewed_at`, so a forced rehost that
  stopped partway can be run again.
- `surrender_fleet_lease` clears only a lease that names its own holder.
- `claim` returns the `Claimed` record it wrote, which names the holder and the
  attempt number. Both the number and the charged count are derived from the board.
- The lease record holds its scope (only `fleet` for now), its holder, `taken_at`
  and `renewed_at`.
- The host id is configured once per host, never in `squadra.toml`, and stamped into
  the fleet root as a check.

An Engine acts only on Increments whose claim is held by this fleet on this host, or
by this fleet with no host while the fleet lease names this host. An Increment whose
claim names another host is left alone.

### 5. The PR stage

A claim loses its host when the board records that the Attempt's PR has opened. The
fleet writes that record only after the PR exists, and the record carries the PR's
URL. The `awaiting-pr-approval` tag is not that record: today it is set with no PR
open. Until the push is wired (G2), no Attempt reaches the PR stage.

A PR-stage Attempt ends only Finalized or Relinquished, until SQ20 rules otherwise.

### 6. Endings

An Attempt ends in exactly one of five ways. The set is closed.

| Ending | Increment requeued | Charged to the attempt budget |
|---|---|---|
| Finalized | no: delivered | no |
| Reaped | yes | yes |
| Escalated | no: left for a human | yes |
| Relinquished | no: withdrawn | no |
| Rehosted | yes | no |

Every ending names the Attempt that ended, n, never n + 1. Escalated also carries its
cause: exhausted or egress-denied.

Three board records are not endings: `Claimed`, `RolledBack` and
`AttemptBudgetExhausted`. A rolled-back claim is undone, starts no Attempt, and its
number can be claimed again.

### 7. The attempt budget

An Attempt is charged to the attempt budget if and only if it ended in failure
(Reaped or Escalated). The charged count is derived from the board's ending records,
each of which names the Attempt it ended: it is the number of distinct Attempts that
ended Reaped or Escalated. The budget is compared with the charged count, never with
the attempt number, because a rehost advances the number without a charge. A claim
declined because the budget is exhausted is not an Attempt and writes no ending.

### 8. The runner cap

`FLEET_MAX_RUNNERS` is the runner cap: how many Attempts this fleet may hold on this
host at once. A PR-stage Attempt is held on no host, so it does not count.

Today it does count, so enough open PRs stop all claiming. That was an accidental
limit on unreviewed PRs. In the same change that stops counting them, SQ14 adds an
explicit one, the PR-stage cap: how many PR-stage Attempts the fleet may hold at once,
including one whose PR was closed unmerged. Rich ruled this on 2026-12-17, because it
broadens what the fleet claims.

The claim budget, how many Increments a tick may still claim, is the runner cap less the
Attempts this fleet holds on this host, or zero while the fleet is at its PR-stage cap.

## What SQ14 must do

1. Make the claim one adapter verb. The supervisor stops calling `set_state`,
   `add_tag` or `add_comment` to claim, and launches nothing unless it
   gets `Claimed`. On `HeldBy` or `Unheld` it undoes the host-side setup and tries no
   further Increment; today a refused claim lets the tick go on. `claim` checks the
   lease again after writing. If it has lost the lease, it withdraws only its own claim
   and never overwrites what another holder has written since.
2. Name the holder in every `Claimed` record.
3. Derive the attempt number, the charged count and the branch from the board. The
   branch is used only to find the PR, never to build a path to delete.
4. Apply the Engine rule of decision 4 to the relinquish, finalize and reap
   branches, the provisioning classification and the runner cap.
5. Build the fleet lease as the lease record above, not as a one-off label or Status.
6. Have a rehost hand over Increments through `end_claim` and `claim`, never through
   direct writes. A normal rehost holds the old host's `supervisor.lock` from before
   it ends the claims until after it surrenders. A forced rehost that stopped partway
   can be run again to finish.
7. Define `FLEET_MAX_RUNNERS` in the README as in decision 8, and add the PR-stage
   cap with it.
8. Rename `max_attempts` to `attempt_budget` and `FLEET_MAX_ATTEMPTS` to
   `FLEET_ATTEMPT_BUDGET`, in the change that compares the budget with the charged count.
   Refuse the old variable if it is set, naming the new one: ignoring it would silently
   restore the default.

A property test guards decision 7: for every history with no Rehosted ending, the
charged count equals today's `status.attempt` at every claim and every failure
decision.

## What must not be done now

- Put the host into the fleet name, tag prefix, compose project or branch template.
- Write "one host at a time" into the glossary's Fleet entry. It is this ADR's rule,
  not part of what a fleet is.
- Infer ownership from "has the fleet's tag and is ACTIVE".
- Make a rehost depend on copying the fleet root.
- Build item leases, renewal of item leases, expiry-based takeover, a registry of
  hosts, or cross-host reaping.
- Pick the arbitration mechanism in the Manager. It belongs to each board adapter.

## Alternatives considered

Juval's prices, 2026-12-07, in his units:

| Option | Now | Later, to reach (ii) | Contracts reopened |
|---|---|---|---|
| (i) One host at a time, as first drafted: a one-off lock field | 1.5–2 | 5–6 | 0 now, about 3 later |
| **(i′) One host at a time, with the contract ready (chosen)** | 3–3.5 | 2–3 | none |
| (ii) One fleet on several hosts, a lease per item | 6–8 | — | none; a new lease protocol |
| (iii) Several fleets on one repository | 8–10, plus claude-skills | — | 3, and ledger N34 |

(i′) costs about 1.5 units more than (i) now and saves about 3 later. Nearly all of the
extra is work a correct rehost needs anyway.

**(ii) is deferred.** It can be built behind `claim` with no contract reopened. Either
of these triggers it:

- The oldest queued Increment waits for a sustained period while the host is at its
  runner cap and saturated, a larger host has been priced and ruled out, and the wait
  is not explained by PRs waiting for approval or by the GitHub API budget.
- Increments need, at the same time, capabilities that no single host provides.

These are not triggers: needing the machine for other work (that is a rehost), and a
host that died (that is a forced rehost).

**(iii) is deferred indefinitely.** N34 stands: one fleet per repository. Reconsider it
only for a named case that needs two configurations on one repository at the same time
and that (ii) with routing can't serve.

## Consequences

- A new fleet needs one manual command, to take its lease. Until someone runs it, the
  fleet writes nothing to the board and says why.
- A host that was off for a week renews its own lease on its next tick, unless someone
  forced a rehost in the meantime.
- A forced rehost waits for the lease to expire, and the old host's unimported commits
  stay there.
- A rehost leaves quarantine refs in the old host's fleet home. Finalize on the new
  host can't delete them.

## Open, for SQ14

Before the lease record's format is frozen:

- Can an App installation token make a conditional write on GitHub (a Projects v2
  field, a label or an issue comment) that fails when the current value isn't the
  expected one? If so, each lease verb is one conditional write. If not, the earliest
  record in the server's order wins, after a settling read-back. A renewal racing a
  forced take needs the same answer.

Also:

- `end_claim` checks the lease too, so it needs `HeldBy` and `Unheld`. In a forced
  rehost the caller is the new host while the claim names the old one: which of them
  its `holder` means is not settled.
- Expiry compares two clocks if one host stamps `renewed_at` and another reads it. Use
  the board's time if it offers one; otherwise the expiry needs a margin for skew.
- What `claim` returns when this holder's own claim, or the fleet's claim with no host,
  is already on the Increment. `ClaimedBy` covers only another holder's.
- Where the PR-stage cap is set. It is per fleet, so Eric puts it in `squadra.toml`: an
  environment variable could change at a rehost. Juval is to confirm.
- What a rehost does with a needs-decision park. It has no PR, so its host still holds
  it, and requeuing it would lose the question put to the human.
