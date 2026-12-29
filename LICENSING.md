# Licensing

`swarm-routing/.github` is licensed per directory, under the same rules as
[AntHocNet](https://github.com/swarm-routing/AntHocNet/blob/main/LICENSING.md), the source repository
([ADR-0028](https://github.com/swarm-routing/AntHocNet/blob/main/docs/adr/0028-core-is-dual-licensed.md)):

| Path | What | Licence |
|------|------|---------|
| `.github/workflows/` | the reusable workflows and this repo's CI | `MIT OR GPL-2.0-only` |
| `.github/actions/` | the composite actions this repo's and other repositories' workflows use (the bot token, setup-vcpkg, the Release build of a core, the docs-only test, the API checks) | `MIT OR GPL-2.0-only` |
| `tools/` | the licence-header checker and other org CI scripts | `MIT OR GPL-2.0-only` |
| `tools/checks/fixtures/ns3-ci/` | the ns-3 contrib module `ns3-ci-selftest.yml` builds (its `.h`/`.cc` listed with `--gpl-only`) | `GPL-2.0-only` |
| `tools/checks/fixtures/ns3-image/sibling/ns3/` | the ns-3 contrib module `ns3-image-selftest.yml` builds as a `:subdir` dependency (its `.h`/`.cc` listed with `--gpl-only`) | `GPL-2.0-only` |
| `tools/checks/fixtures/ns3-image/sibling/core/` | that module's simulator-free sibling `core/`, reached as `../core` | `MIT OR GPL-2.0-only` |
| `cmd/`, `internal/`, `go.mod`, `docker/` | the org's Go pipeline tools and the `ci-tools` image that ships them (ADR-0002) | `MIT OR GPL-2.0-only` |
| `templates/` | what `tools/org-sync` renders into each repo (AGENTS.md/CLAUDE.md sections, SECURITY, ADR, Makefile, README) | `MIT OR GPL-2.0-only` |
| `.clang-format`, `.hadolint.yaml` | the org C++ style; the hadolint settings of the `ci-tools` Dockerfile | `MIT OR GPL-2.0-only` |
| `labels.json` | the label taxonomy | `MIT OR GPL-2.0-only` |
| `ISSUE_TEMPLATE/`, `pull_request_template.md` | the default issue and PR forms | `MIT OR GPL-2.0-only` |
| `SUPPORT.md` | docs: the default support policy | `GPL-2.0-only` |
| `CODE_OF_CONDUCT.md` | the Contributor Covenant 2.1, adapted only by its contact | `CC-BY-4.0` (its own licence) |
| `profile/`, `CONTRIBUTING.md`, `README.md`, `AGENTS.md`, `CLAUDE.md`, `SECURITY.md` | docs | `GPL-2.0-only` |
| `docs/` | docs: the agent reference pages (`tools.md`, `where-to-look.md`, `agents.md`), the ADRs (`docs/adr/`), the research pages (`docs/research/`) | `GPL-2.0-only` |
| `DCO` | the Developer Certificate of Origin 1.1, verbatim | its own notice: The Linux Foundation, verbatim copies only |
| everything else | | `GPL-2.0-only` |

Texts: [`LICENSE`](LICENSE) (GPL-2.0) and [`LICENSE-MIT`](LICENSE-MIT) (the
MIT option). Each source file states its licence in its
`SPDX-License-Identifier` line; CI checks it
(`swarm-routing/.github` `cmd/check-headers`; locally `tools/checks/check-headers.sh`).

## What this means in practice

- **The dual-licensed paths** (a simulator-free `core/`, the standalone
  tooling) may be used under MIT on their own — in another simulator, a routing
  daemon, firmware, or a closed product — keeping the copyright notice and the
  MIT text, or under GPL-2.0-only. Each such source file (`.h`, `.hpp`,
  `.cc`, `.cpp`, `.go`, `.py`, `.sh`) says so in its header (`//` comments
  for C++ and Go, `#` for Python and shell).
- **The ns-3 modules, the site, docs and data are GPL-2.0-only.** An ns-3
  module builds only inside a GPL-2.0 ns-3 tree, so an MIT option would change
  nothing for it. `CODE_OF_CONDUCT.md` is the exception: it is the Contributor
  Covenant and keeps its CC-BY-4.0, so a change to it is offered under
  CC-BY-4.0.
- **The dependency only goes one way.** GPL code may use the dual-licensed
  parts; they never pull GPL-only code in. A `core/` file includes only the C++
  standard library and other `core/` files. CI enforces it.
- **Combined artifacts** (an ns-3 build, a published image, the site) are
  distributed under GPL-2.0; each dual-licensed file inside keeps its notice.
- **Contributions** to the dual-licensed paths are accepted under both
  licences; anywhere else under GPL-2.0-only. Code arriving from another
  project keeps its own licence and may only land where that licence fits
  (GPL-2.0-only code never in a dual path; third-party code, such as AntHocNet's
  vendored AOMDV/GPSR, only with its provenance recorded).
