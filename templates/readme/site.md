<!-- README skeleton, `site` profile. Copy the part between the badge
     table and the managed sections; keep the section names and their order;
     delete these comments. The standard:
     https://github.com/swarm-routing/.github/blob/main/docs/documentation-standard.md -->

# <Title>

<!-- org-sync:begin badges -->
<!-- org-sync:end badges -->

<!-- 2 to 5 sentences: what the site shows, to whom, from which sources. No
     status, no numbers. -->
<Name> is <one-line definition>, published at <URL>. <What it is built
from.> <Who reads it.>

## Status

<!-- One short paragraph or table: the released version, what works, what
     does not yet. Status is written here and in docs/roadmap.md only. -->
<Released version, or "not released">. <What works today>. <What does not
yet>. The plan: [docs/roadmap.md](docs/roadmap.md).

## Quick start

<!-- The shortest commands from nothing to a visible result, copied from CI
     or the Makefile, and what the reader should see. -->
```bash
<install, serve locally, the URL to open>
```

<What this prints or opens.>

## How it works

<!-- One Mermaid diagram and at most three paragraphs. -->
```mermaid
flowchart LR
    sources["<sources>"] --> build["<build>"] --> pages["<published pages>"]
```

<Up to three paragraphs.> In full: [docs/architecture.md](docs/architecture.md).

## Documentation

| Page | What it answers |
|---|---|
| [docs/README.md](docs/README.md) | The map of every page. |
| [docs/architecture.md](docs/architecture.md) | How the pages are built and published. |
| [docs/development.md](docs/development.md) | Building, testing and serving it. |

<!-- The repository's own sections go here: each at most 40 lines, else a
     page under docs/. -->

<!-- Below: the managed and seeded sections, as org-sync and the README seed
     leave them (Releases & citing, Develop, Contributing, Epics, Licence). -->
