# Contributing to swarm-routing

Org-wide defaults. A repository's own `CONTRIBUTING.md` overrides this file.
Participation follows the org's default [Code of Conduct](CODE_OF_CONDUCT.md);
where to ask is in the org's default [SUPPORT.md](SUPPORT.md). A repository's
own `CODE_OF_CONDUCT.md` or `SUPPORT.md`, where it has one, takes precedence.
These conventions come from [`swarm-routing/AntHocNet`](https://github.com/swarm-routing/AntHocNet),
the source repository the org was split out of; its
[ADR-0013](https://github.com/swarm-routing/AntHocNet/blob/main/docs/adr/0013-track-bugs-and-findings-as-issues.md)
is the long form.

## Invariants (every repo)

1. **Licensing per directory, as AntHocNet** ([LICENSING.md](https://github.com/swarm-routing/AntHocNet/blob/main/LICENSING.md),
   [ADR-0028](https://github.com/swarm-routing/AntHocNet/blob/main/docs/adr/0028-core-is-dual-licensed.md)).
   A simulator-free `core/` and the standalone tooling (`tools/`, Python CLIs,
   CI and image scripts) are `MIT OR GPL-2.0-only`; ns-3 modules, the site,
   docs and data are `GPL-2.0-only`. Each repo carries `LICENSE` (GPL-2.0)
   and a `LICENSING.md` map, and `LICENSE-MIT` where it has a dual-licensed
   part (`dual` in `.github/org-sync.toml`, #740). Every original `.h`, `.hpp`, `.cc`,
   `.cpp`, `.go`, `.py`, `.sh` starts with
   ```cpp
   // Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
   // SPDX-License-Identifier: MIT OR GPL-2.0-only   (or GPL-2.0-only)
   ```
   (`//` for C++ and Go, a Go file's header followed by a blank line so it is
   not the package comment; `#` comments for Python and shell). An outside contributor may add their
   own `Copyright (c) <year> <Name>` line beneath the org line, never in its
   place, and signs off every commit ([Outside contributions](#outside-contributions)).
   The dependency goes one way: GPL code
   may use the dual parts, never the reverse — a `core/` file includes only the
   C++ standard library, other `core/` files and the dual-licensed core of a
   declared dependency (a protocol's `core/` on swarm-core's `core/`, the
   `core-deps` input of every workflow that runs the licence check: one calling
   `reusable-licence-check.yml`, or one calling `reusable-ns3-ci.yml`, which
   forwards it; file names differ per repo, and each names the same pin). CI
   (`reusable-licence-check.yml`, `cmd/check-headers`; locally `make headers`,
   through `tools/checks/check-headers.sh`) enforces all
   of it. Where a protocol's `core/` builds on swarm-core, the `swarm-core / pin`
   check (`reusable-swarm-core-pin.yml`, `tools/checks/check-swarm-core-pin.py`)
   fails when the places that name swarm-core disagree with each other or, in a
   repository with a `swarm-core.lock`, with the release it names: the `Makefile` and the ns-3 CI's dependency (its tag; a
   `canary-dependencies:` block may name `main`, #411), `core-deps` and a
   benchmark cell's dependency (its commit), or when the lock does not verify
   against the release. A pin that agrees but is behind a newer release is
   only a warning on a PR; on `main` it is red while org-bot's bump PR is open
   (#586). The details, what it checks in the build files, and the vcpkg
   pins, are in § Dependencies. Contributions are accepted under the licence of the directory they
   land in (inbound = outbound, below). Write clean implementations against public ns-3 interfaces rather
   than copying from ns-3's `src/aodv`, `src/olsr` & co.; third-party code keeps
   its own licence and lands only with its provenance recorded.
2. **POD wire messages.** Control headers are simulator-independent POD structs
   with bounds-checked little-endian readers/writers, a leading version byte, and
   deterministic roundtrip + fuzz tests. The shared 4-byte envelope
   (swarm-core, [ADR-0006](docs/adr/0006-one-wire-format-rule-and-a-daemon-only-envelope.md))
   only wraps a protocol message on swarm-routingd's socket, never replaces its
   version byte, and is never on the wire in ns-3.
3. **No module named `core`.** It collides with ns-3's `src/core`; the shared
   module is `swarm-core` (`#include "ns3/swarm-core-module.h"`).
   `ns3-build-contrib` refuses the name. **Every protocol builds on
   swarm-core**, AntHocNet included: its `core/` on swarm-core's dual-licensed
   `core/`, its ns-3 adapter on `SwarmRoutingBase`; what a protocol needs and
   the base lacks is promoted into swarm-core (maintainer decision,
   swarm-routing/swarm-adapter-ns3#14).
4. **Determinism.** Fixed `--seed=<N>` ⇒ byte-identical output. Comparisons are
   paired per-seed deltas over ≥ 20 seeds, emitting `##CONFIG##`, `##RUN##`,
   `##BENCH##`, `##DIAG##` lines.
5. **CI hygiene.** Actions pinned by full SHA, the org's own reusable workflows
   and actions too: every `uses: swarm-routing/.github/...` names the commit the
   repository's `.github/org-sync.lock` pins, `@<sha> # main@<date>`, written
   and moved only by org-sync (org-bot's refresh PR), and `check / org-sync`
   fails on any other ref, `@main` included (ADR-0004, #716); buildx caches scoped per profile;
   transient artifacts `retention-days` ≤ 7. Every job that runs steps has a
   `timeout-minutes` cap (a job that only calls a reusable workflow cannot take
   one: the called workflow's jobs carry it), and every apt, npm or installer step its own, sized from recent green
   runs; `apt-get update` runs with `--error-on=any` inside a shell retry.
   Ubuntu mirror outages are the usual cause of a red run.
   Every job that runs steps starts with StepSecurity Harden-Runner
   (`step-security/harden-runner`, pinned by SHA, with `timeout-minutes: 2`,
   #164): it records each
   network call, file write and process of the job on the GitHub-hosted
   runner, and in `block` mode allows only the listed egress endpoints, the
   control against a compromised action or dependency sending secrets out.
   Jobs start in `egress-policy: audit`; after about two weeks of audit data a
   job that holds secrets or publishes (release, image push, org-bot,
   repo-settings, pages deploy) moves to `block` with an `allowed-endpoints`
   list copied from the insights of a green run, never guessed. The insights
   are on the StepSecurity page linked from each run's Harden-Runner step
   (and from the job summary); the same record is in the job log, where the
   post-step prints one `endpoint called ip address:port <ip>:<port>, domain:
   <host>.` line per connection.
   In `block` today (#164): `repo-settings.yml` `settings`; `org-bot.yml`
   `refresh`, `branch-sweep`, `release-sync`, `action-pins`, `ci-tools-digest`,
   `project-sync`, `security-alerts`; swarm-routing/swarm-routing.github.io
   `pages.yml` `deploy`; swarm-routing/sim-containers `publish-images.yml`
   `promote`, `latest`, `discard`. Each list is the union of the `host:port`
   lines of at least three green runs of that job, and a comment above it
   names the runs. Two exceptions, each named in its comment: `refresh`
   allows `*.githubapp.com:443` (the maintainer's decision: the runner's own
   `hosted-compute-*-<region>-0N.githubapp.com` hosts rotate), and
   sim-containers' `latest` and `discard` allow Docker Hub's second blob
   host, seen in `promote`'s logs for the same buildx image pull.
   Still in `audit`, each for its reason on #164 (fewer than three real
   runs, or cached runs that hide a cold build's hosts): org-bot
   `ticket-audit`; the jobs of `reusable-release.yml` and
   `reusable-ns3-image.yml`; AntHocNet's `release.yml` and
   `campaign-image.yml`; sim-containers' `publish-images.yml` `build` and
   `publish-protocol-images.yml`.
   To update a list (a job red in `block` after a new host, a new tool or
   task): take three green runs of the job (in `audit`, or in `block` plus the
   run that failed), collect each log's `endpoint called` lines (`gh run view
   --job <id> --log | grep 'endpoint called'`; in `block` a refused call
   shows the same line with a non-empty `status:`), add every host:port any of
   them names, never one none of them names, and name the runs in the
   comment. Its agent allows its own API and GitHub's
   `*.actions.githubusercontent.com`, `codeload.github.com` and
   `productionresultssa*.blob.core.windows.net` itself (step-security/agent
   v0.18.1, the one v2.23.0 installs, `addImplicitEndpoints`), so a rotating
   `run-actions-N-…` or `productionresultssaNN` host the list lacks should
   not fail the job; the lists still name the ones seen. A job that runs entirely in a `container:`
   cannot take it on a hosted runner (it needs sudo on the VM; StepSecurity's
   limitations), so it goes without: today `reusable-ns3-ci.yml`'s `build`.
   Audit is best effort, not a guarantee (#237). Its agent registers each
   job with StepSecurity's API (`agent.api.stepsecurity.io`); when that call
   times out, the job runs on, but nothing is recorded for it. The log then
   shows `error in connecting to https://agent.api.stepsecurity.io/v1
   (attempt 1/3): TimeoutError` three times, `no response from monitor
   endpoint after 3 attempts`, and `fetch policies: API error status 401:
   {"error":"invalid authorization header format"}`. The 401 comes only
   with the failed registration (in every sampled job that timed out, and
   in no other), so it is a consequence, not a token or setting of ours: on
   public repositories the action takes no API key, and there is nothing to
   configure. A sample of 175 hardened jobs in 100 runs across six
   repositories (171 of them on 2026-11-11) found it in 26 jobs (15%), all
   on 2026-11-11 between 15:03Z and 20:05Z, in several
   repositories at once and sometimes in some jobs of a run but not others:
   an outage on StepSecurity's side. So harden-runner stays, in `audit`,
   on every job: it costs seconds, and a failed registration loses only that
   job's audit data (the sampled jobs all ran on and passed). `block` does not
   depend on that API: at the pinned v2.23.0 (`src/setup.ts`) a failed
   registration is logged and the agent still starts with the job's
   `allowed-endpoints`, which it enforces on the runner. It still fails open
   in other ways: the action skips the agent when the API answers 409
   ("Harden-Runner unavailable") or the download from github.com fails; the
   agent reverts its firewall and exits on an error while it starts (a
   resolution of an allowed host failing, for one: `RevertChanges` in
   step-security/agent v0.18.1 `agent.go`); and the action does not stop the
   job when the agent never reports started. So `block` narrows what a
   compromised step can reach; it is no guarantee (#164). An insights page missing for a run is put down to an
   outage only when that run's job logs show `no response from monitor
   endpoint`; without that line, look into it. The same search counts it
   again.
6. **Comparator arms** (protocols we did not design) clear three gates before
   their numbers count: a fidelity sheet from the paper, the per-PR delivery
   smoke, and an anchor reproducing the paper's own trend.
7. **Automatic CI targets the ns-3 release ns-3 supports.** ns-3 maintains its
   latest release only (no maintenance branches, no backports), so push, PR
   and scheduled CI build against `ghcr.io/swarm-routing/ns3-dev:latest-<profile>`
   (`reusable-ns3-ci.yml`'s default). Older ns-3 releases run only on demand:
   a manual `workflow_dispatch` that passes `ns3-versions` (a JSON list such as
   `["3.48"]`; empty or `[]` means latest), on images
   `sim-containers` publishes once (history) or builds on request. A
   published number pins a versioned, immutable image tag instead, never
   `latest`: `-<sha7>`, or `-<sha7>-r<run id>-<attempt>` for a rebuild of the
   same commit (swarm-routing/sim-containers#364).
   **C++ follows the same release**: every org `core/` and module targets the
   C++ standard of the ns-3 release we support, ns-3's own
   `CMAKE_CXX_STANDARD_MINIMUM` (C++23 from ns-3.46, so C++23 today), and
   moves when ns-3 raises it (maintainer decision 2026-11-14;
   swarm-core's `ci.yml` `cxx-standard` job checks its `core/` against the
   image, and `swarm::core` passes the standard on to every protocol core:
   swarm-routing/swarm-adapter-ns3#141, its `docs/api-policy.md` "C++ standard").
8. **If we can automate, we always automate** (maintainer rule 2026-11-17).
   Anything that can run as a pipeline runs as one: a check, a bump, a
   dispatch after a merge, a refresh, a recovery after a missed run. A step
   stays manual only when no API or permission exists for it (name the
   missing one), or when it is a decision the maintainer reserves: cutting a
   release, approving a gated publish, answering a maintainer-only choice.
   Every remaining manual step is listed in #568 with its reason and its
   tracking issue; a manual step found later goes there too, and one that
   becomes automatable gets its own issue. The precedent is
   swarm-routing/ns3-upstream-report's
   [ADR-0002](https://github.com/swarm-routing/ns3-upstream-report/blob/main/docs/adr/0002-a-zero-manual-pipeline-to-ns-3s-gitlab.md),
   a zero-manual pipeline to ns-3's GitLab.
9. **Default-off, byte-identical when off**
   ([ADR-0008](docs/adr/0008-routing-security-one-threat-model-and-default-off-profiles.md),
   item 5; AntHocNet golden rule 8 and its ADR-0020, stated once for every
   protocol). A mechanism a protocol's source papers do not describe, a
   defence included, ships default-off behind a runtime attribute. With it
   off, output is byte-identical to the build before it, proven by a
   determinism check in CI. No fidelity claim cites a run with it on. A
   defence is accepted only when, on paired runs of at least 20 seeds, it
   recovers delivery under the attacks it claims, reads NOISE on delivery
   with no attacker in every network family the protocol runs in, and is
   byte-identical when off (ADR-0008, item 4). A secure profile that changes
   a protocol's wire format takes a new version byte and a major release of
   that protocol (ADR-0008, W).

## Issues

Every finding, bug and decision is an issue, never a chat message or a file.

**Papers are cited by their `https://doi.org/<DOI>` link** in public issues,
PRs and docs (maintainer preference, 2026-11-11), read from a record
(`tools/lit-search/lit_search.py confirm`), never typed from memory; a work
without a DOI is cited by its publisher's or institution's page. A public
surface never points into, or names, the private paper library: no paths,
extracted text or file names from it.

**Body shape:** **Context** (evidence, numbers, links) · **Scope** ·
**Acceptance criteria** (checkboxes) · **Depends on** (cross-repo form
`swarm-routing/<repo>#N`) · **References**. Children of an epic say
"Part of #N" and are linked as sub-issues.

**A finished ticket is closed by the record, weekly** (#730; maintainer
decision 2026-11-22). The `ticket-audit` task (`cmd/ticket-audit`, run by
org-bot) reads every open, non-epic issue of every unarchived org repository
and closes one as completed, with a comment, only when every box under its
**Acceptance criteria** is ticked (at least one), or a merged PR's body says
`Closes`, `Fixes` or `Resolves` `#N` (or `swarm-routing/<repo>#N`, or the
issue's URL) for it and GitHub left it open, unless it was reopened after
that merge. An unticked box keeps an issue open; boxes inside a `<details>`
block or a code fence are superseded text and do not count, so move a
replaced plan into one. It never closes an issue labelled `hold`, `epic`,
`security`, `rcapa` (an RCAPA stays open until a release carries the fix) or
`release:vX.Y.Z` before that release is published. A `handoff` issue is
closed (as not planned) only when a newer open handoff in the same
repository has a "Supersedes #N" line for it. At most 20 issues a run; the
issues at least 80% ticked and those with no checkbox are listed, not
closed, in the `[tickets] audit` issue here, updated in place (private
repositories only as "private repository N"). To keep a finished-looking
issue open, add an unticked box saying what remains, or `hold`. The same run
keeps RCAPA tickets on the record (#952): an open issue whose title starts
`[rcapa]` but lacks `rcapa` (opened through the API, which applies no form
labels) gets its form's labels, `rcapa`, `ns3-upstream`, `verification` and
`ns3` for an `NS3-NNN`, else `rcapa` and `bug` (at most 20 a run, each listed
in `[tickets] audit`); an RCAPA ticket open more than 2 days with no
`<!-- rcapa-step: … -->` comment (`tools/rcapa/rcapa.py log`) and no pull
request referencing it is listed there, never changed.

**Epics are the public plan.** An epic (label `epic`) groups the issues that
deliver one outcome; its children are linked as sub-issues, so its status is
read from them. An open epic is *Planned* (no sub-issue closed) or *In
progress* (at least one closed, as done or not); it becomes *Done* or
*Dropped* only when the epic itself is closed (as completed or as not
planned), so close it once its outcome is delivered. Each public repository's
README lists its epics in an `## Epics` section, and
[ROADMAP.md](ROADMAP.md#epics) and the org profile list them all, generated by
[`tools/epics/epics.py`](tools/epics/epics.py), never typed; private
repositories never appear. The lists follow the issues with no hand step
(#572): when an issue changes in a way that can move them (an `epic` label
added or removed; an epic opened or edited; an epic or a sub-issue closed,
reopened, deleted or transferred), the repository's org-managed
`epics-changed.yml` sends `repository_dispatch` `epics` here (this
repository's own `epics-refresh.yml` watches its issues itself);
`epics-refresh.yml` waits five minutes for the burst to end (a newer event
restarts the wait), then runs org-bot's `epics` task, which opens one
refresh PR per repository whose list drifted and auto-merges it through the
queue. A sub-issue added or removed raises no issue event, so
`epics-refresh.yml` also runs hourly. Never edit a generated section by
hand; to see a list now, run the generator read-only:

```bash
python3 ../.github/tools/epics/epics.py readme . --check    # in the repository that owns the epic
python3 tools/epics/epics.py check-all                     # here, in .github: every list
```

The weekly `epics` workflow here only reports drift: it opens, or comments
on, one issue when any list no longer matches the issues. Every open
sub-issue carries `priority:*` and `model:*`, so a contributor, or the AI
agent working with them, can pick one up and follow that repository's
`AGENTS.md`.

**Labels** ([`labels.json`](labels.json), applied to every org repository,
private ones included, by [`labels.yml`](.github/workflows/labels.yml) here
as soon as a change to it merges, and daily, so a new repository has them
within a day (the schedule backstop dispatches a missed day): the Go tool `labels` from the
`ci-tools` image, with the org App's token, creates a missing label and
updates one whose colour or description differs, and never deletes one, so
a repository's own labels stay (#570); each public repository's
[`sync-labels.yml`](.github/workflows/sync-labels.yml) caller also runs
monthly; nothing is added by hand):

| Kind | Rule | Labels |
|---|---|---|
| Type | exactly one; umbrellas add `epic` | `bug`, `enhancement`, `chore`, `documentation`, `verification` (+ `question`, `handoff`) |
| RCAPA | on every RCAPA ticket: an ns-3 bug beside `verification` and `ns3` ("ns-3 bugs (RCAPA)" below), a regression in a published library beside `bug` ("RCAPA" below) | `rcapa` |
| ns-3 upstream | on every `NS3-NNN` RCAPA ticket, beside `rcapa` (never on a regression or a `PROC-NNN`): it counts the open upstream ns-3 bugs for ns3-tools' "ns-3 bugs" badge | `ns3-upstream` |
| Security | on every ticket the hourly `security-alerts` task keeps, one per open security alert, beside `bug` ("Security alerts" below); never set by hand | `security` |
| Hold | stops an automated action from going out while it stays on (the upstream bridge's veto window; see "ns-3 bugs (RCAPA)" below) | `hold` |
| Area | one or more | `protocol`, `adapter`, `ns3`, `benchmark`, `observability`, `packaging`, `ci`, `learn-site`, `literature` |
| Model | exactly one, a suggestion: what a wrong first pass costs, not code volume; only models a Claude Pro plan includes (maintainer decision, #280) | `model:haiku-5.5` (mechanical), `model:sonnet-5.5` (plumbing, tooling, docs), `model:opus-5.5` (protocol semantics, root cause, adapter work, architecture: write the design first) |
| Priority | exactly one on non-epic issues; never on an epic | `priority:P1` (blocks the current wave's release, breaks `main`, or invalidates published numbers; a protocol's gated v0.2.0 issue while its wave is current), `priority:P2` (gates a result or feature), `priority:P3` (valuable, not blocking). Infrastructure work holds at most 30% of the work in flight (maintainer decision, #262) |
| Release | only when a release in the repository's own ladder (its `docs/roadmap.md`) gates the issue; never on infrastructure-track work that only rides along | `release:v0.1.0`, `release:v0.2.0`, `release:v0.3.0`, `release:v0.4.0`, `release:v0.5.0`, `release:v1.0.0`, `release:v1.1.0`, `release:v1.2.0`, `release:v1.3.0`, `release:v1.4.0`, `release:v2.0.0`, `release:v3.0.0` (shared, from `labels.json`); a repository with a longer ladder (AntHocNet) keeps its own `release:vX.Y.Z` labels: `labels.json` `own_release_labels` lists it, and neither label sync creates or updates a `release:*` label there (#998) |
| Contributor | any number, set by a maintainer when an outside contributor can pick the issue up | `good first issue` (small, well scoped, needs no history), `help wanted` (outside help welcome) |

GitHub lists open `good first issue` issues on each repository's Contribute
page (`/contribute`); `help wanted` issues are found through the label filter
(`/issues?q=is:open+label:"help wanted"`). Either says in its body what a
newcomer needs (files, the check that proves it, the repository's
`AGENTS.md` build commands).

`migrated` marks an issue cloned from `danieljoppi/AntHocNet` during the split;
its body starts with *Migrated from `danieljoppi/AntHocNet#N`*. It takes the
`release:` label of the target repository's ladder, not AntHocNet's (ROADMAP
"Releases"; decision 2026-11-11).

### Where the plan lives

The plan is written in files and labels; nothing else is authoritative:

- the org's direction and release train: [`ROADMAP.md`](ROADMAP.md);
- each repository's release ladder and exit criteria: its `docs/roadmap.md`;
- a release's scope: its `release:vX.Y.Z` labels (a version is released when
  its labelled issues are done);
- epics: the issues labelled `epic`, listed by `tools/epics/epics.py`;
  priorities: `priority:P*`; handoffs: `handoff`; bugs: `rcapa` and
  `ns3-upstream`.

The public org Project **Swarm routing plan**
(https://github.com/orgs/swarm-routing/projects) is a **generated, read-only
view** of that record (#541, option (b)): org-bot's `project-sync` task
(`cmd/project-sync`) makes it match
[`templates/projects/plan.json`](templates/projects/plan.json), the project
as code: its add rules (which labels bring an issue in), its fields (Status,
Release, Priority, Track, Sub-issues, each derived from labels, issue state
and sub-issue progress) and its views. Every value is derived, an edit made
in the Project is overwritten by the next sync, and an item no rule takes is
removed. Only public repositories are listed: an issue of a private
repository is never added. To change what the Project shows, change the
issue or its labels, or `plan.json` by a pull request; never edit the
Project by hand, and never cite it as the record. It syncs hourly, and
within minutes of an issue change that can move it (org-bot, "Automation"
below). It covers every public org repository: the list is read from the
org at each run (`repositories` in `plan.json` is empty), so a new or renamed
repository is in the Project from its next sync, with no edit here. The
first views are Releases and RCAPA; more views (epics, priorities, handoffs)
are a `plan.json` change.

**Every org Project is public** (maintainer decision 2026-11-22, #707; the
plan is #541). This covers the generated one and any other Project the org
owns. Each `project-sync` run lists every org Project and makes a private one
public. Where GitHub refuses the bot's token that change ("Viewer not
authorized to change project visibility"), the run fails and one `chore`
issue here names each Project and gives the maintainer's step: the Project's
Settings → Visibility → Public. The first run that finds every Project public
closes that issue. Never make an org Project private.

### RCAPA

An **RCAPA** (root cause analysis with corrective and preventive actions) is
a ticket first, then a document: five whys, each cited; a reproducer;
diagrams; the corrective and preventive actions, linked; a timeline
([ADR-0003](docs/adr/0003-rcapa-for-ns3-bugs-and-released-regressions.md);
maintainer decisions 2026-11-16, 2026-12-08). It is required for upstream ns-3
bugs, upstream OMNeT++ and INET bugs, and **regressions in a published
library**, and for nothing else.

**Published** means a library another project consumes at a specific
version: a swarm-core release (the protocols' `swarm-core.lock`, the vcpkg
baseline), an ns3-tools release (AntHocNet's `ns3-tools.lock`, PyPI), a
protocol core's vcpkg port, a port recipe in swarm-routing/vcpkg-registry at
a baseline, and any other release a consumer pins by version. A regression
is something that worked in such a version and broke in a later one.

| Defect | RCAPA |
|--------|-------|
| A bug in upstream ns-3, or an investigation of one | **always**: `NS3-NNN` in swarm-routing/sim-tools ("ns-3 bugs (RCAPA)" below) |
| A bug in upstream OMNeT++ or INET, or an investigation of one | **always**: `OMNET-NNN` in swarm-routing/sim-tools ("OMNeT++ and INET bugs (RCAPA)" below) |
| A defect in how we carry an ns-3 report upstream | **always**: `PROC-NNN` in swarm-routing/sim-tools |
| A regression in a published library (above) | **yes**: `<PREFIX>-NNN` in that library's repository |
| A bug in a Docker image (the `ns3-dev` images, `ci-tools`, any image) | **no** by default; **yes** only when it is traced to the image's composition (its Dockerfile, `build-contrib.sh`, the configure line, the base image): then in the repository that owns that Dockerfile (`CNT-NNN` for swarm-routing/sim-containers) |
| A change in a repository whose output no project consumes at a version: swarm-routing/.github (reusable workflows at a pinned commit of `main`, ADR-0004), the site's Pages deploy, swarm-routing/skills (the plugin), swarm-routing/benchmarks (datasets), swarm-routing/ns3-upstream-report | **no** for its own changes |
| A bug or change that never reached a published version (caught on `main`, in a PR, in a campaign before the next release) | **no**: an ordinary `bug` issue |
| A trivial change with no behaviour (a typo, a comment, docs wording) that affects no behaviour, output, number or released artifact | **no** |

Whether a defect reached a published version is read from the record, never
from memory: a release tag contains the commit that introduced it
(`git tag --contains <commit>`), or, for a vcpkg port recipe, a registry
baseline does. A defect introduced after the last release and fixed before
the next one never reached a published version.

**Worked example.** AntHocNet bumps its `swarm-core.lock` to a new swarm-core
release and a check that passed on the old one fails. The suspect is a bug in
the released swarm-core: the RCAPA is an `SWC-NNN` ticket in
swarm-routing/swarm-core, opened from AntHocNet's finding (its issue or
PR linked), and the regression is verified with AntHocNet's failing check on
the new release against the old one. It closes when a swarm-core release
carries the fix and AntHocNet's lock bump to it is green. If the cause turns
out to be AntHocNet's own use of the library, the ticket says so and closes;
the fix is an ordinary bug in AntHocNet.

**The ticket comes first, and the investigation is recorded on it**
(maintainer decision 2026-11-26, #952). The moment a bug is suspected (an
ns-3, OMNeT++ or INET bug, or a regression in a published release), its RCAPA ticket is
opened, before any investigation; a bug met during other work pauses that
work long enough to open it. An issue opened through the API gets none of
the form's labels, so whoever opens it that way sets them: `rcapa`,
`ns3-upstream`, `verification` and `ns3` for ns-3 (`ISSUE_TEMPLATE/rcapa.yml`),
`rcapa` and `verification` for OMNeT++ and INET (`ISSUE_TEMPLATE/rcapa-omnet.yml`),
`rcapa` and `bug` for a regression (`ISSUE_TEMPLATE/rcapa-regression.yml`).
`tools/rcapa/rcapa.py open` does it: the next free ID, the form's title,
labels and sections, read from the form. Each investigation step is posted
on the ticket as it happens, with `tools/rcapa/rcapa.py log` (one comment with a
`<!-- rcapa-step: <step> -->` marker): the hypothesis, the source read, each
reproducer run with its versions or commits and result, each fix tried, the
duplicate search. The RCAPA document and its register row are written from
the ticket (`tools/rcapa/rcapa.py doc` drafts the timeline and evidence
table). The tool lives here, in swarm-routing/.github: run it from a clone of
this repository, as `python3 -I tools/rcapa/rcapa.py ...`.

For a regression in a published library:

1. **Open the ticket first**, in that library's repository, from the form
   *Regression in a release (RCAPA)* (`ISSUE_TEMPLATE/rcapa-regression.yml`)
   or `python3 -I tools/rcapa/rcapa.py open --repo <repo> auto "<short
   description>" --kind regression`: title `[rcapa] <PREFIX>-NNN <short description>`, labels
   `rcapa` and `bug`, a priority and a model suggestion. `NNN` is the next
   free number in that repository's `docs/rcapa/README.md` and its `[rcapa]`
   issues.
2. Copy `docs/rcapa/_template.md` (seeded by org-sync from
   `templates/rcapa/`) to `docs/rcapa/rcapa-<short-description>.md`
   (lowercase, hyphens: what breaks), fill it from the ticket's logged steps,
   and add its row to `docs/rcapa/README.md` in the same pull request.
3. References are fully qualified: `swarm-routing/<repo>#N` for the org's
   items, a link whose text is `nsnam/ns-3-dev#N` to the full GitLab URL for
   ns-3's; never a bare `#N`.
4. **The ticket stays open until the corrective action is merged and a
   release carries the fix** (PROC-001's rule, swarm-routing/sim-tools#247,
   generalised), and the consumer that found it runs green on that release.

Every repository keeps `docs/rcapa/README.md`, linked from its README: its
flow where RCAPA applies, and where it does not, the plain statement and the
reason. ID prefixes, for the repositories where RCAPA applies (a new library
adds its row here):

| Repository | Prefix | Published as |
|------------|--------|--------------|
| swarm-routing/swarm-core | `SWC` (maintainer decision, 2026-11-29; was swarm-adapter-ns3's, no ticket renamed) | releases: `swarm-core.lock` in consumers, the `swarm-core` vcpkg port |
| swarm-routing/swarm-adapter-ns3 | `SAN` (maintainer decision, 2026-11-29) | its releases, the commit consumers pin, the `swarm-adapter-ns3` vcpkg port |
| swarm-routing/sim-tools | `NST` (its own code; ns-3 bugs keep `NS3`, OMNeT++ and INET bugs `OMNET`, process defects `PROC`) | releases: `ns3-tools.lock`, PyPI, the `sim-tools-ns3` vcpkg port |
| swarm-routing/AntHocNet | `AHN` | the `anthocnet-core` vcpkg port |
| swarm-routing/ARA | `ARA` | the `ara-core` vcpkg port |
| swarm-routing/BeeAdHoc | `BAH` | the `beeadhoc-core` vcpkg port |
| swarm-routing/HOPNET | `HOP` | the `hopnet-core` vcpkg port |
| swarm-routing/Termite | `TRM` | the `termite-core` vcpkg port |
| swarm-routing/POSANT | `PSN` (maintainer decision, 2026-12-04) | the `posant-core` vcpkg port, from v0.1.0 |
| swarm-routing/BeeSensor | `BSN` (maintainer decision, 2026-12-05) | the `beesensor-core` vcpkg port, from v0.1.0 |
| swarm-routing/Q-Swarm | `QSW` (maintainer decision, 2026-12-05) | the `q-swarm-core` vcpkg port, from v0.1.0 |
| swarm-routing/vcpkg-registry | `VCP` (maintainer decision, 2026-11-16) | port recipes at a registry baseline: a regression in a published port is a `VCP-NNN` there |
| swarm-routing/sim-containers | `CNT` | image composition only (the table above) |
| swarm-routing/swarm-mcp | `MCP` | the commit or release the `swarm-routing` plugin pins (swarm-routing/skills `swarm-mcp.lock`) |

### ns-3 bugs (RCAPA)

A defect in upstream ns-3 (the simulator, not our code), or an investigation
of one, always gets an **RCAPA ticket** (root cause analysis + corrective and
preventive actions; maintainer decision, 2026-11-16) in
**swarm-routing/sim-tools** first, the moment the bug is suspected and before
investigating it, opened from the form *ns-3 bug (RCAPA)*
(`ISSUE_TEMPLATE/rcapa.yml`: labels `rcapa`, `ns3-upstream`, `verification`,
`ns3`; title
`[rcapa] NS3-NNN ...`, the next free ID of the index and of the `[rcapa]`
issues) or, through the API, with `python3 -I tools/rcapa/rcapa.py open --repo
sim-tools auto "<short description>" --kind ns3`, which sets those labels (the
API applies none of a form's; "RCAPA" above). It holds the ns-3
versions and modules, the symptom, a reproducer (command, `ns3-dev` image tag
and digest, seed, expected vs actual), the evidence and the workarounds in our
repositories, and each investigation step as it happens
(`tools/rcapa/rcapa.py log`). The
register follows the ticket, written from it:

- `docs/ns3-bugs.md` in swarm-routing/sim-tools is the index, one row per
  `NS3-NNN`;
- `docs/ns3-rcapa/ns3-rcapa-<short-description>.md` is the full RCAPA: the 5
  whys, each cited; the reproducer, verified on `ns3-dev:latest` and on
  ns-3-dev master (commit recorded); mermaid sequence, class and
  infrastructure diagrams; source excerpts; the corrective and preventive
  actions, linked; the upstream report text.

Every workaround links its `NS3-NNN` ID: a `test/known-failures.txt` XFAIL in
swarm-routing/sim-containers, an ns-3 version pin in a workflow, a refused or
restricted arm.

**Upstream reports go through the bridge,**
[swarm-routing/ns3-upstream-report](https://github.com/swarm-routing/ns3-upstream-report)
(maintainer decision 2026-11-16, swarm-routing/ns3-upstream-report#2, its
ADR-0002). Each reported `NS3-NNN` has a **mirror ticket** there, linked from
its RCAPA ticket and back. Nothing is pasted into GitLab by hand: an agent
drafts the report as a pull request to that repository
(`reports/NS3-NNN.md`, a reply as `replies/NS3-NNN/<note-id>.md`), CI checks
it, and the merged text goes out after a veto window (24 h, 48 h for a new
issue) announced on the mirror ticket, which the `hold` label stops. No agent
posts upstream any other way, holds or reads the GitLab token, or approves a
deployment. The bridge mirrors every GitLab note and the state of the issue
and merge requests onto the mirror ticket every 6 h and flags stalls.

**An RCAPA ticket stays open until the fix is in an ns-3 release we run**
(PROC-001, swarm-routing/sim-tools#247): filing upstream is a step, not the
end; the ticket closes when the release ships the fix and the workarounds it
lists are removed.

**References across the two trackers** (maintainer rule 2026-11-16): on
GitHub, an item of ours is `swarm-routing/<repo>#N` and an ns-3 item is its
full GitLab URL (https://gitlab.com/nsnam/ns-3-dev/-/issues/N) or a link
whose text is `nsnam/ns-3-dev#N`, never a bare `#N` (GitHub links it to the
repository the text is in). In anything bound for GitLab, an item of ours is
its full GitHub URL (https://github.com/swarm-routing/<repo>/issues/N), never
`swarm-routing/<repo>#N` or a bare `#N` / `!N` (GitLab links those to a
GitLab project or to ns-3's own issue N); an ns-3 item is `nsnam/ns-3-dev#N`
or its full URL. The bridge's guards refuse a text that breaks the rule.

**Handoffs are issues** (template *Handoff*, label `handoff`). A session that
continues handed-off work starts from the newest open `handoff` issue for that
work; a new task starts from the request. A session that continued a handoff
and ends with work in flight updates that issue instead of opening another;
the session that completes the work closes it, and any older handoff it
superseded (AntHocNet ADR-0013 item 5 and its 2026-11-12 amendment; the agent
defaults in `templates/agents/agent-defaults.md`).

## Pull requests

- Branch from `main` (`claude/<short-topic>` for agent work), one focused
  change per PR.
- **Every change goes through a PR to `main`**, opened as soon as the branch is
  pushed, so all work is tracked.
- **PRs are squash-merged** — the only merge method enabled in every repo. The
  PR title becomes the commit on `main`, so it is a lowercase Conventional
  Commit: `type(scope)!: subject`, scope and `!` optional, subject starting
  lowercase. Types: `feat`, `fix`, `docs`, `style`, `refactor`, `perf`, `test`,
  `build`, `ci`, `chore`, `revert` (the list `reusable-pr-title.yml` enforces).
  The `!` is the one mark of a breaking change; the check refuses a commit with
  a `BREAKING CHANGE:` footer under a title without it (#1482). It only warns
  where it cannot read the commits, and it skips Dependabot's PRs.
- **The session link reaches `main` through the commit messages** (#1090).
  Agent commits end with a `Claude-Session: <session URL>` trailer, and an
  agent PR body ends with "🤖 Generated with [Claude Code](…)" and the same
  link. Every settings profile sets the repository's
  `squash_merge_commit_message` to `COMMIT_MESSAGES` (#1106): the squash
  commit on `main`, the merge queue's included, is the PR title and the
  branch commit messages, trailers included, so the link reaches `main`
  whatever the PR tool agents use does to the body (it rewrites a body's
  ending on every write; the trial on #1090). The PR keeps its own body,
  CodeRabbit's summary included; `main` does not. The PR's record still
  wants the link: after opening a PR, re-read its body, PATCH the session
  link back if it is missing, re-read, then enable auto-merge (the 🤖 line is
  best effort; the tool's generic `_Generated by [Claude Code](…)_` footer is
  acceptable). A commit without the trailer leaves `main` without the link.
- Merge when CI is green. A repository that merges through a merge queue
  (`merge_queue = true` in its `[settings]`, #130) is not updated by hand: add
  the PR to the queue by enabling auto-merge with the squash method (the
  merge button, `gh pr merge --auto --squash`, or a GitHub tool's auto-merge
  call); a direct merge (`PUT pulls/<n>/merge`) is refused there with
  HTTP 405 "Changes must be made through the merge queue", so agents never
  retry it. The queue tests
  it on top of `main` and the PRs ahead of it, then merges it. Every workflow
  that produces a required check runs `on: merge_group` there; the reusable
  PR-title check skips itself on a merge group (a skipped check passes) and
  the org-sync check judges the group's own change against its base.
- **Runners are shared, so CI stays cheap where it can** (#505). The org has
  20 concurrent jobs for every repository together; on 2026-11-16 a fan-out of
  22 refresh PRs and 9 docs PRs filled them for an hour and a release's
  publish job waited 19 minutes for a runner. So: (1) a docs-only change
  (every changed file matches `reusable-ns3-ci.yml`'s `docs-only-paths`:
  prose, `docs/`, issue forms, repository metadata, and `.github/org-sync.lock`,
  the template commit a repository was rendered from: maintainer decision
  2026-11-17, recorded on #581, so org-bot's refresh PRs, which move the lock
  with `AGENTS.md`, skip the heavy jobs too) runs no ns-3 build on a
  pull request or in the merge queue: each `ns-<ver> <profile>` leg still
  reports, green, on the bare runner with its steps skipped (a skip by
  `if:` on a matrix job would leave the required check pending), and a
  repository's own heavy jobs (core builds, sanitizers, benchmarks, image
  builds, the site's build) do the same through the org's one docs-only test,
  `.github/actions/changes` (#581): a `changes` job runs it, each heavy job
  `needs:` it and skips its steps when `docs-only` is `'true'` (a container
  job takes an empty `image:`), so every required check still reports, never
  a `paths:` filter on a workflow that produces one; (2) a newer push to a pull request cancels the older run
  (`concurrency` keyed on the PR number with `cancel-in-progress` on
  `pull_request` only, in the reusable ns-3, Python and Go CI and in each
  repository's own PR workflows; a push to `main`, a merge group, a release
  or a dispatch is never cancelled); (3) org-bot opens its whole-org refreshes
  (epics, org-sync, bestpractices) four at a time and waits for the queue
  between batches (`tools/org-bot/org_bot.py`, `Throttle`); (4) release jobs
  keep their own concurrency groups, never cancelled.
- **`main` takes no direct push** in any repo: the `main` ruleset requires a
  PR and the required checks. It does not require an up-to-date branch
  (`strict_required_status_checks_policy` is off in every profile, maintainer
  decision 2026-11-11): a PR behind `main` merges once its checks pass. Bots push `bot/<name>`
  branches and open PRs; releases go through the bump PR (Cutting a release).
- Where there is no queue yet, a PR behind `main` may merge as it is. Update
  it first when `main` changed what it touches (a template, a workflow, a
  required check), and then merge PRs one at a time, each after its CI on
  the updated branch.
  `tools/pr-status/pr_status.py merge
  REPO#N [REPO#N …]` does exactly that: in the order given (repositories
  independently), it merges a PR GitHub reports `behind` as it is, and
  updates it first (`PUT pulls/<n>/update-branch`) only where the ruleset
  requires an up-to-date branch or with `--update` (you judged that `main`
  changed what it touches); it waits for the required checks on the head
  and for CodeRabbit's review (below), squash-merges with the title `<PR title> (#n)`, and only then moves on to
  that repository's next PR. It never merges while a required check is
  missing on the head, and stops and reports on a failing one (or a workflow
  that ended in `startup_failure`, while one is missing), on a red `dco` (it waits for a missing one on an outside contributor's PR), an unresolved review thread, a conflict, a draft or a refusal, and never
  reruns a check or resolves a thread itself (`--dry-run` says what it would
  do). Never force-push a branch someone else pushed. A behind `bot/release` PR is the exception:
  dispatch `bump` again (Cutting a release). A red or
  pending check that no ruleset requires, such as `codecov/patch`, is named
  and holds nothing (#196). `merge` does not enter a merge queue: in a
  merge-queue repository enable auto-merge instead.
- **CodeRabbit's review comes before the merge** (#238). CodeRabbit reviews
  each PR once, when it opens (#37), usually within 10 to 20 minutes; it is
  not a required check, so auto-merge and a merge queue do not wait for it,
  and a PR whose required checks finish first merges unreviewed (CodeRabbit
  then reports "Review failed: The pull request is closed"). So enable
  auto-merge only once CodeRabbit has reviewed and every thread it opened is
  answered and resolved: `python3 -I tools/pr-status/pr_status.py wait
  --review REPO#N` waits for its review (a review on the PR, or its `CodeRabbit`
  check run completed on the head) and `pr_status.py merge` waits for it
  before reading the threads. Both give up after `--review-timeout`
  seconds from the PR's opening (default 1800) and go on with a warning,
  so an absent or failing CodeRabbit never holds a PR. A PR that merged
  before its review is reviewed after the fact: comment
  `@coderabbitai review` on it, and fix what it finds in a follow-up PR.
  Making CodeRabbit's check required was not chosen: a required check has
  no time-out, so a CodeRabbit outage would stop every merge. Instead, the
  org's own **review gate** (#294) is the check that waits: the
  `review / coderabbit` job (`templates/workflows/review-gate.yml` in every
  adopting repository, on `reusable-review-gate.yml` and `pr_status.py
  gate`, with `require-head-review: true` as the template sets it) passes
  only once CodeRabbit has reviewed the PR's head commit (a
  review on it, or its summary comment marking it reviewed, "No actionable
  comments" included), for a draft, or for org-bot's PRs (opened by
  `swarm-routing-bot[bot]` from an `org-bot/` or `bot/` branch: rendered from
  templates reviewed here, and skipped by CodeRabbit as a bot's), or for
  Dependabot's PRs whose head commit carries an APPROVED review from a user
  with write access or more (input `approved-bot-authors`, default
  `dependabot[bot]`; CodeRabbit skips them as a bot's; a new push needs a new
  approval; maintainer decision of 2026-12-09, #1230). A rate
  limit, a skipped review ("Auto incremental reviews are disabled" after a
  new push) or a review of an older head is no pass: the gate waits 30
  minutes, then fails with CodeRabbit's reason and one comment on the head;
  comment `@coderabbitai review` (after a rate limit, once it resets) and,
  once the head is reviewed, re-run the failed job (maintainer decision on
  #507, 2026-12-02; until then it passed, #294). In a merge group it passes
  at once. Where
  `review / coderabbit` is in `[settings]` `required_checks`, auto-merge and
  the queue wait for the review by themselves, org-bot's PRs included. Since
  2026-11-12 it is required in every adopting repository (applied by
  `repo-settings`), so there auto-merge may be enabled when the PR opens;
  where it is not listed in the live rules yet, the rule above still holds.
- **Only the required checks gate a merge.** They are the ones in the
  repository's `[settings]` `required_checks` (live:
  `gh api 'repos/{owner}/{repo}/rules/branches/main'`). A red or pending
  report-only check (Codecov, SonarQube Cloud, Scorecard) is read and
  triaged, never a reason to hold a PR whose required checks are green
  (GitHub then reports the merge state `unstable`, which is mergeable).
  `dco` is report-only too, but a red `dco` on an outside contributor's
  commit still holds the PR until that author signs off (Outside
  contributions); on a member's or the org bot's PR it passes without
  checking (#586).
- `Closes #N` in a PR body closes the issue on merge; write `Part of #N` while
  acceptance criteria remain open.

### AI review findings

CodeRabbit reviews every PR but the bots' own (above). Its finding is a claim, not a verdict: a reviewer
can be wrong, and one that withdraws a finding after evidence did its job.

- **Verify first.** Check each finding against the code at the PR's head, and a
  claim about an external tool by running that tool.
- **Then fix it, or answer with the evidence** (the code line, the command and
  its output) on the thread, and resolve the thread. No thread is resolved
  without an answer or a fix, and none is unread at the merge.
- **A major finding** is fixed in the PR, or moved to an issue that records its
  acceptance criteria and is named on the thread.
- **A minor or optional one** may be answered without a push, or fixed in the
  next PR: each push needs a new review of the head.
- **Never lower a gate** (a threshold, a check, a skipped test) to satisfy a
  finding or to get around one.


### OMNeT++ and INET bugs (RCAPA)

A defect in upstream OMNeT++ or INET (the simulator and its model framework,
not our code), or an investigation of one, gets an **RCAPA ticket** as an
ns-3 bug does (maintainer decision 2026-12-08, swarm-routing/.github#1197;
swarm-routing/sim-tools#487), in **swarm-routing/sim-tools** first, before
investigating: `[rcapa] OMNET-NNN ...`, opened from the form *OMNeT++/INET bug
(RCAPA)* (`ISSUE_TEMPLATE/rcapa-omnet.yml`: labels `rcapa`, `verification`;
there is no `ns3-upstream` or `ns3` label on it, and the ns-3 bugs badge does
not count it) or, through the API, with `python3 -I tools/rcapa/rcapa.py open
--repo sim-tools auto "<short description>" --kind omnet`. `rcapa.py log`,
`steps` and `doc` work on it as on an `NS3-NNN`. The register is sim-tools'
`docs/omnet-bugs.md` (the index, one row per `OMNET-NNN`) and
`docs/omnet-rcapa/` (one RCAPA per bug); a patch to OMNeT++ or INET lives in
sim-tools' `omnetpp/patches/`. Every workaround links its `OMNET-NNN` ID. No
upstream route is decided for OMNeT++ or INET: a session drafts the report on
the ticket and never posts upstream, and the maintainer files it (the ns-3
bridge, swarm-routing/ns3-upstream-report, carries ns-3 reports only). The
ticket stays open until a release we run carries the fix.

### Tests

The test policy of every org repository (a repository's own CONTRIBUTING may
add to it, never take away):

- **A change that adds or changes behaviour carries a test**, in the same PR:
  a `feat` adds the test that shows the new behaviour; a `fix` starts with a
  reproducing test that fails before the fix and passes after it; a
  `refactor` or `perf` keeps the existing tests passing before and after
  (AntHocNet golden rule 7, the org's Working defaults). A protocol's
  `core/` logic is tested in `core/test/`, a Python tool by its `--self-test`
  or `test_*.py`, a Go tool by `go test`, a workflow by its self-test
  workflow.
- **Changes with no behaviour need none**: docs, comments, CI settings, a
  release bump. Say so in the PR's Verification ("no behaviour change").
- **The PR template's checklist line** asks for it, and a reviewer (CodeRabbit
  included) asks for the test when it is missing.
- **Never a test written for a number.** A test checks behaviour someone
  relies on. bestpractices.dev's `tests_are_added` is read from the merged
  `feat`/`fix` PRs (OpenSSF Best Practices below); it follows this policy, it
  does not replace it (#635).

## Dependencies

How one org repository builds on another's code (swarm-routing/swarm-adapter-ns3#134,
maintainer decision 2026-11-14). Every protocol's `core/` builds on swarm-core's
`core/` (swarm-routing/swarm-core), and its ns-3 module on swarm-adapter-ns3
and ns3-tools' `routing-bench`.

### A release lock, not a commit pin

A consumer names a **release** of its dependency, never a moving ref:

- **The lock.** `swarm-core.lock` at the repository root names one swarm-core
  release: `SWARM_CORE_REPO`, `SWARM_CORE_TAG`, `SWARM_CORE_COMMIT` (the commit
  the tag names), `SWARM_CORE_VERSION`, `SWARM_CORE_ASSET` and
  `SWARM_CORE_SHA256` (the asset's line in the release's `SHA256SUMS`). Every
  value is read from the release by `tools/checks/release_lock.py render`,
  never typed. `core/CMakeLists.txt` reads the lock and fetches the asset with
  CMake `FetchContent` `URL` + `URL_HASH`, `SOURCE_SUBDIR core`,
  `DOWNLOAD_EXTRACT_TIMESTAMP FALSE` (CMake 3.24+), so a wrong or replaced
  tarball fails the configure step. `make dist` ships the lock with the
  release asset.
- **Where swarm-core releases.** swarm-core releases from its own repository,
  swarm-routing/swarm-core, since v2.0.0 (swarm-routing/swarm-core#10,
  #691); swarm-routing/swarm-adapter-ns3 keeps the releases up to `v1.0.0`
  and releases the ns-3 module. A lock with `SWARM_CORE_REPO` on
  swarm-adapter-ns3 (or its old name, ns3-swarm-core) counts any
  swarm-core release as newer, whatever its version (`release_lock.py`
  `MOVED`), so the bump moves it across and no lock goes back. That bump
  writes `SWARM_CORE_REPO=swarm-routing/swarm-core` and moves `core-deps`
  and the Makefile's include-check fetch to swarm-routing/swarm-core; the
  ns-3 CI's and a benchmark cell's `dependencies: swarm-core=…` keep naming
  swarm-adapter-ns3: from then on, its newest release whose own
  `swarm-core.lock` names the protocol's swarm-core release (adapter `v2.0.0`
  for swarm-core `v2.0.0`; the ns-3 CI takes its tag, a benchmark cell its
  commit, both read from the adapter's tags). `swarm-core / pin` reports a
  line on another ref as stale once such an adapter release exists, and
  org-bot's `swarm-core-pin` bump moves it, with the lock or alone; while no
  adapter release ships the lock's swarm-core, the line stays and only
  `@main` outside `canary-dependencies:` is refused.
- **`core/` and `ns3/` build on one swarm-core release** (#930). A
  protocol's `core/` takes swarm-core from its lock, its ns-3 module links
  the swarm-core of the swarm-adapter-ns3 release its `dependencies:` names
  (`${libswarm-core}`). So the swarm-adapter-ns3 release each ns-3 CI and
  benchmark-cell line names (tag or commit) must carry its own
  `swarm-core.lock` naming the protocol's lock's swarm-core tag; a line on an
  adapter release built on another swarm-core (or on one from before the
  move, which has no lock) fails `swarm-core / pin` on every event, a hard
  finding, not a stale one. A new swarm-core release that no adapter release
  ships yet holds the bump: org-bot's `swarm-core-pin` leaves the lock where
  it is and says so (the check reports the newer release as stale only), and
  moves the lock and the ns-3 lines together once the adapter release on it
  is out.
- **Where the release is named.** The `Makefile` (`SWARM_CORE_REF`, the include
  check's fetch) and the ns-3 CI's `dependencies:` name the lock's tag
  (`reusable-ns3-ci.yml` clones with `git clone --branch`, which takes a tag,
  not a commit). `core-deps` (rule 1 pins the licence boundary by commit) and a
  benchmark cell's `dependencies:` (`reusable-benchmark-cell.yml`'s build mode
  checks out a commit, #409) name the commit the tag names (the check also
  accepts the tag on a `core-deps` line: the lock ties the two together). ns3-tools'
  `routing-bench` is named by an ns3-tools release tag in `dependencies:`.
- **The canary.** `canary-dependencies:` of `reusable-ns3-ci.yml` names the same
  dependencies at `@main`: one non-blocking leg on push, schedule and dispatch,
  never on a pull request (#411). A red canary on `main` means the next release
  of a dependency needs work here; it never blocks a merge. Org-bot's hourly
  `canary-watch` keeps a ticket open for it (#1471). AntHocNet has no
  canary leg: it does not call `reusable-ns3-ci.yml` and builds from its
  release locks (maintainer decision 2026-11-16, #411).
- **Development against an unreleased dependency.** `-DSWARM_CORE_DIR=<checkout>/core`
  builds `core/` on a local checkout instead of the lock; nothing committed
  names it.
- **The commit pin it replaces.** Before the lock, `core/CMakeLists.txt` set
  `SWARM_CORE_REF` to a swarm-core commit fetched with `GIT_REPOSITORY` +
  `GIT_TAG`, and the `swarm-core / pin` check went red whenever swarm-core
  `main` changed `core/`, blocking every protocol PR until a bump (rule 1,
  #208). A repository without `swarm-core.lock` is still checked that way.
  ARA, BeeAdHoc, Termite and HOPNET consume releases since swarm-core v0.3.0;
  AntHocNet pins no swarm-core yet.

### Checks

- **`swarm-core / pin`** (`reusable-swarm-core-pin.yml`,
  `tools/checks/check-swarm-core-pin.py`): with a lock, it verifies the lock
  against the release (tag, commit, asset and SHA256), checks that the
  `Makefile` and the ns-3 CI name the tag, a benchmark cell's dependency the
  commit and `core-deps` the commit or the tag, and reports a newer
  swarm-core release (#586): on a PR or a merge group as a warning (the
  check passes: a release never turns an unrelated PR red), on `main` as a
  failure only while org-bot's bump PR is open (its branch
  `org-bot/swarm-core-pin` exists), a warning before that. A pin the files
  disagree on, a lock that does not verify, or an ns-3 line on an adapter
  release built on another swarm-core than the lock's (#930), fails on every event
  (`--stale fail|warn|bump-pr`; a local run fails on all of it). Between
  releases nothing moves. In vcpkg mode
  (a root `vcpkg.json` depending on `swarm-core`) it also checks that
  `core/CMakeLists.txt` finds the package instead of reading the lock, that
  the `overrides` entry pins the lock's version, and that the
  `vcpkg-configuration.json` baseline is a commit on the registry's `main`
  whose `versions/baseline.json` holds that version and port-version. In the
  ns-3 adapter's layout (swarm-routing/swarm-adapter-ns3#258: no `core/`, the
  root `CMakeLists.txt` reads `swarm-core.lock`) the lock is the whole pin:
  the check reads the root `CMakeLists.txt`, wants no `core-deps`, and
  org-bot's bump PR moves the lock alone. A root vcpkg consumer
  (swarm-routing/swarm-routingd, #958: no `core/`, the root `CMakeLists.txt`
  finds the package, the root `vcpkg.json` and `vcpkg-configuration.json` pin
  it) is checked as vcpkg mode on the root `CMakeLists.txt`, wants no
  `core-deps`, and org-bot's bump PR moves the lock, the override and the
  baseline. A repository runs the check by
  calling `reusable-swarm-core-pin.yml` from its own workflow (not an
  org-managed file).
- **The moving-ref check** (`tools/protocol-review/check_invariants.py`, the
  `protocol-review` skill): on the lines a diff adds, a CMake `GIT_TAG` that is
  not a literal `vX.Y.Z`, a git `FetchContent` of a swarm-routing repository
  (instead of the lock's `URL` + `URL_HASH`), or a workflow `dependencies:` ref
  that is neither a release tag nor a 40-hex commit (#414). It warns by
  default; `[review] moving_refs = "fail"` in `.github/org-sync.toml` makes it
  fail, set in the PR that switches a repository to its lock. A moving ref
  belongs in `canary-dependencies:`.
- The org-managed AGENTS.md section `dependencies` (`templates/agents/dependencies-lock.md`,
  `dependencies-pin.md`, `dependencies-vcpkg.md`, `dependencies-adapter.md`,
  `dependencies-vcpkg-adapter-lock.md`) states which a repository uses;
  org-sync picks the text by the presence of `swarm-core.lock` and of a root
  `vcpkg.json` depending on `swarm-core` (vcpkg mode, below), takes the
  adapter text where the root `CMakeLists.txt` reads the lock and there is no
  `core/` (swarm-adapter-ns3's layout, swarm-routing/swarm-adapter-ns3#258), and
  the two-lock text in vcpkg mode with a root `swarm-adapter-ns3.lock` beside
  `swarm-core.lock` (AntHocNet, swarm-routing/AntHocNet#1218).

### Bumping

Never by hand. org-bot moves every release lock: `swarm-core.lock` with its pin
lines (task `swarm-core-pin`, below) and any other root `<name>.lock`, such as
AntHocNet's `ns3-tools.lock`, with `release_lock.py bump --write` (task
`release-lock`, hourly, daily and on each `org-release` event, #478): the tag,
the commit, the version and each asset's sha256 read from the new release, one
PR on `org-bot/release-lock`. The entries of `benchmark-cell.yml`'s
`dependencies: |` that name a moved lock's repository move to its commit
(#1379); one at a commit the lock did not have fails the task for that
repository, for a person. The consumer's CI judges that PR like any other,
and the merge queue lands it only when green: a release that changes what a
gate compares (a `##CONFIG##` or `##PERF##` line) waits there for a person. A
hand PR is needed only when the release renamed or dropped an asset the lock
names (the task then fails that repository and says so), together with the
consumer's code that names it; org-bot leaves a lock alone while an open hand
PR changes it. When a newer swarm-core release is out, `swarm-core / pin` warns
(and turns `main` red once the bump PR is open) and org-bot's `swarm-core-pin` task runs `check-swarm-core-pin.py --bump`:
it writes the lock from the new release and moves the old tag to the new tag
and the old commit to the new commit on the pin lines only, then opens one PR
on `org-bot/swarm-core-pin` (#208, #407). To check or reproduce it locally,
with this repository checked out next to the consumer:

```bash
python3 -I ../.github/tools/checks/release_lock.py verify swarm-core.lock
python3 -I ../.github/tools/checks/check-swarm-core-pin.py          # the check as CI runs it
python3 -I ../.github/tools/checks/check-swarm-core-pin.py --bump   # what org-bot would write
python3 -I ../.github/tools/checks/release_lock.py latest swarm-core.lock      # locked vs newest release
python3 -I ../.github/tools/checks/release_lock.py bump ns3-tools.lock        # what release-lock would write (--write writes it)
# write a lock for the newest release (a switch PR; a bump keeps the lock's header comment)
tag=$(gh api repos/swarm-routing/swarm-core/releases/latest --jq .tag_name)
python3 -I ../.github/tools/checks/release_lock.py render --prefix SWARM_CORE \
    --repo swarm-routing/swarm-core --tag "$tag" --asset 'swarm-core-{version}.tar.gz' \
    > swarm-core.lock.new && mv swarm-core.lock.new swarm-core.lock
```

`render` prints the lock on stdout and refuses a tag that is not a release with
a `SHA256SUMS` line for the asset, so a failed run leaves the old lock in place.

A switch from the commit pin to the lock is one PR per repository: write the
lock with `render`, replace the git `FetchContent` with the lock reader, move
the Makefile, `core-deps`, the ns-3 and benchmark dependencies as above, add
`canary-dependencies:`, set `moving_refs = "fail"`, add the lock to `make dist`,
and update AGENTS.md (swarm-routing/ARA#159 is a worked example). The next
step is vcpkg mode, below.

### vcpkg mode: `core/` from the published port

Maintainer decision 2026-11-16 (#489): an org repository's `core/` takes
swarm-core **through vcpkg** in manifest mode, so every PR also tests the port
an outside consumer installs (the registry, below). The ns-3 build keeps the
release tag: it runs in the org's ns-3 image, not on the registry's `ns3` port.

- **The files.** At the repository root, `vcpkg.json` depends on
  `swarm-core` and pins it with an `overrides` entry (version and
  `port-version`: the version is explicit, never only a `version>=` minimum);
  `vcpkg-configuration.json` takes swarm-core from
  swarm-routing/vcpkg-registry at a `baseline` commit of its `main` (the
  port's version and its release asset's SHA512: reproducible as the lock is)
  and vcpkg's helper ports (`vcpkg-cmake`, `vcpkg-cmake-config`) from the
  `builtin` registry at a microsoft/vcpkg commit. Both files are JSON written
  as `json.dumps(indent=2)` writes it, since org-bot rewrites them so.
- **The CMake.** `core/CMakeLists.txt` calls `find_package(swarm-core CONFIG
  REQUIRED)` (the installed package, swarm-routing/swarm-adapter-ns3#137, target
  `swarm::core`) and reads no lock; with the vcpkg toolchain file it gets the
  port, with `CMAKE_PREFIX_PATH` any install. As the manifest is at the root,
  it sets `VCPKG_MANIFEST_DIR` to `..` before `project()` when the caller did
  not. `-DSWARM_CORE_DIR=<checkout>/core` stays the development override.
- **The lock stays**, as the record of the release the ns-3 build uses: the
  `Makefile`, the ns-3 `dependencies:` and `core-deps` name its tag and
  commit as above, and `make dist` ships it.
- **The CI job.** `swarm-routing/.github/.github/actions/setup-vcpkg`
  (an org composite action, pinned by commit as the reusable workflows,
  ADR-0004): vcpkg at a
  pinned microsoft/vcpkg commit (its `vcpkg-commit` input; the configuration's
  `builtin` baseline is fetched beside it, one shallow fetch each), and
  vcpkg's binary cache on the org's GitHub Packages NuGet feed
  (`https://nuget.pkg.github.com/swarm-routing/index.json`, through mono,
  which the action installs). The job asks `permissions: packages: write`
  for `GITHUB_TOKEN`, no secret; on a fork PR the cache is read-only. The
  action's commands carry their own `timeout`; the caller caps the step with
  `timeout-minutes` (rule 5). Its `toolchain` output is the
  `-DCMAKE_TOOLCHAIN_FILE` value.
- **One swarm-core per repository.** `swarm-core / pin` (vcpkg mode, see
  Checks) fails unless the override pins the lock's version and the registry
  baseline holds exactly that version and port-version, so the `core/` and
  ns-3 builds never take two swarm-core releases.
- **Bumping.** org-bot's `swarm-core-pin` task moves the lock, the pin lines,
  the override and the registry baseline in one PR, once the registry's
  `main` holds the new release (its port PR, opened by the release, merged);
  until then it opens nothing and the check stays red, as in lock mode.
- **The switch** is one PR per repository: the two vcpkg files, the CMake
  above, the core job on `setup-vcpkg` (core tests identical before and
  after), `make core-test` on `VCPKG_ROOT`, AGENTS.md through org-sync.
  swarm-routing/ARA is the pilot; the site's WebAssembly build follows
  (swarm-routing/swarm-routing.github.io#153).

### Outside the org: the vcpkg registry

A project outside the org takes the simulator-free C++ cores and the ns-3
modules from the org's vcpkg git registry,
[swarm-routing/vcpkg-registry](https://github.com/swarm-routing/vcpkg-registry)
(epic #436, maintainer decision 2026-11-15). In-org repositories move onto it
too, in vcpkg mode (above, #489), so a broken port is found by our own CI
first; the site's WebAssembly build follows
(swarm-routing/swarm-routing.github.io#153).

- **What is a port.** One per released core, in the registry's `ports/`:
  `swarm-core` and each protocol's `<name>-core`, a CMake package (imported
  target `<name>::core`, Q-Swarm's `qswarm::core`;
  `find_dependency(swarm-core)`). A new core waits in the registry's
  `templates/` until its repository's first release, which moves it. Two
  ns-3 modules are ports too, on the `ns3` port and for `x64-linux` only:
  `swarm-adapter-ns3` and `sim-tools-ns3` (#881). Each port downloads a
  published release asset and checks it by SHA512; CI installs every core on
  `x64-linux` and `wasm32-emscripten` and builds a `find_package` consumer.
- **Using it.** The registry in the consumer's `vcpkg-configuration.json`
  (next to a default registry with its baseline), the port in `vcpkg.json`,
  then the package with vcpkg's toolchain file: `find_package(<name>-core
  CONFIG REQUIRED)` for a core, `find_package(swarm-adapter-ns3 CONFIG
  REQUIRED)` (target `ns3::swarm-core`) or `find_package(sim-tools-ns3 CONFIG
  REQUIRED)` (target `ns3::routing-bench`) for a module. Its
  `vcpkg-configuration.json` (each baseline a commit the consumer
  chooses and moves on purpose):

  ```json
  {
    "default-registry": {
      "kind": "git",
      "repository": "https://github.com/microsoft/vcpkg",
      "baseline": "<a microsoft/vcpkg commit>"
    },
    "registries": [
      {
        "kind": "git",
        "repository": "https://github.com/swarm-routing/vcpkg-registry",
        "baseline": "<a commit of the registry's main>",
        "packages": ["swarm-core"]
      }
    ]
  }
  ```

  `packages` names every port that this registry supplies, dependencies
  included: a protocol core also needs `swarm-core`, `sim-tools-ns3` needs
  `ns3`, and `swarm-adapter-ns3` needs `ns3` and `swarm-core`.

  Before a library's 1.0 any minor may break its API, so the consumer pins
  the version with `overrides` in `vcpkg.json`
  (`"overrides": [{ "name": "swarm-core", "version": "0.4.0" }]`; a
  `version>=` constraint is only a minimum).
- **How a port is bumped.** Never by hand-typed hashes. A repository that
  releases a C++ library passes `vcpkg-ports: <port> ...` to
  `reusable-release.yml` (#439); after publish its `vcpkg` job runs the
  registry's `tools/port_bump.py bump --port <port> --tag vX.Y.Z` (the asset
  named in the portfile, checked against the release's `SHA256SUMS`, its
  SHA512, the version, the git-tree, `versions/`) and the org bot opens or
  updates the PR from `bot/vcpkg-<repository>` with auto-merge on, so the
  registry's merge queue lands it once its required checks pass (#461; a
  refusal is a warning in the job, and then a person merges it). For a
  missed release a person runs the same command and opens the PR.

### One simulator image and harness: `ns3-image.lock`

Maintainer decision 2026-12-08 (#1197, epic #1205): every protocol runs its
registered and published campaigns on one shared ns-3 image and one
routing-bench commit, whatever the protocol. `ns3-image.lock`, at the root of
this repository, is the pin, written by `tools/checks/ns3_image_lock.py`
from the registry and the harness's release, never typed:

- `NS3_VERSION`, `NS3_IMAGE_REPO` and `NS3_IMAGE_PATCHES`: the ns-3 release,
  the image (`ghcr.io/swarm-routing/ns3-dev`) and the sim-tools `NS3-NNN`
  patches it carries (`none` today), read from the image's labels;
- `IMAGE_<PROFILE>_DIGEST` and `IMAGE_<PROFILE>_REVISION`: for `OPTIMIZED`
  (campaigns), `DEBUG` and `SANITIZED` (CI), the digest of the index the
  `<ns3>-<profile>` tag names and the sim-containers commit that built it;
- `IMAGE_<PROFILE>_TAG`: the immutable tag that names that digest,
  `<ns3>-<profile>-<sha7>` or a rebuild's `...-<sha7>-r<run id>-<attempt>`,
  found in the registry by the digest. Read the tag here, never rebuild it from
  the revision; `bump` refuses an image that has none. A lock written before
  the key has none of the three (swarm-routing/sim-containers#364);
- `ROUTING_BENCH_TAG`, `ROUTING_BENCH_COMMIT` and `ROUTING_BENCH_VERSION`: the
  sim-tools release the harness is (v1.1.3 or later: the NS3-001 guard) and
  the commit its tag names;
- `ROUTING_BENCH_BUILD_COMMIT`: the commit the cells build. It is the
  release's commit, or a later commit of sim-tools until a release carries it;
  `bump` moves it to the release's commit as soon as a release does.

A bug found on a new image gets its RCAPA first (`NS3-NNN` in sim-tools), its
fix in sim-tools (`ns3/patches/NS3-NNN/`) and a patched base image from
sim-containers; the lock then moves to that image's digest. A protocol
repository never edits the lock: org-bot's `ns3-image-pin` task moves each
repository's pins to it and `ns3-image / pin` checks them (#1207).
`ns3_image_lock.py verify ns3-image.lock` checks the lock against the
registry and the repository, read-only.

A repository's pins on the lock are three (#1207):
- the routing-bench line of `.github/workflows/benchmark-cell.yml`
  (`routing-bench=<ROUTING_BENCH_REPO>@<ROUTING_BENCH_BUILD_COMMIT>:...`), which
  every cell of every plan builds;
- the `image:` of the change-test template plan
  `tools/bench/campaigns/smoke.yaml` (`<NS3_IMAGE_REPO>@<IMAGE_OPTIMIZED_DIGEST>`);
- AGENTS.md's mentions of the two.

Plan files already on `main` are the record of what ran, and nothing moves
or checks them. `cmd/ns3-image-pin` reads and moves the pins:
- **org-bot's `ns3-image-pin` task** runs it with `--bump --write`, daily and
  on every push that changes the lock. It opens one PR per repository on
  `org-bot/ns3-image-pin`, updated in place when the lock moves again.
- **The `ns3-image / pin` check** (`reusable-ns3-image-pin.yml`; org-sync
  renders its caller into every repository with `benchmark-cell.yml`) fails
  a PR that adds a plan file not naming the locked image, or one whose cells
  would build a harness off the lock.
- **A stale template pin** is a warning on a PR or merge group. On `main` it
  is red only while the bump PR is open, as `swarm-core / pin` handles it
  (#586).

A repository with no cell workflow has nothing to pin. AntHocNet, with its
own `ns3-tools.lock`, moves by release.

**A new ns-3 release starts the benchmark runs.** When a push to `main` raises
the lock's `NS3_VERSION`, `ns3-release.yml` sends `ns3-release` with the locked
campaign image to swarm-routing/benchmarks, which reruns every admitted
protocol. A new image of the same release starts nothing
(swarm-routing/sim-containers#93).

**The image check** (`ns3-image-check.yml`, `cmd/ns3-image-check`; #1208)
runs before a new campaign image is accepted. It runs on a pull request that
changes the lock's `IMAGE_OPTIMIZED_DIGEST`. On any other pull request, on a
merge group and on a fork's PR it reports green with nothing run. For each
protocol repository that has `benchmark-cell.yml` and
`tools/bench/campaigns/smoke.yaml` and no `ns3-tools.lock`, it:

1. derives an image-control plan from the smoke plan: arms `old` (the locked
   image, the control) and `new` (the candidate), one commit (the
   repository's `main`), the smoke's cells and seeds (20 paired per cell), and
   `isolates: image`, or `isolates: ns3` when the ns-3 release moves too;
2. costs it before anything is dispatched. `ns3-campaign plan`'s estimate
   (cost.py's fit, one curve per arm over nNodes and time) is seeded by
   `ns3-image-check seed`: the repository's committed cells whose
   `##CONFIG##` matches a smoke cell and whose `##ARGS##` sets the same
   protocol attributes (an A/B's switched-on arm prices itself, not the
   smoke), else the smoke cells the newest
   earlier check collected and kept in its artifact (7 days), else every committed cell,
   so an anchor cell prices the smoke only when neither earlier source has a
   cell of its shape, or while the pinned ci-tools image has no `seed`
   (both seed every committed cell, as before) (#1247; `budget.txt` names
   the source). The estimate is summed against
   `BUDGET_MINUTES` per repository (120; a repository whose smoke costs more
   gets its own in `BUDGET_OVERRIDES`, by the maintainer's decision: BeeAdHoc
   240), and an estimate over that, or a job of unknown cost, refuses the run;
3. runs it in the repository with the bot's token and sim-tools'
   `ns3-campaign`: `dispatch --wait`, `collect`, `verdicts`. The tool has its
   own pin, `CAMPAIGN_COMMIT` in the workflow, so a fix of it moves neither the
   lock nor the harness the cells build;
4. reads `new` against `old` for every cell and protocol. A dPDR or d_NRL 95 %
   interval that excludes zero is a move.

The verdict lines go into one comment on the PR. A move fails the required
check `ns3-image check`, which blocks the bump, and opens an `NS3-NNN` RCAPA ticket
in swarm-routing/sim-tools (`rcapa.py open`, one per candidate digest). The
fix then goes into sim-tools' `ns3/patches/`, sim-containers builds a
patched base image from it, and that image's own bump PR is checked again. A
run refused by the budget, or a cell that did not run, also fails the check,
and nothing is opened: the bump waits until the check has run.

### Action pins

Every third-party action is pinned by commit SHA with its `# vX.Y.Z` comment
(invariant 8), and the pins move without a hand edit (#773; maintainer
decision 2026-11-22):

- **Here first.** This repository's `.github/dependabot.yml` watches
  `github-actions` in `.github/workflows/` and `.github/actions/*/`, weekly,
  every action in one pull request. Dependabot does not scan `templates/`, so
  the pins org-sync renders into every repository are kept equal to this
  repository's own by `cmd/action-pins`: the lint job fails when a
  `uses: <action>@<sha>` under `templates/` names another commit or version
  than `.github/workflows/` uses for the same action, or an action no workflow
  here uses (nothing would bump it), and prints the fix,
  `go run ./cmd/action-pins --write .`. org-bot's `action-pins sweep`
  commits that fix onto Dependabot's pull request here, so the one pull
  request moves every pin, templates included. Our own workflows and actions
  (`swarm-routing/.github/...`) are not Dependabot's: they follow
  `.github/org-sync.lock` (ADR-0004).
- **Then everywhere.** Once that pull request merges, org-bot's next org-sync
  refresh pull request (one window a day, #464) carries the new pins into each repository's
  org-managed files, the ones whose first line is
  `# Managed by swarm-routing/.github tools/org-sync`.
- **A consumer's own workflows** stay its Dependabot's (the seeded
  `.github/dependabot.yml`, monthly). Dependabot cannot exclude a file, and
  ignoring an action would also stop the bumps of the repository's own
  workflows, so a consumer's Dependabot may still propose a bump in an
  org-managed file, which fails `check / org-sync`. The same sweep handles it:
  a pull request that edits only org-managed files is closed as superseded,
  with a comment; one that also bumps the repository's own workflows gets
  `@dependabot rebase` once the repository's default branch holds the managed
  files as the pull request would make them (the refresh landed), so the
  rebased pull request touches only its own files. Each pull request is acted
  on once per head commit.

## Languages

Which language a piece of code is written in follows what it is
([ADR-0002](docs/adr/0002-pipelines-are-go.md), maintainer decision
2026-11-16):

- **Pipelines are Go.** Code a workflow runs (a check, a gate, a bot task, a
  release step) is written in Go; Python only where no reasonable Go option
  exists, with the reason in the PR. The existing Python pipeline tools move
  one at a time, each port proving byte-identical output with the Python
  version on the same fixtures (epic #531); none moves in bulk.
- **Skill scripts stay Python** by default; a skill may call a Go tool.
- **REST first; GraphQL only in `project-sync`.** Agent sessions and the
  org's tools call GitHub's REST API (or the MCP server). The one exception
  (maintainer decision on #541, 2026-11-17) is org-bot's `project-sync`
  pipeline, which may call GraphQL with the org App's token, because the
  Projects v2 project, its field options and its views are not fully in
  REST; its queries and mutations live in `internal/projectsync`, covered by
  its tests against a fake API, with a dry run that prints the diff
  ([ADR-0002](docs/adr/0002-pipelines-are-go.md) "GraphQL in project-sync").
- **swarm-routing/sim-tools stays Python + C++**; protocol cores and ns-3
  modules stay C++.

A Go module follows the org's conventions:

- module path `github.com/swarm-routing/<repo>`; `go.mod` carries a `go`
  line and a `toolchain` line naming one released Go version, which CI and
  any image build use;
- `cmd/<tool>/` holds each command (package `main`, thin), `internal/` the
  logic, `testdata/` the fixtures beside their tests; no `pkg/`;
- `go test ./...` is the self-test: fixtures in `testdata/`, a fake GitHub
  as an `httptest` server, what a Python tool's `--self-test` does;
- the golden rules apply: deterministic output wherever it is read or
  compared (sorted iteration, no wall clock in an output), bounded
  structures, the licence header of rule 1 (`//` comments); standard library
  first, a third-party module only with a reason in the PR;
- builds are `CGO_ENABLED=0 go build -trimpath`.

CI is `.github/workflows/reusable-go-ci.yml` (build, gofmt, go vet,
staticcheck, govulncheck, `go test -race` with coverage, report-only:
the Go profile for SonarQube Cloud, Cobertura for `reusable-codecov.yml`),
with `actions/setup-go` pinned by SHA and the version from `go.mod`'s
`toolchain` line, never a container. A Go tool that runs from an image is
built multi-stage on a digest-pinned `golang` image into a digest-pinned
`gcr.io/distroless/static-debian12:nonroot` runtime, under the gates of the
org's other images ([Images](#images); ADR-0002 "The image rule").

## Documentation standard

Every repository documents itself the same way, so a researcher or a new
developer finds the same things in the same places (#1043,
[ADR-0007](docs/adr/0007-one-documentation-standard.md)). The standard is
[`docs/documentation-standard.md`](docs/documentation-standard.md); in short:

- **README:** the opening says what the project is, then `## Status`,
  `## Quick start`, `## How it works`, `## Configuration` (protocols,
  adapters, cores) and `## Documentation`, in that order, before the
  repository's own sections and the managed ones. At most 200 lines of its
  own.
- **`docs/`:** fixed names: `README.md` (the map), `architecture.md` (every
  class and port with its file), `configuration.md` (one row per parameter:
  default, unit, source), then the pages the sections below already
  require (`development.md`, `install.md`, `fidelity.md`, `roadmap.md`,
  `adr/`, `rcapa/`). The glossary is `CONTEXT.md`'s `## Glossary`.
- **Figures:** Mermaid in the Markdown first; else an SVG in `docs/img/`
  with its source next to it; a PNG or WebP only for a screenshot or a
  generated plot. No figure without a source or a row in
  `docs/img/README.md`; regenerate, never hand-edit.
- **For researchers:** every concept links its paper by DOI (from
  `docs/references.bib`), every class names its file, every parameter is in
  one table.

A repository's profile (`protocol`, `adapter`, `core`, `tooling`, `site`,
`data`) follows its org-sync kind; `[docs] profile` in
`.github/org-sync.toml` overrides it. org-sync seeds the stubs of
[`templates/docs/`](templates/docs/) where they are missing (the docs map
everywhere, architecture and configuration for protocol, adapter and core)
and a new repository's README from its profile's skeleton in
[`templates/readme/`](templates/readme/); an existing README takes the
skeleton by hand. A page still opening with its stub comment is reported
as unwritten. `tools/docs-review/check_docs.py` reports the
standard in its `standard` area, every finding a warning; a check becomes
a failure only by its own PR, after every repository's gap issue for it is
closed.

## Developer guide

Every repository has `docs/development.md`, the page a newcomer starts from
(#490): the tools to install and their versions, how to get the code and its
dependencies, how to build, test, run and lint it, the Docker images and dev
containers, what each CI workflow checks and which checks are required, how
a release is cut (a link to [Cutting a release](#cutting-a-release)) and the
known pitfalls. It has the `##` sections of
[`templates/development.md`](templates/development.md) (org-sync seeds it in a
new repository; from then on it is the repository's own), in that order:
Prerequisites, Get the code, Dependencies, Build, Test, Run, Docker and dev
containers, Lint and format, CI map, Release, Troubleshooting; a repository
may add its own sections and `###` subsections, and a section with nothing to
say keeps one sentence saying so. Every command in it is one that runs today,
copied from CI, the Makefile or AGENTS.md "Build & verify"; a step only CI
can run names its workflow. AGENTS.md keeps what an agent needs and points
here for the rest.

The README links it through org-sync's managed `develop` section (the
"Develop" heading, `templates/readme-develop.md`), placed before the first
of Contributing, Epics or Licence. `tools/docs-review/check_docs.py` fails
when the guide is missing, lacks a standard section, has them out of order
or the README does not link it.

## Class documentation and install guide

Every repository that ships C++ (org-sync kind `protocol` or `c-cpp`) has the
same two user-facing documents (maintainer decision 2026-11-24, #881):

- **The class documentation**, built by Doxygen from one Doxyfile:
  `docs/api/Doxyfile` (org-sync seeds it from
  [`templates/api/Doxyfile.in`](templates/api/Doxyfile.in); a repository
  whose Doxyfile lives elsewhere names it with `doxyfile` in
  `.github/org-sync.toml`, as AntHocNet's `api/Doxyfile`). The org-managed
  `.github/workflows/api-docs.yml` builds it on every PR
  (`reusable-doxygen.yml`, report-only: the warning count is in the job
  summary), and the site publishes it at `/<Project>/api/`, built at the
  release the site locks. The Doxyfile keeps the template's settings and
  sets only what is the repository's own:
  - `INPUT`: the public API only: the core's public headers
    (`core/include/<name>/`), the ns-3 module's `model/` and `helper/`
    headers, the adapter's public headers, and the main page. Never tests,
    examples, benchmarks, build output or third-party code (a vendored
    baseline, `aomdv`/`gpsr`): they are not this repository's API.
  - The main page: `README.md`, or `docs/api/mainpage.md` when the README
    is not a good API landing page (AntHocNet's `api/mainpage.md`), set as
    `USE_MDFILE_AS_MAINPAGE` and listed first in `INPUT`.
  - `PROJECT_NAME` is the repository's title; `PROJECT_NUMBER =
    $(PROJECT_VERSION)`, which CI sets from `VERSION`, else the tag;
    `GENERATE_XML = YES` (the site reads it). An own
    `HTML_EXTRA_STYLESHEET` is allowed; no other output settings change.
  - Every public class, function and type has a brief (`///` or `/** */`
    with `JAVADOC_AUTOBRIEF`). The warning count only goes down, toward 0:
    a PR that adds warnings fixes them.
- **The install guide**, `docs/install.md`, seeded from
  [`templates/install/install.md.in`](templates/install/install.md.in) and
  filled in by the repository: its platforms, Linux through vcpkg in
  manifest mode (`vcpkg.json`, `vcpkg-configuration.json`,
  `CMakeLists.txt`), one subsection per simulator release it supports (ns-3
  by version; OMNeT++ once swarm-adapter-omnet ships) with the required
  and optional tools and a complete example install, and troubleshooting.
  Its "Known simulator bugs" section is org-managed and generated from
  swarm-routing/sim-tools `docs/ns3-bugs.md` (`cmd/ns3-bugs`, refreshed by
  org-bot's `ns3-bugs` task) in a repository that builds on ns-3 (every
  protocol, and a C++ repository with `ns3 = true` in its
  `.github/org-sync.toml`); elsewhere it is one line saying the register
  does not apply (#961), and any simulator bugs of the repository's own go
  after the block. It is never typed. Every command in the
  guide runs today, as in the developer guide.

## Outside contributions

Contributions from outside the org are welcome in every public repository:
open an issue first for anything larger than a fix, fork, branch, and open a
PR to `main` (the [Pull requests](#pull-requests) rules apply; CI runs on a
fork's PR once a maintainer approves its workflows, which every outside
contributor's fork PR waits for).

**Inbound = outbound.** A contribution is licensed exactly as the directory it
lands in, by that repository's `LICENSING.md` row: in `core/` and the
standalone tooling (`tools/`, Python CLIs, CI and image scripts) under
`MIT OR GPL-2.0-only`, recipient's choice; everywhere else (ns-3 modules, the
site, docs, data) under `GPL-2.0-only`. A contribution that cannot be offered
under its directory's licence belongs elsewhere or is declined; code from
another project keeps its own licence and lands only where that licence fits,
with its provenance recorded (invariant 1).

**Developer Certificate of Origin.** Every commit certifies the
[Developer Certificate of Origin 1.1](https://developercertificate.org/), whose
full text is in [`DCO`](https://github.com/swarm-routing/.github/blob/main/DCO) at the root of `swarm-routing/.github`, by carrying a
`Signed-off-by` trailer with the commit author's own name and email:

```text
Signed-off-by: Ada Lovelace <ada@example.org>
```

`git commit -s` adds it (name and email must be the commit's author's; case
and extra spaces do not matter). Missed one? `git commit --amend -s --no-edit`
for the last commit, `git rebase --signoff HEAD~N` for the last N, then
`git push --force-with-lease` to your fork's branch. `--signoff` signs as you,
so it fixes only commits you authored; a commit someone else authored needs
that author's own sign-off. The `dco` check (`reusable-dco.yml`, placed in every repository
by org-sync as `.github/workflows/dco.yml`) lists any commit without a
matching sign-off and prints these commands. It checks outside contributors'
PRs only: a PR opened by an org member or collaborator, by anyone with write
access, or by one of the org's bots passes at once with a one-line summary,
since the person who opened it certifies its contents (#586), so `dco` is
never red on our own PRs. On an outside contributor's PR, commits by the
org's members and collaborators are exempt, and so is a commit by a GitHub bot account (a login
ending in `[bot]` or a `…[bot]@users.noreply.github.com` author email, such as
the `github-actions[bot]` release bump commit of `reusable-release.yml`) on a
PR opened by one of the org's bots (the org App `swarm-routing-bot[bot]`,
Dependabot, `github-actions[bot]`) or by a member, collaborator or anyone with
write access. Anyone can write a bot's email into a commit, so a bot-authored
commit on an outside contributor's PR is not exempt: it needs a sign-off like
any other (#368). A merge commit that adds nothing beyond its parents (an
"Update branch" merge) is exempt too; a merge that resolves a conflict with new text or
carries a change of its own needs a sign-off like any other commit.
Maintainer and agent commits are made from the maintainer's own account,
under the licence grant already recorded in AntHocNet ADR-0028. **An AI agent
never adds a `Signed-off-by` trailer**, for the maintainer, for itself or for
anyone else: a sign-off is a person's own certification. Instead, an agent
commit (one whose message carries a `Claude-Session:` trailer) is exempt when
the PR's author is the repository's OWNER, a MEMBER or a COLLABORATOR, or has
write access to it (a private org member shows as CONTRIBUTOR in the PR
event, so the check also asks for the author's permission): the
person who opened the PR certifies its contents by opening it (maintainer
decision, #212). The same commit on an outside contributor's PR is not
exempt; it needs its author's own sign-off, since no one signs off on anyone
else's behalf. So **an agent never pushes to an outside contributor's PR**: a
change is asked of the contributor, or made in a follow-up PR after the merge
(maintainer decision, #288). If someone else pushes to such a PR while it is
in a merge queue, disabling auto-merge does not take it out: remove it from
the queue, and enqueue it again only once `dco` has passed on the new head
(swarm-routing/BeeAdHoc#79).

The sign-off is the recorded grant AntHocNet
[ADR-0028](https://github.com/swarm-routing/AntHocNet/blob/main/docs/adr/0028-core-is-dual-licensed.md)
requires before outside code enters a dual-licensed `core/` ("Provenance is a
gate, not a courtesy"; "A new external contributor to `core/` must agree to
both licences"): DCO clause (a) or (b) states the contributor has the right to
submit the work under the licence indicated in the file, which is its SPDX
line, and clause (d) makes the record public and permanent. No separate
agreement is needed.

**Copyright lines.** Keep the org's copyright line and the SPDX line as they
are; to be named, add your own line beneath the org line:

```cpp
// Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
// Copyright (c) 2026 Ada Lovelace
// SPDX-License-Identifier: MIT OR GPL-2.0-only
```

`cmd/check-headers` accepts any number of such lines as long as
the org line comes first and the SPDX expression is exactly the directory's.

## Automation

A tool that prints repository names masks the private ones, since its log,
step summary or issue is public: a private repository is printed as
`private repository N` (N in the order of the run), its name is scrubbed from
any error (`<private>`), and a `run:` line never echoes a repository name that
a dispatch carries. A Go tool goes through `internal/repomask`; a Python tool
masks the same way; each has a test that a fake private repository's name
never reaches its output (#622).

Two scheduled workflows in this repository keep the org current. Both are dry
runs until their secret is set, and the secrets belong to the maintainer:

| Workflow | What it does | Secret |
|---|---|---|
| `org-bot` (daily, and on every push that changes `templates/` or a generator, the template refresh in one window a day ("The template refresh has one window a day" below, #464); task `swarm-core-pin` also every three hours; on each release's `org-release` repository_dispatch, sent by `reusable-release.yml`'s `notify-org` job and AntHocNet's `release.yml`: `release` for that repository (its `zenodo` concept record included, so a first release's DOI PR opens on its own dispatch), then `release-lock` (and `swarm-core-pin` after a swarm-core release) everywhere, the hourly run staying the backstop, its `zenodo` for releases younger than 14 days, #479, #1407) | Opens one PR per repository when its `## Epics` section (and, here, ROADMAP.md and the profile) or its org-managed files have drifted, or when Zenodo holds a concept its CITATION.cff and `zenodo_concept` do not name yet (task `zenodo`, #232), or when swarm-core `main` changed `core/` since a protocol repository's pin, or, for a repository with a release lock `swarm-core.lock`, when a newer swarm-core release is out (task `swarm-core-pin`, #208, swarm-routing/swarm-adapter-ns3#134: `check-swarm-core-pin.py --bump` rewrites the old commit on the pin lines only, `SWARM_CORE_REF` and the workflows' `core-deps` and ns-3 dependency lines, never recorded results, docs or campaign plans, #407; one PR per repository on `org-bot/swarm-core-pin`, updated in place when swarm-core moves again). A pin bump and a template refresh each keep their own PR (#1119): the pin PR holds only the files `--bump` writes, and one that carried more is rebuilt to them. Neither blocks the other's required check: `check / org-sync` judges a repository at the commit its `.github/org-sync.lock` pins, and `swarm-core / pin` only warns of a stale pin on a PR (#586); before that, every protocol repository deadlocked on the pair on 2026-11-14, and #429 carried both in one PR. Every other release lock (a root `<name>.lock` that `release_lock.py` parses, AntHocNet's `ns3-tools.lock` today) is moved by task `release-lock` when the repository it names has a newer release (#478): `release_lock.py bump --write`, every value read from the release, one PR per repository on `org-bot/release-lock`, updated in place, carrying any template drift too while the template-refresh PR stays open; a lock an open hand PR already changes is left alone, and an asset the release renamed fails that repository for a person. Its PR runs the consumer's CI and merges only through the queue when green. Every hour (task `release`, #430, #465, with `release-lock`): `release-rebuild` dispatches `bump` again where an open `bot/release` PR is behind its base, with the `increment` it records; `release-aftercare` records each release younger than 14 days once Zenodo has it (`docs/roadmap.md`'s shipped block, a `CONTRIBUTING.md`'s version-DOI rows, the archived-releases table here) and posts what `release_check.py after` still finds on the site's `[release-sync]` issue; `release-sync-watch` (the Go tool `cmd/release-sync-watch`, from the `ci-tools` image by digest, #571) dispatches the site's `release-sync.yml` for a release published more than an hour ago that has no `[release-sync]` issue or no green run named for it ("Cutting a release" step 6); in the same job, `vcpkg-watch` (`cmd/vcpkg-watch`, #880) keeps `[vcpkg] <repo> <tag>: port not bumped` open here while a release published 2 hours to 14 days ago has a vcpkg port the registry neither holds nor has an open PR for ("Cutting a release" step 7); and `canary-watch` (`cmd/canary-watch`, #1471) keeps one ticket open in a repository whose dependency canary is red on `main`. Daily (`branch-sweep`, #595), the Go tool `branch-sweep` (`cmd/branch-sweep`, from the `ci-tools` image by digest) deletes the org's stale branches in every unarchived repository: a branch whose PRs are all closed, the newest more than 2 days ago, with no commit since and no open PR using it as head or base, and a `claude/*` or `org-bot/*` branch with no PR and no commit for 7 days; never the default branch, `main`, `bot/release`, `gh-readonly-queue/*`, `release/*` or `releases/*`, a protected branch or a tag; at most 200 a run, each deletion listed in the run's summary. Agents never delete a branch by hand and never ask the maintainer to: they leave it to this task. Hourly, daily and on repository_dispatch `project` (task `project-sync`, #541; each repository's org-managed `epics-changed.yml` sends it when a `release:*`, `rcapa`, `ns3-upstream` or, on such an issue, `priority:*` label changes, or such an issue is closed, reopened, deleted or transferred), the Go tool `project-sync` (`cmd/project-sync`, from the `ci-tools` image by digest) makes the public org Project match `templates/projects/plan.json` ("Where the plan lives"). Concurrency is per job (#748; GitHub keeps one pending run per group, and a newer one replaces it, which is how the push runs starved the schedule on 2026-11-22): the `refresh` job (`org_bot.py`) takes `org-bot-refresh` for every task, because its tasks write the same `org-bot/*` branches (org-sync's, which `release-lock` carries), except a `bestpractices` nudge, queued per repository, and a dry run; each Go tool (`branch-sweep`, `release-sync`, `project-sync`, `security-alerts`, `ticket-audit`) has its own `org-bot-<tool>`, so two runs of one task never overlap, a pending one is replaced only by a run of the same task, and none waits behind a refresh. Each run is named `org-bot <task> (<event>)`; a scheduled slot that GitHub skipped, or that another pending run replaced, is caught up by the schedule backstop (`.github/backstop.toml`, a row per scheduled task found by that name), which dispatches it with `scheduled: true` and keeps a `[backstop] scheduled runs stalled` issue open while no scheduled run completed within a row's alarm (2 h for the hourly task). The backstop has three clocks, because GitHub fires few of this repository's schedules (5 of org-bot's 33 cron slots on 2026-11-23): its own hourly cron, every org-bot run's completion (`workflow_run`), and `repository_dispatch` `backstop-tick`, which the org-managed `backstop-tick.yml` sends hourly from a few active repositories (the site, AntHocNet, sim-tools), each at its own minute (`backstop_tick = MINUTE` in its `.github/org-sync.toml`), so a quiet night with no org-bot run still ticks (#748). Weekly (the daily run on Mondays, and a dispatch of `ticket-audit`; #730), the Go tool `ticket-audit` (`cmd/ticket-audit`, from the `ci-tools` image by digest) closes the org's finished issues and keeps `[tickets] audit` here (the rule: "Issues"). The same change is never proposed twice; an older bot PR is closed as superseded, so a repository has at most one open bot PR per task. Where `main` has a merge queue (`merge_queue = true`), it enables auto-merge on its own PR, which enters the queue once green and lands with no hand step (#178); a repository without a queue is logged and its PR is merged by hand | The org GitHub App (`BOT_APP_ID`, `BOT_APP_PRIVATE_KEY`; below), else `ORG_BOT_TOKEN`: a fine-grained token on the org, all repositories, with Contents (also `branch-sweep`'s deletions), Pull requests and Workflows read and write, organization Projects read and write (`project-sync`; the App's permission, granted 2026-11-16), and Actions read and write (`release-rebuild` dispatches a release workflow, `release-sync-watch` the site's `release-sync.yml`) and Issues read and write (`release-aftercare` comments on the site's `[release-sync]` issue, `vcpkg-watch` keeps its `[vcpkg]` issues here) |
| `bestpractices` (weekly, on demand) | `bestpractices check --issues` from the `ci-tools` image by digest: one `[bestpractices]` issue per public repository, with the proposal link(s) to Save or the registration steps ("OpenSSF Best Practices" below, #531); org-bot's task `bestpractices` regenerates `.bestpractices.json` (daily, and on each repository's `bestpractices-evidence.yml` dispatch) | The org GitHub App, else `ORG_BOT_TOKEN` (Issues read and write; Code scanning alerts, Dependabot alerts and Secret scanning alerts: read, for the three owner-only answers it checks against open alerts, #612) |
| `zenodo` (daily) | See Releases and DOIs below | `ZENODO_TOKEN` |
| `labels` (on every push here that changes `labels.json`, daily with a backstop, on demand; a PR that changes it runs a read-only dry run; #570) | `labels` from the `ci-tools` image by digest: `labels.json` on every org repository, private ones included (a private one is logged as `private repository N`, never by name); missing labels created, colour, description or a name's case updated, nothing deleted | The org GitHub App, else `ORG_BOT_TOKEN` (Issues read and write on every repository) |
| `epics-refresh` (on `repository_dispatch` `epics`, which each repository's org-managed `epics-changed.yml` sends when an issue change can move an epic list; on this repository's own issues; hourly, for a sub-issue added or removed; #572) | Waits five minutes for a burst of issue events to end (a newer event cancels the wait), then runs org-bot's `epics` task: one refresh PR per repository whose `## Epics` section (and, here, ROADMAP.md and the profile) drifted, auto-merged through the queue ("Epics are the public plan" above) | The org GitHub App, else `ORG_BOT_TOKEN` (as `org-bot`) |
| `repo-settings` (daily check; apply on every push here that changes `templates/rulesets/`, the tool or this repository's `.github/org-sync.toml`; apply to one repository on its `repo-settings` repository_dispatch, which its org-managed `settings-apply.yml` sends when a push to its `main` changes its `.github/org-sync.toml`, #569; on demand, `plan` or `apply`, the fallback) | Keeps each repository's settings equal to the `[settings]` table of its `.github/org-sync.toml` and its profile in `templates/rulesets/` (`tools/repo-settings/repo_settings.py`): description, homepage, topics; merge settings (squash only, PR title and the branch commit messages as the commit, delete the branch, auto-merge allowed, always suggest updating PR branches) and features (issues on; wiki, projects, discussions off); the `main` ruleset and the `release-tags` ruleset (v* tags cannot be deleted, force-pushed or moved); security features, only ever turned on (Dependabot alerts and security updates, secret scanning and push protection, private vulnerability reporting, CodeQL default setup except where the repository runs its own CodeQL workflow, with every CodeQL language the repository holds added to the languages it analyses (a configured language whose code is gone is reported, never removed: swarm-routing/ns3-upstream-report#70); on a private repository the free plan offers only the Dependabot ones, the rest is reported unsupported); the Actions policy (selected actions: GitHub's own plus the list in `templates/rulesets/defaults.json`, `GITHUB_TOKEN` read-only by default, Actions may not approve PRs, and a fork PR's workflows wait for a maintainer's approval whenever its author is neither a collaborator on the repository nor a member of the org: `all_external_contributors`, the strictest of GitHub's three fork-PR approval policies, on public repositories; a private repository's fork-PR workflow setting is not managed); and, where enabled, a `release` environment with the maintainer as required reviewer (where `release_environment = false`, an existing `release` environment's reviewers and wait timer are removed instead); and every environment a `[settings.environments.<name>]` table declares, with its required reviewers and deployment branches (an undeclared deployment branch policy of such an environment is deleted). The daily check opens, updates or closes one `[settings]` drift issue; a private repository's values are never printed. It never deletes a ruleset or an environment, never turns a security feature off, and only manages the rulesets named in its profiles and the environments its tables name | The org GitHub App, else `ORG_BOT_TOKEN` (a fine-grained token). Either needs, on every repository, besides org-bot's: **Administration: read and write** (every settings write, and reading rulesets, security and Actions settings), **Contents: read** (each `org-sync.toml` and the workflows), **Actions: read** (the `release` environment), Metadata: read. No Dependabot alerts, Secret scanning alerts or Code scanning alerts permission is needed: those cover the alerts, not the settings. The App already has Administration: write; check it also has the reads. Until the token has them, apply reports `refused` (or `unreadable`) and only the check runs |

Each adopting repository pins the swarm-routing/.github commit its
org-managed files were rendered from, in `.github/org-sync.lock` (#586), and
its `org-sync` check (`reusable-org-sync-check.yml`) renders the templates and
tools at that commit, not at `main`. `org_sync.py apply` writes the lock when
it changes a file or the lock is missing, from a clean checkout on `main` (or
a detached HEAD in CI) only, so org-bot's refresh PR moves the pin and the
rendered text together, the `swarm-core.lock` model; a commit here that
renders nothing new for a repository moves nothing there. A template merge
here therefore turns no other repository's check red, on a PR or on `main`:
`check / org-sync` is red only when the repository differs from what it pins.
The lock is not in `.github/org-sync.toml` because that file is the
repository's own configuration (and a push that changes it re-applies the
repository's settings, #569), while the lock is machine-written state; never
edit it by hand. A repository without a lock, a caller passing `pinned:
false`, or one naming another `org-ref` is checked against `org-ref` as
before. On top of the pin, the check
judges a PR by its own change only (#159): on `pull_request` and
`merge_group` it runs `org_sync.py check --changed-only` against the base, so
an item fails only when it drifts at the PR's head and either did not drift at
the base (the same templates rendered on the base's tree: a config change
whose render the PR did not apply) or the PR edited it by hand (changed the
managed file, deleted a seed, or touched a line inside a managed section).
Editing `.github/org-sync.toml` alone (a `[settings]` key such as
`required_checks`) is not a hand edit of every item. Drift a newer template
left on the base is a `::warning::` annotation per item, naming it, and the
check passes. A template change here therefore never turns red the open PRs
of the adopting repositories; they merge as they are, and org-bot's refresh PR
brings the templates in. A push to `main` keeps the full check against the
pin. A caller that wants the full check on
PRs too passes `full-check-on-pr: true`.

**The template refresh has one window a day** (#464): 04:17 UTC, `WINDOW` in
`org-bot.yml`. Every run that GitHub or a schedule starts renders the
templates, and moves the pins, to `main` as it was at the last window, so all
of a day's changes reach a repository in one pull request with one CI run. A
template change that merges at noon arrives the next morning; no check is red
until then (the pin, above). The hourly run opens what the daily one had to
defer from the same window, and still repairs within the hour a repository
whose own `.github/org-sync.toml` changed what it renders. This repository's
references to itself (`org_sync.py refs`) are not held to the window: they
move within the hour, so the next window carries them everywhere.
**What cannot wait** (a security fix in a reusable workflow, say) goes out at
once by a dispatch of `org-bot` with task `org-sync`, and `repos` when only
some need it: a dispatch by hand renders `main` as it is, and the scheduled
runs leave a repository that has the newer commit, or has it in an open
refresh PR, alone until the next window. A PR that the dispatch could not
open in its 30 minutes is named in its summary: dispatch again for those.

**A change to an org-managed section is a template change here, never a hand
edit in each repository** (#236). Text between `org-sync:begin/end` markers
(the AGENTS.md org sections, the README badges, the CodeRabbit head and
tail, …) and the other managed (non-seed) items come from
`templates/`. One per-repository value reaches a managed section: the
CodeRabbit head's `path_filters` list is the org's entries followed by the
repository's `coderabbit_path_filters` (a list of globs in
`.github/org-sync.toml`, e.g. `["!results/**"]` for generated data), since
the list sits inside the head and a hand-added entry would be drift. Give it
exclusions (`!…`) only: an include pattern limits every review to the files it
matches, unless it is exactly one of CodeRabbit's default exclusions, as the
org's `**/*.lock` is (#1453). To change them across the org, open one PR here that edits the
template; in the next window org-bot opens each adopting repository's
`org-bot/org-sync-*` refresh PR (`org_sync.py apply`), which is the only PR that
brings the change in. Do not open a hand-edited PR per repository alongside
it: the check renders the templates of this repository's `main` as they are
when it runs (`org-ref`), so a hand edit pushed while the template PR is
still open is drift, red on `check / org-sync`, and it stays red after the
template merges until the check runs again on that branch; org-bot never
pushes to a branch it did not open (2026-11-11: ten PRs sat red for about
2.5 hours after #230 merged, until each branch was updated and re-applied
by hand). If such a PR exists anyway, close it in favour of org-bot's, or
update its branch from `main`, run `org_sync.py apply .` on it (from a
checkout of `swarm-routing/.github` next to the repository:
`python3 ../.github/tools/org-sync/org_sync.py apply .`) and push. Seeds
(SECURITY.md, the Makefile, LICENSING.md, CITATION.cff, …) belong to the
repository once written, so their shared parts are managed sections inside
them (maintainer decision on #615, option (a)): the Makefile's `org-tools`
block at its end (the org tooling's variables, `org-tools`,
`org-sync-check`, `pre-push`) and LICENSING.md's `licence-texts` block,
which org-bot's refresh brings in like any section; the recipes and the
rows stay the repository's. A seed written before a block existed carries
its text unmarked: `apply` adopts it only when it is the org's text byte
for byte, and a piece the repository changed is a conflict, never
rewritten. A seed still exactly as the pinned templates rendered it (never
edited) takes today's render in the same PR (`apply --reseed-untouched`);
an edited seed is listed there and left alone (`org_sync.py reseed FILE`
takes the template on request). Text a
repository owns outside the markers is likewise edited in that repository.

A repository with its own `.github/ISSUE_TEMPLATE/` (a form of its own, as
sim-containers' *Image request*) loses the org's default forms: GitHub uses
the repository's folder instead. It sets `forms = true` in its
`.github/org-sync.toml`, and every org form here (`ISSUE_TEMPLATE/*.yml` but
`config.yml`) becomes a whole file there, so a form change here reaches it
through org-bot's refresh and a stale copy turns `check / org-sync` red. Its
`config.yml` and its own forms stay its own (#318).

Settings are changed by PR, never by hand: edit the repository's `[settings]` (or a profile here) and the next apply writes it (a profile change applies on push here; a `[settings]` change in another repository applies when it merges: the push to its `main` runs its org-managed `settings-apply.yml`, which sends `repository_dispatch` `repo-settings` with the repository's name, and nothing else, to this repository with the org App's token; `repo-settings` checks the name against the org's repositories (`--org-only`) and applies that one repository from this repository's `main`, #569; a manual `apply` dispatch is only the fallback, for a run whose nudge failed); a hand edit, in the UI or by a direct API write, shows up as drift the next day. A pull request that changes something under `.github/` is checked first: `check / org-sync` runs `repo_settings.py validate`, which reads only the files, and fails on what the apply would refuse as `invalid [settings]` (#194). A required check must run on every PR (no `paths:` filter; skip the work inside a gate job instead), or the PRs it skips can never merge, and its name must match the check run's name exactly. An org-level ruleset (an org-owner setting) can add a floor every repository inherits, including new ones before their `[settings]` land.

A repository's `[settings]` can override what its profile gives it: `features = { has_wiki = true }` (any of `has_issues`, `has_projects`, `has_wiki`, `has_discussions`, `allow_auto_merge`, `allow_update_branch`), `security = { codeql_default_setup = false }` (false leaves that feature alone; it is never turned off), and `release_environment = true` (or `false`, below). `merge_methods = ["squash", "merge"]` (any of `squash`, `merge`, `rebase`) replaces the profile's merge methods, both the repository's `allow_*_merge` flags and the `main` ruleset's `allowed_merge_methods`; a merge queue's `merge_method` must be one of them. It exists for a one-time history-preserving merge (swarm-routing/swarm-core#6, a `git filter-repo` extraction): set it with `merge_queue = { merge_method = "MERGE" }`, merge that one PR, then remove both in the next PR, so squash stays the only method everywhere else. `squash_merge_commit_message = "PR_BODY"` (or `BLANK`; absent: the profile's `COMMIT_MESSAGES`) sets what the body of a squash commit on `main` is built from, the merge queue's included; the title stays the PR title. The profiles' `COMMIT_MESSAGES` keeps the branch commits' trailers, such as `Claude-Session:`, on `main` whatever happens to the PR body (swarm-routing/.github#1090, #1106); `PR_BODY` copies the PR body instead. `merge_queue = true` adds a merge queue to the `main` ruleset (squash; every PR of a group must pass, `ALLGREEN`; groups of 1 to 5 PRs, checks running for at most 5 queued PRs at once; 120 minutes for the required checks; `MERGE_QUEUE` in the tool); a table such as `merge_queue = { check_response_timeout_minutes = 60 }` overrides any of them, within the API's bounds. It needs `required_checks`, GitHub offers it only on public organization repositories, and every workflow that produces a required check must also run `on: merge_group` (with a path filter or a `changes` job, diff against `github.event.merge_group.base_sha`, since a merge group has no `pull_request`), or the queue waits for a check that never comes: `repo-settings` refuses the repository, before writing anything, while a workflow that runs on `pull_request` and has a job named (or with the id) a required check's first ` / ` segment lacks that trigger (a `${{ … }}` in a job name, as in a matrix, matches any text; reusable `workflow_call`-only workflows are not counted). The daily `check` also lists each check that ran on the head of `main` (check runs not skipped, and commit statuses) but is neither in `required_checks` nor matched by `optional_checks` (fnmatch patterns, e.g. `optional_checks = ["codecov/*", "Analyze (*)"]`), one `<repo>: unrequired check: <name>` line each; it is information, not drift, and the workflow keeps one `[settings] <repo>: …` issue per repository listed (#177). Require a check only if it runs on every PR; mark the rest optional. The Actions policy allows only the actions listed in `templates/rulesets/defaults.json` (`selected_actions.patterns_allowed`, besides GitHub's own and local ones): a workflow that starts using a new third-party action needs its `owner/repo@*` added there in the same change (in another repository: merged here first), or `repo-settings` refuses that repository (the check names the action) rather than switching it to a policy that would break its CI. The `release` environment (required reviewer: the maintainer) is created only where `release_environment = true`. **It is off for now, by maintainer decision (2026-11-11):** no repository sets it to `true`, so a release publishes without waiting for an approval. `release_environment = false` turns an existing gate off: `apply` removes the `release` environment's required reviewers and wait timer and keeps its deployment branch policy (an environment is never deleted); with the key absent, an existing environment is left as it is, and a repository without one gets GitHub's unprotected `release` environment the first time a job names it. To turn the gate back on, set `release_environment = true` in the repository's `[settings]`; it applies when the PR merges; the reusable release workflow's publish job already names `environment: release`. Any other environment is declared by a table, `[settings.environments.<name>]` with `reviewers` (users who must approve each deployment; absent: none), `branches` (the only branches that may deploy to it, a custom deployment branch policy; absent: any branch) and `prevent_self_review` (default false, so the maintainer can approve a run his own account started; agents act as that account, so the approval itself, never an agent's, is the gate). `apply` creates it, sets its reviewers and branch policy, adds the missing branch policies and deletes the ones the table does not name (the only DELETE the tool sends); an environment no table names is never touched, none is ever deleted, and a table for `release` next to `release_environment` is refused. A repository holding a third-party secret (such as swarm-routing/ns3-upstream-report's GitLab token) declares one environment per use, with the secret stored in the environment, never in the repository. The `release-tags` ruleset does not restrict who creates a v* tag: the release workflows push tags with the org App's token or, without it, `GITHUB_TOKEN`, which cannot be a ruleset bypass actor, so a creation rule would block every release.

The bot's PRs are generated content only; merge them when CI is green. You
still refresh the epic lists in your own PR when you change an epic: the bot
catches what was missed, it is not the process.

### Benchmark cells

Each protocol repository benchmarks its own changes; `swarm-routing/benchmarks`
records released versions (#156). One cell workflow serves every repository:
`reusable-benchmark-cell.yml` (#157), called by a thin `workflow_dispatch`
caller in the protocol repository (its header has the caller), and dispatched
cell by cell by `ns3-campaign` (`swarm-routing/sim-tools`). A cell is one
harness invocation in one image, on one commit:

| Input | Meaning |
|---|---|
| `image` (required) | The image by digest, `ghcr.io/<owner>/<name>@sha256:<64 hex>`, never a tag |
| `source_sha` (required) | The caller repository's 40-char commit. Every cell checks it out whatever ref it was dispatched at, and fails unless `HEAD` is exactly that commit, so a campaign dispatched over hours from a moving branch still tests one commit (AntHocNet#867) |
| `harness`, `args` | The `./ns3 run` program and its flags, verbatim (a literal `$GITHUB_WORKSPACE` is expanded to the checkout) |
| `seeds` | `<first>-<last>`, appended as `--firstRun=<first> --runs=<count>`; empty when the args carry their own |
| `cell` | The cell's name, for the job and the log |
| `modules`, `dependencies`, `stage` | Build mode only: the caller's modules, and dependencies pinned as `name=owner/repo@<40-char commit>[:subdir]`, built in the job by `ns3-build-contrib` on an ns3-dev `image` |

Without `modules`, `dependencies` or `stage` the cell is **prebuilt**: `image`
is a campaign or release image from `reusable-ns3-image.yml` whose labels say
it was built from the caller's repository at `source_sha`, and the harness runs
with `./ns3 run --no-build`, so every cell of a campaign runs one binary.
Published numbers use this mode. Every cell ends its `results.txt` with
`##ARGS##` and one `##PROV## commit=… ref=… run_id=… attempt=… image=… profile=…
harness=… base=… base_tag=… build_profile=… modules=…` line (AntHocNet's
fields): `ns3-campaign collect` rejects a cell whose commit or image digest is
not its plan's. The `benchmark-cell` artifact is kept 7 days; a released run is
collected into `swarm-routing/benchmarks`, which keeps it.
`benchmark-cell-selftest.yml` runs one build-mode cell (ns3-tools'
`routing-bench` at a pinned commit, OLSR, 2 seeds) on every PR that changes
the workflow.

**Callers follow the safe pattern** (#160). A cell checks out and runs the code
at a commit it is given (`source_sha`), and a `workflow_dispatch` run does that
in the default branch's context, whose Actions caches every other workflow of
the repository shares. Code at that commit could therefore seed a cache that a
trusted run (a release, `main`'s CI) later restores, which is the cache
poisoning CodeQL flags (it did on `benchmark-cell-selftest.yml`, #158). The
rule, which `reusable-benchmark-cell.yml` follows so its callers inherit it:

- **No Actions cache.** The cell job sets `cache-mode: none`, so the cache
  service refuses every restore and save in it (a called workflow never gets
  more cache access than that), and no step asks for one (no `actions/cache`,
  no `setup-*` `cache:`, no buildx `type=gha`), least of all keyed by a caller
  input such as `source_sha`. The mode matters even with no cache step: code
  run by `stage` or the harness could alter a later action step, which holds
  the runtime token, and save a cache from there. The caller adds no cache
  step and no other job to its cell workflow, and sets `cache-mode: none` on
  its calling job too (the caller in the workflow's header does). actionlint
  does not know the key yet; ignore that one message in `.github/actionlint.yaml`
  as this repository does.
- **Least permissions.** The caller grants `contents: read` and
  `packages: read` only, and passes no secrets (no `secrets: inherit`), so the
  code at `source_sha` holds a read-only token and nothing else.
- **No credential left behind.** The checkout uses `persist-credentials:
  false`, and the cell logs out of `ghcr.io` once the image is pulled, before
  any step runs the checked-out code.
- **`workflow_dispatch` only.** No `push`, `pull_request_target`,
  `workflow_run` or `issue_comment` trigger: only someone with write access
  dispatches a cell, on a commit of their choosing. The self-test here runs on
  `pull_request` only: a cache a PR run saves is scoped to the PR's merge ref,
  so it cannot poison `main`'s (a PR run can still restore `main`'s caches, so
  a cache is never a place for secrets; the cell job's `cache-mode: none`
  turns both off anyway).

### The bot's GitHub App

`org-bot`, `repo-settings` and `repo-metadata` get their token from
`.github/actions/bot-token` (#21): an installation token of the org's GitHub
App when the `BOT_APP_ID` and `BOT_APP_PRIVATE_KEY` org secrets are set, else
`ORG_BOT_TOKEN` (`repo-metadata`: `REPO_SETTINGS_TOKEN`, then
`ORG_BOT_TOKEN`). `ORG_BOT_TOKEN` is the maintainer's personal token, so every
workflow using it shares his 5,000 requests an hour (it ran out on
2026-11-10); the App has its own, larger limit and is nobody's account. PRs
opened with either token run CI, unlike those opened with a workflow's
`GITHUB_TOKEN`. With the App, the bot commits as `<app-slug>[bot]`
(`<user id>+<app-slug>[bot]@users.noreply.github.com`); with the personal token
it keeps `github-actions[bot]`. Each run logs which token it used: a notice
`bot token: GitHub App <slug>[bot]`, or `the GitHub App is not configured …;
using the fallback token`, or a warning when the App's token could not be made
(the run then falls back too).

A job that writes to one repository only asks for a token for that repository
and the permissions it needs, with the action's `repositories` and
`permission-*` inputs (#1409); without them the token covers every org
repository with all of the App's permissions. The fallback token cannot be
narrowed.

Creating the App (an org owner, once):

1. Organization **Settings → Developer settings → GitHub Apps → New GitHub
   App**. Name `swarm-routing-bot` (the slug, and so the commit author, follows
   the name); homepage `https://github.com/swarm-routing`.
2. **Webhook**: untick *Active* (no webhook URL, no events).
3. **Repository permissions**, Read and write: Actions, Administration,
   Contents, Dependabot alerts, Environments, Issues, Pull requests, Secret
   scanning alerts, Workflows. Read-only: Code scanning alerts
   (`security_events: read`), which `bestpractices` needs to read each
   repository's open code-scanning alerts (without it the listing is HTTP 403
   "Resource not accessible by integration", the check cannot apply the
   vulnerability answers' age guard and `no_leaked_credentials` stays `?`;
   granted 2026-11-17, #612). Metadata: Read-only (set
   automatically). Since 2026-11-16 the App also holds permissions nothing
   uses yet, organization ones included: the whole granted set is declared in
   `templates/github-app/swarm-routing-bot.json` ("The App's permissions are
   declared" below). Contents: write on every repository is
   also what lets `reusable-release.yml` send the `repository_dispatch`
   event `org-release` to `swarm-routing/swarm-routing.github.io` after each
   release (#388): GitHub requires Contents write on the target repository
   for `POST /repos/{owner}/{repo}/dispatches`, and the App, installed on
   all repositories, has it there. The same workflow sends
   `protocol-release` to `swarm-routing/benchmarks` when a suite there admits
   the released repository (swarm-routing/benchmarks#24). The same permission on this repository
   lets every repository's `settings-apply.yml` send `repo-settings` here
   when its `[settings]` change merges (#569).
4. **Where can this GitHub App be installed?** *Only on this account*. Create
   the App.
5. On the App's page: note the **App ID** (or the Client ID; either works);
   **Private keys → Generate a private key** downloads a `.pem`.
6. **Install App** → `swarm-routing` → **All repositories** → Install.
7. Organization **Settings → Secrets and variables → Actions → New
   organization secret**: `BOT_APP_ID` = the App ID, and
   `BOT_APP_PRIVATE_KEY` = the whole `.pem` file, both with *Repository
   access: All repositories*. Delete the `.pem` from disk.
8. Run `org-bot` (dry run) and `repo-settings` (`plan`) from the Actions tab:
   the *Bot token* step must log `bot token: GitHub App swarm-routing-bot[bot]`.
9. After the App's runs have worked for a few days, delete the
   `ORG_BOT_TOKEN` (and `REPO_SETTINGS_TOKEN`) secrets and revoke the personal
   token. The fallback then does nothing, and can be removed in a later PR.

**The App's permissions are declared** (#542) in
`templates/github-app/swarm-routing-bot.json`: one row per granted permission
with its level and either `used_by` (the workflows and tools that need it) or
`reserved` (unused, kept by the maintainer's decision of 2026-11-16).

- A new permission starts with a PR to that file; the maintainer then changes
  the App on its settings page and accepts it on the installation. GitHub has
  no API for either step.
- The PR that adds a reserved permission's first user also moves its row to
  `used_by`.
- `settings-facts report` (`cmd/settings-facts`, #537) reads the
  installation with the App's own JWT and fails on drift either way: a
  permission granted but not declared, declared but not granted, or at another
  level. A row whose `api` is empty has no confirmed API name yet and counts
  as drift; the first run lists the granted names to fill in.

### Security alerts

Every open GitHub security alert is a ticket (maintainer decision
2026-11-17, #629). The Go task `security-alerts` (`cmd/security-alerts`,
the `ci-tools` image by digest) runs hourly from org-bot with the org App's
token, which reads Code scanning, Dependabot and Secret scanning alerts. It
lists every open code-scanning (CodeQL, Scorecard), Dependabot and
secret-scanning alert in every unarchived org repository; GitHub's alert
events cannot trigger a workflow, so the hourly poll is the trigger. In the
alert's repository it keeps one issue per vulnerability alert (a code
finding, a Dependabot alert, a leaked secret):

- **Labels:** `security`, `bug` and `ci`, a model suggestion, and
  `priority:P1`. Every reported vulnerability is high priority, whatever its
  severity (maintainer decision 2026-11-22), and the ticket states the
  severity.
- **Scorecard findings are policy, not vulnerabilities:** one ticket per
  Scorecard check across the org, in this repository (marker
  `<!-- security-policy: <check> -->`), listing every affected repository
  and its alert (a private repository as `private repository N`, unlinked),
  with the settings-as-code change that fixes the check where one does.
  Labels `security`, `chore` and `ci`, `priority:P2`, and P1 once one of its
  alerts is past the SLA. It is closed when no repository has the check's
  alert open.
- **Its alert:** the alert's URL is held in a hidden marker, matched to a
  boundary (#621), so alert 1's ticket never stands for alert 10. An open
  `bug` issue that already names the alert, such as one the `bestpractices`
  check opened before this task, is adopted, not duplicated.
- **Bounded:** a run reads every repository first, then opens at most 25
  new tickets across the org (`--max-new`): the highest priority first, then
  the highest security severity (a leaked secret, critical, high, ...; a
  quality rule with none last), then the oldest. The rest wait for the next hour, and the run's summary
  line says how many are left. The first listing found 482 open alerts, so
  they land over hours rather than in one burst that would trip GitHub's
  content-creation limits and flood everyone's notifications.
- **Kept current:** the ticket is updated in place, and the task closes it
  with a comment once the alert is no longer open (fixed, or dismissed by
  the maintainer). It closes a ticket only when it could read that kind of
  alert.
- **The SLA:** an alert open more than 14 days (critical) or 45 days (medium
  or higher) is past its SLA, and its ticket becomes P1. The weekly
  `bestpractices` check withdraws its two vulnerability answers on the same
  thresholds ("OpenSSF Best Practices" below).
- **Who acts,** as the ticket says:
  - a code finding is fixed by an agent's test-first PR (below);
  - a policy finding (Scorecard) is on its check's ticket, which proposes
    a `[settings]` change, or a dismissal with its reason;
  - a Dependabot alert gets Dependabot's own security-update PR, on in every
    repository through `defaults.json`;
  - a leaked secret is rotated by the maintainer.

  Dismissing an alert and rotating a secret stay the maintainer's: no task
  or agent does either.
- **The weekly summary:** each Monday the task also keeps
  `[security] open alerts across the org`, an issue in this repository. It
  lists the open alerts by repository and severity, the oldest age, those
  past the SLA, the fix PRs merged that week, and those waiting for the
  maintainer. It opens with the org's open critical and high
  vulnerabilities, and lists the repositories with the most of them first
  (maintainer, 2026-11-22: close the critical and high ones fast). Every run's
  log also breaks the open alerts down by tool and severity. Private repositories are named only as `private repository N`
  (#622).

```mermaid
flowchart LR
  A[open alert<br/>code scanning, Dependabot, secret] -->|hourly security-alerts| T[security ticket<br/>one per alert, P1-P3]
  T -->|code finding| F[security-autofix.yml<br/>agent: test first, minimal fix]
  F -->|guard accepts| P[fix PR<br/>CI, CodeRabbit, merge queue]
  F -->|guard refuses| N[no-fix comment<br/>maintainer]
  T -->|policy finding| S[proposal comment<br/>settings PR or dismissal]
  T -->|Dependabot| D[Dependabot security update]
  T -->|secret| R[maintainer rotates]
  P --> C[alert closes]
  D --> C
  S -->|maintainer| C
  R -->|maintainer| C
  C -->|next hour| X[ticket closed]
  T -->|past SLA 14/45 days| E[P1, Best Practices answer withdrawn]
```

The fix (`.github/workflows/security-autofix.yml`, org-managed in every
repository, runs `reusable-security-autofix.yml` from this repository's
`main`, on the default branch only, every 6 hours and on demand):

- **pick** (no AI, the workflow token): `security-autofix pick` reads the
  open tickets of the repository's code-scanning alerts.
  - A policy finding gets one proposal comment: the settings-as-code change
    that fixes it where one does (branch protection and code review through
    the ruleset profiles in `templates/rulesets/`, SAST through CodeQL
    default setup, ...), else a dismissal with its reason. Making that
    change, or dismissing the alert, is the maintainer's call.
  - The lowest-numbered code finding with no `claude/security-fix-*` branch
    and no no-fix comment goes to the agent, one a run.
- **fix** (the agent): `anthropics/claude-code-action`, pinned by commit (in
  `defaults.json` `selected_actions` by that commit, as is the
  `oven-sh/setup-bun` it runs inside), with the rules in
  `templates/security-autofix/prompt.md`: a reproducing test first, then a
  minimal fix. The agent never dismisses an alert, weakens a check, adds a
  suppression, or touches a workflow, its permissions or a check's
  configuration. It runs with `contents: read` and `security-events: read`,
  a checkout without credentials, and no secret but the model key, so it
  cannot push. `security-autofix guard` then refuses its staged diff unless
  all of these hold:
  - it changes a test and code beside it;
  - it touches at most 20 files;
  - it touches nothing under `.github/` or `.claude/`, no `CODEOWNERS`,
    licence or check configuration;
  - it deletes no test and adds no suppression.
- **pr** (no AI, the bot's token, so that CI runs): applies the accepted diff
  to `main`, runs the guard again, pushes
  `claude/security-fix-code-scanning-<n>` (a new branch, never a force push),
  opens `fix(security): fix code scanning alert #<n>` naming the ticket, and
  enables auto-merge. Required CI, the review gate and the merge queue
  decide.
- **failed** (no AI): an alert the agent did not fix (the guard refused, no
  change, an error) gets a no-fix comment on its ticket, and `pick` then
  leaves it to the maintainer. Deleting that comment lets the pipeline try
  again.

The model key is the org Actions secret **`ANTHROPIC_API_KEY`**, an Anthropic
API key, which the maintainer adds once. Until it is set, the fix job logs a
notice and the run stays green; the tickets, the proposals and the SLA work
without it.

## Releases and DOIs

A citable repository carries a `CITATION.cff` whose `doi:` is its Zenodo
**concept** DOI (it always resolves to the newest version; #45). Zenodo's
GitHub integration archives each published release and mints its version DOI.
The daily `zenodo` workflow here (`tools/zenodo/zenodo.py`) is the check behind
it:
- it lists every such repository's releases against every version of its concept;
- it archives a release still missing after 12 hours as a new version, with
  that tag's `CITATION.cff` metadata (title, abstract, authors, keywords, and
  a `requires` related identifier for each org work its `references:` cite by
  Zenodo DOI) and its `github.com/swarm-routing/<repo>/tree/<tag>` link;
- it never adds a release older than the newest archived one, since that would
  become the concept's newest version. The run fails and opens an issue
  instead.

Its Zenodo token (`ZENODO_TOKEN`, scopes `deposit:write` and `deposit:actions`)
belongs to the maintainer. Without it every run is a dry run. Never type a DOI:
read it from Zenodo (`zenodo.py status --repo swarm-routing/<repo>`).

**Repositories with no Zenodo archive** (maintainer decision 2026-11-22, #811:
"We don't need zenodo for skills, MCP, site and .github"). swarm-routing/skills,
swarm-routing/swarm-mcp, swarm-routing/swarm-routing.github.io and this
repository release as versioned GitHub releases only: no Zenodo record, no DOI.
Each sets the top-level `zenodo = false` in its `.github/org-sync.toml`
(default true), and every tool honours it: `zenodo.py` skips the repository in
`repos`, `status`, `sync`, `orphans` and `table` and says so in the summary,
`record` writes nothing, `shipped` lists its releases without a DOI, and
`create`, `publish-release` and `bibtex` refuse it; org-sync renders no DOI
badge, no `doi:` line and no "no DOI yet" sentence (the citing section says
its releases are not archived), even if a `zenodo_concept` is set; the
release job's summary says there is no archive, and `release_check.py after`
lists no Zenodo step. A `CITATION.cff` (`citation = true`) still makes the
repository citable by its release tag. Keep Zenodo's GitHub integration off
for these repositories (#568 b7), so it never archives a release by itself.

**The push path** (#232). Zenodo's GitHub integration *pulls*: it fetches
each release from GitHub as the maintainer's account, and fails when that
account's quota is spent (below). A repository can instead have its release
job *push* the release to Zenodo: `reusable-release.yml` with `zenodo: true`
and the `ZENODO_TOKEN` secret passed in (its header has the caller lines).
Its `zenodo` job runs after the GitHub release is published, in the
`release` environment, and runs `zenodo.py publish-release`: it uploads the
release's own assets (the build's files, `SHA256SUMS`, the SBOM, the
provenance) with the release commit's `CITATION.cff` metadata, as the first
version of a new concept for a first release, else as a new version of the
repository's concept (so the concept DOI never changes). It is idempotent (a
tag already on Zenodo, archived by the integration or by an earlier run, is
reported and nothing is written), retries a 429 or 5xx with backoff, writes
the concept and version DOIs to the job summary, and fails the job when
Zenodo refuses; the GitHub release stays published either way. It is opt-in
per caller (`zenodo` defaults to false), so repositories move over one at a
time:
1. the caller adds `zenodo: true` and `ZENODO_TOKEN: ${{ secrets.ZENODO_TOKEN }}`;
2. the maintainer turns **off** Zenodo's GitHub integration for that
   repository (Zenodo, *GitHub* in the account menu, the repository's
   switch), before its next release, or that release is archived twice
   (the integration's copy is a source zip; the push uploads the assets);
3. the daily `zenodo` run stays the backstop: a release whose `zenodo` job
   failed is archived by `sync` after the 12-hour grace period, or re-run the
   job. Not a *first* release: with no concept yet, `sync` has nothing to add
   it to, and the daily run only reports it (`orphans`, an issue once past
   the grace period). Re-run the release run with "Re-run all jobs", or
   dispatch `gh workflow run zenodo.yml -R swarm-routing/.github -f mode=create
   -f repo=<repo> -f tag=<tag>` (a dry run first with `-f dry-run=true`;
   "When Zenodo fails a release", below).

**After the upload** (#232). The job writes the concept to its outputs
(`zenodo-concept`, `zenodo-doi`) and checks the release commit against it with
`zenodo.py record`: the `doi:` of `CITATION.cff`, `zenodo_concept` in
`.github/org-sync.toml` (which renders the README's DOI badge and citing
section) and any DOI badge in the README must all name the concept Zenodo
returned. A missing one, as after a first release, which makes the concept,
is a notice: org-bot's `zenodo` task (daily, or dispatch `org-bot` with task
`zenodo` and the repository) runs `zenodo.py record --write`, which writes
`zenodo_concept` and the `doi:` and `identifiers:` lines of CITATION.cff from
the Zenodo record that links the release tag, then `org_sync.py apply` for the
badge and the citing section, and opens the PR; nobody types the DOI. A
different concept fails the job (the release and the archive stand) and fails
org-bot's run for that repository, until the maintainer decides which is
right. The task only reads Zenodo, and also covers a repository still on the
integration.

`zenodo-sandbox: true` sends the same upload to sandbox.zenodo.org (with a
sandbox token as `ZENODO_TOKEN`), to prove the path before a real release.
`release-selftest.yml` runs the command on its dry run's assets against a
fake Zenodo on every change to the release workflow or `tools/zenodo/`.

**Who can read `ZENODO_TOKEN`.** It is the maintainer's personal Zenodo
token. Settings as code (`[settings]`, `templates/rulesets/`) do not manage
secrets, so its scope is the maintainer's to set, in GitHub's settings: as an
organization secret, its repository access is *Selected repositories*
(`.github` for the daily run, plus each repository that opted into the push
path), never *All repositories*. A repository may hold it as a secret of its
`release` environment instead: the `zenodo` job runs in that environment, so
the environment's secret takes the place of the passed one, and no job
outside the environment reads it.

The README badges are one org-sync table, `| Group | Badges |`, a row per group
that has a badge (#415): **Build** (`ci`, `container-security`, `hadolint`,
`trivy`, `ghcr`, `ns3dev`), **Quality** (the `sonar-*` badges, `codecov`,
`coderabbit`), **Release** (`release`, `doi`, `cite`, `licence`), **Trust**
(`scorecard`, `bestpractices`, `cosign`), **Indexes** (`indexes`), **Stack** (`cxx`, `ns3`, `python`) and
**Community & docs** (`docs`, `arena`, `rcapa`, `ns3-bugs`, `claude-plugin`,
`conventional`; no Codespaces badge, maintainer decision 2026-11-15), in that order within each row.
`rcapa` ("open RCAPA", the repository's open issues labelled `rcapa`, linking
its `docs/rcapa/README.md`; ADR-0003) is on in every repository; `ns3-bugs`
("ns-3 bugs", open issues labelled `ns3-upstream`, linking
`docs/ns3-bugs.md`) appears only where that register exists
(swarm-routing/sim-tools). Both are counts, in a neutral colour. **Indexes**
holds a badge for each external directory that lists or scores the
repository, only for those its `.github/org-sync.toml` opts into with
a top-level table keyed by index, each the id the index issued the listing
(never derived from owner/name, #966):
`indexes = { m8ven-mcp = "<id>" }`, or
`indexes = { m8ven-mcp = { id = "<id>", variant = "verified" } }` once the
index offers a variant (#963), or
`indexes = { m8ven-mcp = { id = "<id>", verify_id = "<verify id>" } }` once the
index issues the publisher a verified badge of its own (#968); a repository
without the key gets no row. The known indexes, their variants and verified
badges are `INDEXES` in `tools/org-sync/org_sync.py`: `m8ven-mcp` (the
[M8ven Trust Index](https://m8ven.ai) of public MCP servers; badge
`https://m8ven.ai/badge/mcp/<id>`, `?variant=verified` for a verified
publisher, linking `https://m8ven.ai/mcp/<id>?s=readme`; with `verify_id`
instead the "M8ven Verified" badge
`https://m8ven.ai/api/agent-verify/badge?id=<verify id>`, linking
`https://m8ven.ai/verified/verify?id=<verify id>`, exactly as M8ven issues
them) and `glama` (Glama's [MCP server directory](https://glama.ai/mcp/servers),
`indexes = { glama = "<namespace>/<slug>" }`, the listing's path, #990; its
score badge `https://glama.ai/mcp/servers/<id>/badges/score.svg` linking
`https://glama.ai/mcp/servers/<id>`, alt text `<slug> MCP server – quality
and maintenance score on Glama`, exactly as the listing's "GitHub badge" page
gives them; no variant, no verified badge). One row holds every index the
repository names, in `INDEXES` order (`m8ven-mcp`, `glama`) whatever the
config's order. An unknown index, an id outside its index's pattern
(`m8ven-mcp`: `[a-z0-9][a-z0-9-]*`; `glama`: one `owner/name`), an unknown
variant, a verify id outside `[0-9a-f]{16}` (or for an index that issues
none) or a `variant` with a `verify_id` fails `org_sync.py plan`, `apply` and
`check`; a new index is a new `INDEXES` entry. OpenSSF Best Practices stays in Trust: it is a certification the
project answers, not a listing. A repository's `badges` list
says which appear, never their order. A badge of the repository's own (a
coverage endpoint, a sponsor link) is an `[[extra_badges]]` entry in
`.github/org-sync.toml` (`group`, `alt`, `image`, `link`), placed after its
group's kinds, never a line written by hand next to the table: `check_docs.py`
(the `docs-review` skill) fails a badge block that is not the table, a badge
outside it (Markdown, linked or not, or HTML), and a badge that repeats another
or its metric (two coverage badges, two `runs on` shields, the release twice):
keep one. The `codecov` badge names `main` (Codecov's own default branch can
be stale and then reads "unknown"), and the `release` badge needs a workflow
that calls `reusable-release.yml`, not one that only names it in a comment.

A repository's README shows AntHocNet's three badges through org-sync, each
only once its target exists: **Release** when a workflow calls
`reusable-release.yml` or the repository has its own `release.yml` (AntHocNet),
and `CHANGELOG.md`, which the first release writes, exists, **Cite** when it has a `CITATION.cff`, and **DOI**
when its `.github/org-sync.toml` names the concept as top-level
`zenodo_concept = "<record id>"`. `citation = true` (also top-level) seeds a
`CITATION.cff` from `templates/CITATION.cff.in`: title, abstract (the
`[settings]` description, else `description`), the maintainer's author entry
as in AntHocNet's, the whole work's licence (GPL-2.0-only unless the whole
repository is dual: a CFF list reads as a choice), the repository URL and the
version in the repo's `.cz.toml`; add `"CITATION.cff:^version:"` to its
`version_files` so each bump keeps it current. The concept exists only after
the first release is archived; org-bot's `zenodo` task then opens the PR that
sets `zenodo_concept` and CITATION.cff's `doi:` from Zenodo's record (above),
so the daily check here covers the repository. With `zenodo = false` (above)
there is never a concept, a DOI badge or a `doi:` line.

A repository is cited as AntHocNet is. `citation = true` also manages the
README's **Releases & citing** section (`<!-- org-sync:begin citing -->`):
how releases ship, the concept DOI (or, before the first archived release,
that there is none yet), a pointer to each release's version DOI on its
Zenodo record (never a hand-kept row per version), the work the repository
implements or builds on, and `docs/fidelity.md` when it exists. That work
comes from `docs/references.bib` once it has an entry (References, below);
until then it is listed once, as `[[references]]` in `.github/org-sync.toml` (type, title,
authors, year, venue, `doi`, a one-line `role`; a work with no DOI gives its
publisher's or institution's `url` and `no_doi`, the reason), and renders
both the README list and CITATION.cff's `references:` (reseed it after a
change). Take every field of a work with a DOI from Crossref, confirmed with
`tools/lit-search/lit_search.py confirm <DOI>`, never from memory; for a work
with none, from its publisher's or institution's record (`fidelity.py bib
entry --url URL`, References below).
`role` is the repository's own line on what the work is for.
`citation_type = "dataset"` (`software` by default) gives a dataset's
`type:` and message; `citation_message = "..."` (one line, no double quotes)
replaces that message with the repository's own, which CITATION.cff then
keeps on `reseed`. `tools/docs-review/check_docs.py` checks a released
repository (a `v*` tag or `zenodo_concept`) for all of it: the DOI badge,
CITATION.cff's `doi:` equal to the concept, the citing section, and for a
protocol a reference per source with a DOI or the reason it has none.

**When Zenodo fails a release.** Zenodo fetches each published release from
GitHub as the maintainer's account, so it shares that account's API rate
quota (5,000 requests an hour, shared by every OAuth token of that user). benchmarks
`v0.1.0` (2026-11-11) failed this way: Zenodo's GitHub page lists the release
as *Failed* with `403 API rate limit exceeded`, and the webhook delivery shows
"An exception occurred". Zenodo keeps a failed release id, so redelivering the
webhook gets `409` and never archives it. The repository's next release is
archived as usual (for a repository without a concept yet, it creates the
concept), but that archives the new release, not the failed one, and the daily
check adds versions only to an existing concept and may skip the older tag.
The failed release itself needs its own recovery: dispatch the `zenodo`
workflow with mode `create`, the repository and the tag (`zenodo.py create
--repo OWNER/NAME --tag vX.Y.Z --publish`; a dry run first, with `dry-run`).
It archives the tag as the first version of a new concept, with its
CITATION.cff metadata (a dataset stays a dataset), refuses when the repository
already has a concept, and prints the concept and version DOIs; org-bot's
`zenodo` task then records the concept (above). The daily `zenodo` run lists every
released repository without a concept (`zenodo.py orphans`) and opens an issue
once its first release is past the 12-hour grace period (#226).

**No polling as the maintainer around a release.** From the bump PR's merge
until Zenodo has archived the release, nothing runs a polling loop on the
maintainer's GitHub account: monitors use webhooks or `subscribe_pr_activity`,
long intervals (minutes, not seconds) and conditional requests (`ETag` /
`If-None-Match`, whose `304` costs no quota). `pr_status.py` backs off when its
token's `X-RateLimit-Remaining` drops below `--min-rate` (default 500), and
`reusable-release.yml` prints the release token's remaining quota in the job
summary before it publishes (a signal only: that token is the job's, not the
maintainer's) (#226).

### References

Each repository keeps one bibliography, `docs/references.bib` (#307, #308):
the works it relies on, one BibTeX entry each. org-sync seeds it with a
commented header and no entry; a repository with nothing to cite keeps it so.
The header holds these rules, so it is managed: the section `bib-header`,
between `% org-sync:begin bib-header` and `% org-sync:end bib-header`
(`templates/references-header.bib`), reaches every repository through
org-bot's refresh, and an edit there is drift. The entries, and any comment
lines of the repository's own after the end marker, stay the repository's
(#343).

- **Roles.** An entry's `keywords` hold its roles: `implemented` (the work the
  repository implements), `restates`, `compared`, `dataset`, `tool`,
  `background`, `adapter`. `adapter` is the reverse relation: a work built on
  this repository (swarm-core lists its ns-3 adapter, swarm-adapter-ns3). Its
  entry renders in the README under "Works that build on it", never under
  "Please also cite the work it builds on", and in `CITATION.cff` with
  `keywords: ["adapter"]` (in `[[references]]`: `adapter = true`). The
  release tool reads the repository's own DOI from the top of `CITATION.cff`
  only, never from `references:`, and gives Zenodo the entry as
  `isRequiredBy`, where every other org work cited by Zenodo DOI is
  `requires`.
- **DOI links first.** An entry gives its `doi`, and a reference to it is
  shown as its `https://doi.org/` link; a `url` only for a work that has no
  DOI. Never the repository's own DOI (CITATION.cff carries it), and only
  public sources: a work is cited by its DOI link, never by where a copy of it
  is kept.
- **Fields come from Crossref, DataCite or Zenodo, never typed.** `fidelity.py
  bib entry DOI --key K --role R` prints Crossref's record as an entry, or,
  when Crossref has none, DataCite's (a university repository's report or
  thesis, a dataset: the type from its `resourceTypeGeneral`); `zenodo.py
  bibtex OWNER/REPO --role tool` prints an org release's concept record as
  `@software`, keyed as the table below says (`--key K` for a repository it
  does not list yet), with its concept `doi` and no `url` or `version` (a
  Zenodo DOI is never looked up through `bib entry`). A work with no DOI (a
  thesis, a report) takes `bib entry --url URL --key K --role R` on its
  repository's landing page: the page's `citation_*` tags and, for a handle,
  the repository's OAI-PMH record (ETD-MS, which names the degree and its
  grantor, else Dublin Core) give an entry with the url (the handle's) and no
  `doi`; a field the record lacks stays out (a thesis whose record states no
  degree is `@misc`), and `bib entry --url` refuses a page that names a DOI:
  that work takes `bib entry DOI` (#342). One exception, for a thesis only: when its repository record
  names neither the degree nor the grantor, the entry may take its type
  (`@phdthesis`, `@mastersthesis`) and its `school` from the thesis's own
  title page, and its `note` says so (for example "degree and school from the
  title page; the record names neither"); every other field still comes from
  the record (maintainer decision 2026-11-14 on #342). `bib check --online`
  suggests a DOI for a url-only entry by its title; that match may be another
  work with the same title (a later chapter or article), so check its type and
  year before adopting it. When it is another work, the entry says so with
  `notdoi = {DOI}`, which silences that warning for that DOI only.
- **One key per work across the org.** A key is the fidelity sheets' style,
  the authors' initials and the year (`G02`, `DDG04`); an org release keeps a
  short name. A work that more than one repository cites, and every released
  org repository, has one key everywhere, chosen to need the fewest renames
  and never to change a fidelity sheet's `[KEY]` citations:

  | Work | DOI | Key |
  |---|---|---|
  | AntHocNet (org release) | https://doi.org/10.5281/zenodo.20981979 | `AHN` |
  | swarm-adapter-ns3 (org release) | https://doi.org/10.5281/zenodo.24138628 | `SwarmCore` |
  | swarm-core (org release) | https://doi.org/10.5281/zenodo.24476619 | `SwarmCorePorts` |
  | sim-tools (org release) | https://doi.org/10.5281/zenodo.24136068 | `ns3tools` |
  | Riley & Henderson 2010, the ns-3 paper | https://doi.org/10.1007/978-3-642-12331-3_2 | `RH10` |
  | Di Caro, Ducatelle & Gambardella 2004, AntHocNet (PPSN VIII) | https://doi.org/10.1007/978-3-540-30217-9_47 | `DDG04` |
  | Di Caro, Ducatelle & Gambardella 2005, AntHocNet (ETT) | https://doi.org/10.1002/ett.1062 | `DDG05` |
  | Güneş, Sorges & Bouazizi 2002, ARA | https://doi.org/10.1109/icppw.2002.1039715 | `G02` |
  | Roth 2005, Termite (PhD thesis) | https://hdl.handle.net/1813/240 | `R05` |
  | Roth & Wicker 2003, Termite (GLOBECOM) | https://doi.org/10.1109/glocom.2003.1258772 | `RW03` |
  | Schoonderwoerd et al. 1997, ABC | https://doi.org/10.1177/105971239700500203 | `S97` |
  | Wedde et al. 2005, BeeAdHoc (GECCO) | https://doi.org/10.1145/1068009.1068034 | `W05` |
  | Farooq & Wedde 2006, PG 460 report | https://doi.org/10.17877/de290r-14312 | `PG460` |
  | Zhao & Pan 2024, the LENS dataset | https://doi.org/10.1145/3625468.3652170 | `ZP24` |

  A new shared work or a new org release adds its row here, and an org
  release also its key in `zenodo.py`'s `ORG_KEYS` (its self-test compares the
  two).
- **Generated sections.** Once the file has an entry, org-sync renders
  CITATION.cff's `references:` and the README's Releases & citing list from its
  `implemented`, `tool` and `dataset` entries (an entry's `note` is its role
  line), in place of `[[references]]`, which it then reports as redundant: remove
  it in the same PR. An `@incollection` whose `booktitle` names proceedings, a
  conference, workshop or symposium, or whose `series` is a proceedings series
  (Lecture Notes in Computer Science: Crossref registers each LNCS paper as a
  book chapter), is a CFF `conference-paper` with `collection-type:
  proceedings`; any other stays `book` (#331). CITATION.cff is a seed, so a bib
  change reaches it through `python3 -I tools/org-sync/org_sync.py
  citation-refs REPO`, which rewrites only its `references:` block and leaves
  every other byte (`--check` reports drift and changes nothing); it works with
  or without `citation = true`, so a repository whose CITATION.cff is its own
  (AntHocNet) uses it too. A fidelity sheet's Sources table is `fidelity.py bib
  sources`'s, between its `fidelity:sources` markers.
- **Checked in CI.** `fidelity.py bib check` runs in the `org-sync` check
  (`reusable-org-sync-check.yml`) once `docs/references.bib` holds more than
  `%` comments (an entry, or text that is not one, which fails): the
  keys a sheet cites, the roles, a DOI or url per entry, the doi.org links, the
  repository's own DOI and any public line about where papers are kept. Once
  the bib has an entry and CITATION.cff exists, the same step runs
  `org_sync.py citation-refs --check`: CITATION.cff's `references:` that is not
  the bib's render fails it. The seed alone is not checked, so a repository
  turns it on with the PR that fills it.

### Archived releases

Rendered from Zenodo by `python3 -I tools/zenodo/zenodo.py table CONTRIBUTING.md
--write` (#428): one row per org repository with a concept, its concept DOI
(which resolves to the newest version) and its newest version with that
version's DOI, every DOI as Zenodo returns it; never edit the block by hand.
A repository with `zenodo = false` (skills, swarm-mcp, the site, this one;
#811) has no row.
The nightly `zenodo.yml` runs `table --check` and reports drift (a warning
and its job summary), so a release that is not in the table yet shows up the
next morning; org-bot's `release-aftercare` task opens the PR that renders
it within the hour of Zenodo archiving a release. Every older version is on the concept's Zenodo page
(AntHocNet's CONTRIBUTING lists its own); benchmarks v0.1.0 failed on the
rate limit and was archived from its tag by `zenodo.py create` on 2026-11-11
(#226).

<!-- zenodo:archived:begin (zenodo.py table --write; never edit by hand) -->
| Repository | Concept DOI | Newest version |
|---|---|---|
| AntHocNet | [10.5281/zenodo.20981979](https://doi.org/10.5281/zenodo.20981979) | v2.10.0 [10.5281/zenodo.24731885](https://doi.org/10.5281/zenodo.24731885) |
| ARA | [10.5281/zenodo.24125198](https://doi.org/10.5281/zenodo.24125198) | v1.0.0 [10.5281/zenodo.24841020](https://doi.org/10.5281/zenodo.24841020) |
| BeeAdHoc | [10.5281/zenodo.24124821](https://doi.org/10.5281/zenodo.24124821) | v0.4.0 [10.5281/zenodo.24672122](https://doi.org/10.5281/zenodo.24672122) |
| BeeSensor | [10.5281/zenodo.24835521](https://doi.org/10.5281/zenodo.24835521) | v0.1.0 [10.5281/zenodo.24835522](https://doi.org/10.5281/zenodo.24835522) |
| benchmarks | [10.5281/zenodo.24145189](https://doi.org/10.5281/zenodo.24145189) | v0.1.0 [10.5281/zenodo.24145190](https://doi.org/10.5281/zenodo.24145190) |
| HOPNET | [10.5281/zenodo.24125265](https://doi.org/10.5281/zenodo.24125265) | v0.3.0 [10.5281/zenodo.24651030](https://doi.org/10.5281/zenodo.24651030) |
| POSANT | [10.5281/zenodo.24834159](https://doi.org/10.5281/zenodo.24834159) | v0.1.0 [10.5281/zenodo.24834160](https://doi.org/10.5281/zenodo.24834160) |
| Q-Swarm | [10.5281/zenodo.24835947](https://doi.org/10.5281/zenodo.24835947) | v0.1.0 [10.5281/zenodo.24835948](https://doi.org/10.5281/zenodo.24835948) |
| sim-containers | [10.5281/zenodo.24202109](https://doi.org/10.5281/zenodo.24202109) | v1.1.0 [10.5281/zenodo.24542596](https://doi.org/10.5281/zenodo.24542596) |
| sim-tools | [10.5281/zenodo.24136068](https://doi.org/10.5281/zenodo.24136068) | v1.3.0 [10.5281/zenodo.25175040](https://doi.org/10.5281/zenodo.25175040) |
| swarm-adapter-ns3 | [10.5281/zenodo.24138628](https://doi.org/10.5281/zenodo.24138628) | v2.2.4 [10.5281/zenodo.24772927](https://doi.org/10.5281/zenodo.24772927) |
| swarm-adapter-omnet | [10.5281/zenodo.24476619](https://doi.org/10.5281/zenodo.24476619) | v2.3.0 [10.5281/zenodo.24769520](https://doi.org/10.5281/zenodo.24769520) |
| swarm-core | [10.5281/zenodo.24476619](https://doi.org/10.5281/zenodo.24476619) | v2.3.0 [10.5281/zenodo.24769520](https://doi.org/10.5281/zenodo.24769520) |
| Termite | [10.5281/zenodo.24124722](https://doi.org/10.5281/zenodo.24124722) | v0.2.0 [10.5281/zenodo.25576958](https://doi.org/10.5281/zenodo.25576958) |
<!-- zenodo:archived:end -->

### Cutting a release

**When to release** (maintainer decision 2026-11-11, on #216 and its
children). Every public repository releases, and Zenodo archives each release
(#216), except the four with `zenodo = false` (skills, swarm-mcp, the site
and this repository; maintainer decision 2026-11-22, #811), whose releases
stay GitHub releases. There is no automatic, scheduled or per-change release. A version's
scope is the set of issues labelled `release:vX.Y.Z`, set when the issue is
opened or triaged (each repository's ladder, its `docs/roadmap.md`, or, for a
repository whose ladder has not landed yet, the ROADMAP's release train;
ROADMAP "Releases"). When that version's labelled issues are done, the maintainer, or
an agent on the maintainer's instruction, dispatches `bump`; an agent never
dispatches it on its own initiative. SemVer meaning: a minor for new features
(in `benchmarks`, new runs), a patch for fixes and docs, a major for a
breaking change (an API, wire-format, manifest or marker schema change). The
first release of every repository is `v0.1.0`, unless the maintainer decides
it is `v1.0.0` (sim-containers, 2026-11-13: dispatched with `increment:
MAJOR`, below), or a repository already published versions before its first
tag: then its caller passes `first-release-from-config: true` and the first
tag continues that numbering (swarm-routing/skills, whose `plugin.json` was
at 0.32.x; maintainer decision 2026-11-17, #636). Commitizen bumps a patch only
from `fix:`, `refactor:` or `perf:` commits, so docs-only changes ride along with the
next release rather than making one of their own. While a repository is at 0.x,
Commitizen turns a breaking change into a minor (`major_version_zero`); a
major is a deliberate input of the release workflow (#211). After the release
is archived, read its concept DOI from Zenodo and set `zenodo_concept`,
reseed `CITATION.cff` and get the DOI badge (Releases and DOIs, above); a
repository with `zenodo = false` has none of these steps.

Every org repository releases through `reusable-release.yml` (#20); none
copies AntHocNet's `release.yml`. `main` takes no direct push (the `main`
rulesets require a pull request, and `GITHUB_TOKEN` cannot be a bypass
actor), so the bump goes through a PR and the tag follows the merge
(AntHocNet#789 option B, as AntHocNet#883 does for AntHocNet):

1. **Bump** (dispatch with mode `bump`). Commitizen computes the next version
   from the Conventional-Commit history since the last tag (`feat` → minor,
   `fix` → patch; a breaking change → minor while 0.x), rewrites the version
   files and writes `CHANGELOG.md`. A repository with no `v*` tag yet gets
   **v0.1.0** (ROADMAP "Releases"), or, dispatched with `increment: MAJOR`,
   the next major of its configured version (**v1.0.0** from any 0.x), or,
   where the caller passes `first-release-from-config: true`, its configured
   version bumped by the commits like any later release (#636).
   The same commit carries `org_sync.py apply` at the repository's
   `.github/org-sync.lock` commit, so a first release's new `CHANGELOG.md`
   link in the README's "Releases & citing" never turns `check / org-sync`
   red on the bump PR (#810).
   The input `increment` (`PATCH`, `MINOR`, `MAJOR`) forces the bump's size
   (`cz bump --increment`) instead of the one read from the commits (#211).
   Pass it when the version the ladder fixes differs from the one Commitizen
   would compute: a patch the maintainer authorised while `feat` commits are
   pending (`PATCH`; ARA and BeeAdHoc v0.2.1), or a `v1.0.0` / `v2.0.0`
   (`MAJOR`); otherwise leave it `auto`. Every caller forwards it
   (`increment: ${{ inputs.increment != 'auto' && inputs.increment || '' }}`
   from a `choice` input, as in `reusable-release.yml`'s caller block), and
   `release_check.py ready` fails a caller that does not (#512). A run with nothing that bumps (only
   `docs:`, `ci:`, …) fails, and nothing happens. The commit goes on the
   fixed branch `bot/release`, rebuilt on `main`'s tip, as the PR
   **`chore(release): bump version A to B`** (opened, or updated when one is
   open). It is pushed with the org GitHub App's token
   (`.github/actions/bot-token`: `BOT_APP_ID` / `BOT_APP_PRIVATE_KEY`, else
   `ORG_BOT_TOKEN`, else `GITHUB_TOKEN`), so CI runs on it. With
   `GITHUB_TOKEN` no CI starts, and the org's Actions policy
   (`can_approve_pull_request_reviews: false`, which also covers creating
   PRs) refuses the PR, so the App (or `ORG_BOT_TOKEN`) is needed. Nothing is tagged or published.
   **The ladder gate** (#430): where the repository keeps a ladder
   (`docs/roadmap.md`), a bump or dry-run whose version has no row there
   fails before anything is proposed (`release_check.py ladder`, the same
   check `ready` makes); add the version and its exit criteria in a PR
   first. A repository with no ladder gets a warning. A dry run then runs
   `release_check.py preflight` before the build: a `downstream-consumers`
   list that does not name the repository by its current name, or a PyPI
   project whose URLs name another repository, fails it there. If
   `main` moves before the merge, `bump` runs again on the new tip: org-bot's
   `release-rebuild` task (hourly) dispatches the caller with mode `bump` and
   the `increment` the PR was opened with (the PR body's `release-increment`
   line), as long as the bump PR is open and no run of that workflow is
   queued or running (#430); a PR whose body records no increment (one
   opened before the line existed) is left for a dispatch by hand, since its
   size is never guessed. A dispatch by hand does the same sooner. It only
   ever rebuilds a bump PR the maintainer asked for, never opens one.
2. **Merge the bump PR.** That is the release: the push to `main` runs the
   workflow, which releases only when the commit is the merge of a PR whose
   head is `<owner>/<repo>:bot/release` (`GET /repos/{repo}/commits/{sha}/pulls`)
   and its version is the one the PR's title names; any other push to `main`
   is a no-op. It reads every commit of the push, not only its head (#943):
   a merge queue pushes a batch at once, and a bump PR merged below another
   PR in the batch is still released, its own commit built and tagged, never
   the push's head (swarm-routing/sim-containers v1.1.0 was lost that way:
   swarm-routing/sim-containers#279 landed as `fbb8cc6` under
   swarm-routing/sim-containers#252's `04571a4`, and the caller's
   head-commit gate skipped the run). The caller's gate must read the whole
   push too (`contains(toJSON(github.event.commits.*.message), …)`, in the
   caller below): it is org-managed, the `release-gate` section of every
   caller's `.github/workflows/release.yml` (`templates/release/gate.yml`,
   #1012), so org-bot's refresh adopts it from an old head-only gate and a hand
   edit is drift; the rest of the caller stays the repository's.
   `release_check.py ready` fails a gate on `head_commit.message`. A bump that merged and never released is published
   by hand with mode `publish` and `sha: <the bump commit's full SHA>`
   ("A publish that fails, or waits", below). Before merging, read the bump PR's `CHANGELOG.md` diff: a
   version whose section would be empty (a milestone bump with no `feat`/`fix`,
   or a previous tag Commitizen cannot see) gets a hand-written paragraph or
   the regenerated entries in a commit on the bump PR first, since the
   release notes are that section (ns3-tools v1.0.0 shipped one empty,
   swarm-routing/sim-tools#185). The workflow enforces it (#524): a bump
   whose section is empty warns, and its PR body asks for the paragraph; a
   release whose merged `CHANGELOG.md` has nothing under `## vX.Y.Z` fails
   before anything is tagged or published. A bump that merged with its section
   empty (its push failed so, nothing tagged; swarm-routing/swarm-core#106) is
   released by writing the paragraph under `## vX.Y.Z` on `main` (a PR), then
   mode `publish` with the bump commit's `sha`: publish takes the empty
   section from `main`'s `CHANGELOG.md` and still tags the bump commit
   (#1049). A release already out with empty
   notes (swarm-routing/BeeAdHoc v0.2.1) is mended without hands on the
   release: write the paragraph under its heading in `CHANGELOG.md` on `main`
   (a PR), then dispatch the caller's release workflow with mode
   `release-notes` and `tag: vX.Y.Z`; it re-renders the notes from that
   section with `GITHUB_TOKEN`, keeping "Verify your download" byte for byte
   (`tools/release/release_notes.py`; the caller needs `release-notes` among
   its `mode` options and passes `tag`).
3. **Build.** The caller's `build` command (default `make dist`) writes the
   assets of the merged commit into `dist/`, with `RELEASE_VERSION` and
   `RELEASE_TAG` set. It may test what it built; a failure stops the release.
   This job's token is read-only.
4. **Sign.** `SHA256SUMS`, a CycloneDX SBOM (`<repo>-<ver>.cdx.json`), signed
   SLSA build provenance for every asset as `<repo>-<ver>.intoto.jsonl`
   (Scorecard's Signed-Releases name) and as the Sigstore bundle
   `<repo>-<ver>.sigstore.json`, and an SBOM attestation. The verify commands
   of the notes then run on the runner: a release that does not verify never
   goes out.
5. **Publish.** The merged commit is tagged `v<ver>` (tags are outside the
   branch ruleset; the `release-tags` ruleset only stops a tag being moved or
   deleted). The org App's token (else `ORG_BOT_TOKEN`, else `GITHUB_TOKEN`)
   pushes the tag: GitHub refuses a new ref to `GITHUB_TOKEN`, which can never
   hold the `workflows` permission, when the tagged commit's
   `.github/workflows/` differs from the default branch's tip, as it does when
   `main` moved while the `release` environment waited for approval
   (ns3-tools v0.1.0). Then the GitHub release is created
   with every asset and notes holding the version's `CHANGELOG.md` section,
   the checksums and the verify commands. Zenodo then archives it (above:
   the integration's pull, or, with `zenodo: true`, the `zenodo` job's push;
   never with `zenodo = false`).
   A re-run resumes: a tag already on this commit is kept and the release
   completed; a tag on another commit fails the run.
6. **Confirm the site saw it.** The publish job's last step sends the
   `org-release` `repository_dispatch` to `swarm-routing/swarm-routing.github.io`
   (#388; AntHocNet's own `release.yml` sends it too,
   swarm-routing/AntHocNet#1011). The site's `release-sync.yml` then refreshes
   its hub data (the `bot/hub-data` PR), moves the repository's
   `protocols.lock` pin if it has one (the `bot/lock` PR) and opens one
   `[release-sync] <repo> <tag>` issue there (only for a public repository
   the site lists). Each run is named after its release, `Release sync
   swarm-routing/<repo> <tag>` (swarm-routing/swarm-routing.github.io#217).
   The release counts as synced once the issue has opened and a run of that
   name has ended green: the ticket step runs even when the hub-data or lock
   step failed, so an issue alone does not prove the site is current. No one
   dispatches a missing sync by hand (#571): org-bot's hourly
   `release-sync-watch` (`cmd/release-sync-watch`) finds every release of a
   public repository published more than an hour and less than 14 days ago
   that has no issue or no green run of its name (it failed, was cancelled or
   never ran), and dispatches the site's `release-sync.yml` with `repository`
   (`owner/repo`) and `tag`, so a missed sync is dispatched within two hours.
   Every step there is idempotent, so a second run completes what is
   missing, and it leaves the existing issue alone, so the run that opened
   it stays red and the green recovery run is what counts. It waits an hour
   and keeps at most two site runs active, because the site's runs share one
   concurrency group, which keeps a single pending run, so an early or a
   third dispatch can replace another release's waiting run; and it
   dispatches a release at most once every three hours. Its lines are in the
   hourly org-bot run's summary. A green run has only dispatched the Pages
   redeploy (`pages.yml`), not waited for it: whoever cut the release still
   looks at that `pages.yml` run. The weekly Monday run is only the
   backstop. AntHocNet v2.7.0 (2026-11-13), cut
   just before its dispatch landed, reached the site only that way
   (swarm-routing/swarm-routing.github.io#134,
   swarm-routing/swarm-routing.github.io#135).

7. **The record follows by itself** (#465). Once Zenodo has archived the
   release, org-bot's `release-aftercare` task (hourly, for releases younger
   than 14 days) opens one PR per repository, with auto-merge: the shipped
   block of `docs/roadmap.md` (between `releases:shipped` markers, appended
   once as `## Shipped releases` where the ladder has none: each release, its
   date, its release page and its Zenodo version DOI), the version-DOI rows of
   a `CONTRIBUTING.md` that keeps them (AntHocNet's), and, here, the
   archived-releases table (`zenodo.py shipped`, `zenodo.py table`; every DOI
   read from Zenodo, never typed; a release joins only once Zenodo has it;
   with `zenodo = false`, every release at once, with no DOI and no table row).
   Then it runs `release_check.py after` and posts what is still open (WARN
   and FAIL lines) as one comment, updated in place, on the site's
   `[release-sync] <repo> <tag>` issue. Nothing in this step waits for a
   person; the comment says what does.

   The vcpkg port bump is watched too (#880): a release that names a port
   (`vcpkg-ports` for a reusable-release.yml caller, the `vcpkg` job's
   `PORT:` in AntHocNet's own `release.yml`) bumps it in its `vcpkg` job
   right after the publish, and a failed job turns nothing else red (the
   swarm-core v2.0.0 job failed on a portfile that still named the old
   repository; swarm-routing/vcpkg-registry#70 bumped it by hand). Org-bot's
   hourly `vcpkg-watch` (`cmd/vcpkg-watch`) checks each release published 2
   hours to 14 days ago: while swarm-routing/vcpkg-registry's
   `versions/baseline.json` lacks the version and no open registry PR carries
   it (head `bot/vcpkg-<repo>`, or a title naming the port and the version),
   it keeps `[vcpkg] <repo> <tag>: port not bumped` open here (`bug`,
   `packaging`, `priority:P2`), with the port, its baseline and what to do:
   read the run's `vcpkg` job, fix the cause, re-run it or bump with the
   registry's `tools/port_bump.py`. It closes the issue once the PR is open
   or the baseline holds the version.

Two read-only checks bracket these steps (`tools/release/release_check.py`,
the `release` skill of swarm-routing/skills): `ready <checkout> --repo
<owner>/<repo> [--version X.Y.Z | --increment SIZE]` before the dry-run or
the bump (the caller, the Commitizen config, `make dist`, the version's row
in `docs/roadmap.md`, the version being `--version` or else what the bump
would produce, `cz bump --get-next`; the repository's current name from the
GitHub API, which follows renames; the `downstream-consumers` list naming the
repository by that name; where the release publishes to PyPI, the project on
PyPI and TestPyPI, a pending publisher to add when it is not there yet, its
URLs naming no other or old repository, and the trusted publisher to confirm
on its settings page, which PyPI's API does not show; no open
`release:vX.Y.Z` issue, a `bot/release` PR behind `main`; the sim-tools
v1.1.3 dry runs failed on the ladder row, the list and the publisher after a
rename), and
`after <owner>/<repo> --tag vX.Y.Z` once the bump PR merged (the release and
its provenance, its notes not empty, the site's `[release-sync]` issue, each consumer's lock or
org-bot's bump PR, the vcpkg port, PyPI, the ladder marked shipped). Neither
writes anything; the Zenodo DOI is still read with `zenodo.py status` (none
with `zenodo = false`).

Mode `dry-run` bumps on the runner only, then builds, signs and verifies, and
stops: nothing is pushed, proposed, tagged or published, and its artifact
holds the release it would have published.

**Releasing 1.0.0 (a major)** (#211). While 0.x, `major_version_zero = true`
turns a breaking change into a minor, so a major is never computed from the
commits: it is asked for.

1. Set `major_version_zero = false` in the repository's Commitizen config
   (`.cz.toml` or `pyproject.toml`) in a PR merged before the dispatch, or a
   commit added to the bump PR before it merges. Leaving it `true` still
   gives 1.0.0 with `increment: MAJOR` (Commitizen 4.19.3), but every later
   breaking change would then bump only the minor (1.0.0 → 1.1.0), so the
   flip is part of the release.
2. Dispatch the caller's release workflow with mode `dry-run` and
   `increment: MAJOR`: the job summary and the `version` output read 1.0.0.
3. Dispatch it with mode `bump` and `increment: MAJOR`: the bump PR is
   `chore(release): bump version 0.x.y to 1.0.0`. Merging it tags and
   publishes `v1.0.0` as any other release (the release run takes the version
   from the merged commit and ignores `increment`).

A repository with no `v*` tag (a first release that is 1.0.0) does the same:
`increment: MAJOR` bumps its configured version's major, so `version =
"0.0.0"` releases 1.0.0. The caller forwards the input from its
`workflow_dispatch` (empty on a push, which is the default and changes
nothing):

```yaml
on:
  workflow_dispatch:
    inputs:
      mode: { type: choice, options: [dry-run, bump], default: dry-run }
      increment:
        description: "Force the bump's size (MAJOR for 1.0.0); auto: from the commits"
        type: choice
        options: [auto, PATCH, MINOR, MAJOR]   # a choice option cannot be empty (actionlint)
        default: auto
jobs:
  release:
    # the commit .github/org-sync.lock pins, moved by org-bot's refresh PR (ADR-0004)
    uses: swarm-routing/.github/.github/workflows/reusable-release.yml@<sha> # main@<date>
    with:
      mode: ${{ inputs.mode }}
      increment: ${{ inputs.increment != 'auto' && inputs.increment || '' }}   # auto, or a push: ''
```

Any other value fails the run in its first job, before anything is built or
pushed. `release-selftest.yml`'s `release-major` leg dry-runs
`tools/release/fixture-major/` (0.4.0, `major_version_zero = false`) with
`increment: MAJOR` and requires 1.0.0.

**A publish that fails, or waits.** Where a repository has the `release`
environment gate (Automation; off for now, #215, review #214), approving the
publish job is the maintainer's alone: an agent reports the waiting run and
never approves it. To recover a failed publish of a merged bump, re-run the
release run with **"Re-run all jobs"** (`gh api -X POST
repos/<owner>/<repo>/actions/runs/<id>/rerun`), never "Re-run failed jobs": a
partial re-run keeps the outputs and the one-day artifact of the first attempt.
The one exception is an image whose `sign` job alone failed, after the release
went out: there only "Re-run failed jobs" works, and the job says so (#1364).
The re-run keeps the bump's merge commit, rebuilds, re-attests and resumes; a
new `bump` dispatch is no substitute, since it would propose the version again
on another commit. A re-run keeps the caller's workflow file too, and with it
the commit that file pins this workflow to (ADR-0004): a fix merged here after
the release commit does not reach it, whichever re-run is chosen.

Once the GitHub release is out it is **immutable** (#1361): a re-run cannot
add, replace or delete an asset. It compares instead. The caller's rebuilt
assets must match the published ones (byte for byte, or a `.tar.gz` by the
files in it, since its headers can carry the build's time, as sim-tools' sdist
does); one that is missing or different fails `publish` with its name. The
files the workflow writes itself (`SHA256SUMS`, the SBOM, the provenance)
differ on every attempt and stay as published, as do the notes, which list the
published checksums (edit them with mode `release-notes`). The later jobs
(`zenodo`, `vcpkg`, the caller's own `pypi` and `image`) then run, with the
published files as the run's artifact; the org site and the benchmarks are not
told again (the summary has the command for the benchmark run, in case the
first run never started it). When the rebuild cannot match, those jobs are
recovered without the release run: Zenodo as in "When Zenodo fails a release",
and a caller's own publish job (PyPI) from the release's files (`gh release
download <tag>`, checked with `sha256sum -c SHA256SUMS`), never from a new
build. "Re-run failed jobs" also stops on the build's artifact, kept for one
day.

**A merged bump that never released** (#943: its push run was skipped, or
saw only another commit of a batch; no tag, no release). Dispatch the
caller's release workflow on `main` with mode `publish` and `sha:` the bump
commit's full 40-character SHA (the caller offers `publish` among its `mode`
options and forwards `sha: ${{ inputs.sha }}`). The run refuses unless the
commit is on `main`, is the merge of a `bot/release` PR, its message is
`chore(release): bump version A to B`, its version files hold `B` and
`vB` is not out yet (a tag on that very commit with no release is a failed
publish, which a new dispatch resumes; once the release is out, only "Re-run
all jobs" of the run that published it resumes, say after a failed zenodo
job); then
it builds, attests, tags and publishes that commit, with Zenodo, vcpkg and
the notifications, exactly as its push would have. The notes are the bump
commit's `## vB` section; when that is empty (the push failed on #524's
rule), they are the same section of `CHANGELOG.md` on `main`, the dispatched
commit, so write the paragraph there first (a PR); both empty fail before
anything is tagged (#1049). The `mode` output reads
`release`, and the `commit` output is the commit published. An agent
dispatches it only on the maintainer's instruction, as `bump`. A caller's
`image` job still builds the run's own commit (`reusable-ns3-image.yml` has
no ref input yet): after a manual publish, check the image's tag by hand.

To adopt it, a repository adds a Commitizen config (in `pyproject.toml`, or
`.cz.toml` as in `tools/release/fixture/`):

```toml
[tool.commitizen]
name = "cz_conventional_commits"
version = "0.0.0"
version_scheme = "semver"
tag_format = "v$version"
major_version_zero = true
update_changelog_on_bump = true
version_files = ["VERSION"]   # every file that carries the version, e.g. "CITATION.cff:^version:"
```

a `make dist` target that writes its assets into `dist/`, and a workflow:

```yaml
name: Release
on:
  workflow_dispatch:
    inputs:
      mode:
        description: "dry-run: bump, build, attest and verify on the runner only; bump: open the bump PR (merging it releases); publish: release the merged bump commit `sha` that never released"
        type: choice
        options: [dry-run, bump, publish]
        default: dry-run
      sha:
        description: "publish only: the merged bump commit's full SHA"
        type: string
        default: ''
  push:
    branches: [main]   # the merged bump PR releases; any other push is a no-op
permissions:
  contents: read
# One run per commit at a time, never cancelled (a later run must not replace
# a merged bump's pending release).
concurrency:
  group: release-${{ github.sha }}
  cancel-in-progress: false
jobs:
  release:
# org-sync:begin release-gate
    # Saves a runner on ordinary pushes; the workflow itself checks the PR.
    # Every commit of the push, never only its head: a merge queue batches the
    # bump PR below another (swarm-routing/.github#943, swarm-routing/.github#1012).
    # Quoted: the expression holds ': ', which YAML reads as a mapping in a plain scalar.
    if: "${{ github.event_name != 'push' || contains(toJSON(github.event.commits.*.message), 'chore(release): bump version ') }}"
# org-sync:end release-gate
    permissions: { contents: write, pull-requests: write, id-token: write, attestations: write }
    uses: swarm-routing/.github/.github/workflows/reusable-release.yml@<sha> # main@<date>  (ADR-0004)
    with:
      mode: ${{ inputs.mode }}   # empty on push: release
      sha: ${{ inputs.sha }}     # publish only; '' on push
    secrets:
      BOT_APP_ID: ${{ secrets.BOT_APP_ID }}
      BOT_APP_PRIVATE_KEY: ${{ secrets.BOT_APP_PRIVATE_KEY }}
      ORG_BOT_TOKEN: ${{ secrets.ORG_BOT_TOKEN }}
```

Run the dry run first. The publish job runs in the `release` environment,
which is ungated for now (maintainer decision 2026-11-11: set
`release_environment = false` in the repository's `[settings]`, Automation,
above); `release_environment = true` would make the maintainer approve each
publish. A repository that ships an
ns-3 module adds an `image` job after `release` that calls
`reusable-ns3-image.yml` with `tag: ${{ needs.release.outputs.tag }}` and
`if: ${{ needs.release.outputs.mode == 'release' }}` (Images, below; the
workflow's header has the snippet), so each release has both the module
tarball and the image. Users verify a download with:

```bash
grep ' <asset>$' SHA256SUMS | sha256sum -c -   # fails when the file is missing or renamed
gh attestation verify <asset> --repo swarm-routing/<repo> \
  --signer-workflow swarm-routing/.github/.github/workflows/reusable-release.yml
gh attestation verify <asset> --repo swarm-routing/<repo> --predicate-type https://cyclonedx.org/bom \
  --signer-workflow swarm-routing/.github/.github/workflows/reusable-release.yml
```

Every check names the signer workflow: without `--signer-workflow`, `gh`
expects the signer in `--repo`, and the signer is this repository's
reusable workflow, not the caller's.

Inputs (a public contract, golden rule 10: they are only added, with
backward-compatible defaults): `build` (`make dist`), `dist-dir` (`dist`),
`working-directory` (`.`), `sbom-path` (`.`, the checkout at the release
commit), `dry-run` (`false`; `true` is mode `dry-run`), `mode` (empty:
`release` on a push, `bump` otherwise; or `bump`, `release`, `dry-run`),
`increment` (empty: from the commits; or `PATCH`, `MINOR`, `MAJOR`, in bump
and dry-run modes, #211).
Secrets (optional): `BOT_APP_ID`, `BOT_APP_PRIVATE_KEY`, `ORG_BOT_TOKEN`.
Outputs: `mode` (`bump`, `release`, `dry-run`, or `none` for a push that is
not a merged bump PR), `version`, `tag`, `artifact`, `pull-request` (bump
mode).

### Images

No repository builds its own ns-3 (#107). Every protocol image is built by
`reusable-ns3-image.yml` `FROM ghcr.io/swarm-routing/ns3-dev@sha256:…`: the
`ns3-dev:<version>-<profile>` tag is resolved to its digest once, the
repository's modules and their dependencies are built on that warm tree by
`ns3-build-contrib`, and their `test.py` suites run on the built image before
anything is pushed. Each image records its base in the label
`io.github.swarm-routing.ns3-dev.digest`, and its commit and every
dependency's commit in its other labels; it is signed (cosign keyless), with
build provenance and a CycloneDX SBOM. The workflow's header has the caller
examples and the verify commands (`cosign verify`, `gh attestation verify`).

- **Releases** publish `ghcr.io/swarm-routing/<repo>:<version>-<profile>`,
  `optimized` and `debug` by default: a caller names the package after its
  repository with `image: <repo>` (epic #370; the input's default stays
  `<repo>-ns3`, as golden rule 10 keeps a default's meaning, #371). Each release also moves the rolling `latest-<profile>`,
  and `latest` (its optimized image), to its digests, so a project can
  follow the newest release without a hash; a re-run of an older release
  never moves them back, and a pre-release never moves them (#373). When the
  `sign` job fails (signature, provenance, SBOM, rolling tags), "Re-run failed
  jobs", never "Re-run all jobs", completes the pushed image without a rebuild
  (#1364). For the rolling tags alone, once the run can no longer be re-run,
  `tools/images/rolling_tags.py move --repo …
  --tag vX.Y.Z --profile <p> --verify-signature` repairs it from the version
  tag's digest, with no rebuild.
- **Campaigns** build one image per (commit, base digest),
  `<repo>-dev:<commit7>-<base7>-<profile>` (the caller passes `image:
  <repo>-dev` and `tag: <commit7>-{base7}`), with `skip-existing: true`, so a second call with
  the same pair pushes nothing; every cell pulls it by digest. A campaign on a released version uses the release image.
  A plan that pins its base (`base = "<version>-<profile>@sha256:…"`,
  swarm-routing/sim-tools#458) passes the pin as `base-digest` (one profile),
  so the image is built FROM it whatever the tag points to by then (#1152).
- **Version tags never move.** A release tag that exists fails the build;
  only the `latest…` tags move. Anything that produces a published number
  pins a version tag or a digest, never `latest` (benchmarks rule 11). A
  campaign image is kept while any `swarm-routing/benchmarks` manifest names
  it.
- **Development images** live in a `<repo>-dev` package (a repository's
  campaign images: `anthocnet-dev`, `ns3-tools-dev`; epic #370) and are
  deleted after 2 days by a job of the owning repository's main pipeline
  that calls `reusable-dev-image-cleanup.yml` (`packages: <repo>-dev`, the
  job granted `packages: write`). A pinned image is never deleted:
  `tools/images/retention.py` keeps every version whose digest or tag a
  committed file names, on the default branch of any public org repository
  or the head of an open `swarm-routing/benchmarks` PR, as well as the
  package's newest image, its untagged versions and the signatures of the
  images it keeps (#371). Commit a campaign's plan, with its image digest,
  before dispatching it.
- **The CI tools image** `ghcr.io/swarm-routing/ci-tools` carries the org's
  Go pipeline tools (ADR-0002): built from this repository's `cmd/` by
  `ci-tools-image.yml` on `docker/ci-tools/Dockerfile` (a digest-pinned
  `golang` build stage at go.mod's `toolchain` version, a digest-pinned
  `gcr.io/distroless/static-debian12:nonroot` runtime, the `ci-tools`
  dispatcher as entrypoint). It is built once per change, pushed as a
  candidate to `ci-tools-dev`, tested on that digest, and on `main` the same
  digest is copied to `ci-tools` (no rebuild), signed and attested; a
  workflow runs a tool in a `run:` step with
  `docker run --rm --user "$(id -u):$(id -g)" -v "$GITHUB_WORKSPACE:/github/workspace:ro" -w /github/workspace ghcr.io/swarm-routing/ci-tools@sha256:<digest> <tool> …`
  (read-only mounts, the runner's user, output printed and redirected by the
  step), never a tag and never `uses: docker://`, which ended in
  `startup_failure` on a caller (ADR-0002, amended 2026-11-17). The image has
  no git and no `gh`: a tool that needs either reads git's files itself, as
  `cmd/check-headers` does. Dependabot keeps both bases
  current (`.github/dependabot.yml`). No pin is bumped by hand (#533): the
  promote job dispatches org-bot's `ci-tools-digest`, which resolves
  `ci-tools:latest` to its digest, verifies its keyless signature by
  `ci-tools-image.yml` on `main`, and runs `cmd/ci-tools-digest` from that
  digest: every `ghcr.io/swarm-routing/ci-tools@sha256` pin under
  `.github/workflows/` and `.github/actions/` (here also `templates/`) of
  every public repository moves to it, only forward (each image's
  `org.opencontainers.image.revision` label, compared on this repository),
  in one pull request per repository on `org-bot/ci-tools-digest`
  (`chore(deps): bump ci-tools to sha-<sha7>`, auto-merge on). A pin whose
  image cannot be placed is kept and named, an open hand PR bumping the
  same pin holds the repository, and an org-managed file moves with its
  template here. The daily org-bot run is the backstop.

## Quality gates

The org's reusable workflows carry the checks; a repo turns them on in its
caller. Order of adoption and the decisions behind them: #35.

| Check | Where | Default |
|---|---|---|
| PR title is a Conventional Commit | `reusable-pr-title.yml` | on in every caller; org-sync places the caller, `pr-title.yml` (#131) |
| clang-format (org `.clang-format`) | `reusable-ns3-ci.yml` `format` | on |
| Strict warnings as errors on the repo's own modules (ns-3 headers exempt) | `reusable-ns3-ci.yml` `strict-warnings` | off; turn on from a module's first PR |
| Determinism: same seed byte-identical, another seed differs (invariant 4) | `reusable-ns3-ci.yml` `determinism` | off; give it a short program with `{seed}` that prints its results (the marker lines) on stdout. Only stdout is compared: logging and sanitizer output on stderr are not results. A program that prints its seed (a `firstRun=` field, a run index) strips it with `determinism-normalize`, or the label alone would satisfy "seed 2 differs" |
| C++ coverage (gcovr), report-only. With `coverage-branch-filter: true`, the branches gcov adds for exception edges and those gcovr's heuristic judges unreachable are not counted (`--exclude-throw-branches --exclude-unreachable-branches`; decision of 2026-11-15, #425), so the Codecov and SonarQube Cloud condition coverage is closer to the conditions a test can take (a heuristic, not proof that each remaining branch is reachable) | `reusable-ns3-ci.yml` `coverage` | off; the branch filter off unless the caller sets `coverage-branch-filter: true` (ns3-swarm-core does) |
| SonarQube Cloud CI analysis (compile database + gcovr coverage of the repo's own modules) | `reusable-ns3-ci.yml` `sonar` + the org secret `SONAR_TOKEN`; the repo's `sonar-project.properties` (org-sync seed). A repo with Python passes `sonar-python-coverage: python-coverage` and makes the CI job `needs:` its `reusable-python-ci.yml` job in the same workflow, so the one analysis imports coverage.py's report too (SonarQube Cloud keeps one analysis per branch) | off; skipped on fork PRs and while the project is on Automatic Analysis |
| Codecov upload of that coverage, report-only (PR comment, badge) | `reusable-codecov.yml` in a job `needs: ci` with `id-token: write` (GitHub OIDC; no Codecov token is stored); the repo's `.codecov.yml` (org-sync seed). It uploads the `coverage` artifact, so the CI job needs `coverage` or `sonar` on and the `debug` profile | off; an upload failure, or no artifact, never fails CI |
| clang-tidy (org `.clang-tidy`: bug-finding and performance checks), findings as errors, on a protocol's `core/` sources (its tests excluded) | the repository's `core` check (`core.yml`), which sparse-checks `.clang-tidy` out of this repository as it does `.clang-format` (#635) | on in ARA, BeeAdHoc, Termite and HOPNET |
| Release build of `core/` and its tests with `-fPIC`, as its vcpkg port is compiled (GCC warns differently there than in Debug, and warnings are errors), then ctest | a step of the repository's `core` check: the action `.github/actions/core-release` after `setup-vcpkg`, never a copy of its commands (#922), with `warnings-as-errors: 'true'` where `core/` sets no `-Werror` | for every repository whose release passes `vcpkg-ports` |
| Container lint and scans: hadolint, Trivy config and image reports to code scanning | `sim-containers` `container-security.yml`, `publish-images.yml` | on there |
| ruff check + format (org `ruff.toml`) and Python coverage, report-only, child Python processes included (`patch = subprocess`, #480; a repo's own coverage config wins) | `reusable-python-ci.yml` (`measure-subprocesses: false` measures the test process only) | on in every caller |
| OpenSSF Scorecard, report-only: score published to the OpenSSF API (badge) and SARIF to code scanning | `reusable-scorecard.yml`, called by org-sync's `.github/workflows/scorecard.yml` (weekly, on push to `main`, on demand) | on in every public repo; a private one lists the workflow in `skip` |

Coverage has no threshold: read it as a map of untested paths (AntHocNet #162).
A floor, if ever, is chosen from evidence in its own issue. Codecov's statuses
(project: no drop over 1%, patch: 80%) are information, not a required check.
SonarQube Cloud and Codecov were adopted on 2026-11-09 (#35, #24). A C++ repo
switches its SonarQube Cloud project to CI-based analysis (Administration >
Analysis Method) when it turns `sonar` on: Automatic Analysis cannot import
coverage, and the two cannot run together. Their badges come from org-sync
(`sonar`, `codecov`, `coderabbit` in `badges`; `[quality] sonar = false` in
`org-sync.toml` for a repository with no SonarQube Cloud project yet); the org profile shows each
repository's quality gate and coverage.

OpenSSF Scorecard (#23) runs from the reusable workflow, not a copy per repo:
the Scorecard API accepts a published result only from a workflow that keeps
its [restrictions](https://github.com/ossf/scorecard-action#workflow-restrictions),
and it checks the called workflow (the one holding the `ossf/scorecard-action`
step), so `reusable-scorecard.yml` keeps them: no top-level `env` or
`defaults`, no workflow-level write permission, `id-token: write` on the
Scorecard job only, a literal Ubuntu runner, and only `uses:` steps from the
approved actions. The caller's job grants `security-events: write` and
`id-token: write`. The `scorecard` badge (org-sync) appears with the workflow,
and the first push to `main` after it lands publishes the first score. A low
score is a finding to triage in an issue, not a build break. Whether a repo
also fills the CII Best Practices questionnaire is decided per repo on #23. A
repo registered at [bestpractices.dev](https://www.bestpractices.dev) names its
project as top-level `bestpractices_project = "<id>"` in
`.github/org-sync.toml`; the `bestpractices` badge (org-sync, in the Trust
row after Scorecard) then shows its level, `in progress` until the passing
criteria are answered. A repository that sets its own `badges` list also adds
`"bestpractices"` to it.

### OpenSSF Best Practices

bestpractices.dev has no write API: every answer is saved by a person logged
in to the site, and no workflow logs in, keeps a session or submits answers
(maintainer decision 2026-11-13, kept 2026-11-16). Everything before that
click is automated, read-only towards the site, by the Go tool
`cmd/bestpractices` (`internal/bestpractices`; the port of the former
`tools/bestpractices/bestpractices.py`, #391, #531): the maintainer's one step
is **Save**, once per project, only when something changed. By hand, from a
`swarm-routing/.github` checkout with the `go.mod` toolchain (or the
`bestpractices` skill's wrapper):

- **Scope.** Every public org repository is registered (maintainer decision
  2026-11-16): each gets its `.bestpractices.json` and, until it is
  registered, a `[bestpractices]` issue with the registration steps. A
  repository opts out with `bestpractices = false` under `[settings]` in its
  `.github/org-sync.toml`; its open issue then closes at the next run.
- **Register.** `go run ./cmd/bestpractices register swarm-routing/<repo> --dir ../<repo>`
  first asks the site whether the repository is registered. If not, it says
  where to register (https://www.bestpractices.dev/en/projects/new; the site
  has no pre-filled registration form): the maintainer registers it there,
  logged in. If it is, it prints the project id, the
  `bestpractices_project = "<id>"` line for `.github/org-sync.toml`, and the
  site's proposal links for that project
  (`/en/projects/<id>/passing/edit?<criterion>_status=…`, each at most 1800
  characters, since the site keeps the link in its session cookie while it
  sends the maintainer to log in and a longer one fails there (#626); no
  justification is ever cut, and the owner-only criteria are left out;
  `--answers FILE` proposes a reviewed `.bestpractices.json`). Nothing is
  saved by opening a link.
- **Licence of the answers.** bestpractices.dev publishes what a project
  submits under [CDLA-Permissive-2.0](https://cdla.dev/permissive-2-0/), so
  write nothing in a justification that cannot be released under it.
- **The answers, `.bestpractices.json`.** `go run ./cmd/bestpractices answers ../<repo> --write`
  writes it at the repository's top level: every passing criterion the
  repository gives evidence for, each justified by its full https URL on
  `main`. Evidence is what a CI workflow runs (on push, pull request, merge
  group or schedule, itself or through the workflow that calls it): a
  sanitizer or fuzzer flag in a step, a CodeQL analysis step, a reusable
  workflow called with the input that turns its tool on (`sonar: false` is
  no analysis). A word in a comment, a step name or a description string is
  not; where nothing runs, the answer stays `?` (#559). org-bot's task `bestpractices` regenerates it in every public
  repository and opens a PR when it changes: daily, and at once when a push
  to `main` touches the files the answers read (the org-managed
  `bestpractices-evidence.yml` sends repository_dispatch `bestpractices`). The
  crypto criteria are N/A unless the code calls a crypto library (`ssl`,
  `hmac` and `secrets` count; `hashlib` for a checksum does not) or
  `.github/org-sync.toml` sets `bestpractices_crypto = true`.
  `static_analysis_fixed` is Met only where a static-analysis finding
  blocks the merge: the ruleset's CodeQL gate (`code_scanning = true` under
  `[settings]`), or an analyser whose finding fails its run (ruff,
  staticcheck, shellcheck, actionlint, hadolint, clang-tidy with warnings as
  errors) in a job a `required_checks` entry runs, itself or through
  `needs:` (#634). `test_most` and `tests_are_added` stay `?` in the file
  (org-bot's checkout is shallow and offline) and are read by the weekly
  check from the history (`history.go`, #634): `tests_are_added` is
  proposed Met when the repository has a written test policy and at least
  half of its 10 most recent merged `feat`/`fix` pull requests that change
  code also change a test (at least 3 such pull requests);
  `test_most` when Codecov's public record of `main`, at most 90 days old,
  covers more than 50%. Otherwise they stay `?`, and the check's output
  says what it read.
- **The maintainer answers the owner-only criteria** on the site:
  `know_secure_design`, `know_common_errors`, `vulnerabilities_fixed_60_days`,
  `vulnerabilities_critical_fixed`, `no_leaked_credentials`,
  `report_responses`, `enhancement_responses`,
  `vulnerability_report_response` (self-assessments, or facts behind the
  Security tab). They are always `?` in the file. Five of them the
  maintainer attested once for every project (decision 2026-11-17,
  swarm-routing/AntHocNet#790) in `.github/bestpractices-owner.toml`, and
  the weekly check puts them in the proposal links, citing that file once
  (by URL in the first of them; the others name that one):
  `know_secure_design` (its core clause only where there is a `core/`),
  `know_common_errors` (naming only the CI checks the repository's
  `.bestpractices.json` justifies), `vulnerabilities_fixed_60_days` and
  `vulnerabilities_critical_fixed`, Met by default (maintainer decision
  2026-11-17, #629: every alert is to start an automated fix), and `no_leaked_credentials` only when the check reads
  the repository's open secret-scanning alerts with the bot's token and
  none is open. The check reads the open code-scanning and Dependabot
  alerts too and withdraws a vulnerability answer only past its age guard:
  `vulnerabilities_fixed_60_days` for a medium or higher alert open more
  than 45 days (an escalation margin before the criterion's 60),
  `vulnerabilities_critical_fixed` for a critical alert open more than 14
  days. Both answers state how many critical and high
  vulnerabilities are open in the repository; a Scorecard finding is policy
  and counts for neither. An alert listing the token cannot read is named on the issue and
  turns the run red (the org App needs read access to code-scanning,
  Dependabot and secret-scanning alerts); it leaves `no_leaked_credentials`
  `?` but not the two defaults. An alert that withdraws an answer is a
  finding; its issue is the alert's `security` ticket, which the hourly
  `security-alerts` task keeps and raises to `priority:P1` on the same
  thresholds. The other three,
  `report_responses`, `enhancement_responses` and
  `vulnerability_report_response`, the weekly check reads from the
  repository's history (`history.go`, #613) and proposes Met only when
  the data shows it: a majority of the `bug` (`enhancement`) issues opened
  in the last 12 months by someone outside the project (not an owner,
  member, collaborator or bot) had a maintainer's or a bot's comment, or
  were closed, within 14 days (a report younger than 14 days and not yet
  answered is not counted); every private vulnerability report (security
  advisory) of the last 6 months was published or closed within 14 days.
  An empty history, or one that does not show it, leaves them `?`, with the
  numbers and the query in the owner-only list; never from a file.
- **The weekly check.** `bestpractices.yml` runs `bestpractices check --issues`
  from the `ci-tools` image (by digest) with the bot's token. For each public
  repository it reads the project's public JSON (one request a second, never a
  POST) and keeps one `[bestpractices] N finding(s)` issue per repository: a
  registered repository without `bestpractices_project`, answers in
  `.bestpractices.json` the site does not have yet, answers the site
  contradicts, justifications pointing at files no longer on `main`, a lost
  level, a Met the file no longer finds evidence for, or a workflow-based
  answer whose saved justification cites a workflow the file no longer
  cites; or, for a repository in scope that is not registered, the
  registration steps. A registered project's issue carries the **proposal
  link(s) for exactly what differs**, numbered "Link i of N" in the form's
  order under "Open, review, Save" (with a fallback: log in first, then open
  the link), and lists
  the owner-only criteria still `?` on the site, which are never findings: they
  neither open nor update an issue (swarm-routing/AntHocNet#790). The issue
  updates in place when its findings or links change and closes itself when
  the site matches. It is report-only, never a required check.

## AI agents

Every repo carries an `AGENTS.md` (what the repo is, build & verify, golden
rules, conventions, the org's working defaults, session habits, response style
and agent pitfalls, where to look), in the shape of AntHocNet's, and a
`CLAUDE.md` that is the single line `@AGENTS.md` and nothing else (#277): Claude
Code reads `CLAUDE.md`, every other agent reads `AGENTS.md`, and each rule is
written once. `CLAUDE.md` is an org-managed file, so text added to it is drift;
anything a repository wants an agent to know goes in its `AGENTS.md`. Change a convention here and in each repo's `AGENTS.md` together.
