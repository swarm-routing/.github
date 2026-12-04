# 0008. Hold routing security to one threat model, with default-off profiles and a major release for any wire change

- **Status:** accepted by the maintainer on 2026-12-04, relayed by the
  coordinating session ("Do all": the ADR as drafted, with
  swarm-routing/ARA#9 as a separate sim-tools comparator;
  [#273 comment](https://github.com/swarm-routing/.github/issues/273#issuecomment-7426236533)).
  The wire question W was decided earlier the same day
  ([#273 comment](https://github.com/swarm-routing/.github/issues/273#issuecomment-7413192240)),
  and items 1 to 8 were first accepted on 2026-11-12 as one-line answers.
- **Date:** 2026-12-04
- **Issue:** #273 (step 1 of the routing-security epic #272; started by the
  maintainer on 2026-12-04,
  [#272 comment](https://github.com/swarm-routing/.github/issues/272#issuecomment-7413127702))

## Context

The org has 18 open security issues in four repositories, written at
different times, and they disagree on what each depends on (#272 lists the
conflicts). On 2026-11-12 the maintainer accepted eight one-line answers on
#273 ([comment](https://github.com/swarm-routing/.github/issues/273#issuecomment-6832599027)):
protocol-agnostic attackers are adversary nodes in ns3-tools (now
swarm-routing/sim-tools); one key per node identity; a secure variant is a
default-off profile inside the protocol; one acceptance rule for a defence;
default-off as an org rule; one crypto cost model (delay plus bytes); the
forwarding-evidence monitor goes into swarm-core on its second user; one
attack grid in `benchmarks`. Those answers are not written down anywhere a
change can be checked against, and they left three things open; the third
was decided on 2026-12-04:

1. **The threat model itself**: which adversary classes, insider or
   outsider, which attacks are in scope. swarm-routing/AntHocNet#302 phase 0
   scopes blackhole, grayhole, pheromone forgery and replay and assumes a
   group key; swarm-routing/AntHocNet#564 adds wormhole, rushing, Sybil and
   coordinated poisoning; swarm-routing/sim-tools#37 and
   swarm-routing/sim-tools#127 build the agnostic attackers; and
   swarm-routing/sim-tools#279's scenario IR wants an adversary block in the
   same vocabulary (#272, comment of 2026-11-22).
2. **The details of the key model** that the one-liner leaves to each
   implementer: how keys are distributed, what an insider holds, and how a
   simulator that executes no cryptography decides that a tag is valid.
3. **The wire question.** ARA, BeeAdHoc, Termite and HOPNET freeze their wire
   formats at `1.0.0` (ROADMAP wave E); their secure variants come after
   (ROADMAP "After 1.0", line 2.0). ROADMAP says "an additive security arm is
   a minor release", while each protocol's own contract makes any change to
   a frozen layout a major. swarm-routing/ARA#83 held ARA's freeze on this
   question (its status comment of 2026-12-04) until the maintainer
   answered it the same day
   ([#273 comment](https://github.com/swarm-routing/.github/issues/273#issuecomment-7413192240)).

### Evidence for the wire question

Read on 2026-12-04 from each repository's `main` (ARA a46bf65, BeeAdHoc
125e096, Termite 3d0c5b6, HOPNET 398524c):

| Protocol | Messages and their version byte | Released | What its decoder does with an unknown leading byte |
|----------|--------------------------------|----------|-----------------------------------------------------|
| ARA | ant, `kAntWireVersion` = 1, fixed 16 bytes (`docs/wire-format.md`) | v0.5.0 | rejects it, and rejects trailing bytes ("What a decoder rejects") |
| BeeAdHoc | scout, swarm, route trailer, each version 1 (`docs/wire-format.md`) | v0.4.0 | rejects it, and trailing bytes ("Common rules") |
| Termite | packet header, `kPacketWireVersion` = 1, on every packet (`core/termite-packet.h`) | v0.1.0 | rejects it, and trailing bytes |
| HOPNET | ant `kWireVersion` = 2, data header `kDataWireVersion` = 1 (`core/hopnet-ant.h`, `core/hopnet-data.h`) | v0.3.0 | rejects it, and trailing bytes |
| AntHocNet (own ladder, not in wave E) | every ant, `kWireVersion` 0x04 (ADR-0006's table) | v2.10.0 | rejects it (AntHocNet ADR-0006) |

None of the four has a flags field or a reserved bit. Every version byte in
use is below `0x80`. ARA's accepted v1.0.0 contract (`docs/wire-format.md`,
accepted 2026-12-01) says: wire version 1 is the 16 bytes "for good"; any
change to the ant's bytes is a new version number and a major release; and
"a new header carries its own version byte and its own section on this page;
adding one does not change the ant's version" (rule 3, a 1.x minor).
BeeAdHoc's page says a changed field "ships only in a new major release".
CONTRIBUTING "Cutting a release": a wire-format change is a major.

An authenticated control message cannot keep a frozen layout as it is: it
carries at least an authenticator, and the mutable fields need more. The
readings on the issues show how much more. SAODV protects the hop count with
a hash chain and still lets a forwarder pass it unchanged
(swarm-routing/sim-tools#17, comment of 2026-11-23); a rushed or forged
AntHocNet ant can lower its self-reported travel time, which an HMAC over the
"immutable fields" does not cover (swarm-routing/AntHocNet#599, comment of
2026-11-23); BeeSec signs at every hop, so a scout's header grows by 45–49
bytes per hop (swarm-routing/sim-tools#16, comment of 2026-11-23, from
[BeeSec](https://doi.org/10.1145/1276958.1276973)). So any room would have
to hold a bounded, variable-length block whose layout each profile defines; a
fixed field of a few bytes reserved before the freeze would not be enough for
any of them.

What one byte reserved inside every header would cost, from the frame sizes in
ADR-0006: ARA ant 16 → 17 bytes (+6.3 %); BeeAdHoc swarm 15 (+6.7 %), scout
21 (+4.8 %), route trailer 8 (+12.5 %, on every data packet); Termite 23
(+4.3 %, on every packet); HOPNET ant 32 (+3.1 %), data header 17 (+5.9 %).
It would change every protocol's bytes before its freeze, so the released runs
the 1.0.0 gates rely on (ARA's global-suite run of v0.5.0,
swarm-routing/benchmarks#206) would be re-run.

ADR-0006 put the shared 4-byte envelope on swarm-routingd's socket only, never
in ns-3, and named "an authentication trailer for #272" as the first
candidate for its `flags` byte. Published numbers come from ns-3 only
(decision 4 of 2026-11-22), so a defence that lives only in the envelope
could never be measured.

## Questions, options, recommendations

Each question lists the options, the evidence and one recommendation with its
reason. **W** comes first because it had the only deadline; it is decided and
recorded as decided. **T**, **K** and **R** were accepted with the rest on
2026-12-04 (see Status). Items 1 to 8
restate what was accepted on 2026-11-12, with the detail an implementer needs.

### W. Room for authentication in a header frozen at 1.0.0 (decided 2026-12-04)

The deadline was the `v1.0.0` bump PR of ARA (swarm-routing/ARA#83), BeeAdHoc
(swarm-routing/BeeAdHoc#86), Termite (swarm-routing/Termite#80) and HOPNET
(its `docs/roadmap.md` v1.0.0 row). The options weighed:

- **W-A. A field in every header now** (an extension length byte, or a flags
  byte). Costs 1 byte or more on every frame forever (the figures above, up
  to +12.5 % on BeeAdHoc's data trailer), changes every layout and re-runs the
  released runs before the freeze, and is too small for any published scheme
  (above), so each secure profile would still change the layout.
- **W-B. Reserve the leading-byte range `0x80`–`0xFF` of every message for a
  wrapper** (own version byte, a bounded profile block, then the plain
  message unchanged). Zero bytes and no decoder change, since every decoder
  already rejects those values; it needed one paragraph and one test per
  protocol before its freeze, and would have let a secure profile that
  changes the wire ship as a 1.x minor (ARA's rule 3: a new header with its
  own version byte).
- **W-C. Reserve nothing.** The formats freeze as they stand; a secure
  profile's layout is a new version number after 1.0.0, so a secure variant
  that changes the wire is a major in its protocol (ARA rule 2, BeeAdHoc's
  page, CONTRIBUTING "Cutting a release").
- **W-D. Hold the freezes until each secure profile is designed.** Blocks
  wave E on an after-1.0 theme whose sources are partly missing (#272:
  written infeasibility verdicts are a likely outcome for most secure arms).
- **W-E. Authenticate only in ADR-0006's envelope.** The envelope is never on
  the wire in ns-3, so no defence could be measured or published.

**Decided by the maintainer on 2026-12-04: W-C**
([#273 comment](https://github.com/swarm-routing/.github/issues/273#issuecomment-7413192240)):
"Cut now. Security implementation we need to plan to do in later releases for
all the protocols." No header room is reserved; ARA, BeeAdHoc, Termite and
HOPNET freeze their wire formats at 1.0.0 as they stand. A secure profile
that changes a protocol's wire format takes a new version byte (golden rule
3) and a major release of that protocol, and that cost is accepted.
swarm-routing/ARA#83's wire box is no longer held on #273.

What follows from it, for the other answers: a profile's authenticated layout
is designed with the profile, not before (no fixed field has to fit SAODV's
hash chain, BeeSec's per-hop signatures and a replay counter at once); the
default path keeps the frozen version byte, so a profile that is off sends
exactly today's bytes (item 5); and the authentication is in the protocol
message, never only in ADR-0006's envelope (W-E), which ADR-0006 leaves
unchanged. AntHocNet is on its own ladder and already plans its
`kWireVersion` bump in a major, v3.0.0 (its ADR-0020). Whether a protocol of
our own (#252) puts authentication into its wire format v1, as #265 lists,
is #265's to decide under T and K; W covers the four protocols in wave E.

### T. The threat model (accepted 2026-12-04: T-C)

- **T-A. AntHocNet's phase-0 list** (blackhole, grayhole, forgery, replay;
  wormhole, rushing and Sybil out). Too narrow: sim-tools#37 and
  AntHocNet#564 already build the rest, and the secure comparators are judged
  on them.
- **T-B. Outsiders only** (no valid key), the classic setting of
  authentication papers ([Ariadne](https://doi.org/10.1145/570645.570648),
  [SAODV](https://doi.org/10.1145/570681.570682)). Misses droppers, the attack
  every trust scheme (TAODV, the watchdog, BeeSec's and the trust-ACO arms')
  is evaluated on.
- **T-C. Two adversary classes, every attack labelled with the class it
  needs (recommended).**
  - **Outsider:** holds no valid key. It hears, injects, replays and relays
    frames within radio range, as the network attacker of
    [Dolev & Yao](https://doi.org/10.1109/TIT.1983.1056650) restricted to its
    own position. Colluding outsiders may share an out-of-band link.
  - **Insider:** a compromised member. It holds its own identity's key (K
    below) and does everything an honest node may, plus lie in the fields it
    signs, drop what it forwards, and collude.

| Attack | Class | Agnostic or protocol-specific | Where | Source |
|--------|-------|-------------------------------|-------|--------|
| Blackhole, grayhole (drop data it forwards) | insider | agnostic | swarm-routing/sim-tools#127 | [Marti et al.](https://doi.org/10.1145/345910.345955) |
| Flooding DoS | either | agnostic | swarm-routing/sim-tools#307 | [Simaremare et al.](https://doi.org/10.1109/ICC.2014.6883591) |
| Wormhole (link-layer relay; control-only or all traffic) | outsider pair | agnostic | swarm-routing/sim-tools#37 | [Hu, Perrig & Johnson, packet leashes](https://doi.org/10.1109/INFCOM.2003.1209219) |
| Rushing (its four variants) | either | agnostic | swarm-routing/sim-tools#37, swarm-routing/sim-tools#314 | [Hu, Perrig & Johnson, rushing](https://doi.org/10.1145/941311.941317) |
| Sybil (fabricated or stolen identities) | outsider (fabricated), insider (stolen) | agnostic | swarm-routing/sim-tools#37 | [Douceur](https://doi.org/10.1007/3-540-45748-8_24); [Newsome et al.](https://doi.org/10.1145/984622.984660) |
| Forgery and route attraction (forged or inflated control) | outsider without a key; insider in its own messages | specific (a protocol's own format) | the protocol's repository; the AODV one in swarm-routing/sim-tools#313 | [SAODV](https://doi.org/10.1145/570681.570682); [BeeSec](https://doi.org/10.1145/1276958.1276973) |
| Replay | outsider | specific | the protocol's repository | [SAODV](https://doi.org/10.1145/570681.570682) |
| Coordinated pheromone poisoning | colluding insiders | specific | swarm-routing/AntHocNet#601; BeeAdHoc's formats, swarm-routing/BeeAdHoc#219 | none found (AntHocNet#601) |

  Out of scope: jamming and other physical-layer attacks; capture of a node
  beyond its key; traffic analysis and privacy; attacks on the key
  distribution itself; attackers on hosts that are not ns-3 (#272); the
  daemon's control port, which is swarm-routing/swarm-routingd's (#272,
  comment of 2026-11-22).

**Recommendation: T-C.** Both classes are what the issues already measure,
and labelling each attack lets a defence say which adversary it claims
against: authentication answers outsider forgery; replay needs freshness on
top of it (an authenticated sequence number with a replay window, as
swarm-routing/AntHocNet#302 phase 3 plans, or another freshness check),
because a captured message still carries a valid tag; a trust layer or a
watchdog answers an insider dropper; and none of them answers a wormhole. A protocol-specific attacker sits behind a protocol-neutral harness
switch, so the attack grid's flags stay arm-agnostic (sim-tools rule 12);
swarm-routing/sim-tools#314 holds the hooks. The scenario IR's adversary
block (swarm-routing/sim-tools#279) uses these names.

### K. The key model (item 2 accepted 2026-11-12; details K-C accepted 2026-12-04)

Accepted 2026-11-12: one key per node identity, which covers a compromised
member.

- **K-A. One network-wide group key** (AntHocNet#302 phase 0). Stops
  outsiders only. One captured node breaks every node, and it cannot bind an
  identity, which swarm-routing/AntHocNet#600 needs.
- **K-B. Pairwise shared keys** (SEAD's evaluation; one of Ariadne's options).
  Binds pairs, not broadcasters; a flooded ant needs one tag per receiver.
- **K-C. An identity key pair per node, pre-distributed before the run, no
  online authority and no revocation during a run (recommended).** It matches
  the papers the arms come from: BeeSec pre-distributes DSA keys, TAODV
  assumes certificates obtained beforehand, SAODV leaves key management out.

**Recommendation: K-C,** with these details:

1. An insider holds its own key. A Sybil attacker's fabricated identities have
   none and fail verification. Stolen identities are modelled by giving the
   attacker the keys of the nodes it captured.
2. A profile whose paper uses symmetric keys (SEAD's pairwise keys) declares
   it in `##CONFIG##` as a deviation, with the cost model charging what that
   scheme costs.
3. **No cryptography runs in `core/`.** Golden rule 2 lets a `core/` file
   include only the C++ standard library, other `core/` files and swarm-core,
   and ns-3 executes no cryptography anyway (#16). The authenticator goes on
   the wire at its real size, and whether it verifies is decided through an
   injected port: in ns-3, a model authenticator that knows which identities'
   keys each node holds, deterministic from the seed (golden rule 5). A real
   implementation belongs to a host runtime (swarm-routingd) and is out of
   scope here.

### 1. Where attackers live (accepted 2026-11-12)

Protocol-agnostic attackers are adversary nodes in sim-tools (`ns3/adversary/`,
swarm-routing/sim-tools#37 and swarm-routing/sim-tools#127). Attackers that
need a protocol's own format live in that protocol's repository (T's table).
This settles the duplicate: AntHocNet#598 to AntHocNet#600 keep their
defences, and their attackers come from sim-tools#37 (AntHocNet#564, comment
of 2026-11-03).

### 3. Profile inside the protocol, or a separate arm (accepted 2026-11-12)

Options: a default-off profile in the protocol's `core/` (AntHocNet ADR-0020:
one implementation, no fork, no second binary), or its own ns-3 module
(swarm-routing/ARA#9, swarm-routing/ARA#10, swarm-routing/BeeAdHoc#9).
**Recommendation, as accepted: a profile,** for the reason ADR-0020 gives:
the secure-versus-plain comparison on identical seeds is then one binary and
one attribute. The boundary this record adds: a published secure variant *of
an org protocol* is a profile in that protocol, and it still clears the three
gates as a comparator does (golden rule 6). A published secure protocol whose
base is *not* an org protocol is a comparator arm in sim-tools
(`ns3/arms/<name>/`: SAODV, SEAD, TAODV). swarm-routing/ARA#9's paper is
AODV-based (its comment of 2026-11-23), so it falls on the arm side: the
maintainer decided on 2026-12-04 that it becomes a separate comparator arm in
sim-tools, outside this ADR. Under W, a profile that
changes the wire is a major of its protocol; one that does not (a trust layer
or a watchdog alone) is a minor.

### 4. The acceptance of a defence (accepted 2026-11-12)

A defence is accepted when all three hold, on paired runs of at least 20 seeds
(golden rule 6) read by the readers' verdicts:

1. **It recovers delivery under attack:** profile on against off, with the
   attacks it claims (named by T's classes) present, gives IMPROVED on
   delivery, with the paired CI excluding zero.
2. **It reads NOISE with no attacker:** profile on against off, without
   attackers, gives NOISE on delivery in every network family the protocol
   runs in. Its overhead (control bytes, the cost model's delay) is reported
   beside it, never hidden.
3. **It is byte-identical when off:** with the attribute off, output is
   byte-identical to the build before the change (the determinism check).

This replaces "the target family improves and no other regresses" in
AntHocNet#598 to AntHocNet#601: condition 2 over every family is that "no
other regresses", and it adds the benign case those issues lack.

### 5. Default-off as an org rule (accepted 2026-11-12)

**Rule text for CONTRIBUTING's invariants:** "A mechanism a
protocol's source papers do not describe, a defence included, ships
default-off behind a runtime attribute. With it off, output is byte-identical
to the build before it, proven by a determinism check in CI. No fidelity claim
cites a run with it on." This is AntHocNet's golden rule 8 and ADR-0020,
stated once for every protocol. ARA's roadmap currently cites "org golden
rule 6" for it, which is the rule on paired comparisons.

### 6. The cost of cryptography (accepted 2026-11-12)

One model, in sim-tools (swarm-routing/sim-tools#16): a computation delay per
operation, measured on stated hardware and library versions, plus its bytes
on the wire, recorded in `##CONFIG##`. From the readings on #16: each node is
a serial CPU server (a FIFO with a service time per operation), so the rushing
paper's queue-filling attack exists; there is a verify-only-when-uncertain mode
for TAODV ([TAODV](https://doi.org/10.1109/AERO.2004.1367726)); and
`##CONFIG##` says whether CPU energy is counted. A protocol's `core/` reports
the operations it performs through a port. Like the trust seam, that port is
designed with no protocol type in it (decision 2 of 2026-11-16) and moves to
swarm-core on its second user (item 7).

### 7. Shared evidence and ports in swarm-core (accepted 2026-11-12)

Nothing moves to swarm-core now. The forwarding-evidence monitor, the trust
seam, the authentication check and the cost port are each
designed as ports with no protocol type, and promoted when a second protocol
uses them (swarm-core's rule 11; decision 2 of 2026-11-16).

### 8. The attack grid (accepted 2026-11-12)

One definition: the `attack-grid` suite in `benchmarks`
(swarm-routing/benchmarks#117; decision 1 of 2026-11-16). "The v3.0.0 attack
grid" in the comparator issues means that suite, and each arm states which of
T's attacks it is judged on.

### R. Which release of each protocol carries its secure profile (accepted 2026-12-04)

Under W, a profile that changes a protocol's wire format is that protocol's
next major; one that leaves the wire alone (trust from overheard forwarding,
a watchdog, an immune-system detector) is a minor. Every profile also needs
T and K accepted, and the attack grid suite (swarm-routing/benchmarks#117) to
judge it. The other things each needs first are below; the issue numbers are
those of 2026-12-04.

| Protocol | Secure profile(s) planned | Changes the wire? | Release that carries it | Needs first |
|----------|---------------------------|-------------------|-------------------------|-------------|
| AntHocNet (own ladder) | trust layer, then authenticated ants and a replay window (swarm-routing/AntHocNet#302 phases 2–3); then wormhole, rushing, Sybil and poisoning defences (swarm-routing/AntHocNet#564) | yes (authenticated ants) | **v3.0.0**, already a major on its ladder (ADR-0020); the #564 defences in **v3.3.0** as planned, a minor where they leave the wire alone, otherwise its next major | the phase-0 design ADR swarm-routing/AntHocNet#1078; swarm-routing/sim-tools#127 (droppers, for the trust layer's pair); swarm-routing/sim-tools#16 (cost model, for the authenticated ants); for #564: swarm-routing/sim-tools#37 and swarm-routing/sim-tools#314 |
| ARA | ACO + watchdog (swarm-routing/ARA#10) | no, as a watchdog reads overheard forwarding; its paper is not in hand, so unconfirmed | a **1.x minor**; **v2.0.0** only if its design authenticates | swarm-routing/sim-tools#127 (the watchdog's attack), swarm-routing/sim-tools#37 (ARA#10 also cites it) |
| ARA | trust-weighted ACO (swarm-routing/ARA#9) | no (trust from forwarded/received counts) | none in ARA: a separate AODV-based comparator arm in sim-tools (decided 2026-12-04), released with sim-tools | swarm-routing/sim-tools#307 (the flooding attack its paper measures) and swarm-routing/sim-tools#127 |
| BeeAdHoc | BeeSec (per-hop DSA signatures on scouts and foragers; swarm-routing/BeeAdHoc#9) | yes | **v2.0.0** | swarm-routing/sim-tools#16 (BeeSec signs at every hop, so its cost is the result); swarm-routing/BeeAdHoc#219 (attackers in BeeAdHoc's formats) and swarm-routing/BeeAdHoc#220 (verdict hooks in `core/`) |
| BeeAdHoc | iBeeAIS, optionally BeeAIS static-only (swarm-routing/BeeAdHoc#9) | no (detectors read the agents they already receive) | a **1.x minor**, before or after BeeSec | swarm-routing/BeeAdHoc#219, swarm-routing/BeeAdHoc#220; the detection metrics swarm-routing/sim-tools#316 |
| Termite | none filed (only its decoder as the trust boundary, swarm-routing/Termite#71) | — | none planned. Termite runs in the attack grid's ungated table as an unprotected arm (decision 1 of 2026-11-16) | — |
| HOPNET | none filed (only its `SECURITY.md` trust boundary, swarm-routing/HOPNET#66) | — | none planned. HOPNET runs in the same table, unprotected | — |

The order of work follows #272's dependency order. Attackers come first
(sim-tools#127, then sim-tools#37), with the cost model (sim-tools#16) in
parallel. AntHocNet's v3.0.0 comes next, because its phase-0 ADR designs the
ports a second protocol reuses (item 7). The BeeAdHoc and ARA profiles follow
on their own ladders. A protocol that should get a profile later (Termite,
HOPNET) needs an issue first, filed under #272 when the maintainer asks for
one.

**Recommendation:** adopt this table as the plan of record, and give each
version a `release:` label in its repository only when that repository
schedules it ("After 1.0": no security line gates a release before 1.0).
Reason: under W the version number follows from whether the wire changes, so
the plan can be fixed now without fixing any dates.

## Decision

Accepted on 2026-12-04: W-C (no header room; a wire-changing profile is a
major), T-C, K-C, the release plan R, and items 1 and 3 to 8 as written,
which restate the answers of 2026-11-12. swarm-routing/ARA#9 is a separate
comparator arm in sim-tools.

## Consequences

Of W, already:

- ARA, BeeAdHoc, Termite and HOPNET freeze their wire formats at 1.0.0 as
  they stand; no byte, layout or released run changes for security.
- A secure profile that changes a protocol's wire format is a major release
  of that protocol. ROADMAP's sentence under "After 1.0", "an additive
  security arm is a minor release in the repository that ships it", then
  holds only for a profile that leaves the wire alone, and is corrected to
  say so with the ROADMAP reordering below.

Of the rest, to do (tracked in #1179):

- The default-off rule of item 5 becomes a CONTRIBUTING invariant, and
  AGENTS.md's golden rules follow through org-sync.
- The issues #273's acceptance criteria name are reworded to match (one
  issue per repository lists the edits): AntHocNet#302's group key becomes
  K-C, AntHocNet#598 to AntHocNet#601 take item 4, and the "own ns-3 module"
  criterion of ARA#10 and BeeAdHoc#9 becomes item 3's boundary, and
  ARA#9 moves to a sim-tools comparator arm.
  ROADMAP's lines 1.1 and 2.0 are reordered to #272's dependency order.
- Harder: every secure profile that authenticates carries a new wire version
  with its own roundtrip and fuzz tests, and a model authenticator in its
  adapter. Ruled out: keys
  shared by the whole network as the org model, cryptography in `core/`, a
  defence that exists only in the envelope, and a security fork of a
  protocol.
