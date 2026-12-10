# Depth analysis: circuit depth, starting point and formulation (GPU matrix, P1–P5)

This report covers the 192 GPU runs from December 2026. They compare:
- **circuit depth:** 2 vs 3 QAOA layers;
- **starting point:** SPIQ vs random;
- **formulation:** new vs old;
- **optimizer:** COBYLA vs NFT.

The short version is also in `RESULTS_INDEX.md` ("GPU matrix …, 2026-12-08").

---

## 1. What we ran, in plain words

**The circuit.**
- QAOA alternates a cost layer (encodes plan cost) and a mixer layer. One cost-plus-mixer pair is
  one **layer**, and the number of layers is the **depth** *p*.
- We use the *relaxed* SPIQ circuit, where every rotation has its own angle. So the number of
  angles grows with both qubits and depth.

**The starting point.**
- **SPIQ start:** a genetic algorithm searches over "Clifford" circuits, whose angles are multiples
  of π/2 and which are cheap to simulate. It hands the best one to the optimizer as its starting
  angles.
- **Random start:** angles drawn uniformly at random, with seeds 1–5.

**The formulation.**
- **Old (`q2o`):** the paper's original QUBO.
- **New (`qaoa`):** our rewrite. It uses fewer qubits and a smaller penalty weight (see
  `problem-formulation.md`).
- The old formulation was skipped on P4/P5, where it needs 30 and 52 qubits.

**The optimizers.**
- **COBYLA:** a general-purpose method that can stop early once it decides it has converged.
- **NFT:** tunes one angle at a time, exactly, using the sine shape of the energy.

**The budget.** Every run gets 10,000 energy evaluations, computed exactly (statevector, no shot
noise) on an RTX 5080 on dbresearch2.

**How we score a run.** We take the lowest-energy point of the run, then score its output:
- **P(optimal):** the probability that a measurement gives the optimal join order, after the
  standard fallback repair for invalid bitstrings.
- **Cost ratio:** the expected plan cost divided by the optimal cost. 1 means perfect.
- **P(valid):** the probability that a measurement is a valid plan *before* repair.
- **Remaining energy gap:** (E − E_ground) / (E_uniform − E_ground). 1 = the uniform superposition
  (no information), 0 = the ground state. This puts all problems and both formulations on one
  scale, which raw energies can't do.

| Problem | Tables | Predicates | Qubits new / old | Angles new, depth 2 / 3 | Angles old, depth 2 / 3 |
|---|---|---|---|---|---|
| P1 | 3 | 2 | 3 / 5 | 18 / 27 | 40 / 60 |
| P2 | 4 | 2 | 8 / 12 | 64 / 96 | 116 / 174 |
| P3 | 4 | 6 | 8 / 20 | 64 / 96 | 268 / 402 |
| P4 | 5 | 5 | 15 / — | 140 / 210 | — |
| P5 | 6 | 7 | 24 / — | 252 / 378 | — |

Each combination of problem × formulation × depth × optimizer has 1 SPIQ run and 5 random runs.

## 2. Main results

### 2.1 The new formulation beats the old one, and the gap grows with size

![Old vs new energy traces](figures/depth_energy_old_vs_new.png)

- **On P1 and P2** both formulations get close to their ground state, but the new one gets there
  about 10× sooner (a few hundred evaluations vs a few thousand).
- **On P3 the old formulation stalls.** After 10,000 evaluations it still has 25–60% of its energy
  gap left. The new formulation has essentially none left after about 1,000.
- **Depth 3 makes the old formulation worse on P3,** not better: 402 angles is too many to tune in
  10,000 evaluations.

![P(optimal)](figures/depth_p_optimal.png)
![Cost ratio](figures/depth_cost_ratio.png)

- On P3 the new formulation's plans cost 1.0–3.0× the optimum on average; the old formulation's
  cost 6–8×.
