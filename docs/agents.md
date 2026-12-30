# Agent tooling: MCP servers, plugins and token habits

The org standard for what an AI agent session runs and how it keeps its
context small. The decision and its measurements are
[ADR-0005](adr/0005-the-mcp-and-agent-tooling-standard.md); this page is the
short form. Every repository's AGENTS.md links it from "Session habits".

## MCP servers

| Server | Status | How it reaches a session |
|---|---|---|
| `swarm-mcp` (read-only verdicts of the org scripts; its own repository, [swarm-routing/swarm-mcp](https://github.com/swarm-routing/swarm-mcp), released on its own; swarm-routing/skills#185) | standard, once released | bundled in the `swarm-routing` plugin (swarm-routing/skills), which will pin a swarm-mcp release once the code has moved, and which every repository's committed `.claude/settings.json` enables |
| GitHub's MCP server | standard where the host provides it (hosted sessions) | the host; in a local session, GitHub's own server with `--read-only` unless the task writes, or the `gh` CLI |
| `clangd-lsp`, `gopls-lsp`, `pyright-lsp` (Claude Code's official LSP plugins) | optional, local terminal sessions only (cloud sessions do not start language servers); swarm-routing/skills#175 measures them | a person installs the plugin and the language server; never a committed setting |
| Obsidian or any notes vault, Serena, third-party clangd bridges, code-graph indexes, repo packers, hosted MCP endpoints | ruled out (ADR-0005, Decision 3) | — |

Rules for any server:

- It arrives only through the plugin or a committed `.mcp.json`, by a
  reviewed PR. No skill installs or configures one (skills golden rule 10).
- Local, stdio, pinned by version or digest, no account, nothing sent
  anywhere but the model. No `_meta["anthropic/alwaysLoad"]`: its tools stay
  deferred until used.
- Its PR states its effect, measured with `token_audit.py` (below).

## Worker permission rules

`templates/claude-settings.json` puts the same rules in every repository's
`.claude/settings.json` (#1174): allow `make check` and `make pre-push`; deny
force-push (`--force*`, `-f`, a `+refspec`) and remote branch deletion
(`--delete*`, `-d`) in any argument position after `git push`, a bare or
`--admin` `gh pr merge`, `gh release create` and edits to
`.claude/settings.json`. org-sync unions `permissions.allow` and
`permissions.deny` with the repository's own lists (the org's rules first); a
rule the previously applied template (the commit `.github/org-sync.lock` pins)
carried is the org's, so a refresh drops it when the new template no longer
has it. `gh pr merge --auto --squash` is the sanctioned merge-queue path
(CONTRIBUTING "Merge when CI is green"), so it stays allowed. A rule is a
command text with `*` for any text and has no negation: it cannot deny a
direct `gh pr merge <n> --squash` and allow `--auto`, nor express
`git push origin :topic` (a trailing `:*` reads as a prefix wildcard); the
merge queue refuses a direct merge (HTTP 405), and the worker briefs and the
AGENTS.md pitfalls cover the rest. Two things cannot be written as rules at
all: read-only `add_repo` attaches, and comments
posted for the maintainer. They stay allowed and are governed by the worker
briefs and the AGENTS.md pitfalls (attach only what the task needs; comments
end with the Claude Code footer). Nothing pre-approves a merge, a release,
archiving a session or writing settings.

## Habits that save the most

In the order the 2026-11-22 audit ranked them:

1. **Attach only the repositories the task needs.** Each attached repository's
   agent files cost 8,000 to 13,000 tokens on every request of the session and
   of every subagent. In the audited session (13 repositories attached,
   measured with `token_audit.py`), the agent files were about 114,000 of
   the 141,050 tokens of its first request (81 %), carried on each of its
   5,675 requests (about 2.49 billion tokens read from cache in all).
2. **Start the session inside a repository folder.** The `swarm-routing`
   plugin, and with it swarm-mcp, the `org-worker` agent and the skills,
   loads only from the `.claude/settings.json` of the folder the session
   starts in. A hosted session with several repositories that starts in
   their parent folder (`/home/user`) reads none, so it has no swarm-mcp
   tools and no `org-worker`, as the audited session had none. Start in the
   repository the task is about; check that the session lists the
   `swarm-routing` skills before relying on them.
3. **Delegate single-repository work to a worker that skips the others'
   agent files** (`omitClaudeMd: true`; the `org-worker` agent,
   swarm-routing/skills#186), and read-only searches to the built-in Explore
   agent, which skips them too.
4. **Search large outputs, never read them whole**: an output the harness
   saved to a file goes through `grep`, `head`, `sed -n` or a section reader
   (#286). Wait on a PR with `tools/pr-status/pr_status.py`, not by
   subscribing to its activity (below; #794).
5. **Run the script, read its verdict** (AntHocNet ADR-0014; #286 adds the
   issue index and readers).
6. **Keep agent files under their budget**: `check_docs.py` fails an
   AGENTS.md whose org-sync sections pass 23,200 B, and its self-test fails a
   template PR that would (#793). A template PR states its byte delta
   (`token_audit.py files` before and after).
7. **A coordinator's state lives on its handoff issue, never a local file**
   (#1009): each pass is `tools/issues/handoff.py append REPO#N --status
   FILE ...` (FILE: `tools/status/status.py --json`), a marked comment in a
   fixed shape (Closed, Released, Running workers, Maintainer items,
   Scheduled) that also replaces the issue body's state section; a new
   session starts from `handoff.py read REPO#N`. A local `ROADMAP_STATE.md`
   was lost with its container and re-posted to #921 by hand.

## Worker access across repositories (#1010)

A cloud session reaches GitHub only for the repositories attached to it.
What that means for a worker, and for the coordinator that briefs it
(epic #1005):

- **Another repository's endpoints are refused.** `repos/{owner}/{repo}/...`
  for a repository not attached answers HTTP 403 ("GitHub access to this
  repository is not enabled for this session"), and so does every
  `orgs/...` endpoint ("sessions are bound to their configured
  repositories"). `port_bump.py refresh` (other repositories' descriptions)
  and `release_check.py after` (the consumers) failed this way (#1010); a
  tool that needs the org's repository list takes it from the checkout or
  `--repos`, never from `orgs/swarm-routing/repos` (`pr_status.py`'s
  `DEFAULT_REPOS`; `status.py` since #1028).
- **Cross-repository reads a tool needs run in CI**, where the token can read
  the public repositories: the port refresh is a job in
  swarm-routing/vcpkg-registry (#993).
- **`add_repo` can be refused by the permission check** (swarm-routing/ARA,
  #1010). A refusal is final for that session: never retry it, never ask
  another agent to attach it; report it with what stays blocked (Agent
  pitfalls). The maintainer's settings decision on it is #1004.
- **One worker, one repository.** A worker crossing repositories was refused,
  and two workers in one repository collide (#1005), so the coordinator
  splits and sequences the work. The records a worker cannot post (a comment
  or a tick on another repository's issue, the epic's state) are the
  coordinator's: the worker reports them, the coordinator posts them.
- **Releases and dispatches are permission-checked.** A release session was
  refused on its first try and allowed on a repeat (#1010); releases are cut
  only on the maintainer's request (CONTRIBUTING "Cutting a release"), a
  refused release or dispatch is reported, not worked around, and which
  sessions may run them is the maintainer's decision on #1004.

## Large outputs and PR waits (#794)

Every tool result stays in the context for the rest of the conversation and
is re-read from cache on every later request. Two sources dominated the
audited orchestrating session of 2026-11-22 (`token_audit.py transcript`,
main transcript, measured):

| Source | Calls | Result bytes | Per call |
|---|---:|---:|---:|
| `Read` of an output the harness had saved to a file | 21 | 4,036,452 (36 %) | ≈ 192,000; the largest 655,082 |
| `ReadNotifications` (subscribed PR activity) | 152 | 1,517,535 (13 %) | ≈ 9,980 |

**A saved output:** when a result is too large to show, the harness writes
it to a file and says where. Search that file (`grep -n PATTERN`, `head -n`,
`sed -n 'A,Bp'`, `tail`); never `Read` it whole. Better still, make the
command print less in the first place (a summary flag, `--jq`, a filter).

**Waiting on a PR:** poll with `pr_status.py`, do not subscribe.

| Way to wait (one PR: CI, review, queue, merge) | Result bytes |
|---|---:|
| Subscription (`subscribe_pr_activity`, then `ReadNotifications`): every event, review-bot comments relayed whole, again on each edit | ≈ 9,980 per read (measured above); #801's two bot comments alone (a CodeRabbit rate-limit note, Sonar's gate) are 6,908 B before any edit |
| `pr_status.py wait REPO#N` (CI done), `threads REPO#N`, `queued REPO#N`, `wait --merged REPO#N`: #801 from push to merge, measured 2026-11-22 | 179 + 22 + 110 + 27 = 338 in total |

- `wait REPO#N` polls until no check is pending and prints one line per PR
  (`ci=`, `merge=`, `threads=`); `--review` also waits for CodeRabbit.
- `threads REPO#N` prints each unresolved review thread as one line
  (severity, title from CodeRabbit's headings, path:line, comment id); read
  the full comment only for the thread you are fixing.
- `queued REPO#N` says whether the PR is in the merge queue and how its
  queue runs stand; `wait --merged REPO#N` returns when it merged, or stops
  at the first thing that needs a hand (an unresolved thread, a failed
  required check, auto-merge off).

Subscribe only when the session has nothing else to do for hours and expects
a human reviewer, and the PR has no review bot: an active review bot makes a
subscription the most expensive way to wait.

## Measure

```bash
# what a session loads, per repository and with all of them attached (estimate)
python3 -I ../skills/tools/token-audit/token_audit.py files . ../ARA ../AntHocNet
# where a finished session's tokens went (measured usage; sizes only, no content)
python3 -I ../skills/tools/token-audit/token_audit.py transcript ~/.claude/projects/<dir>/<session>.jsonl
```

Compare a task with and without the change: the first request's context, the
totals, and the calls and bytes per tool.

## Agent pitfalls in full

Every repository's AGENTS.md states each pitfall in one or two sentences
(`templates/agents/agent-defaults.md`, kept under its budget, #793). This is
the long form each line was shortened from on 2026-11-22, with the detail and
the story; CONTRIBUTING holds the procedures it names.

- **Before every push, run the repository's `make check`** (where it has
  none, the commands of its "Build & verify" section; `make pre-push
  TITLE='…'` where the Makefile has it) **and check the PR title** is a
  lowercase Conventional Commit, `type(scope)!: subject` with the type one
  of `feat fix docs style refactor perf test build ci chore revert` and a
  subject that starts lowercase. A check that goes red because a step was
  skipped costs a whole CI round (swarm-routing/.github#586). Never add
  commits to an unrelated PR to re-apply org-sync or fix template drift:
  each repository is checked at the template commit its
  `.github/org-sync.lock` pins, and org-bot's refresh PR moves the pin and
  the text together.
- `gh api … -F body=@file` reads the file; `-f body=@file` posts the literal
  text `@file`.
- When the permission system refuses a command (a merge, say), stop and report
  it. Never retry it another way, and never ask another agent to run it.
- Edit files with the editor tools, never a shell heredoc or `sed -i`, and
  touch one repository per command: the permission system refuses the
  others (swarm-routing/.github#578).
- Stage files by name, never `git add -A`, and keep build output in
  `.gitignore` (`build/core-local/` reached three repositories,
  swarm-routing/.github#644).
- A Go test reads only files under `cmd/` or `internal/` (`testdata/`):
  the image build sees nothing else (swarm-routing/.github#587).
- Clean up only your own directory, never a shared one
  (swarm-routing/.github#644).
- A PR body's `Closes #N` closes the issue on merge; write `Part of #N` while
  acceptance criteria remain open.
- Before saying a tool or check is missing, look at `main` (`git fetch`,
  `origin/main`), not a stale local checkout.
- In an issue, PR or comment, write every issue of another repository in
  full, `swarm-routing/<repo>#N`, also inside a list or a range. A bare `#N`
  links to the repository the text is in: in
  `swarm-routing/AntHocNet#65, #151` the second number points at this
  repository's #151 (swarm-routing/.github#277). An ns-3 item on GitHub is
  its full GitLab URL (or a link whose text is `nsnam/ns-3-dev#N`); in
  anything bound for ns-3's GitLab, an item of ours is its full GitHub URL,
  never `swarm-routing/<repo>#N` or a bare `#N` / `!N` (CONTRIBUTING "ns-3
  bugs (RCAPA)").
- A sentence in `ROADMAP.md` or an AGENTS.md that calls an issue done is not
  evidence: read the issue's acceptance criteria. On 2026-11-12 nine issues
  described as done had open criteria (swarm-routing/.github#274).
- Change text inside `org-sync:begin/end` markers only through the template
  in `swarm-routing/.github` `templates/`: one PR there, then org-bot's
  `bot/org-sync` refresh PR in each repository. A hand edit per repository
  stays red on `check / org-sync` (swarm-routing/.github#236).
- In a repository with a merge queue, merge by enabling auto-merge (squash);
  a direct merge (`PUT pulls/<n>/merge`) is refused with HTTP 405. Only the
  required checks (`gh api 'repos/{owner}/{repo}/rules/branches/main'`, which
  `gh` fills from the checkout) gate a merge: a red or pending report-only
  check (`codecov/patch`, Sonar) is triaged, not waited on. `dco` (not
  required, `pull_request` only) passes at once on a member's, an agent's or
  the org bot's PR (swarm-routing/.github#586); merge an outside
  contributor's PR only after `dco` passed on the head that merges, and
  never push to it: ask them, or follow up after the merge
  (swarm-routing/.github#288). A maintainer who must push to it first
  disables auto-merge or removes it from the queue, and re-enables only
  after `dco` passed on the new head.
- `review / coderabbit` is a required check (the review gate,
  swarm-routing/.github#294): it passes once CodeRabbit has reviewed the PR,
  once it says it will not, for a draft, or 30 minutes after the PR opened
  (then with one comment). So auto-merge may be enabled at once: the merge
  waits for the gate, and the ruleset holds it while a CodeRabbit thread is
  unresolved. Still read every thread and fix or answer it before resolving;
  call a PR free of threads only after CodeRabbit has posted and
  `pulls/N/comments` and the reviews show none
  (swarm-routing/ns3-upstream-report#41).
  Where the gate is not required yet (`gh api
  'repos/{owner}/{repo}/rules/branches/main'` does not list it), wait first
  with `python3 -I ../.github/tools/pr-status/pr_status.py gate REPO#N`,
  which waits for CodeRabbit alone (swarm-routing/.github#238).
- CodeRabbit's hourly review limit counts per repository, not for the org:
  plan about one requested review an hour in each, whatever the others do.
  Reported by the orchestrating session for 2026-12-27, 15:08-15:12Z, all
  requests from one account: a review started in eleven repositories, while a
  second request was refused in AntHocNet (swarm-routing/AntHocNet#1460, for
  59 minutes) and in sim-tools (swarm-routing/sim-tools#568).
- Never add a `Signed-off-by` trailer, for the maintainer or anyone else: a
  DCO sign-off is a person's own certification (CONTRIBUTING "Outside
  contributions").
- Leave a stale branch (a closed PR's head, a validation branch, a
  superseded bot branch) to org-bot's daily `branch-sweep`, which deletes it
  once its PR has been closed for 2 days, or after 7 days without a commit
  for a `claude/*` or `org-bot/*` branch that never had a PR
  (swarm-routing/.github#595). Agent sessions cannot delete branches; never
  ask the maintainer to delete one.
- Releases are cut on request only: dispatch the release `bump` when the
  maintainer asks, once the version's `release:vX.Y.Z` issues are done and
  its exit criteria in the ladder (`docs/roadmap.md`, or the org ROADMAP's
  release train until it lands) are met; never approve a gated publish. A
  failed publish is recovered with "Re-run all jobs", never "Re-run failed
  jobs" (CONTRIBUTING "Cutting a release"); only an image's failed `sign` job
  takes "Re-run failed jobs", as its log says (#1364). Never type a release's DOI: read
  it from Zenodo. A public repository's release reaches the site by itself:
  a `[release-sync] <repo> <tag>` issue opens in
  `swarm-routing/swarm-routing.github.io` and a `release-sync.yml` run named
  `Release sync swarm-routing/<repo> <tag>` ends green. If, an hour after
  the release, either is missing, org-bot's hourly `release-sync-watch`
  dispatches that run again within the next hour (swarm-routing/.github#571;
  CONTRIBUTING "Cutting a release"); never dispatch it by hand, and the
  site's weekly Monday run is only the backstop.
- Cite a paper in a public issue, PR or doc by its `https://doi.org/<DOI>`
  link, read from its record (`lit-search` confirms it), or, for a work with
  no DOI, by its publisher's or institution's page; never point into or name
  the private paper library there.
- Never dismiss a security alert, and never rotate or handle a leaked
  secret: both are the maintainer's. Every open alert has a `security`
  ticket kept by the hourly `security-alerts` task (P1 past its SLA), and
  `security-autofix.yml` opens a test-first fix PR for a code finding and a
  proposal for a policy finding (swarm-routing/.github#629); review its PR
  like any other (CONTRIBUTING "Security alerts").
- An ns-3 bug, or an investigation of one, always gets an RCAPA ticket in
  swarm-routing/sim-tools first (form *ns-3 bug (RCAPA)*, labels `rcapa` and
  `ns3-upstream`, ID `NS3-NNN`); its doc in `docs/ns3-rcapa/` and its
  `docs/ns3-bugs.md` row follow, and every workaround links the ID. Upstream
  reports go out only through swarm-routing/ns3-upstream-report (CONTRIBUTING
  "ns-3 bugs (RCAPA)"). A regression in a published library, a version
  another project consumes (a swarm-core or ns3-tools release through its
  lock, PyPI, a vcpkg port), gets an RCAPA too, in that library's repository,
  even when a consumer finds it: ticket first (form *Regression in a release (RCAPA)*,
  `<PREFIX>-NNN`), then `docs/rcapa/rcapa-<name>.md` and its row in
  `docs/rcapa/README.md`; the ticket stays open until a release carries the
  fix. A Docker image gets one only when its composition is the cause.
  None for a bug that never reached a published version, for changes in
  .github, the site, skills, benchmarks or ns3-upstream-report, or for a
  typo with no behaviour; the pins and `git tag --contains <commit>` decide,
  never memory (CONTRIBUTING "RCAPA"). The API sets no form labels, so open
  the ticket with `tools/rcapa/rcapa.py open`, which sets them (ns-3:
  `rcapa`, `ns3-upstream`, `verification`, `ns3`; a regression: `rcapa`,
  `bug`), and log each step on it with `rcapa.py log`: the doc and the
  register row are written from the ticket (swarm-routing/.github#952).

### Coordinated work (#1140)

Observed coordinating about 15 workers on 2026-12-02 and 2026-12-03. The
AGENTS.md line is the short form of the first six.

- **Agent sessions cannot create tags**: the proxy answers HTTP 403. A frozen
  campaign's tags come from each repository's `campaign-tag.yml`. The
  maintainer dispatches it, or the orchestrating session does, for a frozen
  plan (`freeze: true`) that merged to `main` through a reviewed PR, with
  the plan's `generation` and its `ref`, a commit on `main` (maintainer
  decision 2026-12-20). The workflow refuses a tag that already names
  another commit, and its token cannot tag a commit whose
  `.github/workflows/` differ from `main`'s (HTTP 403): report that one to
  the maintainer, never retry another way. A worker never dispatches it;
  it reports the tag that is needed. A release's tag comes from its bump
  PR's merge (CONTRIBUTING "Cutting a release").
- **The REST `git/refs` write is refused through the proxy.** Create a
  branch with `git push -u origin <branch>`, which is what the proxy's
  refusal points to.
- **Say "needs <repo>" as the first blocker.** A worker whose task needs
  another repository's data (run artifacts, an issue, a file) reports it at
  once: swarm-routing/benchmarks#194 sat blocked for hours because its worker
  could not read swarm-routing/sim-tools' run artifacts, which the
  coordinator, holding every repository, fetched in minutes. The
  cross-repository read is the coordinator's (Worker access across
  repositories, above).
- **Reply to the coordinator with `@parent`**, never a typed session id. A
  worker sent its report to its own id, which looks much like the
  coordinator's, and the report was lost until resent.
- **Close an issue only with its boxes ticked.** Tick each acceptance box with
  its evidence (a PR, a run, a line of output), then close. Six issues
  (swarm-routing/BeeSensor#53, swarm-routing/POSANT#46,
  swarm-routing/Q-Swarm#48, swarm-routing/swarm-adapter-omnet#42,
  swarm-routing/sim-tools#367, #1075) were closed with every box unticked;
  each criterion was met, and they were ticked afterwards with evidence. A
  scheduled check could flag a closed issue whose boxes are all unticked.
- **An after-the-fact review is a normal PR titled "do not merge".**
  CodeRabbit will not review a closed PR, so to review merged work open a PR
  from the merge's parent to the merged commit (two branches pushed with
  `git push`; #507's procedure) and never merge it. Open it as a normal PR,
  not a draft: CodeRabbit can skip drafts. The reviews that worked
  (swarm-routing/HOPNET#291, swarm-routing/Termite#275,
  swarm-routing/benchmarks#201, swarm-routing/BeeAdHoc#326) were all normal
  PRs (correction of 2026-12-03 to the draft first recorded on #1140).
  Once it is open, comment `@coderabbitai review` on it, so the review is
  requested rather than left to CodeRabbit's own start.
- **`auto_merge` reads `null` while a PR sits in the merge queue**: that is
  not "auto-merge off". Disabling auto-merge does not take the PR out of the
  queue. Read the queue with `pr_status.py queued REPO#N`.
- **Auto-merge that reads `merge` after a squash request**: while a check is
  pending, GitHub can store `merge` for a pull request to a branch with a
  merge queue, and the enabling call then answers `merge` too (#1141, seen on
  #1363). The queue merges by its own rule, so read that, not `auto_merge`:
  `gh api "repos/{owner}/{repo}/rules/branches/main" -q '.[]|select(.type=="merge_queue").parameters.merge_method'`.
  `SQUASH`, the org's default, means the readback is harmless. `MERGE` means
  the repository has the temporary override of CONTRIBUTING's settings
  section, and the pull request lands as a merge commit.
- **A repository without a merge queue whose `review / coderabbit` gate is
  required and checks the head (`require-head-review: true`, the current
  template; not a repository whose `.github/org-sync.lock` still pins the
  old gate, below): enable auto-merge (squash) as soon as the PR is
  opened.** GitHub refuses to enable auto-merge on a PR that is already
  green and clean (HTTP 422, "clean status"), and a direct merge may be
  refused by the session's permissions, so a PR that waited until green
  needs the maintainer's hand merge (swarm-routing/POSANT#90,
  swarm-routing/POSANT#92). That gate is what holds the merge for
  CodeRabbit's review of the head. Worker briefs for such repositories
  (POSANT today) say "enable auto-merge at PR open", not "do not merge".
  Elsewhere the rules of CONTRIBUTING "Merge when CI is green" stand:
  auto-merge only after CodeRabbit's review of the head and its threads.
  In every repository without a queue, auto-merge at open included, a PR
  whose base changed what it touches is updated first, and such PRs merge
  one at a time, each after CI on the updated branch (`pr_status.py
  merge`); auto-merge does not waive that. An after-the-fact review PR
  (above) never gets auto-merge: it must never merge.
- **A green `review / coderabbit` is not proof of a review** where the
  repository's `.github/org-sync.lock` still pins the old gate. Look for a
  CodeRabbit review, or its summary comment, that covers the head commit.
- **The PR-posting layer can rewrite the closing lines.** The "Generated with
  Claude Code" line and the session link can come out as the plain footer,
  and re-reading or patching the body does not always restore them. Check
  the posted body once; report a rewrite that stays rather than patching in
  a loop.
- **A command that fetches and runs a tool is refused by the auto-mode
  classifier.** On swarm-routing/HOPNET#288 a step with `go run
  github.com/rhysd/actionlint/cmd/actionlint@v1.7.7` was refused twice
  ("Undermining Oversight"), while the repository's own `make lint headers
  org-sync-check` passed. Run the repository's make targets (or the pinned
  tools its "Build & verify" installs) and leave fetched linters to CI. After
  a refusal, change the command only with the maintainer's say-so: the
  "never retry it another way" pitfall holds.
- **A maintainer decision relayed by the coordinator goes on the issue
  itself.** The Termite worker found no maintainer comment for an approval
  the coordinator had relayed (swarm-routing/Termite#59). The coordinator
  posts the decision, quoted and dated, on the issue it applies to (as on
  #1139), and the worker links it.
- **`pr_status.py` is not reachable from a single-repository worker.** A
  worker attached to one repository has no `swarm-routing/.github` checkout
  and cannot add one under its write scope; the swarm-routing.github.io
  worker (swarm-routing/swarm-routing.github.io#500) fell back to polling
  `check-runs` by hand. Until the org tools reach a worker without attaching
  `.github` (a vendored copy, the plugin's snapshot cache or an MCP tool),
  poll `commits/<head>/check-runs` with a `--jq` that prints one line per
  check.
- **The editor-tool rule is not enforced.** The same worker edited files with
  shell Python instead of the editor tools (swarm-routing/.github#578); no
  check catches it yet (a hook, or a `protocol-review` check of the session
  transcript, could).

The state of `ns3-campaign`'s dispatches, lost when its worker is archived,
is a tool gap: swarm-routing/sim-tools#459.

## Detail cut from the other org sections (#793)

The rules stay in every AGENTS.md; these sentences, cut for size, are their
detail.

- **Conventions:** the shared release labels are `release:v0.1.0` to
  `release:v0.5.0` and `release:v1.0.0`; `.github`'s `labels` workflow applies
  `labels.json` to every repository, private ones included. An issue change
  that moves the epic lists is an `epic` label, an epic opened, edited,
  closed or reopened, or a sub-issue closed or reopened; `epics-changed.yml`
  asks `.github`'s `epics-refresh`, debounced, plus hourly for a sub-issue
  added or removed. "Make minimal, reviewable changes; update the relevant
  doc/ADR when you change a documented decision" is now part of *Surgical
  diffs* (Working defaults).
- **Git workflow:** the PR-title rule (type list, lowercase subject) lives
  here once; the pre-push pitfall points to it. A `[settings]` change's push
  runs `settings-apply.yml`, which asks `repo-settings` in
  `swarm-routing/.github` to apply that one repository; the daily run only
  checks, a manual `apply` dispatch is the fallback. A new third-party action
  goes into `defaults.json` in the same `swarm-routing/.github` PR as the
  workflow that uses it, otherwise merged there first.
- **Agent skills:** each skill's own description carries what its table row
  no longer does (`references`: Crossref, DataCite or Zenodo, DOI links first,
  the fidelity Sources table and CITATION.cff references generated;
  `pr-shepherd`: each finding verified and fixed or answered, auto-merge where
  there is a merge queue; `dependency-bump`: the places that name the release
  and the `swarm-core / pin` check, org-bot's bump PR first; `release`: the
  ladder row, dry-run, bump, merge, the Zenodo DOI, the site, consumers'
  locks, the vcpkg port, PyPI; `sonar-triage`: recorded where the quality gate
  reads it, never by exclusion or in the UI). Some hosted sessions with several
  repositories do not read a repository's settings. The section is managed by
  org-sync: a new row goes into `templates/agents/skills.md`, never into a
  repository's AGENTS.md (an edit there is undone by the next
  `org_sync.py apply`).
- **Response style:** the carve-out keeps byte-for-byte exact code, commands,
  file paths, error text and benchmark numbers, and keeps commit messages, PR
  bodies, ADRs, `docs/` and issue / finding threads detailed, because
  cross-session traceability depends on them.
