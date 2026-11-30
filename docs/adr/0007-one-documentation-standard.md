# 0007. Hold every repository to one documentation standard, text-first and report-only

- **Status:** accepted (the maintainer, 2026-11-29: "Proceed", on the
  recommendations of #1043; no question of that issue was answered
  otherwise)
- **Date:** 2026-11-29
- **Amended:** 2026-11-29 (maintainer decision, #1043): the templates reach
  every repository through org-sync; item 9 was "copied by hand, org-sync
  does not seed them"
- **Issue:** #1043

## Context

The maintainer asked (2026-11-28) to "review all the readmes and create a
standard to use in our images and docs mds structures to help the other
researchers and developers to understand our projects, classes and ideas +
configurations".

The survey of the 22 public repositories at `main` (#1043, the table):

- What org-sync manages is uniform: badges, citing, Develop, Epics, Licence.
  What a repository writes itself is not. Seven of eight protocols have no
  README section of their own, and their opening paragraph mixes what the
  protocol is with its release status and gate verdicts.
- Only AntHocNet has `docs/configuration.md` (every tunable, where its
  default came from, the ns-3 attribute that sets it) and
  `docs/architecture.md`. Two wrong AntHocNet defaults were provenance
  errors nobody could see by reading the value (swarm-routing/AntHocNet#88).
- Two of eight protocols have a quick start. Every C++ repository has a
  Doxyfile (#881), but most READMEs do not link the class documentation and
  no page maps a concept to its class and file.
- 11 repositories have more than one docs page and no `docs/README.md`.
- Diagrams are already Mermaid almost everywhere. Binary figures are in
  three repositories; AntHocNet's 27 PNG have no source or generator
  recorded beside them, in two directories, up to 599 kB.
- The only written standard was `check_docs.py`'s docstring and three
  CONTRIBUTING sections; it said nothing about a README's own sections,
  configuration, architecture or figures.

Constraints: a template or check change must turn no repository red (golden
rule 10, ADR-0004); other repositories are edited by their own sessions;
org-sync cannot generate a repository's own prose.

## Decision

1. **One standard, one page:**
   [`docs/documentation-standard.md`](../documentation-standard.md). It
   fixes the README's section order, the names of the pages under `docs/`,
   the figure rules and the writing rules for researchers. What already has
   a rule (badges, citing, developer guide, install guide, class
   documentation, fidelity, references) keeps it.
2. **Required sections, by profile.** Status, Quick start, How it works and
   Documentation in every README with a profile; Configuration,
   `docs/configuration.md` and `docs/architecture.md` for the `protocol`,
   `adapter` and `core` profiles. The profile follows the org-sync `kind`;
   `[docs] profile` in `.github/org-sync.toml` overrides it. No new
   org-sync kind: a kind also chooses the Makefile and CI templates.
3. **Status has one place:** the README's `## Status` and
   `docs/roadmap.md`. The opening paragraph says what the project is.
4. **A README has at most 200 lines of its own;** reference material is a
   docs page.
5. **Fixed names, no synonyms:** `docs/configuration.md`,
   `docs/architecture.md`, `docs/img/`. The glossary is `CONTEXT.md`'s
   `## Glossary`, not a new file.
6. **The configuration table is hand-written and checked:** one row per
   key with its default, unit and source, and every ns-3 attribute of the
   repository's own `model/` in it. Generating it from the code is a later,
   per-repository step.
7. **Figures are text first:** Mermaid; else an SVG with a same-stem
   source; a raster image only for a screenshot or a generated plot. No
   figure without a source or a manifest row; no JPEG, GIF or PDF; size
   limits; alt text; `docs/img/`. Existing figures get a manifest row, not
   a redraw.
8. **Report-only.** `check_docs.py` reports the standard as WARN
   (`STANDARD_LEVEL`). A check becomes a FAIL only by its own PR, after
   every repository's gap issue for it is closed, as #490 and ADR-0003 did.
9. **org-sync seeds the stubs; the gap issues write them** (amended
   2026-11-29). org-sync seeds `docs/README.md` in every repository with a
   profile, and `docs/architecture.md` and `docs/configuration.md` in the
   protocol, adapter and core profiles, from `templates/docs/`, where the
   file is missing; a new repository's README seed carries its profile's
   skeleton (`templates/readme/`). A seed never overwrites an existing
   file, so an existing README takes its skeleton by hand, in its gap
   issue. The objection of the first version (a placeholder page looks
   written) is met by the check: a page still opening with its stub
   comment, or a README with the skeleton's comment, is reported as an
   unwritten stub, and its placeholder links are not reported as broken.
   One issue per repository lists its findings; its own session writes the
   pages.

## Consequences

- A newcomer finds the same five sections in every README and the same
  file names in every `docs/`; a researcher finds every parameter's source
  in one table.
- Every repository starts with findings: 21 of 22 lack at least one README
  section. They are warnings and block nothing; the gap issues carry the
  work.
- Most protocol READMEs get a new opening paragraph, and AntHocNet moves
  `docs/images/` to `docs/img/` and trims its README (296 own lines).
- `check_docs.py` grows a ninth area; its self-test's passing fixture is
  now a repository that meets the standard.
- Ruled out: a binary diagram with no source, a second place for a default,
  status in the opening paragraph, a new docs file name for a page the
  standard already names.
- Left open: turning each check into a FAIL (one PR per check, later);
  generating `docs/configuration.md` from code; dark-theme legibility stays
  a review point, since no script here renders a figure.
