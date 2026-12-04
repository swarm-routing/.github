# Design note: a swarm protocol of the org's own (proposed)

**Status: proposed (2026-12-04), for the maintainer's acceptance on
[#265](https://github.com/swarm-routing/.github/issues/265).** It has no name
yet, no repository and no code. Every mechanism below is a **hypothesis**,
kept or dropped by #269's tests and by its own pre-registered A/B under the
gates proposed in [`original-protocol-gates.md`](original-protocol-gates.md)
(#264).

Part of [#252](https://github.com/swarm-routing/.github/issues/252), whose
scope the maintainer widened on
[2026-12-04](https://github.com/swarm-routing/.github/issues/252#issuecomment-7413145490):
draft and prototype a protocol of the org's own now, in parallel with
#263 and #269, not after #269's outcome. The protocol works under the
placeholder **P0** until a name passes #269's four checks.

Evidence cells (P#, M#, D#) refer to the evidence table,
[`evidence-table.md`](https://github.com/swarm-routing/.github/blob/main/docs/research/evidence-table.md)
(#263, first edition in swarm-routing/.github#1168). Tests F1–F7 refer to
#269's pre-registration
([comment of 2026-12-04](https://github.com/swarm-routing/.github/issues/269#issuecomment-7413346034)).

## What it is for

A swarm-intelligence routing protocol meant to be **installed**, not
reproduced: the best measured defaults, authenticated control in its wire
format from version 1, and only the signals a Linux host has. AntHocNet
keeps its contract (reproduce the paper, everything else default-off); P0
is where mechanisms the paper lacks may be on by default, which is why it
needs a new name (#269, the naming rule).

## Candidate mechanisms, each a hypothesis

| # | Mechanism | Evidence behind it | Hypothesis (pre-registrable form) | Test that confirms or kills it | Cost | Where it comes from |
|---|---|---|---|---|---|---|
| C1 | **Uncertainty-gated proactive ants**: a node sends proactive ants to a destination only while its pheromone picture for it is uncertain (a local measure: variance of the recent path-quality samples, or time since the last change of the best next hop), and backs off otherwise; data packets refresh pheromone as they pass | P1–P4 and M13–M14: ant protocols already spend far less control than AODV; BeeAdHoc vs DSDV dNRL CI spans zero at pause 500 and 1000 s (P20, P22): against a proactive arm on a near-static field the advantage disappears; AntHocNet's static-mesh and idle cost are #269's predicted F3 failure. M4 (data-only learning, Termite) is **not measured** | on the idle `static-mesh` cell and on RT-7 `mesh-25`, P0 with C1 sends at least 50 % fewer control bytes per node per second than AntHocNet (CI wholly below −50 %), while on `manet` its dPDR against AntHocNet has a CI lower bound ≥ −5 pp | F3 and F7 (cost), F1's `manet` cell (delivery); its own A/B C1 on vs off | a per-destination sample window (bounded, rule 7); the gate's constants must not be per-network (no presets) | Termite (learning from data), AntHocNet's quiet mode (swarm-routing/AntHocNet#571) |
| C2 | **A bounded discovery buffer** on by default: data waiting for a route is held up to a packet and time cap, dropped by cause when either is hit | M8: +10.74 pp on `grid-rwp`, +8.03 and +5.20 at `anchor-p0`/`-p30`, +0.38 on static-mesh, no detectable control cost; tail delay +828.05 ms (`grid-rwp`) | on `manet`, C2 on vs off: dPDR CI wholly above 0, with d99 increase bounded by the cap | its own A/B; RT-4 `no-route` (held packets never exceed the caps) | memory: cap × packet size per node | ARA's `BufferDuringDiscovery`; AntHocNet's reconvergence hold |
| C3 | **Unicast backward ants** along the recorded path, never flooded | M1: flooding backward ants −7.81 to −8.51 pp in every mobile cell, dNRL +1.67 on `grid-rwp`; M10, M11: it undoes C2's gain | adopting C3 is the default; no A/B against flooding is proposed (the evidence is ARA's, and flooding is not a candidate) | none beyond F1–F7 | none | AntHocNet, ARA 2002 |
| C4 | **Deterministic best-next-hop forwarding** with a kernel-installable route set (the best few next hops per destination), per-packet stochastic choice off | M2: ARA's probabilistic forwarding bought no measurable delivery (every PDR CI spans zero) | P0 forwarding only on its best next hop is non-inferior to AntHocNet's stochastic forwarding (dPDR CI lower bound ≥ −5 pp) in every design family | F2 (AntHocNet's own switch measures the same question for AntHocNet) | none; it removes per-packet randomness | #250, #255 (data plane) |
| C5 | **Link signals a Linux host has**: neighbour loss from hello timeout and data-path delivery feedback only; MAC transmit failure, overhearing and SINR as optional inputs with a defined "absent" | no recorded evidence in the table (F1 is the first measurement) | P0 with no MAC signal passes F1's thresholds in every family | F1 | slower loss detection where links break fast (VANET, FANET predicted, #269 §4) | swarm-routing/ns3-swarm-core#73 |
| C6 | **Authenticated control in wire format v1**: an authentication field present and empty when off (one layout), originator-fixed fields separated from per-hop fields, a per-source counter in a bounded replay window, a node id that is not an interface address | #265's first-version table; the evidence table has no security cells (F5 is the first) | with authentication off, P0's wire format costs at most a fixed header overhead (bytes recorded in the spec) and no delivery (A/B against the same core without the field) | F5 (what an attacker does today), #273 (the security decision) | header bytes per control packet; crypto cost from swarm-routing/ns3-tools#16's model | #265's table; swarm-routing/AntHocNet#302 |
| C7 | **Zone-scoped proactive work** | P23–P24, D2: HOPNET's reconstruction failed at scale (s = 2, −57.80 pp vs AntHocNet, **n = 5**, pilots only) | **not proposed for version 0**: the only evidence is a pilot below rule 6, and the zone radius is a per-network constant the no-presets rule forbids unless it adapts | — | — | HOPNET |
| C8 | **Link lifetime and energy as metrics** | M7: AntHocNet's link-lifetime and energy mechanisms have only raw legacy cells, no recorded verdict | **not proposed for version 0**: no recorded A/B; revisit after the evidence table's next edition reads AntHocNet's own pages | — | a position/velocity port that is absent, not zero | swarm-routing/AntHocNet#574, swarm-routing/ns3-swarm-core#2, BeeAdHoc |

**The strongest hypothesis** is C1. It targets the failure #269 predicts
first (F3), it is the cell the evidence table finds uncovered (reading item
4: no existing protocol has a recorded advantage over a proactive arm on a
near-static field), and it is the mechanism a deployable protocol needs
most, since an installed mesh spends most of its life idle or static. C2,
C3 and C4 are the base it stands on: C3 and C4 are adopted from evidence,
C2 is the largest recorded single-mechanism gain.

## The minimal prototype slice

The smallest `core/` that tests C1 on ns-3 against AntHocNet.

**In the slice (`core/`, `MIT OR GPL-2.0-only`, on swarm-core's ports):**

1. Neighbour discovery by hello with timeout loss only (C5's floor); no MAC
   signal read.
2. Reactive route discovery: forward ants broadcast with a bounded duplicate
   history, backward ants unicast along the recorded path (C3); pheromone
   per (destination, next hop) from the backward ant's path quality.
3. Deterministic forwarding on the best next hop (C4).
4. The bounded discovery buffer (C2), its caps in the spec.
5. Proactive ants at a fixed period **or** gated by C1 — one switch,
   `UncertaintyGate`, default off in the slice so the A/B is on vs off in
   the same code.
6. Wire format v0: POD, little-endian, leading version byte, bounds-checked
   readers, roundtrip and fuzz tests (golden rule 3); the C6 layout with the
   authentication field present and empty, so v1 does not change the
   layout.
7. Bounded state everywhere (golden rule 7), seeded randomness only (rule 5).

**Out of the slice:** local repair, multipath, energy and link-lifetime
metrics, any cryptography, zones, the daemon and the kernel data plane
(#250, #255), every host but ns-3.

**The ns-3 module:** a GPL-2.0-only adapter on `SwarmRoutingBase`
(swarm-routing/swarm-adapter-ns3#14), registered as an arm of
`routing-compare` so P0 and AntHocNet run in one invocation per seed, as
HOPNET's pilots ran beside AntHocNet.

**What the slice must show (pre-registered under G3 before its first run):**

| Hypothesis | Cells | Arms | Rule |
|---|---|---|---|
| S1: C1 lowers idle control cost | F3's two cells (idle `static-mesh`, RT-7 `mesh-25`), 20 paired seeds | P0 gate on, P0 gate off, AntHocNet | control bytes per node per second, P0 gate on − AntHocNet: CI wholly below −50 % of AntHocNet's; gate on − gate off: CI wholly below 0 |
| S2: without losing delivery where nodes move | `manet` and `vanet` presets, 20 paired seeds | P0 gate on, P0 gate off, AntHocNet | dPDR, P0 gate on − AntHocNet: CI lower bound ≥ −5 pp in both; dPDR, gate on − gate off, reported in both, so a shortfall can be attributed |
| S3: the slice delivers at all | (a) `static-mesh` with flows, 20 paired seeds; (b) #268's RT-1 to RT-4 | (a) P0 gate off, AntHocNet; (b) P0 | (a) dPDR, P0 − AntHocNet: CI lower bound ≥ −5 pp; (b) every scene's expected outcome. (b) is a conformance check of fixed scenes with expected outcomes, not a comparative claim, so G3's seed count and comparison arm do not apply to it |

If S1 fails, C1 is recorded as failed (G3) and the design note returns to
the candidate list. If S2 fails, the gate-on − gate-off delta decides what
failed: a shortfall that the gate-off arm shares belongs to the base
protocol (C2–C5), not to C1; one the gate-off arm does not share means C1's
gate is too slow to follow mobility. An inconclusive interval is recorded
as inconclusive, not as a pass. Every outcome is written on #265.

## Constraints from the first version

- The driver contract and node id of #250 (swarm-routing/ns3-swarm-core#71).
- Only link signals with a stated fallback (swarm-routing/ns3-swarm-core#73).
- A versioned POD wire format (rule 3) with the C6 layout.
- Bounded state (rule 7); determinism (rule 5); a dual-licensed `core/` that
  includes no GPL-only code (rule 2).
- No per-network presets (AntHocNet ADR-0019).

## Deliberately left out

A learned component, DTN and mmWave (`ROADMAP.md` non-goals); wormhole,
rushing and Sybil defences in the first version (swarm-routing/AntHocNet#302:
each needs capabilities beyond a routing layer); zones and new metrics until
their evidence exists (C7, C8).

## Where the code starts

On swarm-core's primitives, not a fork of AntHocNet's core: the
maintainer's widening comment names swarm-core's ports as the start, and a
fork would inherit the single wire layout, 32-bit ids and evictable
duplicate history that C6 changes (#269 §5). Mechanisms are re-implemented
from their papers and specs, never copied.

## Decisions that are the maintainer's

- **The name**, once it passes #269's four checks (placeholder P0 until
  then).
- **The repository**: the maintainer creates it; `org_sync.py init` brings
  it onto the templates. Recommendation: create it when this note and the
  gates (#264) are accepted, so the spec (G1) is its first commit.
- **Version 0's scope**: recommendation, the slice above (C1–C6 layout, C1
  behind a switch).
- **Defaults**: recommendation, in two steps.
  - *Prototype settings* (the slice, not a release): C2, C3, C4 and C5 on,
    C1 behind its switch, authentication off.
  - *Release defaults* (G5): a mechanism with a switch (in the slice, C1) is
    on by default only after its paired A/B in every design family of G4
    shows it not worse in any; S1 and S2 cover only part of that for C1.
    C2 to C5 have no off-variant in the slice, so they are judged with the
    protocol as a whole against AntHocNet in every design family; any of
    them the spec later puts behind a switch needs its own G5 A/B first. Authentication stays off until #273 decides.
