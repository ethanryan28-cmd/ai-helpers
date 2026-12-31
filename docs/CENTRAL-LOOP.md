# Central loop runner (plan, no code yet)

## Status

Planned, not built. One workflow in this public repo would run `loop.py` against Ethan's private repos.

- Triggers: `schedule` and `workflow_dispatch` only. No `pull_request` or `pull_request_target`.
- The workflow's own `GITHUB_TOKEN`: `contents: read`.
- One concurrency group per target repo. `timeout-minutes` of 10 or less.
- Targets: an explicit allowlist. One job per allowlist entry, one target repo per job.
- `DIGEST_TOKEN`: a fine-grained personal access token limited to the allowlisted private repos, with Contents read/write and Pull requests read/write.

## Why

Actions in public repos are free. Actions in private repos are billing-limited.

The cost of moving the loop here: anyone can read this repo's Actions logs, artifacts, run names, job names and step summaries. `loop.py` prints task titles, notes, PR links and parts of tool output to stdout. Its `redact()` function removes key-shaped strings only, so private content would reach a public log.

## How one run works

1. The job takes one target repo from the allowlist.
2. It clones the target using `DIGEST_TOKEN` through the git credential helper (`gh auth setup-git`, with the token in `GH_TOKEN`). The token is never part of the clone URL. The clone has full history and its directory is named exactly like the repo, because `loop.py` takes the repo name from the directory name.
3. It installs Aider and the test tools, and passes the free-model keys as environment variables. `loop.py` fails a task if Aider is missing.
4. It runs `python loop.py --repo <dir> --probe` with output redirected to a file, reads `tasks=N` from that file, and stops if `N` is 0. The probe also prints the repo's owner and default branch, so its output stays out of the log.
5. It runs `python loop.py --repo <dir>` with stdout and stderr redirected to a file under `RUNNER_TEMP`.
6. `loop.py` picks one task from the target's `QUEUE.md` (or seeds a small docs or tests task), edits it with a free model, runs tests and lint, and has a second model check the diff. On success it pushes a `claude/loop-*` branch and opens a PR in the private repo. State and reports go to the private repo's `claude/loop-reports` branch.
7. The public log prints one line: repo name or index, exit code, and the status word only if it is exactly one of `PASS`, `PASS-LOCAL`, `NO-TASK`, `FAIL`, `ERROR`. The exit code alone is not enough, because `loop.py` returns 0 for a failed task.
8. The job deletes the log file. It is never uploaded.

## Keeping private content out of public logs

- Redirect stdout and stderr of every step that touches a target repo, including clone, install, probe and run. This is the main control.
- No `set -x` and no `set -v`.
- Register `::add-mask::` for each secret-derived value before it is used. Masking matches exact strings only, so it is a backup.
- No `actions/upload-artifact` and no `actions/cache` for anything from a target repo.
- Nothing from a target repo goes into step summaries, step or job outputs, run names, job names or annotations.
- A failure prints the exit code and status word only. For detail, read the private `claude/loop-reports` branch or run `loop.py` locally.
- `workflow_dispatch` inputs are read from the event file, not expanded into `run:` or `env:`.

## Risks and mitigations

| Risk | Mitigation |
| --- | --- |
| A traceback, git error or tool error prints private source. | Redirect stdout and stderr. Print only the fixed status line. |
| Private code or tool output prints GitHub workflow commands (lines starting `::`). | The same redirect, so the runner never reads those lines. |
| Dependency install scripts, tests or lint from a target repo read tokens and model keys from the environment and send them elsewhere. | Remove tokens and keys from the environment of those subprocesses. This alone does not protect them: a process running as the same user can still read the parent's environment and the runner's files. Target code has to run in a job or container that holds no secrets. Scope the token to the allowlisted repos. |
| A target repo's process writes straight to the runner's log or to the `GITHUB_*` command files, bypassing the redirect. | Remove the `GITHUB_*` variables from subprocesses. This reduces the risk and does not remove it. |
| A compromised Python or npm dependency runs with the token. | Pin versions. Same environment limits as above. |
| Someone with write access to this repo edits the workflow to print or send the token. | Keep Ethan as the only collaborator (one on 28 Nov 2026), protect `main` (unprotected on that date), and review workflow changes by hand. A manual dispatch can run any branch's workflow, so write access is the real boundary. |
| A fork pull request reaches secrets. | No pull-request triggers. |
| Debug logging on a re-run adds output. | Leave step debug logging off. The redirect still applies. |
| Run history and the allowlist reveal which private repos are worked on and when. | Some repo names already appear in this repo's code. To hide the list, keep it in a secret and name jobs by index. |
| Private code is sent to free model providers, as the loop does today. | Keep the existing deny lists. Repos holding client data or trading logic fall under the never-send list in [ROUTING.md](../ROUTING.md) and stay off the allowlist. |
| The token leaks or expires. | Set an expiry date. On a leak, revoke it, create a new one and update the secret. |
| The per-repo free-loop workflow and the central runner open duplicate PRs. | Disable the per-repo workflow when a repo moves to the central runner. |

## Changes needed before building

- `loop.py`: a clean environment for install, test, lint and Aider subprocesses (keeping only what Aider needs to call its model), and a quiet mode that prints only the status word.
- A leak test: plant a marker string in a fake private repo and fail if it appears anywhere in the runner's output.
- Fix `DIGEST_TOKEN`. It exists, but it could not read the private repos in the 28 Nov 2026 digest run.

## Open decisions

- Auto-merge. Today `loop.py` auto-merges additive docs and tests PRs in Ethan's own repos unless `LOOP_NO_AUTOMERGE` is set. Proposed: set `LOOP_NO_AUTOMERGE=1`, so the central runner only opens PRs.
- Time limit. `loop.py` allows 900 seconds for a single install, test or Aider call, and the per-repo workflow allows 30 minutes. Proposed: keep the 10-minute limit and shorten the per-call limits to fit. Raising it breaks this repo's workflow limit and needs Ethan's approval.
- Test isolation. Proposed: do not enable the runner until target code runs in a job or container with no secrets. The alternative is that Ethan accepts the token risk in writing.
- Schedule frequency.
- Whether repo names may appear in public logs.
