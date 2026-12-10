# Fault tolerance and resource estimation for quantum join ordering

How the Qomet paper ([arXiv 2605.14042](https://arxiv.org/abs/2605.14042)) could help us answer:
*how many qubits, and how much time, would a future error-corrected quantum computer need to give a
good join order, and is our formulation close to the minimum?*

Written 2026-12-09, based on the paper and our team discussion. The numbers in sections 5 and 6 are
rough estimates made by hand, not Qomet output.

---

## 1. Background in plain words

**Today's hardware vs fault-tolerant hardware.** Today's quantum computers make an error every few
hundred to few thousand gates, so long circuits turn into noise. A *fault-tolerant* (FT) machine
fixes this with error correction: it spreads one reliable **logical qubit** over many unreliable
**physical qubits**, and keeps checking and correcting them.

**Surface code and code distance.** The most common error-correcting scheme is the *surface code*.
Each logical qubit is a square "patch" of about **2·d² physical qubits**, where *d* is the
**code distance**. A bigger *d* means fewer logical errors, but more physical qubits and slower
operations. For example, d = 11 means about 242 physical qubits per logical qubit.

**Lattice surgery.** On a surface-code machine, two logical qubits interact by temporarily merging
their patches. This is called *lattice surgery*. It needs free space between patches for routing,
much like wires on a chip. So the layout and the routing decide how long a circuit takes.

**Easy gates vs expensive gates.**
- Clifford gates (H, S, CNOT) are cheap on a surface code.
- A rotation by an arbitrary angle, Rz(θ), is not. It has to be built from many **T gates**,
  roughly 3·log₂(1/ε) of them for precision ε.
- Each T gate consumes a **magic state**, made in a separate "factory".

Our QAOA circuits are mostly arbitrary-angle Rz rotations, so this is where most of their cost
would go.

**The three costs.**
- **Space:** how many qubits.
- **Time:** how many clock cycles.
- **Space-time volume:** space × time.

The chance that the whole program fails grows with volume: P_fail = 1 − (1 − p_L)^V, where p_L is
the error rate of one logical patch per cycle.

## 2. What Qomet is

Qomet is a **compiler with a cost model** for surface-code machines that use lattice surgery.

It takes:
- a circuit (C-Phase/ZZ gates and Rz rotations);
- a layout (how logical qubits sit on the grid);
- a magic-state regime: early fault-tolerant (STAR), cultivation (MSC) or distillation (MSD).

It reports:
- run time in logical clock cycles;
- space-time volume;
- probability that the program fails.

**Its main idea.** ZZ-type gates (C-Phase) commute, which means their order doesn't matter. So
several ZZ gates that share a qubit can be merged into one multi-target operation and run in
parallel instead of one by one. QAOA cost layers are made almost entirely of such ZZ gates.

**Reported gains** over the previous best compiler (DASCOT):
- run time: up to 24.5× shorter (3.7× geometric mean);
- volume: up to 20.8× smaller (2.9× geometric mean);
- failure probability: up to 2.7× lower.

Its benchmarks include **QAOA Max-Cut at depth 2**, which is close to our circuits.

**What it does not do:**
- It does not search for the smallest number of qubits. It costs a circuit you give it.
- It knows nothing about plan quality.
- It reports logical cycles and volume, not physical qubit counts. Physical qubits come from the
  layout density and *d* (see section 5).
- It assumes magic states are always available in the distillation regime and doesn't model
  factory output, so its times are optimistic.

## 3. Why this fits our problem

Our pipeline already produces everything Qomet needs: a QUBO, then a QAOA circuit made of CNOT pairs
(ZZ terms) and Rz rotations (see `circuitanalysis.md`).

What we have been missing is the other side of the question: *what would it cost to run this on a
real machine?* That is the part Qomet provides.

It also justifies our noiseless simulations. On a FT machine, once *d* is large enough, logical
errors are rare. So the plan quality we measure with the exact statevector *is* the quality the
machine would give. The only extra price is the *d* (and therefore physical qubits) needed to keep
P_fail small.

## 4. Working backwards: "what is the least we need to reach quality Q?"

This came up in our discussion as "move backwards". Qomet cannot do it alone, but we can build it
around Qomet in five steps.

1. **Pick a quality target Q.** Examples: expected cost ratio ≤ 1.1, or "see the optimal plan
   within 1,000 shots".
2. **List candidate setups.** Formulation (old, new, or a compact one) × depth *p* × optimizer
   budget. For P1–P5 we already know each setup's quality from the GPU matrix (`depthanalysis.md`).
3. **Run each setup's circuit through Qomet.** This gives time per shot, volume per shot, and P_fail.
4. **Add up the total cost to reach Q:**
   - sampling: volume per shot × shots-to-solution;
   - training: optimizer evaluations × shots per evaluation × volume per shot. On P4/P5, training
     is probably the larger part.
5. **Keep the cheapest setup that reaches Q.** Choose *d* so that P_fail is well below 1 − Q. Then
   physical qubits = (logical qubits ÷ layout density) × 2d².

The output is a statement like: *"To get within 10% of the optimal plan on a 6-table query you need
about X physical qubits for Y seconds, using the new formulation at depth 2."*

## 5. Is our formulation close to the minimum number of qubits?

**The lower bound.** Every possible plan needs its own bitstring. With R tables there are R!/2
left-deep plans (the first two tables can swap). So any encoding needs at least ⌈log₂(R!/2)⌉
qubits.

| Problem | Tables | Minimum possible | New formulation, R(R−2) | Old formulation |
|---|---|---|---|---|
| P1 | 3 | 2 | 3 | 5 |
| P2 | 4 | 4 | 8 | 12 |
| P3 | 4 | 4 | 8 | 20 |
| P4 | 5 | 6 | 15 | 30 |
| P5 | 6 | 9 | 24 | 52 |
| typical JOB query | 10 | 21 | 80 | — |
| largest JOB query | 17 | 48 | 255 | — |

![Qubits vs minimum](figures/ft_qubits_vs_minimum.png)

- **Where we stand:** the new formulation uses about 2–3× the minimum today. Because it grows as R²
  while the minimum grows as R·log R, the gap reaches about 5× at 17 tables.
- **The old formulation:** it also depends on the number of predicates. That is why P3 needs 20
  qubits but P2 needs only 12.
- **Why not just use the minimum?** Compact encodings, such as storing the plan as a
  binary-encoded permutation, get close to the bound. The catch is that their cost function has
  terms that involve three or more qubits at once. Those need many more gates and longer circuits.
- **What Qomet adds:** this is exactly a **space vs time** trade, and space-time volume is the
  single number that can settle it.
- **Plan space matters:** allowing bushy plans or cross products raises the minimum.

**Rough non-Clifford count from our circuits.** This is a hand estimate, not a Qomet result.
- Each angle in the SPIQ circuit is one arbitrary Rz. The fixed RZ(5π/2) gates are Clifford and
  cost nothing extra.
- At precision ε = 10⁻³, each rotation needs about 30 T gates.

| Depth 2 | Arbitrary rotations | ≈ T gates | CNOTs |
|---|---|---|---|
| P5 new formulation | 252 | ≈ 7,500 | 312 |
| P5 old formulation | 868 | ≈ 26,000 | 1,320 |

**Rough physical-qubit count.** This uses d = 11 (≈ 242 physical qubits per patch) and a layout where
one patch in three holds data:
- P5 new formulation: 24 × 3 × 242 ≈ **17,000** physical qubits;
- P5 old formulation: about **38,000**.

Both counts leave out the magic-state factories.

## 6. Database metrics we could estimate or work backwards from

### What the user is buying (quality targets)
- **Expected cost ratio.** We already measure it.
- **P(within k× of optimal),** for example k = 1.1 or 2. This is more realistic than asking for the
  exact optimum; PostgreSQL's own genetic optimizer doesn't promise the optimum either.
- **P(valid plan) before repair.** Shows how much of the quality comes from the classical fallback.
- **Runtime regret.** Run the chosen plan in PostgreSQL and compare wall-clock time with the best
  plan, instead of comparing cost-model cost.
- **Robustness to bad estimates.** Does the plan stay good if the cardinalities are off by 10×?

### Costs Qomet doesn't see that we must add
- **Coefficient precision.** We round log-cardinalities (`num_decimal_pos`), and that rounding sets
  how precise each rotation must be, which sets its T count. The question to answer is: *what is
  the coarsest rounding that still keeps the optimal plan as the lowest-energy state?* It depends
  on the cost gap between the best and second-best plan, which we can compute classically for each
  query.
- **Training cost.** Optimizer evaluations × shots per evaluation. Our runs use 10,000 evaluations.
- **Time-to-plan.** Shots-to-solution × time per shot.

### Comparisons a database audience will care about
- **Break-even.** Quantum planning time must be smaller than the execution time it saves:
  runtime(PostgreSQL plan) − runtime(quantum plan). PostgreSQL plans in milliseconds, so this is the
  honest bar.
- **Feasibility frontier.** For a budget of 10⁴, 10⁵ or 10⁶ physical qubits, what is the largest
  join solvable at quality Q? This could be one headline plot.
- **Workload coverage.** The share of JOB and JoinGym queries that reach Q within budget B. Queries
  with zero cardinalities need `clamp_to_one_row` first.

## 7. Caveats
- We only have measured quality up to 6 tables (P5). JOB-scale numbers would come from fitting how
  quality falls with size, and that extrapolation has to be stated.
- Qomet's distillation model is optimistic: magic states are always on hand and factory throughput
  isn't modelled.
- We haven't checked whether the Qomet code is public.
- The estimates in section 5 are back-of-envelope. Qomet's routing and parallelism would change
  the time and volume numbers, though not the logical qubit counts.

## 8. Suggested first steps
1. Export the P1–P5 SPIQ circuits (both formulations, depth 2 and 3) in Qomet's input format and
   cost them under all three magic-state regimes.
2. Combine Qomet's volume per shot with our shots-to-solution to get the **total volume to reach
   each quality level**: one table, one plot.
3. Compute the best-vs-second-best plan gap for P1–P5 and JOB, to find the rotation precision each
   query really needs.
