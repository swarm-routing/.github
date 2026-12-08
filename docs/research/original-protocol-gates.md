# Gates for a protocol with no paper (proposed)

**Status: proposed (2026-12-04), for the maintainer to accept, change or
reject item by item on [#264](https://github.com/swarm-routing/.github/issues/264).**
Nothing here is in force until then; CONTRIBUTING invariant 6 and
`ROADMAP.md` "Releases" change only after that decision, in their own PR.

Part of the own-protocol track
([#252](https://github.com/swarm-routing/.github/issues/252); scope widened
on [2026-12-04](https://github.com/swarm-routing/.github/issues/252#issuecomment-7413145490)
to draft and prototype a protocol of the org's own). The design it gates is
[`design-note.md`](design-note.md) (#265).

## The problem

Org invariant 6 lets a comparator arm, "a protocol we did not design",
count only after three gates: a fidelity sheet from its paper, the per-PR
delivery smoke, and an anchor reproducing the paper's own trend. A protocol
the org designs has no paper, so there is nothing to be faithful to and no
published trend to reproduce. Without a replacement it either cannot be
released under the org's rules or is released on weaker evidence than the
protocols it is compared with. The risk the gates guard against is larger
here: the designers also choose the scenarios.

## The six gates, each replacing or keeping one of today's

| # | Today (comparator) | Proposed (original protocol) | Why |
|---|---|---|---|
| G1 | fidelity sheet from the paper | **A versioned specification**, written before `core/`, in the protocol's repository (`docs/spec.md`): state, messages and wire format (POD, versioned, golden rule 3), every parameter with its default and the reason for it, every host signal it reads with its "absent" value. The fidelity sheet is checked against the spec with `tools/fidelity/fidelity.py`; a deviation is either a spec change (a new spec version) or a bug. | the spec plays the paper's role: a fixed text the code can be held to |
| G2 | per-PR delivery smoke | **Unchanged.** | it guards the code, not the claim |
| G3 | anchor reproducing the paper's trend | **Pre-registered hypotheses.** Before any run that a claim rests on: the cells (family, scenario, at least 20 paired seeds), the comparison (against the oracle where the cell has one, and against the best existing arm in that cell, AntHocNet by default), the expected sign, the smallest effect that counts, and the result that rejects it. Filed as an issue from the template below and accepted by the maintainer before the first dispatch, as swarm-routing/Termite#5 was. A hypothesis that fails is recorded as failed, never re-worded. | the anchor's job (a claim fixed before the data) without a paper |
| G4 | (none) | **Held-out cells.** Some cells are not run while the protocol is designed and tuned, and are run once for the release. Proposed: the `fanet` and `disaster` families of the sim-tools catalogue are held out until the first release candidate; `manet`, `static-mesh`, `vanet` and #268's RT-7 `mesh-25` are the design cells. | the designers choose the scenarios; a held-out family is the check that they did not tune to them |
| G5 | no per-network presets; a mechanism default-off until its A/B | **Unchanged in spirit, changed in one point.** No per-network presets (AntHocNet ADR-0019). A mechanism enters the defaults only after its paired A/B in every design family (G4) shows it not worse in any of them. With no paper, there is no fidelity reason to keep a measured mechanism off; the remaining reason, that every later benchmark becomes a benchmark of the switched protocol, is what the A/B answers. | keeps the A/B discipline without a paper's defaults to protect |
| G6 | released versions recorded in `benchmarks` | **An independent check.** The runs are campaign plans in the protocol's own repository, pinned to a commit and an image, and every released version is recorded in swarm-routing/benchmarks like any other, with the label `original: pre-registered hypotheses` in place of an anchor verdict, so anyone can rerun them. | the same reproducibility as a comparator's numbers |

A protocol with no paper is admitted to the global suite (swarm-routing/benchmarks
`suites/global.toml`) once G1, G2 and G3 have passed for its release, with
G4's held-out run recorded; its `label` says so wherever its numbers appear,
as ARA's does today.

## The pre-registration template (G3)

One issue per hypothesis, label `verification`, body:

```markdown
## Hypothesis
<one sentence: mechanism, regime, direction>

## Evidence it rests on
<cells of docs/research/evidence-table.md (P#, M#, D#) or a #269 test result>

## Cells
| Family / scene | Preset at sim-tools@<commit> | Seeds | Arms |
|---|---|---|---|

## Comparison
- against: <oracle | AntHocNet@<commit> | the mechanism off>
- metric(s), each with its reader (`ns3-campaign verdicts`, or the script committed with the plan)

## Rule, fixed before the run
- expected sign:
- smallest effect that counts: <e.g. the CI wholly below -20 % of control bytes>
- non-inferiority bounds on the other metrics: <e.g. dPDR CI lower bound >= -5 pp>
- rejected if:

## Plan
`tools/bench/campaigns/<generation>.yaml` at <commit>, image <digest>; held-out cells: none / <which>

## Result (filled after the run, never edited)
```

## What changes elsewhere once accepted

- CONTRIBUTING invariant 6 and `ROADMAP.md` "Releases": the original-protocol
  gates next to the comparator gates.
- `tools/fidelity/fidelity.py`: accept a spec as the source of a fidelity
  sheet, or an issue saying what it needs (#264's third criterion).
- An issue form `ISSUE_TEMPLATE/preregistration.yml` from the template
  above.

## Questions for the maintainer

- **Q1, held-out families.** Recommendation: `fanet` and `disaster`, as
  above: they are the two families with no recorded result for any
  protocol, so holding them out costs no existing evidence
  ([`evidence-table.md`](https://github.com/swarm-routing/.github/blob/main/docs/research/evidence-table.md), P26).
- **Q2, the default comparator in G3.** Recommendation: AntHocNet at its
  latest release, since #269 decides against it and the new protocol must
  be "not worse than AntHocNet in any family".
- **Q3, the label in `benchmarks`.** Recommendation:
  `original: pre-registered hypotheses`, shown next to every number as
  ARA's `anchor: written infeasibility verdict` is.
