# Handoff: SQ13 · the credential gate (board-writes)

Rich starts a fresh `claude` session in `~/Code/squadra`, gives it this file and
says which unit to build: **SQ13a** or **SQ13b**. One unit per session, SQ13a
first. Together they are the gate before squadra's first run on any machine
logged in to `gh` as `rinman24`.

Gate for SQ13a: the PR carrying this handoff merged on squadra `main`, and no
other board-writes unit in flight (the dependabot PRs #13 and #14 don't count).
Decision 1 below must be ruled before its allowlist is built.
Gate for SQ13b: SQ13a merged, and decisions 2 to 4 ruled. Fetch, then
fast-forward the `feat/board-writes` worktree (`.claude/worktrees/board-writes`)
to `origin/main`. GitHub deletes the branch on merge; if it's gone, recreate it
from `origin/main` under the same name. If it can't fast-forward, stop and tell
Rich.

Line numbers are from `main` at `5901024` (2026-12-22).

## Why

"No agent process holds a credential that can reach `quiet-development`, other
than the App's installation token" (claude-skills T2-D15 (2), T2-D35). Today
squadra breaks this in two places:

- `gh` and git fall back to `gh`'s stored login, which on Rich's Mac is
  `rinman24`. A check in `squadra start` can't fix that; the transport can.
- `docker compose up` inherits squadra's whole environment, and the compose file
  it interpolates comes from a branch that agents write to through PRs.

## Read first

- `CLAUDE.md` (hard invariant: no silent broadening).
- `docs/board-writes/LEDGER.md`: row SQ13; N48; N49's layout; N37, N38 and N40.
- board-knowledge `sessions/2026-12-11-juval-sq13-credential-gate-scope.md`, in
  full. Rich adopted it as written. It may be uncommitted; read the working tree.
- SQ13a: `sandbox.py`, `config.py` (`_resolve_github`), `tests/test_sandbox.py`.
- SQ13b: `remote_auth.py`, `repo.py`, `github_board.py` (its docstring, `_run_gh`,
  `validate_config`), `cli.py`, the git runners in the table below,
  `tests/test_remote_auth.py`, `tests/test_supervisor_remote_preflight.py`.

## The split

SQ13's row holds five parts for before the first run and two for after. That is
more than one session, so it is split (Rich, 2026-12-28):

| Unit | Parts of the row | Size (estimate) |
|---|---|---|
| **SQ13a** | (b) docker's environment as an allowlist; (e) the owner check | ~0.5 d |
| **SQ13b** | (c1) the credential Utility and its host config; (a) no fallback, at the transport; (f) the loader refuses a credential key; the stale texts; (d) the README line | ~1.5–2 d |
| **SQ13c** | (c2) the App-minted Utility, after the first run and perhaps never (see "(c2)" below) | not priced |

Juval calls (a) and (b) one gate, and they stay one: the first run waits for both
units. (b) goes first because (a) is what would make its leak worse. (d) may
follow the first run, but it is one line, so it rides with SQ13b.

## Decisions for Rich

Ask one at a time. 1 to 3 are Juval's lane, so Rich may want `/ask-juval`; only
Rich can invoke it. Decision 1 is needed for SQ13a, the rest for SQ13b.

1. **Does docker's allowlist include `ANTHROPIC_API_KEY`?** The row says "what
   `docker` needs, plus `FLEET_WORKSPACE`". Read literally, the agent gets no API
   key: the consumer's compose file takes it from `up`'s environment
   (`secrets.py`, `supervisor_environ`; SMOKE.md section 3). *Recommended: yes, on
   `up` only.* It is the one secret ADR-0002 §11 lets the agent have, and this
   makes §11's projection real in code, which N38 says it isn't.
2. **What is the credential source?** The row says only "configured on the host".
   *Recommended: a command,* named in `~/.config/squadra/config.toml`, that prints
   one JSON object, `{"token": "…", "expires_at": "…" or null}`. The file never
   holds a token. One shape serves the Mac (mint from the keychain's App key), the
   fleet-host (Key Vault, SQ7c) and an adopter's PAT. An environment variable
   would be weaker: the tmux ticker keeps the environment its server started with,
   so a token there goes stale.
3. **What about an SSH remote to github.com?** It authenticates with the host's
   ssh key, which on Rich's Mac is `rinman24`'s, and no token replaces it. The
   row and Juval's session don't mention it. N29 found `~/Code/squadra-sandbox`
   with an SSH `origin` (2026-10-27; not rechecked). *Recommended: refuse
   github.com over SSH, naming the HTTPS form to use.* ADO over SSH stays. This
   narrows N37's ruling, so it needs a README upgrade line, and Rich changes the
   sandbox clone's `origin`. The tests' stub origin is SSH too
   (`tests/helpers/github_stub.py`, `ORIGIN_URL`).
4. **Which git calls carry the token?** Juval's row 2 says every one.
   *Recommended: only those that talk to the remote* (`clone`, `fetch`,
   `ls-remote`, later `push`). Local calls run in `FLEET_HOME` and in workspaces
   and have no use for it. Every call still gets an explicit environment.

## SQ13a · docker's environment and the owner check

### Build

1. **The allowlist** (`sandbox.py:147-166`, `_run_docker`). Replace the copy of
   `os.environ` less `COMPOSE_FILE` with an explicit list. Every other variable is
   dropped, `COMPOSE_*` included, so `_COMPOSE_FILE_ENV` goes.
   - Candidates: `PATH`, `HOME` (docker's config, contexts and CLI plugins live
     under it), `DOCKER_HOST`, `DOCKER_CONTEXT`, `DOCKER_CONFIG`,
     `DOCKER_CERT_PATH`, `DOCKER_TLS`, `DOCKER_TLS_VERIFY`, `DOCKER_API_VERSION`,
     `DOCKER_DEFAULT_PLATFORM`, and `HTTP_PROXY`, `HTTPS_PROXY`, `NO_PROXY`. They
     come from the docker CLI's reference, not from a run. Leave out
     `DOCKER_CUSTOM_HEADERS`: it can carry a credential.
   - The row wants the list established by running docker. There is none on
     Rich's Mac (row SQ10), so that check joins SQ10's VM start. A missing
     variable fails safe: `up` fails and the claim is rolled back.
   - `ANTHROPIC_API_KEY` (decision 1) goes on `launch`'s call only, beside
     `FLEET_WORKSPACE`.
   - Read the consumers' compose files (`~/Code/gswa-backend/.squadra/`, and the
     sandbox's if it has one by now) for other `${VAR}`s. List them for Rich.
     Don't add them to the allowlist.
2. **The testable seam.** `DockerRun` receives only `extra_env` today, so the
   tests' `_CannedDocker` never sees what docker inherits. Build the full environment
   above the seam and pass it, so row 3 asserts on what docker gets.
3. **(e)** in `_resolve_github` (`config.py:517`; the fields are at
   `config.py:148-149`): refuse when `repository`'s owner and `project_owner`
   differ, compared case-folded. The `ConfigError` names both owners and says a
   fleet serves one trust domain (always that term in full). Make the comparison
   a function SQ19 can call.

### Done when

Rows 3 and 5 of the acceptance table pass, and also: `ANTHROPIC_API_KEY` is in
`up`'s environment and in no other docker call's. Update ADR-0002 §11 and close
N38 in the ledger note.

## SQ13b · the Utility and the transport

### Settle first, on Rich's Mac

**An empty `gh` config directory does not hide a keychain login.** The row
offers it as an example of making the stored login unreachable. In gh 2.101.0
(`internal/config/config.go`, `ActiveToken`), with no token in the environment and
no user in the config, gh still asks the keychain for the host's entry. That is
from reading the source; confirm it (a read-only call, never print a token):

```bash
d=$(mktemp -d)
env -i PATH="$PATH" HOME="$HOME" GH_CONFIG_DIR="$d" gh api user --jq .login
env -i PATH="$PATH" HOME="$d"    GH_CONFIG_DIR="$d" gh api user --jq .login
```

If the first prints `rinman24`, the config directory alone isn't enough. If the
second prints nothing, give `gh` an empty `HOME` too. Whatever the result, the
control that must hold is this: **squadra never starts `gh` without a non-empty
token in that call's environment.** gh reads `GH_TOKEN` before any stored login.

### Build

Names are placeholders. Before writing them, print an `/ask-eric` prompt for Rich
covering the Utility, its result, the host config's table and key, the
no-credential error, and `CredentialKind.GITHUB_GH`'s new name and value.

1. **The Utility** (c1). `token(repository) -> (token, expires_at)`;
   `expires_at` is `None` for a token with no expiry. It runs decision 2's
   command without a shell and with a timeout. It keeps the result in memory
   until shortly before `expires_at`, then runs the command again. Failure,
   timeout, malformed output, an empty or already expired token are all "no
   credential", with a named error that never includes the command's output. The
   token never enters `os.environ`, argv, a log line or a file.
2. **Host config.** `~/.config/squadra/config.toml` for the user squadra runs as
   (N49; SQ14 later adds `[host] id` to the same file, so ignore tables you
   don't know). Nothing reads this file today.
3. **`gh`** (`github_board.py:170`, `_run_gh`). An explicit environment: `PATH`,
   `HOME` as settled above, `GH_TOKEN` from the Utility, an empty
   `GH_CONFIG_DIR`, `GH_PROMPT_DISABLED`, and the proxy and CA variables.
   `GH_HOST` is dropped, so the adapter reaches github.com only; the comment at
   `github_board.py:152-153` says otherwise, so fix it.
4. **git.** `GITHUB_GH_HELPER` (`remote_auth.py:92-98`) becomes an environment
   variable helper like `ADO_PAT_HELPER` (`remote_auth.py:84-90`), with
   `username=x-access-token`. No argv contains `gh auth git-credential`. The git
   runners take only an argv today, so the seam (`GitRun`) has to carry the
   per-call environment. This touches many test fakes and is most of the work:

   | Runner | Talks to the remote? |
   |---|---|
   | `repo.py:81` `_run_git` | clone, fetch |
   | `repo.py:86` `_run_git_probe` | `ls-remote` |
   | `workspace.py:174` `run_git` | the claim's fetch |
   | `workspace.py:179` `run_git_fed` | no |
   | `cleanup.py:89` `_run_quiet` | no |
   | `supervisor.py:332` `_run_git_quietly` | no |

   - Keep `HOME`: the host's git config is policy squadra complies with (N55).
     Checked with git 2.43 on Linux: `-c credential.helper=` also resets a helper
     that `gh auth setup-git` writes under `credential.https://github.com`.
   - An `insteadOf` rule can turn the HTTPS `origin` into SSH. `git remote
     get-url` reports the rewritten URL (checked the same way), so decision 3's
     refusal catches it for `origin`. Test it.
   - `SSH_AUTH_SOCK` goes only to a call whose credential is SSH.
     `AZURE_DEVOPS_EXT_PAT` goes only to a call whose credential is the ADO PAT,
     still read from squadra's environment.
5. **Every entry point.** The check sits in the transport, so `tick`,
   `fleet-tick`, `init --check` and every `board` verb get it. Each must turn the
   named error into its own exit: `board` 2 as for `ConfigError`, one stderr line
   (`verb-contract.md`); the tick and `init --check` 1.
   - `start` calls no `gh` itself; it hands over to `fleetctl.sh`
     (`cli.py:440`). Juval's row 1 still wants it to refuse, so check there, for
     `start` only. `stop`, `status` and `log` must work with no credential.
   - `fleet-tick` clones before the tick (`cli.py:309-312`) and reports only
     "failed to sync". Name the missing credential.
   - A credential is required only when GitHub is touched: a `github` board, or a
     github.com remote. `fake` boards and ADO fleets run with none configured.
   - An ADO board over a github.com remote with no credential keeps today's
     degrade: no claims, finalize and reap still run. Only `start` refuses.
6. **(f)** The loader refuses the credential table or key anywhere in
   `squadra.toml`, saying where it belongs. `_refuse_worktree_dir` and
   `_find_key` (`config.py:273`, `:291`) are the pattern.
7. **Texts that instruct the fallback.** The row's `supervisor.py:247` is now
   `supervisor.py:285-292`. The others are where it says: `scaffold.py:182`,
   `github_board.py:5-6`, `remote_auth.py:17-19`. The row misses
   `scaffold.py:82-83`, `README.md:97`, `:159`, `:388` and `:424-425`,
   and `repo.py:10-12`. SMOKE.md's prerequisite about SQ7c stays true; add
   the host config to it.
8. **(d)** README, Install: create an agent PR author for your trust domain before
   installing.

**Unchanged:** the ADO board adapter's `az` and `curl` calls (frozen, N49), the
ADO helper's bytes, the hooks guard first on every git argv, and
`install-units`, which only reads `origin`.

### Done when

Rows 1, 2, 4 and 6 pass, rows 3 and 5 still pass, and also:

- With no credential configured, an ADO board over an ADO remote ticks as before.
- A local git call's environment holds no token (decision 4).
- github.com over SSH, and an HTTPS `origin` that `insteadOf` rewrites to SSH,
  are refused with no network call (decision 3).

## Acceptance (Juval's table; claude-skills T2-D15 (4) (b1) cites it)

Hermetic: a stub `gh` that would succeed as a logged-in `rinman24`, and a recording
`DockerRun`. Rows 1 to 3 are the security gate.

| # | Unit | Setup | Pass |
|---|---|---|---|
| 1 | b | No credential, stub `gh` "logged in" | `start`, one tick, `init --check` and each `board` verb (`queue`, `withdraw`, `origins`, `scope`, `partial-items`) exit non-zero with a named error; the stub records no calls |
| 2 | b | Credential configured | Every `gh` call and every git call to the remote carries the Utility's token (narrowed by decision 4). None can reach a stored login. No git argv contains `gh auth git-credential` |
| 3 | a | Host environment has `GH_TOKEN`, `GITHUB_TOKEN` and the token under a made-up name | None of those values is anywhere in docker's environment, and no key is outside the allowlist. Assert on values, not names |
| 4 | b | `squadra.toml` contains a credential key | Refused |
| 5 | a | `repository` owner differs from `project_owner`; then only by case | Refused; accepted |
| 6 | b | Fake clock, an `expires_at` | A use after expiry fetches again; no use presents an expired token |

Row 1 for the tick means a `github` board.

**Live, not in either session:** T2-r5's first observation. On a machine logged in
as `rinman24`, the fleet's first board edit is recorded as the App, and with the
credential removed `squadra start` refuses. The row also asks for the first PR, but
**squadra can't open one yet**: `_handoff` (`supervisor.py:1186`) says the push and
the PR are still to be built, and SQ7g3 builds only the unwired push argv. N48 gave
this no row unless T2-r5 found the gap. The code already shows it; tell Rich.

## (c2), and Juval's open question

His 12-06 question 2: can one squadra process outlive an hour-long token with its
environment captured at start? From the code:

- **It can outlive an hour.** A tick's `docker compose up --build` has no timeout,
  and board writes and further claims follow it in the same process. `gh`, clone
  and fetch have no timeout either; only `ls-remote` does (30 s).
- **Nothing is captured at start** once SQ13b lands: each call asks the Utility,
  which fetches again after expiry (row 6). Only one command that itself runs past
  expiry could fail.

So with decision 2's command source, which can mint, (c2) need not hold up T2-r5.
If Rich picks a source that can't mint, it does. Record this on row SQ13c, and tell
Rich it answers the open item in claude-skills' t2-decomposition queue.

## Beside this gate, not in it

- **SQ7h1**, the bind guard: before gswa-backend's first live run. The allowlist
  keeps `HOME`, so until SQ7h1 a compose file can still bind-mount
  `${HOME}`.
- CODEOWNERS for `/.squadra/` and `/squadra.toml`: in place on the sandbox
  (its PR #26, per claude-skills' ledger); on gswa-backend it is Rich's step.
- **SQ7c**: gh on the fleet-host, and Key Vault as its credential source.
- **SQ19**, which reuses (e). SQ15 and SQ16, which touch `init --check` too.
- The claude preflight (`supervisor.py:204`) runs `claude` on the host with
  squadra's whole environment. squadra puts no GitHub token there, but a shell that
  exports `GH_TOKEN` would. Found writing this; no row. Rich's call.

## Rich's steps before the first run

1. Write the credential command and `~/.config/squadra/config.toml` on the Mac.
   From SQ13b on, design-to-board's `squadra board` calls need it as well.
2. Switch `~/Code/squadra-sandbox`'s `origin` to HTTPS, if decision 3 is yes.

## Ledger

The PR carrying this handoff splits row SQ13 into SQ13a, SQ13b and SQ13c, and makes
SQ19 wait for SQ13a only. Row SQ13's text stays, since the new rows point at it.
Still to do in claude-skills, in its own PR: T2-r5's `squadra:SQ13` becomes
`squadra:SQ13b`.

## Finish, each session

Run the validation in `CLAUDE.md`. Add a ledger note (the next free N) with the
rulings and what the live checks showed, update the unit's row, and add a
session-log row. Commit, push, open a PR; no Claude trailers. Don't merge.
