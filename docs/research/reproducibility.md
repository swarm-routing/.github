# Published claims we could not reproduce

Every comparator protocol must reproduce its own paper's headline trend in our
harness before its numbers count (org golden rule 6, gate 3: the anchor). This
page lists, in one place, the anchors that have not reproduced so far, what each
paper claims, what we measured, and the plausible causes. Each row links the
pre-registered verdict, which holds the numbers and the scripts that recompute
them; nothing here is typed from memory.

**How to read it.** "Not reproduced" means *not reproduced under the conditions
the source states, in ns-3 on our harness*. It is never a claim that the authors
erred or misreported. None of the misses below shows impossible numbers or a
contradiction inside a paper. Each has ordinary explanations we cannot rule out:

- **Unstated parameters.** Every source leaves values open (timers, thresholds,
  weights, ranges). We fill them as documented `repo choice` rows in each
  protocol's `docs/fidelity.md`, and results are sensitive to them.
- **Simulator differences.** The sources used ns-2, GloMoSim or their own
  simulators, with different radio, MAC and traffic models from ns-3's.
- **Baseline drift.** The AODV or DSDV the authors compared against is not
  ns-3.49's.
- **Small original samples.** Most sources report a few runs without confidence
  intervals, so a reported difference may have been within noise.

When a later pre-registered anchor passes, its row stays: the Verdict column
then reads "reproduced" and links that run, next to the earlier verdict.

| Protocol | Source | Claimed trend | Our result | Verdict |
|---|---|---|---|---|
| ARA (2002) | Güneş, Sorges & Bouazizi, ICPP Workshops 2002, https://doi.org/10.1109/icppw.2002.1039715 | delivery comparable to AODV's, lowest routing overhead | overhead below AODV's (passes); delivery below AODV's at pause 0 and 30 s (misses) | [ARA v0.2.0 anchor](https://github.com/swarm-routing/ARA/blob/main/docs/benchmarks/v0.2.0-anchor.md), written infeasibility verdict |
| ARA (2003) | Güneş & Spaniol, Network Control and Engineering for QoS, Security and Mobility II, 2003, https://doi.org/10.1007/978-0-387-35703-4_9 | the same trend, with the 2003 mechanisms | overhead below AODV's (passes); delivery 13–16 pp below AODV's at pause 0 and 30 s, outside the 5 pp margin (misses) | [ARA v0.3.0 anchor](https://github.com/swarm-routing/ARA/blob/main/docs/benchmarks/v0.3.0-anchor.md), written infeasibility verdict |
| HOPNET | Wang, MSc thesis, University of Manitoba (2008 in its record), https://hdl.handle.net/1993/20935 | better than AntHocNet, scaling better with network size | three pilot rounds miss threshold A; HOPNET's own control traffic saturates the channel; AntHocNet meets threshold B in every round | [HOPNET anchor verdict](https://github.com/swarm-routing/HOPNET/blob/main/docs/anchor-verdict.md), written infeasibility verdict; its numbers do not count |
| BeeAdHoc | PG 460 report, §7.2.5, Fig. 7.14, https://doi.org/10.17877/de290r-14312 | the fewest control packets, flat over pause time | below AODV's at every pause time; level with DSDV's at 500 and 1000 s; holds at 3 of 5 pause times where the rule needs 4 (misses) | [BeeAdHoc v0.2.0 anchor](https://github.com/swarm-routing/BeeAdHoc/blob/main/docs/benchmarks/v0.2.0-anchor.md), written infeasibility verdict; a new pre-registration, `bee-anchor-w05c`, is ready (swarm-routing/BeeAdHoc#251) |
| Termite | Roth, PhD dissertation, Cornell University, 2005, https://hdl.handle.net/1813/240 | delivery falls and path length rises with node speed | stage 1 of `anchor-miss-609a069`: delivery falls as claimed, but path length falls from 25 to 250 m/s, so the pre-registered rule reads WRONG-WAY, which its outcome table treats as an arm defect calling for an arm fix; AODV's path length falls the same way, so a property of the scenario is the other possible explanation, and which one applies is the maintainer's decision; v2.5.0's original speeds pass | [stage-1 reading on Termite#59](https://github.com/swarm-routing/Termite/issues/59#issuecomment-7430313400), the script in swarm-routing/Termite#283; stage 2 runs only on an S miss, so it was not reached, and whether to run it is the maintainer's decision |

## Inconsistencies in the record, not in the results

These are not reproduction failures, but they change what an anchor must use.

- **POSANT:** the first author's thesis
  (https://spectrum.library.concordia.ca/id/eprint/975539/) draws transmission
  ranges in [50, 70] units, and the ICWMC 2007 paper
  (https://doi.org/10.1109/icwmc.2007.68, §4) in [25, 35], on the same 80
  nodes in a 500-unit square. Both are recorded in POSANT's `docs/fidelity.md`;
  which one the anchor uses is the maintainer's choice (swarm-routing/POSANT#102).
- **BeeSensor:** a secondary source our v0 sheet relied on credits BeeSensor
  with the least energy among bee algorithms. The Information Sciences 2012
  paper (https://doi.org/10.1016/j.ins.2012.02.024) compares no other bee
  algorithm, so that claim is the secondary source's, not the authors'. The
  sheet withdraws it and now cites the paper row by row (swarm-routing/BeeSensor#121);
  its anchor candidate is the paper's own evaluation, the maintainer's to accept.

## Next step

Where a miss may come from parameters the source leaves open, the cheapest
evidence is the authors' own settings or scripts. Asking for them is the
maintainer's decision; it is not done from this page.
