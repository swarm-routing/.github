<!-- README skeleton, `data` profile. Copy the part between the badge
     table and the managed sections; keep the section names and their order;
     delete these comments. The standard:
     https://github.com/swarm-routing/.github/blob/main/docs/documentation-standard.md -->

# <Title>

<!-- org-sync:begin badges -->
<!-- org-sync:end badges -->

<!-- 2 to 5 sentences: what was measured, with what, and who should cite it.
     No status, no numbers. -->
<Name> holds <what measurements>, produced by <tool> under the org's paired
comparison rule (>= 20 seeds). <Who uses the numbers, and how to cite one.>

## Status

<!-- One short paragraph or table: the released version, what works, what
     does not yet. Status is written here and in docs/roadmap.md only. -->
<Released version, or "not released">. <What works today>. <What does not
yet>. The plan: [docs/roadmap.md](docs/roadmap.md).

## Quick start

<!-- The shortest commands from nothing to a visible result, copied from CI
     or the Makefile, and what the reader should see. -->
```bash
<clone, read one number of one run>
```

<What this prints or opens.>

## How it works

<!-- One Mermaid diagram and at most three paragraphs. -->
```mermaid
flowchart LR
    run["<a benchmark run>"] --> lines["##CONFIG## / ##RUN## / ##BENCH## lines"] --> files["<files in this repository>"]
```

<Up to three paragraphs.> The schema in full: [docs/architecture.md](docs/architecture.md).

## Documentation

| Page | What it answers |
|---|---|
| [docs/README.md](docs/README.md) | The map of every page. |
| [docs/architecture.md](docs/architecture.md) | The layout and schema of a run. |
| [docs/development.md](docs/development.md) | Adding and checking a run. |

<!-- The repository's own sections go here: each at most 40 lines, else a
     page under docs/. -->

<!-- Below: the managed and seeded sections, as org-sync and the README seed
     leave them (Releases & citing, Develop, Contributing, Epics, Licence). -->
