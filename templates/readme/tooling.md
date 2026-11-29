<!-- README skeleton, `tooling` profile. Copy the part between the badge
     table and the managed sections; keep the section names and their order;
     delete these comments. The standard:
     https://github.com/swarm-routing/.github/blob/main/docs/documentation-standard.md -->

# <Title>

<!-- org-sync:begin badges -->
<!-- org-sync:end badges -->

<!-- 2 to 5 sentences: what the tools do, on what input, for whom. No
     status, no numbers. -->
<Name> is <one-line definition>. <What goes in, what comes out.> <Who
runs it, and when.>

## Status

<!-- One short paragraph or table: the released version, what works, what
     does not yet. Status is written here and in docs/roadmap.md only. -->
<Released version, or "not released">. <What works today>. <What does not
yet>. The plan: [docs/roadmap.md](docs/roadmap.md).

## Quick start

<!-- The shortest commands from nothing to a visible result, copied from CI
     or the Makefile, and what the reader should see. -->
```bash
<install, then one read-only run>
```

<What this prints or opens.>

## How it works

<!-- One Mermaid diagram and at most three paragraphs. -->
```mermaid
flowchart LR
    input["<input>"] --> tool["<tool>"] --> output["<output>"]
```

<Up to three paragraphs.> <Link docs/architecture.md if the repository has one.>

## Documentation

| Page | What it answers |
|---|---|
| [docs/README.md](docs/README.md) | The map of every page. |
| [docs/development.md](docs/development.md) | Building, testing and running it. |
| [Project page](https://swarm-routing.github.io/projects/<id>/) | The project on the org's site. |

<!-- The repository's own sections go here: each at most 40 lines, else a
     page under docs/. -->

<!-- Below: the managed and seeded sections, as org-sync and the README seed
     leave them (Releases & citing, Develop, Contributing, Epics, Licence). -->

<!-- A tool with parameters adds `## Configuration` between How it works and
     Documentation, and docs/configuration.md. -->