- One misleading cell: **old formulation, P2, NFT, depth 3** shows P(optimal) = 1.00, but only 9%
  of its samples are valid plans. The fallback repair happens to turn the invalid ones into the
  optimal plan. See the chart below.

![P(valid)](figures/depth_p_valid.png)

- **The new formulation almost always gives valid plans** (0.90–1.00 on P1–P4). Its validity drops
  only on P5 (0.35–0.52), where the optimizer hasn't finished.
- **The old formulation loses validity quickly:** 0.31–0.63 on P2 and 0.16–0.46 on P3, and it gets
  *worse* at depth 3.

### 2.2 Random starts beat SPIQ starts in almost every case

![SPIQ vs random energy traces](figures/depth_energy_new_spiq_vs_random.png)

**What the orange (SPIQ) lines show:**
- The SPIQ start is already low in energy: 0–34% of the gap remains at evaluation 1.
- After that the lines are almost flat. The optimizer can't improve on it, because a SPIQ point is
  usually a local minimum along each angle.
- COBYLA notices this and stops after 140–1,800 evaluations; its flat line after that is padding.
  NFT keeps going but finds nothing better.

**What the blue (random) lines show:**
- They start at the top (gap ≈ 1) and need about 300–1,000 evaluations to catch up with SPIQ.
- After that they keep falling, to near 0 on P1–P4.

**So SPIQ helps only if the budget is under about 1,000 evaluations.**

**Exceptions:**
- **P2, NFT, depth 3:** SPIQ breaks out at the very end (the dashed orange line drops) and reaches
  the optimal plan.
- **P5, depth 3:** SPIQ ends with a *higher* P(optimal) than random (0.32 vs 0.16 with COBYLA),
  even though its energy is higher. On P5 lower energy and better plans no longer line up exactly.

![SPIQ vs random per cell](figures/depth_spiq_vs_random.png)

Each point is one problem × formulation × depth × optimizer. Points below the diagonal mean random
won. Most points sit below it. Many SPIQ points sit at exactly 0.5 or 0: the SPIQ start is close to
a basis state, so it puts most of its probability on one or two plans.

### 2.3 Depth 3 helps up to P4, then hurts on P5

New formulation, random starts, P(optimal):

| | P2 | P3 | P4 | P5 |
|---|---|---|---|---|
| COBYLA, depth 2 → 3 | 0.70 → 0.62 | 0.70 → **1.00** | 0.38 → **0.60** | **0.57** → 0.16 |
| NFT, depth 2 → 3 | 0.70 → **1.00** | 0.60 → **0.80** | 0.80 → **0.86** | **0.27** → 0.15 |

- **Up to P4,** an extra layer gives the circuit more freedom and improves the result in 5 of the 6
  cells above.
- **On P5,** depth 3 means 378 angles. The P5 energy traces are still falling at evaluation 10,000,
  with 5–13% of the gap left. So the run ran out of budget before the extra freedom could pay off.
  **This is a budget limit, not a ceiling on depth 3.**

### 2.4 Neither optimizer wins everywhere

- **NFT wins:** on P4 (0.80–0.86 vs 0.38–0.60) and on P2 at depth 3.
- **COBYLA wins:** on P3 and on P5 at depth 2 (0.57 vs 0.27).
- **Time:** both take about the same time per evaluation. COBYLA's SPIQ runs finish much sooner
  only because they stop early.

### 2.5 Run time

![Run time](figures/depth_runtime.png)

- **New formulation:** about 1.5 min (P1), 4 min (P2, P3), 7 min (P4) and 40–50 min (P5) per
  10,000-evaluation run.
- **Old formulation on P3** (20 qubits): 13–29 min.
- Points far below the main trend are COBYLA runs that stopped early.

## 3. What this means for us
1. **Use the new formulation.** It is better on every problem we can compare, and it needs half the
   qubits or fewer.
