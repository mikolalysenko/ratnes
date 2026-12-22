# Game analysis

Design proposal. Mario is the first application. A useful test of the design is whether we
could ask a question about a Zelda dungeon without teaching the console what a dungeon is.
The directories below are proposed. This note adds no file format, command or proof.

## Start with the question

Keep three things separate even when they all refer to the same byte.

| Part | Example | What changing it means |
|---|---|---|
| Observation | Read the world number from internal RAM at `$075F` | Check the interpretation against the selected ROM revision |
| Objective | At frame end require world 7 and mode 2 | Changes which runs count as wins |
| Conjecture | Reaching the final room requires a particular transition | May help a search, but needs proof before it can exclude a route |

For example, discovering a warp should invalidate a route assumption without changing
the definition of victory. A category that explicitly forbids warps is a different question.
Keep observations available to replay, debugging and search even when no proof exists.

## Where to put things

| Proposed location | Contents |
|---|---|
| `games/<game>/` | ROM revision identifiers, board configuration and named observations with evidence |
| `games/<game>/objectives/` | Initial states, allowed events, scoring clock, finish and avoidance predicates |
| `games/<game>/invariants/` | Candidate statements, scope, dependencies and links to counterexamples |
| `games/<game>/potentials/` | Route graphs and candidate lower bounds on remaining cost |
| `games/<game>/proofs/` and `tests/` | Checked statements, certificate recipes and small replay or synthetic regression cases |

Use plain data for definitions. Keep ROMs and save images out of the repository. The host
loads files and resolves names. Crates receive explicit values and perform no IO. Start with
the existing predicate types. Introduce a shared analysis crate only when multiple consumers
need the same semantics. Keep discovery tools free to experiment with richer representations.

An observation specifies its memory space, address or ordered bytes, width, signedness,
mask and sampling point. A banked address needs a mapping context. Reading a snapshot
must never acknowledge an interrupt or advance a controller. Record why the observation
has its name. A proof about a byte alone does not establish what players see on screen.

## Carry the whole question through verification

Identify the ROM and board revision, region, allowed power-on and persistent memory,
reset policy, controllers, input granularity, start and finish events, sampling boundaries,
cost units and endpoint convention. Say whether the root is a supplied state, a replayed
prefix or every permitted start. For a prefix, retain the evidence connecting it to power-on.

Keep history in a separate monitor updated by observed events. Two paths can end in
identical machine states while only one has ever collected an item. A search for completion
without collecting that item must distinguish the paths or reject the violating path as it
happens. Include relevant monitor state in search identity and justify any cost dominance
used to discard a path. Leave the console key alone.

The existing consumers support different questions.

* [Exact search](semantics-search.md) compares assembled RAM words at frame boundaries
  from one root, with explicit moves and avoidance rules.
* [The lifted checker](semantics-lift.md) accepts conjunctions of masked RAM equalities
  and has its own clock and safety conditions. Its current model assumes NROM.
* [The Mario objective](optimality.md) allows waiting before Start and input changes within
  a frame. A restricted search cannot settle that question.

For the first shared example, encode `RAM[$0770] == 2 && RAM[$075F] == 7` as two byte
equalities for exact search and two full-mask goal records for the lifted checker. Test
agreement on all 65,536 pairs of byte values. This tests the predicate only. The two methods
still differ in when they observe it and which runs they cover.

Reject unsupported queries explicitly. Never drop a predicate, fix a free controller or
substitute a different clock to make a query fit. A verified result should expose the
statement actually checked. Compare it with the requested statement independently of the
generator. Test this by changing the goal, clock, ROM or initial memory while keeping the
certificate fixed. A valid proof of a different claim must not answer the original question.

## From observations to reusable proofs

For each invariant record a stable name, the quantified states or transitions, preconditions,
dependencies, evidence and verification status. Preserve a failing input and the first
violating transition when a candidate fails. Narrowing its scope creates a new claim.
Keep measured, refuted, conditional and proved results distinct. Recheck dependents when
their premises change.

For an inductive region, cover every allowed initial state and show every allowed successor
stays covered. Prove any conditions needed to use a local lemma at its application sites.
Mutually dependent invariants can be proved together by induction. Counting each as an
independent assumption would leave a circular argument.

The [potential experiments](lift-gap.md) suggest a reusable proof pattern. For a proposed
remaining cost P and target T, check the following on the covered states.

1. Every allowed root has P at least T.
2. Every transition from s to t of charged cost c satisfies P(s) ≤ c + P(t).
3. Every winning state has P equal to zero.

Summing along a winning path gives a lower bound of T. Include zero-cost waiting, unexpected
exits and glitches in the transition check. A route graph built from observed runs may miss a
shortcut. Use it to suggest P and check the inequality against the program's transitions.
An optimality claim also needs a winning replay of cost T under the same rules.

For a lifted proof, separately establish that every allowed console run is covered, victory
is preserved and the lifted cost does not exceed the console cost. The current R1 reduction
is conditional. Neither an accepted lifted certificate nor agreement on recorded runs alone
establishes a console bound.

## Try Zelda early

Start with a small question on a selected revision. From a replayed dungeon entrance,
can the player reach a specified room within K frames without ever acquiring a particular
item? Define how to recognize entry and acquisition, including what happens if the item is
later lost. A frame-end inventory check can miss a transient acquisition. Specify the initial
inventory and save data, and decide whether death, reset or leaving the dungeon is allowed.

This exercises branching routes, revisits, persistent state and history without assuming
horizontal progress, a Mario frame rule or one game update per interrupt. Verify the board
and memory requirements before choosing a reduction. If banking or cartridge RAM matters,
use concrete replay first and leave lifted verification unavailable until a model covers it.
Do not infer a whole-game result from the selected entrance.

The first milestone is to express one Mario goal and one Zelda question with the same
observation and objective vocabulary, then list exactly which parts each existing tool can
check. That comparison should guide the first shared interface.
