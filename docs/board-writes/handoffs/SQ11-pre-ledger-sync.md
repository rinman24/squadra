# Handoff: before SQ11 · bring squadra's and claude-skills' ledgers into sync (board-writes)

Rich starts a fresh `claude` session in `~/Code/squadra` and gives it this file.
The session audits both repositories' ledgers against each other and against
the code, reports every mismatch to Rich, and fixes only what he approves. It
runs before SQ11 (`handoffs/SQ11-fleet-host-layout.md`), so SQ11 starts from
ledgers that agree.

Gate: the PR that added this file merged on squadra `main`, and no other
board-writes unit in flight. Fetch both repositories first. In squadra,
fast-forward the main checkout and the `feat/board-writes` worktree
(`.claude/worktrees/board-writes`) to `origin/main`. In claude-skills
(`~/Code/claude-skills`), local `main` was 5 commits behind `origin/main` when
this was written: fast-forward it if it's clean, and read `origin/main` either
way. If anything can't fast-forward, stop and tell Rich. List both repositories'
open PRs; an open PR that touches a ledger is part of the audit.

## Why

The two ledgers are written from both sides. claude-skills sessions have
recorded rulings in squadra's ledger (N39, N46 and N47 came from claude-skills
sessions, N47 via squadra PR #84), and squadra's rows gate work in claude-skills
(DB4, DB5, DB11, and T2's SQ12–SQ15). Several weeks of work have merged on both
sides since they were last checked together. This session makes sure that what
each ledger expects of the other is still true.

## What to read

squadra (at `origin/main`):

1. `CLAUDE.md`; `docs/board-writes/LEDGER.md` in full (rows, notes N1–N47,
   session log); `docs/board-writes/verb-contract.md` (the `squadra board`
   surface claude-skills calls); `GLOSSARY.md` and `GLOSSARY-SETTLED.md`.
2. The code the contract describes: `src/squadra/cli.py` (the `board`
   subcommands, their flags, exit codes and JSON output),
   `src/squadra/increments.py`, `src/squadra/domain.py`.

claude-skills (`~/Code/claude-skills`, at `origin/main`):

3. The three ledgers that reference squadra, found by grep when this was
   written (verify the count; the fourth, `docs/handoff-skill/LEDGER.md`,
   had no squadra mention):
   - `docs/design-to-board/LEDGER.md`: about 170 squadra mentions; it cites
     squadra rows only up to SQ8b. Its DB-D<n> decisions are the source
     squadra's ledger cites ("cite them by ID, don't copy them").
   - `docs/t2-decomposition/LEDGER.md`: cites SQ12–SQ15 and the T2-D
     decisions (T2-D9, T2-D13) behind N46 and N47.
   - `docs/wayfinder-port/LEDGER.md`: cites SQ1, SQ2 and SQ5g.
4. `GLOSSARY-MAP.md` and `GLOSSARY-SETTLED.md` at claude-skills' root.
5. Every skill or script in `plugins/` that calls `squadra` (grep for
   `squadra board`, `squadra increment`, `squadra init`).

board-knowledge (`~/Code/board-knowledge`), only where a ledger entry names a
session file as its source and the entry's wording is in doubt.

This is a wide read. Fan it out: one `Explore` or `general-purpose` subagent
per claude-skills ledger, one for squadra's ledger and verb contract, and one
for the `plugins/` call sites. Each returns findings with file and line, not
file dumps. Check every finding yourself before reporting it.

## The checks

For each, record agree, mismatch (with both sides quoted) or missing.

1. **Cross-reference inventory.** Every ID one ledger cites from the other:
   claude-skills' SQ<n>, N<n> and squadra PR numbers; squadra's DB<n>, DB-D<n>,
   T2-D<n> and T2-<session> names. Each must exist on the other side and mean
   what the citing side says it means.
2. **Status and gates.** For each squadra row claude-skills waits on (and each
   claude-skills item squadra waits on), the two ledgers agree on its status
   (todo, done, merged, PR number) and on its gate. In particular:
   - design-to-board's view of squadra stops at SQ8b; what it records for the
     rows after that (SQ9, SQ5f–SQ5g2, SQ7–SQ7g2, SQ10–SQ15) and whether it
     needs to know them;
   - t2-decomposition's SQ12–SQ15 against squadra's rows SQ12–SQ15 (scope,
     order, "before the first run on any machine logged in to `gh` as
     `rinman24`" for SQ13 (a) and (b));
   - wayfinder-port's SQ1, SQ2 and SQ5g against what those rows delivered.
3. **Rulings recorded on both sides.** Every ruling one ledger says the other
   adopted (DB-D1 to DB-D21 cited in squadra; T2-D9 to N46; T2-D13 and
   T2-auth-record to N47) reads the same on both sides: same decision, same
   names, same date, same source session. A ruling recorded on one side only,
   or reworded so it says something different, is a mismatch.
4. **The contract against the code.** `verb-contract.md`'s verbs, flags, exit
   codes (0, 2, 3, 1) and output shapes match `cli.py` today, and every call
   site in claude-skills' `plugins/` matches both. A flag or exit code
   claude-skills relies on that squadra no longer has (or never had) is the most
   severe kind of finding here.
5. **Vocabulary.** Terms both repositories use (Increment, Origin, partial
   item, Withdrawn, Vertical, Foundation, Fleet, and N47's drafted Host,
   Holder, Claim, Fleet lease, Rehost, attempt budget) mean the same in
   squadra's `GLOSSARY.md`, claude-skills' `GLOSSARY-MAP.md` and
   `GLOSSARY-SETTLED.md`, and both ledgers. Note where one side has settled a
   term the other still drafts (N47's terms enter squadra's glossary at SQ12).
6. **Numbering and authorship.** Note IDs are unique and in order in squadra's
   ledger (N46 and N47 were written from claude-skills sessions). The next
   free N is the one this session or SQ11 uses. Every session-log row names
   the session that wrote it.
7. **Open asks in both directions.** Everything one ledger says it is waiting
   for from the other (a row, a ruling, a verb, a release) is either delivered,
   still tracked as a row on the other side, or lost. A lost ask is a finding.

## After the audit

1. **Report to Rich**, most severe first: contract mismatches (check 4), then
   lost asks and status disagreements (7, 2), then rulings (3), then
   vocabulary and numbering (5, 6). Each finding names both sides with file
   and line, and proposes which side changes. Say plainly if a check found
   nothing.
2. **Fix nothing without his go-ahead.** For each approved fix:
   - squadra's side: commit on `feat/board-writes`, type-prefixed subjects,
     no Claude trailers, one PR;
   - claude-skills' side: a branch and PR in claude-skills under that repo's
     own conventions (read its README first). Don't push to its `main`.
   A mismatch that needs a decision, not a correction, goes to Rich as a
   question. Offer `/ask-juval` (structure) or `/ask-eric` (names) if it's
   theirs to weigh.
3. **Record in squadra's ledger.** A session-log row "Ledger sync
   (claude-skills)" with the outcome, after the last row. If a fix records a
   decision, add the next free note (N48 when this was written) and say in
   the row which N it took, because SQ11's handoff takes the next one after.
   If claude-skills gets a PR, name it in the row.
4. **Point SQ11 at the right note.** If this session took N48, update
   `handoffs/SQ11-fleet-host-layout.md` and row SQ11 so SQ11 records its
   rulings as N49, in the same PR.

Out of scope: building code (a contract mismatch that needs code becomes a
row, not a fix here), SQ11's layout question, starting the VM, and any merge.
