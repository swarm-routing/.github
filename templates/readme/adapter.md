<!-- README skeleton, `adapter` profile. Copy the part between the badge
     table and the managed sections; keep the section names and their order;
     delete these comments. The standard:
     https://github.com/swarm-routing/.github/blob/main/docs/documentation-standard.md -->

# <Title>

<!-- org-sync:begin badges -->
<!-- org-sync:end badges -->

<!-- 2 to 5 sentences: which host this adapts the protocol cores to, what a
     protocol author gets from it, who uses it. No status, no numbers. -->
<Name> runs the swarm-routing protocol cores in <host>: it implements
[swarm-core](https://github.com/swarm-routing/swarm-core)'s ports
(<clock, timers, send, RNG>) on <host>'s interfaces. <Who uses it.>

## Status

<!-- One short paragraph or table: the released version, what works, what
     does not yet. Status is written here and in docs/roadmap.md only. -->
<Released version, or "not released">. <What works today>. <What does not
yet>. The plan: [docs/roadmap.md](docs/roadmap.md).

## Quick start

<!-- The shortest commands from nothing to a visible result, copied from CI
     or the Makefile, and what the reader should see. -->
```bash
<clone, build, run one protocol in the host>
```

<What this prints or opens.>

## How it works

<!-- One Mermaid diagram and at most three paragraphs. -->
```mermaid
flowchart LR
    core["protocol core/"] -->|ports| adapter["<this adapter>"]
    adapter --> host["<host>"]
```

<Up to three paragraphs.> In full: [docs/architecture.md](docs/architecture.md).

## Configuration

<!-- The three to five parameters a first user changes. The full table, one
     row per key with its default, unit and source, is docs/configuration.md;
     do not restate other defaults here. -->
- `<Attribute or option>` (default `<value>` `<unit>`): <what it changes>.

Every parameter, its default and where it comes from:
[docs/configuration.md](docs/configuration.md).

## Documentation

| Page | What it answers |
|---|---|
| [docs/README.md](docs/README.md) | The map of every page. |
| [docs/architecture.md](docs/architecture.md) | The layers and ports, each class with its file. |
| [docs/configuration.md](docs/configuration.md) | Every parameter: default, unit, source. |
| [docs/install.md](docs/install.md) | Installing it, per platform and simulator release. |
| [Class documentation](https://swarm-routing.github.io/<Project>/api/) | Every public class, port and function. |
| [Project page](https://swarm-routing.github.io/projects/<id>/) | The project on the org's site. |

<!-- The repository's own sections go here: each at most 40 lines, else a
     page under docs/. -->

<!-- Below: the managed and seeded sections, as org-sync and the README seed
     leave them (Releases & citing, Develop, Contributing, Epics, Licence). -->
