# Documentation standard

How every `swarm-routing` repository documents itself: the README's
sections, the pages under `docs/` and their names, figures, and the rules
that let a researcher get from an idea to its paper, its parameter and its
class. The decision and its reasons are
[ADR-0007](adr/0007-one-documentation-standard.md); the survey behind it is
#1043.

It is for whoever writes or reviews a README or a docs page, person or
agent. `tools/docs-review/check_docs.py` checks what a script can decide
([Enforcement](#enforcement)); the rest is the reviewer's.

What already had a rule keeps it, and this page only names the file: the
badge table and the citing section (org-sync), the developer guide
([CONTRIBUTING "Developer guide"](../CONTRIBUTING.md#developer-guide)), the
class documentation and the install guide
([CONTRIBUTING "Class documentation and install guide"](../CONTRIBUTING.md#class-documentation-and-install-guide)),
the fidelity sheet and the bibliography
([CONTRIBUTING "References"](../CONTRIBUTING.md#references)), ADRs and RCAPAs.

## Profiles

A repository's profile decides which sections and pages it needs. It
follows the org-sync `kind`, and `[docs] profile` in
`.github/org-sync.toml` overrides it where the kind says too little (an
adapter or a tool whose kind is `protocol` or `c-cpp` for its build):

| Profile | Default for kind | What it is |
|---|---|---|
| `protocol` | `protocol` | a routing protocol: a simulator-free `core/` and its ns-3 module |
| `adapter` | set by `[docs] profile` | a host for the cores (ns-3, OMNeT++, the daemon) |
| `core` | `c-cpp` | a C++ library other repositories build on |
| `tooling` | `python`, `container`, `skills` | scripts, images, pipelines, skills |
| `site` | `site` | a web site or UI |
| `data` | `data` | published measurements |

A settings-only repository (`[settings]` and no `kind`, as `.github`) has no
profile; the standard is guidance there.

## README

One order. A section a profile does not need is left out, never renamed;
the managed sections stay where org-sync puts them.

| # | Section | It answers | Required for |
|---|---|---|---|
| 1 | `# Title`, the badge table (managed) | | all |
| 2 | the opening: 2 to 5 sentences, no heading | What is it, for whom, and which paper it implements (its DOI link) or which problem it solves. No status, no numbers. | all |
| 3 | `## Status` | The released version, the gates it cleared (golden rule 6), what does not work yet; links `docs/roadmap.md`. | all |
| 4 | `## Quick start` | The shortest commands from nothing to a visible result (a scenario's output, a served page, one tool run, one number read), copied from CI or the Makefile; links `docs/install.md` or `docs/development.md` for the rest. | all |
| 5 | `## How it works` | One Mermaid diagram and at most three paragraphs: the mechanism (protocol), the ports and layers (core, adapter), the pipeline (tooling, site), the schema (data); links `docs/architecture.md`. | all |
| 6 | `## Configuration` | The three to five parameters a first user changes, and a link to `docs/configuration.md`. | protocol, adapter, core; others when they have parameters |
| 7 | `## Documentation` | A table (page, what it answers): the docs map's main pages, the class documentation (`https://swarm-routing.github.io/<Project>/api/`), the project's page on the site. | all |
| 8 | the repository's own sections | Whatever is only its own (network regimes, an image matrix). Each at most 40 lines, else a docs page. | optional |
| 9 | Releases & citing, Develop, Contributing, Epics, Licence | Managed or from the README seed, as today. | as today |

- Length: at most 200 lines of its own (managed sections and blank lines
  not counted). Reference material is a docs page.
- Status is written in `## Status` and `docs/roadmap.md` and nowhere else;
  the opening has no `**Status:**`.
- Skeletons to copy, one per profile:
  [`templates/readme/`](../templates/readme/).

## docs/

Lower-case, hyphenated file names; these names and no synonyms
(`configuration.md`, not `config.md` or `parameters.md`;
`architecture.md`, not `design.md`; `img/`, not `images/` or `figures/`).

| File | Content | Required for |
|---|---|---|
| `docs/README.md` | The map: every page, one line each, grouped *Understand*, *Build and extend*, *Measure and reproduce* (AntHocNet's shape). | every repository with more than one page |
| `docs/architecture.md` | Layers, ports and data flow, a diagram each. Every class and port is named with its file path and linked to its page in the class documentation. | protocol, adapter, core; recommended for tooling and site |
| `docs/configuration.md` | One table, one row per key ([below](#docsconfigurationmd)). | protocol, adapter, core; any repository with parameters |
| `docs/fidelity.md` | What the implementation reproduces from its paper, and every deviation (`tools/fidelity/fidelity.py`). | protocol |
| `docs/install.md` | The install guide (#881). | C++ kinds |
| `docs/development.md` | The developer guide (#490). | all |
| `docs/roadmap.md` | The release ladder and each release's exit criteria. | every repository with releases |
| `docs/where-to-look.md` | The long form of AGENTS.md's "Where to look". | optional, once that table passes 15 rows |
| `docs/adr/`, `docs/rcapa/` | Decisions and RCAPAs, each with its index. | all |
| `docs/img/` | Figures ([below](#figures)). | where figures exist |
| `docs/api/` | The Doxyfile and, where the README is not a good landing page, `mainpage.md`. The main page links `architecture.md` and `configuration.md`. | C++ kinds |
| `CONTEXT.md`, `## Glossary` | Every term of art the docs use, one line each, with the DOI of the paper that defines it. No separate glossary file. | all |

Stubs to copy: [`templates/docs/`](../templates/docs/).

### docs/configuration.md

Every parameter a user can set, in **one table**, and nowhere else: other
pages link the row and do not restate the default.

| Column | Content |
|---|---|
| Name | The key as the code spells it, in backticks, with the file that declares it. |
| Type | `double`, `Time`, `bool`, an enum's values. |
| Default | The value in the code today. |
| Unit | `s`, `ms`, `hops`, `packets`, or `none`. Never empty. |
| Range | The values that are valid, or checked. |
| Source | Where the default comes from: the paper's section, table or equation with its DOI link; the issue or benchmark run that calibrated it; or `implementation choice` with one clause of why. Never empty: a default nobody can trace is how AntHocNet's `hopTimeSec` went wrong (swarm-routing/AntHocNet#88). |
| Set by | The ns-3 attribute, CLI flag, environment variable or build argument that changes it; `rebuild` when only the source does. |

Every ns-3 attribute the repository's own `model/` registers
(`AddAttribute`) has its row. A large repository may split the table by
component under `##` headings, each with the same columns.

## Figures

1. **Mermaid first.** A diagram Mermaid can draw (flow, sequence, state,
   class, layers) is a ```` ```mermaid ```` block in the page that uses it:
   it is text, it diffs, and GitHub and the site both render it.
2. **Otherwise SVG with its source.** The SVG goes in `docs/img/`, and its
   source next to it under the same stem: `route-setup.svg` with
   `route-setup.drawio`, `.puml`, `.dot`, `.mmd` or the `.py` that plots it.
3. **A raster image (PNG or WebP) only for a screenshot or a plot of
   measured data**, and only with what regenerates it. No JPEG, GIF or PDF
   figures.
4. **No figure without a source.** A figure has a same-stem source file,
   or a row in the `README.md` of its directory (`docs/img/README.md`):
   file, source or script, the command that regenerates it, what it shows.
   A hand-drawn SVG that is its own source says so in that row.
5. **Regenerate, never hand-edit.** Change the source or the script and
   run it again; a repository with generated figures has a `make figures`
   target that rebuilds all of them.
6. **Names:** `<topic>-<what>.<ext>`, lower-case, hyphenated, no version or
   date.
7. **Alt text** on every embedded image: a sentence saying what the figure
   shows, not its file name. A figure that carries a number has a caption
   line under it naming the release, the run and the seeds.
8. **Readable in GitHub's light and dark themes:** an SVG with no fixed
   white background and `currentColor` text, or a `<picture>` pair
   `<stem>-light` / `<stem>-dark`; Mermaid with no hard-coded colours.
9. **Size:** an SVG at most 200 kB, a raster image at most 300 kB. Larger
   goes to a release asset or the site.
10. **Benchmark plots stay with their data**, `docs/benchmarks/<run>/`,
    under rules 3 to 9, the manifest row in that directory's `README.md`.

## Writing for researchers

1. Every concept, mechanism and parameter that comes from the literature
   links its paper as `https://doi.org/<DOI>` on first use in a page. The
   DOI is read from `docs/references.bib` (`fidelity.py bib entry`), never
   typed, and never points into the private paper library.
2. Every class, port, function or file named in prose is in backticks with
   its repository-relative path on first use; in `docs/architecture.md` it
   also links its class documentation page.
3. Every configuration key appears in exactly one table,
   `docs/configuration.md`.
4. Every number names its release, its benchmark run and its seeds (golden
   rule 6), or links the page that does.
5. Every command runs today, copied from CI, the Makefile or AGENTS.md.
6. One page answers one question; its first paragraph says which, and for
   whom.
7. A term of art is defined once, in `CONTEXT.md`'s glossary.

## Enforcement

`python3 -I tools/docs-review/check_docs.py REPO` reports the standard
under the area `standard`. **Every finding is a WARN** (`STANDARD_LEVEL`):
it never fails a repository. A check becomes a FAIL only by its own PR
here, after every repository's gap issue for it is closed (ADR-0007).

| Checked | Finding |
|---|---|
| README sections | a section of the profile missing; the standard sections out of order |
| README length | more than 200 own lines |
| Status | `**Status:**` in the opening |
| Class documentation | a C++ repository whose README and docs map do not link `/<Project>/api/` |
| Pages | a page of the profile missing; a replaced name (`docs/config.md`, `docs/design.md`, `docs/images/`, ...) |
| Glossary | `CONTEXT.md` without a `## Glossary`, or an empty one |
| Configuration | no table with the columns default, unit, source; a key with no default or source; an ns-3 attribute with no row |
| Figures | embedded from outside `docs/img/` or `docs/benchmarks/`; no alt text; JPEG or GIF; over the size limit; no source; in `docs/img/` and embedded nowhere |
| DOIs | a `doi.org` link whose DOI is not in `docs/references.bib` (Zenodo records excepted) |

Not checked, the reviewer's (the `docs-review` skill): whether the opening
explains the project, whether the diagram shows the real mechanism,
dark-theme legibility, captions, whether every concept is linked, one
question per page, the 40-line limit of an own section.

## Adopting it

org-sync seeds the stubs (ADR-0007 item 9): `docs/README.md` in every
repository with a profile, `docs/architecture.md` and
`docs/configuration.md` in the protocol, adapter and core profiles, from
`templates/docs/`, each only where the file is missing; org-bot's refresh
PRs carry them out. A new repository's README seed carries its profile's
skeleton from `templates/readme/`. A seed never overwrites a file, so an
existing README or page stays as it is.

A repository adopts the standard through its own gap issue (one per
repository, listed on #1043): set `[docs] profile` where the kind is not
the profile (before the refresh, so the right stubs arrive), copy the
profile's skeleton from `templates/readme/` into the README's own part,
replace every placeholder of the seeded stubs and delete their stub
comment, and run `check_docs.py` until the `standard` area passes. A page
that still opens with its stub comment is reported as an unwritten stub:
a README's own text and a configuration table cannot be generated.