2. **Use random starts (or several of them) when there are more than ~1,000 evaluations to spend.**
   SPIQ starting points are a good answer for small budgets but a trap for large ones. A middle
   ground worth testing: SPIQ plus a small random nudge to the angles.
3. **Depth should grow with the budget.** On P5, depth 3 needs more than 10,000 evaluations. A run
   at 30,000 evaluations would show whether it then overtakes depth 2.
4. **Report P(valid) next to P(optimal).** The fallback repair can hide a broken formulation (old,
   P2, NFT, depth 3).

## 4. Caveats
- **One SPIQ start per cell, five random seeds.** SPIQ results are a single sample; the random
  results are averages of 5.
- **Exact energies.** A real device would add shot noise and hardware noise. See
  `faulttolerance.md` for why exact energies are the right model on an error-corrected machine.
- **Small problems.** P1–P5 have 3–6 tables; real JOB queries have up to 17.
- **Energy ≠ plan quality.** On P5 the two stop lining up exactly (section 2.2).

## 5. Full table

The averages are over the 5 random seeds; SPIQ is a single run. "Gap" is the remaining energy gap at
the end. "ΔE" is the energy change from the start. "min" is minutes per run.

| Problem | Form. | Depth | Opt | Qubits | Angles | Start | P(opt) | Cost ratio | P(valid) | Gap | ΔE % | min |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| P1 | old | 2 | cobyla | 5 | 40 | random | 0.91 | 1.09 | 1.00 | 0.01 | -74 | 3.0 |
| P1 | old | 2 | cobyla | 5 | 40 | spiq | 0.50 | 1.50 | 1.00 | 0.03 | -0 | 0.1 |
| P1 | old | 2 | nft | 5 | 40 | random | 0.71 | 1.29 | 1.00 | 0.02 | -73 | 3.7 |
| P1 | old | 2 | nft | 5 | 40 | spiq | 0.50 | 1.50 | 1.00 | 0.03 | -0 | 2.5 |
| P1 | old | 3 | cobyla | 5 | 60 | random | 0.90 | 1.10 | 1.00 | 0.01 | -75 | 4.2 |
| P1 | old | 3 | cobyla | 5 | 60 | spiq | 1.00 | 1.00 | 1.00 | 0.00 | -0 | 0.2 |
| P1 | old | 3 | nft | 5 | 60 | random | 0.95 | 1.05 | 1.00 | 0.00 | -75 | 4.2 |
| P1 | old | 3 | nft | 5 | 60 | spiq | 1.00 | 1.00 | 1.00 | 0.00 | -0 | 4.3 |
| P1 | new | 2 | cobyla | 3 | 18 | random | 1.00 | 1.00 | 1.00 | 0.00 | -51 | 0.4 |
| P1 | new | 2 | cobyla | 3 | 18 | spiq | 1.00 | 1.00 | 1.00 | 0.00 | -0 | 0.0 |
| P1 | new | 2 | nft | 3 | 18 | random | 1.00 | 1.00 | 1.00 | 0.00 | -51 | 1.4 |
| P1 | new | 2 | nft | 3 | 18 | spiq | 1.00 | 1.00 | 1.00 | 0.00 | -0 | 1.4 |
| P1 | new | 3 | cobyla | 3 | 27 | random | 1.00 | 1.00 | 1.00 | 0.00 | -52 | 0.6 |
| P1 | new | 3 | cobyla | 3 | 27 | spiq | 1.00 | 1.00 | 1.00 | 0.00 | -0 | 0.0 |
| P1 | new | 3 | nft | 3 | 27 | random | 1.00 | 1.00 | 1.00 | 0.00 | -52 | 1.5 |
| P1 | new | 3 | nft | 3 | 27 | spiq | 1.00 | 1.00 | 1.00 | 0.00 | -0 | 1.5 |
| P2 | old | 2 | cobyla | 12 | 116 | random | 0.65 | 1.40 | 0.63 | 0.09 | -71 | 7.2 |
| P2 | old | 2 | cobyla | 12 | 116 | spiq | 0.50 | 1.79 | 0.00 | 0.30 | -0 | 0.7 |
| P2 | old | 2 | nft | 12 | 116 | random | 0.51 | 1.43 | 0.50 | 0.12 | -68 | 8.1 |
| P2 | old | 2 | nft | 12 | 116 | spiq | 0.50 | 1.79 | 0.00 | 0.30 | -0 | 8.2 |
| P2 | old | 3 | cobyla | 12 | 174 | random | 0.60 | 1.45 | 0.31 | 0.10 | -70 | 10.8 |
| P2 | old | 3 | cobyla | 12 | 174 | spiq | 0.50 | 1.55 | 0.50 | 0.21 | -0 | 1.4 |
| P2 | old | 3 | nft | 12 | 174 | random | 1.00 | 1.00 | 0.09 | 0.01 | -76 | 10.9 |
| P2 | old | 3 | nft | 12 | 174 | spiq | 0.50 | 1.55 | 0.50 | 0.21 | -0 | 12.2 |
| P2 | new | 2 | cobyla | 8 | 64 | random | 0.70 | 1.27 | 1.00 | 0.04 | -62 | 3.5 |
| P2 | new | 2 | cobyla | 8 | 64 | spiq | 0.50 | 1.55 | 1.00 | 0.08 | -0 | 0.2 |
| P2 | new | 2 | nft | 8 | 64 | random | 0.70 | 1.27 | 1.00 | 0.03 | -63 | 3.7 |
| P2 | new | 2 | nft | 8 | 64 | spiq | 0.50 | 1.55 | 1.00 | 0.08 | -0 | 3.6 |
| P2 | new | 3 | cobyla | 8 | 96 | random | 0.62 | 1.37 | 1.00 | 0.04 | -63 | 4.5 |
| P2 | new | 3 | cobyla | 8 | 96 | spiq | 0.50 | 1.55 | 0.50 | 0.21 | -0 | 0.3 |
| P2 | new | 3 | nft | 8 | 96 | random | 1.00 | 1.00 | 1.00 | 0.00 | -66 | 4.1 |
| P2 | new | 3 | nft | 8 | 96 | spiq | 1.00 | 1.00 | 1.00 | 0.00 | -28 | 3.9 |
| P3 | old | 2 | cobyla | 20 | 268 | random | 0.38 | 6.81 | 0.46 | 0.29 | -64 | 28.9 |
| P3 | old | 2 | cobyla | 20 | 268 | spiq | 0.25 | 9.03 | 0.25 | 0.28 | -24 | 12.8 |
| P3 | old | 2 | nft | 20 | 268 | random | 0.24 | 6.17 | 0.45 | 0.23 | -69 | 12.9 |
| P3 | old | 2 | nft | 20 | 268 | spiq | 0.25 | 9.61 | 0.19 | 0.39 | -4 | 12.4 |
| P3 | old | 3 | cobyla | 20 | 402 | random | 0.20 | 7.27 | 0.18 | 0.59 | -37 | 22.2 |
| P3 | old | 3 | cobyla | 20 | 402 | spiq | 0.08 | 11.28 | 0.21 | 0.52 | -17 | 14.8 |
| P3 | old | 3 | nft | 20 | 402 | random | 0.22 | 7.31 | 0.16 | 0.57 | -39 | 22.0 |
| P3 | old | 3 | nft | 20 | 402 | spiq | 0.06 | 11.90 | 0.13 | 0.54 | -15 | 28.4 |
| P3 | new | 2 | cobyla | 8 | 64 | random | 0.70 | 2.54 | 1.00 | 0.04 | -73 | 3.4 |
| P3 | new | 2 | cobyla | 8 | 64 | spiq | 0.00 | 6.98 | 1.00 | 0.14 | -0 | 0.2 |
| P3 | new | 2 | nft | 8 | 64 | random | 0.60 | 2.98 | 1.00 | 0.05 | -73 | 3.7 |
| P3 | new | 2 | nft | 8 | 64 | spiq | 0.00 | 6.98 | 1.00 | 0.14 | -0 | 3.6 |
| P3 | new | 3 | cobyla | 8 | 96 | random | 1.00 | 1.00 | 1.00 | 0.00 | -76 | 3.9 |
| P3 | new | 3 | cobyla | 8 | 96 | spiq | 0.00 | 9.09 | 1.00 | 0.19 | -0 | 0.3 |
| P3 | new | 3 | nft | 8 | 96 | random | 0.80 | 1.14 | 1.00 | 0.01 | -76 | 3.9 |
| P3 | new | 3 | nft | 8 | 96 | spiq | 0.00 | 9.09 | 1.00 | 0.19 | -0 | 3.9 |
| P4 | new | 2 | cobyla | 15 | 140 | random | 0.38 | 1.46 | 0.95 | 0.03 | -77 | 6.9 |
| P4 | new | 2 | cobyla | 15 | 140 | spiq | 0.12 | 2.94 | 0.25 | 0.21 | -0 | 0.7 |
| P4 | new | 2 | nft | 15 | 140 | random | 0.80 | 1.09 | 1.00 | 0.01 | -79 | 6.7 |
| P4 | new | 2 | nft | 15 | 140 | spiq | 0.24 | 2.23 | 0.25 | 0.19 | -5 | 6.6 |
| P4 | new | 3 | cobyla | 15 | 210 | random | 0.60 | 1.18 | 0.90 | 0.04 | -77 | 7.8 |
| P4 | new | 3 | cobyla | 15 | 210 | spiq | 0.00 | 8.64 | 0.50 | 0.14 | -0 | 1.3 |
| P4 | new | 3 | nft | 15 | 210 | random | 0.86 | 1.08 | 0.99 | 0.01 | -79 | 7.4 |
| P4 | new | 3 | nft | 15 | 210 | spiq | 0.00 | 8.64 | 0.50 | 0.14 | -0 | 7.5 |
| P5 | new | 2 | cobyla | 24 | 252 | random | 0.57 | 1.74 | 0.40 | 0.08 | -77 | 39.8 |
| P5 | new | 2 | cobyla | 24 | 252 | spiq | 0.05 | 4.23 | 0.03 | 0.23 | -0 | 7.2 |
| P5 | new | 2 | nft | 24 | 252 | random | 0.27 | 2.61 | 0.52 | 0.08 | -77 | 40.3 |
| P5 | new | 2 | nft | 24 | 252 | spiq | 0.00 | 2.86 | 0.25 | 0.17 | -14 | 41.4 |
| P5 | new | 3 | cobyla | 24 | 378 | random | 0.16 | 3.22 | 0.35 | 0.13 | -72 | 45.6 |
| P5 | new | 3 | cobyla | 24 | 378 | spiq | 0.32 | 2.31 | 0.13 | 0.18 | -30 | 45.4 |
| P5 | new | 3 | nft | 24 | 378 | random | 0.15 | 3.11 | 0.43 | 0.11 | -74 | 46.2 |
| P5 | new | 3 | nft | 24 | 378 | spiq | 0.18 | 2.38 | 0.00 | 0.21 | -23 | 51.7 |

## 6. Reproducing
- **Runs:** `logs/run_gpu_matrix.sh` on dbresearch2. The output goes to
  `experiments/results/gpu_matrix_10000/`, about 6.7 GB, kept on the server only.
- **Figures and the table above:** on dbresearch2, run
  `.venv-spiq/bin/python experiments/plot_depth_analysis.py experiments/results/gpu_matrix_10000 docs/figures`.
  It needs numpy and matplotlib, and writes the PNGs in `docs/figures/`.
