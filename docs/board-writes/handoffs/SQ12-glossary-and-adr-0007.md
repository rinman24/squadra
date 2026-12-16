# Handoff: SQ12 · the glossary and ADR-0007 for parallel hosts (board-writes)

Rich starts a fresh `claude` session in `~/Code/squadra` and gives it this
file. The session writes N47's words into `GLOSSARY.md` and its ruling into
ADR-0007. Docs only: no code, no tests.

Gate: the PR that carries this handoff merged on squadra `main`, and no other
board-writes unit in flight (the dependabot PRs #13 and #14 don't count). Fetch,
then fast-forward the `feat/board-writes` worktree
(`.claude/worktrees/board-writes`) to `origin/main`. GitHub deletes the branch on
merge; the next push recreates it. If it can't fast-forward, stop and tell Rich.

Why now: SQ7g2b, next after this, writes these words into code and onto the board.

## Read first

- `CLAUDE.md`; `GLOSSARY.md`; `GLOSSARY-SETTLED.md`; `docs/adr/adr-0006-*.md` for
  the house ADR format.
- `docs/board-writes/LEDGER.md`: rows SQ12, SQ7g2b, SQ14 and SQ20; N47 in full;
  N49's rulings 3 and 4; N50's Juval, Eric and Rulings parts.
- In `~/Code/board-knowledge/sessions/`, only these parts:

| File | Part | For |
|---|---|---|
| `2026-10-29-eric-sq7g0-quarantine-ref-entries.md` | the Attempt and Relinquish entries | both entries' base text |
| `2026-12-07-eric-claim-lease-rehost-terms.md` | "Changes the ruling forces" and "Draft entries" | Holder, Claim, Fleet lease, Rehost, Relinquish's fixes |
| `2026-12-07-juval-escalated-charged-attempt-budget.md` | "Amended text" | the charge rule, for Attempt and the ADR |
| `2026-12-07-juval-parallel-hosts-claim-contract.md` | sections 2 to 4 | the ADR |
| `2026-12-11-eric-fleet-host-names.md` | "SQ12 glossary drafts" | Host, Fleet home, Fleet root |

Where a session and the ledger differ, the ledger wins: it has Rich's rulings and
Eric's five renames applied.

## What is ruled, and not reopened

N47 (i′), the closed ending set, the charge rule, the names, N49's layout and
N50's rulings. Rich's adoption of them is the explicit instruction
`GLOSSARY-SETTLED.md` asks for before a settled term changes.

## Entries

| Entry | Work |
|---|---|
| Host | new: the 12-11 text. The 12-07 draft is superseded (one fleet per host) |
| Fleet home | new: the 12-11 text |
| Fleet root | new: the 12-11 text, with Juval's note (item 6 below) |
| Holder, Claim, Fleet lease, Rehost | new: the 12-07 drafts, after items 1 to 4 |
| Attempt | one entry merged from three sources: the 10-29 text (confirmed, never entered), Juval's amended text, and "declined" |
| Relinquish | one entry merged from the 10-29 text, N47's three fixes and "sandbox torn down" (N50) |
| Fleet | strike the last sentence only. Never write "one host at a time" here |

"Claim budget" (the runner cap less what's in flight) and "attempt budget" are
always written in full.

## Settle these before writing

Found while writing this handoff. In each, an adopted draft disagrees with another
ruling, or is out of date. The suggested wording is a starting point, not a ruling.

**For Rich to rule** (Juval's lane; Rich may want `/ask-juval` on 1 to 3):

1. **A rehost revokes the host's credential, but a host can run several fleets on
   that one credential.** N47 revokes host A's live key as part of a rehost. N49
   makes the credential per host. Rehosting one of A's two fleets would then stop
   the other. Either the revocation happens only when A's last fleet leaves, or the
   key is per holder.
2. **How often the fleet lease is renewed.** Eric's draft says "every tick". N47's
   must-not list includes "per-tick renewal", in an item that is otherwise about
   (ii). Suggested: the entry says only that the holder renews it, and SQ14 sets
   how often.
3. **Who holds an Attempt once its PR is open.** Rich ruled (N50) "held by the fleet
   with no host". But Holder is (fleet name, host id), and N47's Relinquish fix says
   "a claim whose holder is this fleet on this host", which would leave an item
   withdrawn at the PR stage to nobody. Holder and Relinquish both need to allow
   for it.

**Wording, for Eric's review:**

4. **Claim.** "Each claim starts one Attempt" is false for a rolled-back claim, which
   the next sentence admits, and the draft predates "declined". Don't promise that
   a number is claimed only once: the Quarantine ref entry says it can be again.
5. **Attempt's exit sentence.** "Its commits are imported into its quarantine ref"
   isn't true when no bundle was handed over or the import failed.
6. **Fleet root.** "Exit markers" is now "pending exits" (N50). "Claim record" gets no
   entry of its own before SQ10 (N45), so use it as plain words. "Never inside the
   fleet home" needs the note: until SQ7i, the default without an explicit
   `FLEET_ROOT` is inside it.
7. **`max_attempts`.** It names a count of Attempts, but the budget counts charged
   ones. Does the config field keep its name? It is set only by
   `FLEET_MAX_ATTEMPTS`, never in `squadra.toml`. Decide here; a rename is code, so
   it goes on SQ14's row.

**Words ahead of the code.** Host ids, holders, the fleet lease, rehost and
`end_claim` don't exist until SQ14, and the endings change in SQ7g2b. The ADR's
Status says so: accepted, implemented by SQ7g2b and SQ14. An entry that would
mislead a reader of today's code says so in one clause.

## Steps

1. Ask Rich items 1 to 3, one at a time. If Rich wants Juval, print a prompt to
   paste: the two texts that disagree, quoted, and no opinion of yours. Only Rich
   can invoke `/ask-juval` and `/ask-eric`.
2. Use the `domain-modeling` skill for the entries and their `GLOSSARY-SETTLED.md`
   rows. Never delete a settled row; supersede it.
3. Draft ADR-0007, `docs/adr/adr-0007-parallel-hosts.md`.
4. Print an `/ask-eric` prompt with the drafted entries in full, items 4 to 7 as
   questions, and the paths above. Rich rules on the answer. Apply it, and fill in
   Choice in the session file.
5. Finish (below).

## ADR-0007

From N47, with Rich's rulings on items 1 to 3. It holds:

- **Decision:** a fleet runs on one host at a time, through a fleet lease on the
  board; a rehost transfers it. The claim is one board verb, with its contract. The
  holder, and the board as the only shared state. fleet_root is "host-local, never
  shared, never copied by a rehost", never "cache".
- **The closed ending set** (Finalized, Reaped, Escalated, Relinquished, Rehosted),
  the records that are not endings (Claimed, RolledBack, AttemptBudgetExhausted),
  and the charge rule in Juval's words.
- **The must-do and must-not lists.** Link them to SQ14.
- **Deferred:** (ii) with its triggers, and what is not a trigger; (iii)
  indefinitely, with N34 standing.
- **Alternatives:** Juval's priced table, options (i), (ii) and (iii).
- **Open:** whether GitHub offers a conditional write (SQ14, before the lease
  record's format is frozen).

It leaves out the host's directory layout (an ADR-0002 §11 addendum, SQ18) and the
review-response path (SQ20).

## Done when

- Every entry in the table is in `GLOSSARY.md`, and each new or changed term has its
  settled row.
- No entry contradicts another. Read the whole file once for this: Quarantine ref
  and Workspace mention Attempts, claims and the fleet home.
- `grep -n "archives the worktree\|is a fleet host\|bounded by the attempt budget" GLOSSARY.md`
  prints nothing.
- ADR-0004 decision 1 still says "archive the worktree" and "retry cap", and the
  Relinquish entry links there. Add a dated amendment; don't rewrite the decision.
- `uv run pytest` still passes, though nothing should have touched it.

Then: a ledger note (the next free N), row SQ12 done, any rows the rulings change
(SQ14 for 1 to 3 and 7), and a session-log row. Commit (`docs:`), push, open a PR.
Don't merge.

**Next is SQ7g2b.** Its design is in `handoffs/SQ7g-workspace-import.md` ("SQ7g2b ·
the resumable exit and the endings"), last refreshed 2026-12-14. SQ21 and SQ22 have
changed the import since, so check it for drift first, and say so to Rich.

## Not in scope

- Any code, including renames and the code's own "retry cap" and "retry budget"
  texts (SQ7g2b, SQ14).
- README's "claim budget" for `FLEET_MAX_RUNNERS` and its "fleet host" (N49's doc
  fixes, rows SQ17 and SQ18; N47's must-do 7, SQ14).
- The conditional-write question (SQ14).
