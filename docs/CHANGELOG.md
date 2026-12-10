# Change log: what changed and why

Newest first. Each entry says what changed, why it was needed, and how it was checked.
See `RESULTS_INDEX.md` for which week folder holds which run.

---

## 2026-12-09: Resume a GPU run from its best angles; P5 continued

**Files:** `experiments/gpu_qaoa_refinement.py`, `logs/run_p5_resume.sh` (new), `experiments/plot_depth_analysis.py`.

**Why:** after 10,000 evaluations, P5's energy was still falling (5–15% of the gap left). Estimated budget to get there: 30,000 evaluations at depth 2 and 50,000 at depth 3. Continuing the existing runs is cheaper than starting over.

**What changed**
- **`--resume-from <result.json>`:** starts the optimizer from that run's `trace_best_parameters`. It refuses a file that was run on a different circuit (checked with the QPY hash). The output records `resumed_from` and `resumed_from_evaluations`.
  - NFT carries no state except the angles, so a resumed NFT run continues where it stopped. The only difference is that its angle-by-angle sweep starts again at the first angle.
- **`run_p5_resume.sh`:** continues the 10 P5 NFT random-start runs (seeds 1–5 × depth 2 and 3), adding 20,000 evaluations at depth 2 and 40,000 at depth 3. Output goes to `experiments/results/gpu_matrix_resume/`.
- **`plot_depth_analysis.py`:** joins each original trace to its continuation and adds `depth_p5_resume.png` plus a before/after table. The other charts still compare everything at 10,000 evaluations.

---

## 2026-12-09: Depth analysis report, fault-tolerance notes, figures

**Files:** `experiments/plot_depth_analysis.py` (new), `docs/depthanalysis.md` (new), `docs/faulttolerance.md` (new), `docs/figures/*.png` (new).

**Why:** the GPU matrix results only existed as one table in `RESULTS_INDEX.md`, with no plots of how the energy moves during a run. Separately, we needed notes on how the Qomet resource estimator (arXiv 2605.14042) could cost our circuits on error-corrected hardware.

**What changed**
- **`plot_depth_analysis.py`** reads the 192 run JSONs and writes 8 PNGs plus a markdown table:
  - energy traces, shown as the remaining gap (E − E_ground)/(E_uniform − E_ground);
  - P(optimal), cost ratio and P(valid) bars;
  - SPIQ vs random scatter;
  - run time;
  - qubits vs the log₂(R!/2) minimum.
- **`depthanalysis.md`:** the experiments, main results and full table.
- **`faulttolerance.md`:** background, how Qomet applies, the qubit lower bound, and database metrics for resource estimation.

**Checked:** the script ran on dbresearch2 (`.venv-spiq`; local matplotlib has a broken Pillow). Its table matches `summary.csv` and the RESULTS_INDEX findings. I looked at every figure.

---

## 2026-12-09: Zero cardinalities and selectivities

**Files:** `base/Scripts/QUBOGenerator.py`, `base/Scripts/ProblemGenerator.py`, `base/test_zero_cardinality.py`.

**Why:** the JOB and JoinGym benchmarks contain measured zeros: an empty filtered table, or a join with no matching rows (JOB 5a/5b; 168 of 700 JoinGym queries). Both formulations take log10 of every value. A zero became -inf and then a `nan` QUBO coefficient, with only a warning.

**What changed**
- **`get_log_values` raises `ValueError`** for any value that is not finite and > 0. It is shared by both formulations, so neither can build a non-finite QUBO any more.
- **New `ProblemGenerator.clamp_to_one_row(card, pred, pred_sel)`**, for benchmark converters to call before building the QUBO. It assumes every table and every pairwise join gives at least one row, as PostgreSQL's `clamp_row_est` does.
  - A table of 0 rows counts as 1.
  - A selectivity below `1 / (card_a * card_b)` is raised to that value.
  - That floor keeps the new formulation's penalty weight valid: one predicate can lower the energy by at most log10(card_a), which is less than 1.1 × max log10(card).
  - The clamp is lossy: an empty join still ranks as cheap, but no longer as infinitely cheap.

**Checked:** `test_zero_cardinality.py` (run in `.venv-spiq` on dbresearch2) passes:
- both formulations reject a zero cardinality and a zero selectivity;
- the clamped 4-table problem builds finite coefficients;
- its ground state is a valid, optimal plan, for the new formulation and also for the old one;
- `test_qubo_formulation.py` (P1–P5) and `test_plan_quality.py` still pass.

---

## 2026-12-08: GPU matrix results; shots-to-solution fix

**Files:** `experiments/summarize_gpu_matrix.py`, `docs/RESULTS_INDEX.md`.

**What changed**
- **`shots_to_solution` now uses `log1p(-p)`.** For a tiny but non-zero P(optimal), around 1e-17, `log(1 - p)` rounded to 0 and the division crashed. The summary now covers all 192 runs.
- **Results:** the full matrix (P1–P5; new vs old formulation; SPIQ vs random start; NFT vs COBYLA; depth 2 vs 3) is written up in the `RESULTS_INDEX.md` findings.

---

## 2026-12-06: P4/P5 on the GPU pipeline; fast plan quality

**Files:** `base/Scripts/Postprocessing.py`, `experiments/gpu_qaoa_refinement.py`, `base/test_plan_quality.py`.

**What changed**
- **`plan_quality` is vectorised over all 2^m v-patterns.**
  - Validity is a single array test.
  - Decoding (argsort, then argmax among neighbours) only compares scores. So each score vector is replaced by its rank pattern (the number of smaller scores in its row), and each distinct pattern, at most 4,683 for R = 6, is decoded once.
- **The runner gets plan-quality probabilities from Aer** on the run's device (`save_statevector`), not from `qiskit.quantum_info.Statevector`.
- **The P4 and P5 matrix (new formulation only)** runs into the same `gpu_matrix_10000` folder: `FORMULATIONS=qaoa PROBLEMS="3 4" bash logs/run_gpu_matrix.sh`.
  - **Old formulation skipped:** P4 needs 30 qubits, so the statevector alone is 16 GiB, more than the RTX 5080's 15.9 GiB. P5 needs 52 qubits.

**Why:** P5 with the new formulation has 24 qubits. The old code spent about 12 minutes per run outside the optimizer:
- qiskit's CPU `Statevector` took 172 s per call, twice per run;
- the per-pattern decode was a Python loop over 16.8M states.

The evaluations themselves took 3 s.

**Checks**
- **Same results as before:**
  - `test_plan_quality.py` compares the new `plan_quality` with the original loop on random distributions for every workload up to 12 qubits; they agree to 1e-12.
  - On P5, Aer and `Statevector` probabilities differ by at most 1e-20. A P5 rerun reproduces the earlier plan quality to 1e-11, with an identical starting energy.
- **Speed:** one P5 run (10 evaluations) went from 720 s to 49 s. Decoding P5 takes 12 s, E₀ by brute force 20 s.
- **RTX 5080, per evaluation:**

  | | p = 2 | p = 3 |
  |---|---|---|
  | P4 new (15 qubits) | 0.04 s | 0.07 s |
  | P5 new (24 qubits) | 0.23 s | 0.38 s |

---

## 2026-12-06: GPU matrix runs both optimizers at 10,000 evaluations

**Files:** `logs/run_gpu_matrix.sh`, `experiments/summarize_gpu_matrix.py`.

**What changed**
- `run_gpu_matrix.sh` runs every cell with both NFT and COBYLA (`OPTIMIZERS="nft cobyla"`) at `MAXITER=10000`.
- SPIQ now runs once per (formulation, depth, problem) and writes to `$OUT/spiq/...`. Every optimizer and every start of that cell reuses the bundle, and a rerun skips cells whose bundle already exists.
- Runs go to `$OUT/<optimizer>/<formulation>/reps<p>/input<idx>/`. The default `OUT` is `experiments/results/gpu_matrix_<MAXITER>`.
- The summary collects every optimizer into one `summary.csv`.
- `N_PROC` defaults to 8 again.

**Why**
- **Both optimizers:** the user asked for NFT and COBYLA at 10,000 evaluations each, for p = 2 and p = 3.
- **Shared SPIQ:** a single SPIQ search per cell means the optimizers start from the same point and differ only in the optimizer.
- **`N_PROC=8`:** with 12, SPIQ crashed on P1. `clapton.eval_xs_terms_mp` splits S·P fitness tasks into chunks of ⌈S·P/n_proc⌉ each; at 66 tasks and 12 processes, the 12th chunk starts past the end and `n_to_dits` asserts. 8 is what every earlier run used.

**Checks**
- Pilot on dbresearch2 (P1, both formulations, both optimizers, 20 evaluations):
  - 8 runs, and one SPIQ bundle per cell.
  - A rerun reuses the bundles.
- Timing on the RTX 5080: old P3 at p = 3 (20 qubits, 402 angles) takes 0.078 s per evaluation; small circuits about 0.02 s.

---

## 2026-12-06: GPU pipeline compares formulations; SPIQ parse fix

**Files:**
- `experiments/gpu_qaoa_refinement.py`
- `base/spiq_initialization.py`
- `base/Scripts/Postprocessing.py`
- `base/test_plan_quality.py` (new)
- `logs/run_gpu_matrix.sh` (new)
- `experiments/summarize_gpu_matrix.py` (new)
- `experiments/SPIQ_GPU_QAOA_GUIDE.md`
- `requirements-gpu.txt`

**What changed**
- **GPU runner, QUBO choice:** it now rebuilds the QUBO the SPIQ bundle was made with (`problem_input.formulation`). Before, it always built the old `q2o` QUBO. Bundles that don't record a formulation still get `q2o`, as before.
- **GPU runner, plan quality:** it reports `plan_quality_initial` and `plan_quality_trace_best`, the exact plan quality at the start and at the lowest-energy point found.
- **GPU runner, energy gaps:** it also records the workload's ground energy E₀ (brute force, up to 26 qubits) and the uniform-superposition energy E_uniform (closed form). From these it gives two gaps at the start and at the lowest-energy point:
  - `percent_gap` = 100·(E − E₀)/|E₀|;
  - `normalized_gap` = (E − E₀)/(E_uniform − E₀): 0 = ground state, 1 = no better than a random guess.

  **Use `normalized_gap` to compare formulations.** `percent_gap` depends on each QUBO's constant and penalty weight. A random guess already sits at 127% (new) vs 294% (old) on P1, and 323% vs 847% on P3.

  **Caveat:** the old formulation's E₀ on P2 belongs to an invalid plan, so reaching it there doesn't mean the problem was solved. Read the gap together with `plan_quality`.
- **GPU runner, start vs end:** every run also records `final_energy_qubo` (the lowest energy reached), `energy_change` and `energy_change_percent` = 100·(E_final − E_initial)/|E_initial|.
- **New `experiments/summarize_gpu_matrix.py`:** collects all runs into `summary.csv`, one row per run. `run_gpu_matrix.sh` calls it at the end. Each row has:
  - initial and final energy, and the % change;
  - P(optimal plan), raw and after repair;
  - shots needed to see the optimal plan with 99% confidence, = ⌈ln 0.01 / ln(1 − p)⌉;
  - expected cost ratio and P(valid).
- **GPU runner, optimizer:** `--optimizer nft` is the new default, and `cobyla` is still available. `run_gpu_matrix.sh` uses NFT (`OPTIMIZER=nft`) and writes to `experiments/results/formulation_x_init_<optimizer>`. The summary has an `optimizer` column.
  - **Dependency:** `requirements-gpu.txt` adds `qiskit-algorithms==0.3.1`, because qiskit 1.x has no `qiskit.algorithms`.
  - **Why NFT fits:** every relaxed gate is a plain `Rz(theta)`, which is exactly the form NFT's sinusoid step assumes. It also did better than COBYLA in the earlier NFT runs.
  - **Not yet run:** the NFT path can't run in the container (Python 3.8, too old for qiskit 1.3). The pilot on the GPU machine is its first test.
- **Which numbers compare what:**
  - **Across formulations:** P(optimal), shots-to-solution and the cost ratio only.
  - **Within one formulation:** energies and % change. SPIQ and random runs of the same workload share the circuit and QUBO, so their energies compare directly.
- **SPIQ `--problem-json`:** it now uses the configured formulation (`QUBO_FORMULATION`), the same as `--input_idx` already did, and as the bundle already recorded.
- **New `Postprocessing.plan_quality(probabilities, card, pred, pred_sel)`:** decodes only the v[t, j] bits, which come first in both formulations. It returns:
  - `p_valid`;
  - `p_optimal_raw` and `p_optimal_fallback`;
  - `expected_cost_ratio_fallback`.
- **Indentation fix in `spiq_initialization.py`:** the file didn't parse at all; the statevector check block was mis-indented. This came in with `79daf329` (scale-up), so it is also on `spiq-joo`. The container's copy of the repo had a correct version, which is why runs there worked.
- **New `logs/run_gpu_matrix.sh`:** runs formulation (new, old) × P1–P3 × depth (p = 2, 3) × start (SPIQ, random seeds 1–5). Every cell uses the same relaxed per-gate circuit and COBYLA budget, and only the start differs.

**Why**
- **Wrong QUBO:** a new-formulation bundle would have been evaluated against the old QUBO. That is a different qubit count (P3: 8 vs 20), so the run fails.
- **Energies can't compare formulations:** QUBO energies are on different scales in the two formulations, so the comparison needs a measure of the decoded plans.

**Checks**
- `test_plan_quality.py`, in the container: on P1–P3, both formulations:
  - Uniform distribution: `p_valid` = (R!/2) / 2^(R(R−2)).
  - Brute-force QUBO ground state: valid and optimal for the new formulation.
  - The old formulation's P2 ground state decodes as invalid, the known "cheating" from its low penalty.
- The GPU runner was not run: it needs qiskit 1.x and Aer, which the container lacks. The first run on the GPU machine should be a pilot.

---

## 2026-11-19: Vectorised QUBO energy in the optimizer loop

**Files:** `base/IBMQExperiments.py`, `base/test_vectorised_energy.py` (new).

**What changed**
- New `_qubo_energies`: computes E(x) = constant + c·x + xᵀQx for every sampled bitstring at once with numpy. It builds the 0/1 matrix of bitstrings in QUBO variable order, reversed from qiskit order as before.
- `_counts_to_samples` and `_evaluate_expected_qubo_energy` now use it instead of calling `qubo.objective.evaluate` once per bitstring.
- `_counts_to_samples` returns the same sample dicts as before (`x`, `fval`, `probability`, `count`), so nothing downstream changes.

**Why:** the per-bitstring Python loop was the largest per-evaluation cost once the samples spread out. On P5 with about 10,000 distinct bitstrings it took 6.2 s, against 0.056 s vectorised. It also has to be fast for larger budgets, 3-layer runs and global optimizers.

**Checks**
- `test_vectorised_energy.py`, in the container: for P1–P5 and both formulations, every `fval` and the mean energy match `qubo.objective.evaluate` to 1e-9. It also checks that each `x` decodes as before, including a bitstring with a register space. Speedup on 2000 bitstrings: 30–100×.
- End-to-end NFT run on P1, 20 evaluations: the SPIQ self-check matches (relative error 0.000), and the run reaches the exact ground energy 1.176.

---

## 2026-11-18: `run_nft.sh` takes the optimizer and the budget

**Files:** `logs/run_nft.sh`.

**What changed:** two optional arguments, the optimizer (`1` = COBYLA, `3` = NFT; default 3) and the number of evaluations (default 1000). The result, readout and pickle paths follow the budget. Called with three arguments, it does exactly what it did before.

**Why:** to rerun P4/P5 from the same SPIQ start with 10000 evaluations, under both optimizers (Week117–120).

**Checks:** Week117 and Week119 ran end to end, including postprocessing, and wrote to the `iterations_10000/.../COBYLA` and `.../NFT` paths.

---

## 2026-11-12: Gate inventory of the QAOA circuits, and hardware compile

**Files:** `base/circuit_gate_report.py` (new), `docs/hamiltonians/circuit_gates.json` (new), `docs/circuitanalysis.md` (new).

**What changed**
- `circuit_gate_report.py`: for P1–P5, both formulations and 1–3 layers, counts every gate type in three versions of the circuit:
  - the plain QAOA circuit;
  - the SPIQ circuit that the runs execute;
  - at 2 layers, the circuit compiled for FakeBrooklyn (65-qubit heavy-hex), with SWAP overhead and estimated success probability.
  It doesn't simulate anything.
- `circuitanalysis.md`: the gate tables, the exact counting rules, the pattern by workload, the hardware results, and suggestions for what to analyze next.

**Why:** the user asked which gates the circuits contain, how many of each per workload and formulation, what pattern they follow, and whether the new circuit is better.

**Checks:**
- The rebuilt SPIQ circuits have the same gate counts as the saved `spiq_pcirc_*.qpy` from Weeks 105–111.
- All 12 counting rules in §3 hold for all 30 rows.

---

## 2026-11-11: Circuit depth and Pauli-term structure, old vs new

**Files:** `base/circuit_depth_report.py` (new), `docs/hamiltonians/circuit_depth.json` (new), `docs/problem-formulation.md`.

**What changed**
- `circuit_depth_report.py` (new): builds the QAOA circuit for P1–P5 and both formulations at 1–3 layers, decomposed into CNOT, RZ, RX and H, and records the depth, the CNOT count, the CNOT depth and the most couplings on a single qubit. It doesn't simulate anything.
- `problem-formulation.md` §9.6 (new): depth per workload, how depth relates to the Pauli terms, how the terms are spread, the rule ZZ ≈ n²/(2J), and how the term count scales.

**Why:** the user asked how circuit depth and the number and spread of Pauli terms differ between the formulations, and how they scale.

**Checks:** CNOTs = 2 × ZZ terms × layers holds for all 30 circuits, and the ZZ-count rule reproduces all 10 Hamiltonians.

---

## 2026-10-28: General form of both Hamiltonians, and the experiment log moved to the results index

**Files:** `base/test_hamiltonian_form.py` (new), `docs/problem-formulation.md`, `docs/RESULTS_INDEX.md`.

**What changed**
- `problem-formulation.md` §9.0 (new): the general formulas for the old and new Hamiltonians: the QUBO weights, the full Pauli (Z/ZZ) form of both, and the counting rule for the ZZ terms.
- `test_hamiltonian_form.py` (new): builds every coefficient from those formulas (including the closed-form Z coefficients of both formulations) and compares it with `qubo.to_ising()` for P1–P5 and both formulations.
- The experiment log (old §9) moved to `RESULTS_INDEX.md`, under "Findings: formulation experiments". Verification is now §9.

**Why:** the user asked for the general form of the Hamiltonians, and for the experiment log to live in one place.

**Checks:** `test_hamiltonian_form.py` passes in the container for all 10 cases, with a maximum error of 3e-13.

---

## 2026-10-27: Hamiltonian verification, plain-language intuition, and NFT optimizer runs (Week112–116)

**Files:** `base/IBMQExperiments.py`, `base/hamiltonian_report.py` (new), `graphs/nft.rmd` (new), `logs/run_nft.sh` (new), `docs/hamiltonians/` (new), `graphs/formulation.rmd`, `docs/problem-formulation.md`.

**What changed**
- `IBMQExperiments.py`: `--optimizer 3` = NFT (`NFT(maxfev=iterations)`), so it gets the same 1000-evaluation budget as COBYLA. Results go under `.../reps_2/NFT/`.
- `hamiltonian_report.py` (new): for P1–P5 and both formulations, it writes the full Ising Hamiltonian and counts the terms, the coefficient range and the offset. Up to 24 qubits it also runs the exact eigensolver plus a brute force over all 2^n bitstrings. It checks whether the lowest energy is a real plan and how many bitstrings sit below the best plan, and computes the best-vs-second-best gap. Output goes to `docs/hamiltonians/`.
- `problem-formulation.md`: a new "The intuition, in plain terms" subsection at the start of §5, with database analogies, and a new "Verification" section (now §9) covering the Hamiltonians, the eigensolver, degradation checks, and pros and cons.
- `graphs/nft.rmd` (new): NFT vs COBYLA on one plot per workload (energy over iterations plus a normalized best-so-far panel) and optimal-ratio tables, first vs final iteration, for raw and fallback decoding. Its optimal ratios match `formulation.rmd` (P4 fallback 0.252).
- `formulation.rmd`: run paths now include the optimizer (an `optimizer` column; COBYLA for all earlier runs). New section 10 compares NFT and COBYLA from the same single-start SPIQ points.

**Why:** the user asked for the Hamiltonians and eigensolver results to be compared across formulations and documented, for the intuition behind the changes, and for P1–P5 to be run with NFT instead of COBYLA.

**Checks**
- The eigensolver and the brute force agree to within 1e-13 in every case.
- The best-plan energies match the exact ground energies for the new formulation.
- The NFT runs reuse the Week105–109 SPIQ JSONs, so only the optimizer differs.
- `formulation.rmd` knits without errors through section 10. Sections 1–9 still find all their runs now that the paths include the optimizer.
- The `hamiltonian_report.py` rerun in the container matches the numbers in §9 "Verification" of `problem-formulation.md`.

**Results:** NFT vs COBYLA final energies: P1 and P3 at the ground state with both. P2 4.860 vs 5.100. P4 7.390 vs 7.380. P5 17.504 vs 17.482. The share at the best plan is unchanged on every problem. Details are in `RESULTS_INDEX.md`, "Findings".

---

## 2026-10-21: Old vs new formulation on P4/P5, comparing SPIQ starting points only (Week110–111)

**Files:** `base/config.py`, `base/spiq_initialization.py`, `base/spiq_sample.py` (new), `logs/run_spiq_only.sh` (new), `graphs/formulation.rmd`, docs.

**What changed**
- `config.py`: the `QUBO_FORMULATION` environment variable overrides `qubo-formulation` for one run, so q2o can run without editing the file.
- `spiq_initialization.py`: above `MAX_EXACT_QUBITS = 25` it skips the exact ground-state solve and the statevector self-check. Both need a 2^n vector (16 GB at 30 qubits). The JSON then stores `exact_ground_state: null`.
- `spiq_sample.py` (new): samples a saved SPIQ starting point with stim and decodes it with `Postprocessing.readout`. It writes `<json>_readout.csv` and prints the share of valid plans, the share at the best plan and the cost distribution.
- `formulation.rmd` section 9: q2o vs qaoa starting points for P4/P5 (boxplots, summary table, bar chart, uniform-random baseline). Runs whose files haven't been pulled yet are left out.

**Why:** the user wanted an old-vs-new comparison on P4/P5. QAOA can't be simulated at 30/52 qubits, but the Clifford starting point can be sampled at any size.

**Checks**
- `spiq_sample.py` asserts that the rebuilt stim circuit gives the GA's energy exactly, and that the mean sampled QUBO energy is within 5 standard errors of the SPIQ expectation, which checks the bit order. On Week108/109 it reproduced the QAOA first-iteration readouts (P4: 330 at 50%).
- Both q2o runs finished. `formulation.rmd` knits without errors (118 figures).
- Results: valid plans P4 0.247 (new) vs 0.003 (old), P5 0.065 vs 0.000 (`docs/RESULTS_INDEX.md`, "Findings").

---

## 2026-10-20: 5- and 6-table problems (P4, P5) with single-start SPIQ (Week108–109)

**Files:** `base/ExperimentalAnalysis/IBMQ/QPUPerformance/Problems/JSON/3_predicates/`, `4_predicates/` (new), `base/IBMQExperiments.py`, `base/test_qubo_formulation.py`, `graphs/formulation.rmd`, docs.

**What changed**
- New problems P4 (`--input_idx 3`, 5 tables, 5 join conditions, 15 qubits) and P5 (`--input_idx 4`, 6 tables, 7 join conditions, 24 qubits).
- `check_qubit_from_qubo_and_exit` cap raised from 23 to 25 qubits. Otherwise P5 (24) exits before running.
- `test_qubo_formulation.py` covers P1–P5. A vectorised brute force over all 2^n bitstrings checks that the ground state is a valid plan with the true optimal cost.
- `formulation.rmd` section 8: the P4/P5 input table, boxplots, energy curves, and a P1–P5 single-start summary with a normalized plot.
- `plot_energy_curves` normalization: when a run starts at the ground state (start − ground ≈ 0), it now plots the raw gap instead of dividing by zero.

**Why:** the user asked for one 5-table and one 6-table join, with the new formulation and single-start SPIQ. Week104/105, the weeks the user named, already held results, so these runs use Week108/109.

**Checks**
- `test_qubo_formulation.py` passes in the container. Ground states are valid and optimal: P4 cost 165, energy 4.908; P5 cost 1605, energy 8.340.
- Both runs finished without errors and wrote `pcirc.qpy`.
- `formulation.rmd` knits without errors (109 figures).
- Results: optimal ratio P4 0.000 raw / 0.252 fallback, P5 0.000 (`docs/RESULTS_INDEX.md`, "Findings").

---

## 2026-10-13: Single-start SPIQ with the new formulation (Week105–107) and its plots

**Files:** `graphs/formulation.rmd`, docs. No pipeline code changes.

**What changed**
- `formulation.rmd` has a new section 6 for single-start SPIQ (boxplots, energy over iterations, all three workloads on one normalized plot). The comparisons are now section 7.
- Section 7.2 now compares random, single-start and multi-start SPIQ under the new formulation: ratio table and bars, an energy table, and raw energy curves.
- The overview table (7.3) includes the single-start runs.

**Why:** the user asked for the single-start SPIQ baseline with the new formulation, with the same plots as before.

**Checks**
- All three runs loaded SPIQ (`[diag]` rel_err ≤ 1e-15) and wrote `pcirc.qpy`.
- `formulation.rmd` knits without errors (98 figures).
- Results: optimal ratio P1 1.000, P2 0.000, P3 1.000 (`docs/RESULTS_INDEX.md`, "Findings").

---

## 2026-10-12: Multi-start SPIQ with the new formulation (Week102–104) and its plots

**Files:** `graphs/formulation.rmd` (sections 4–6), docs. No code changes to the pipeline.

**What changed**
- `formulation.rmd` gained:
  - section 4: Week102–104 boxplots, the winning run's energy and every start's energy log;
  - section 5: Week93–95 boxplots;
  - section 6: multi-SPIQ old vs new, new-formulation random vs multi-SPIQ, and one overview table of every run.
- The energy tables have a new `gap_to_ground` column. `share_to_bottom` is NA when a run starts at the ground state, because it is 0/0 there; Week102 and Week104 start at the ground state.

**Why:** the user asked for the like-for-like comparison of Week93–95 under the new formulation.

**Setup found along the way (not changed in the repo):** the SPIQ step must write QPY that the QAOA environment (qiskit-terra 0.19.2) can read.
- `requirements-spiq.txt` pins qiskit ≥ 0.44. Installed that way, the QPY files are unreadable, and `IBMQExperiments.py` silently falls back to random-start QAOA.
- The working setup is the QAOA environment plus only `stim==1.16.0` and `pygad==3.3.1`, installed with `pip --target /home/repro/spiq-site`.
- The container driver used for these runs (`logs/run_diverse.sh` inside the container, not in the repo) stops if `pcirc.qpy` is missing, so a silent fallback cannot go unnoticed.

**Checks**
- All three runs loaded SPIQ ([diag] rel_err ≤ 1.3e-15) and wrote `pcirc.qpy`.
- `formulation.rmd` knits without errors (82 figures).
- The results are in `docs/RESULTS_INDEX.md`, "Findings": optimal ratio P1 1.000, P2 0.503, P3 1.000.

---

## 2026-10-12: Formulation comparison plots (`graphs/formulation.rmd`)

**Files:** `graphs/formulation.rmd` (new)

**What changed:** a new R Markdown file that plots the random-initialization runs for both formulations: new = Week96–98, old = Week99–101. It has:
- energy-vs-cost boxplots (final and first iteration, raw and fallback) and energy over iterations for every run;
- the three new-formulation workloads together on one normalized plot;
- optimal-ratio and start/final-energy tables (`kable`) with bar charts;
- old-vs-new energy-over-iteration plots per workload, both normalized and raw.

The boxplot and energy helpers come from `qcdkm.rmd` and `visualization.rmd`. The boxplot's size legend now lets ggplot choose its breaks, because one break per distinct probability covered the P2/P3 plots. Paths are relative to the repo root, not hard-coded.

**Why:** visual record of the formulation change. Energies of the two formulations are on different scales, so the comparisons use a normalized energy (1 = start, 0 = lowest possible).

**Checks:** the file knits with `rmarkdown::render` without errors (39 figures). Its tables match `docs/RESULTS_INDEX.md`, "Findings".

---

## 2026-10-12: New "qaoa" QUBO formulation; checker applies repeated join conditions

**Files:** `base/Scripts/QUBOGenerator.py`, `base/Scripts/Postprocessing.py`, `base/config.py`,
`base/IBMQExperiments.py`, `base/spiq_initialization.py`, `base/postprocess_results.py`,
`base/test_qubo_formulation.py` (new), `docs/problem-formulation.md`

**What changed**
- New builder `generate_qaoa_qubo_left_deep`:
  - no join-condition bits; a condition applying is written as the product of its two table bits;
  - the cost is log size per join step, not squared;
  - penalty weight = 1.1 × the largest log table size.
- The qubits drop to 3 / 8 / 8 (from 5 / 12 / 20).
- `config.py` has a new `"qubo-formulation"` setting (`"qaoa"` by default, or `"q2o"`), read by all three scripts through `QUBOGenerator.FORMULATIONS`.
- SPIQ file names end in `_<formulation>` and the JSON records the formulation. `IBMQExperiments.py` refuses a SPIQ file made for the other formulation.
- `get_selectivity_for_new_relation` now multiplies every condition between the new table and the joined ones. Before, it used `pred.index`, so a pair listed twice used only its first selectivity.

**Why:** with the old penalty weight (λ = number of join steps), P1's and P2's lowest-energy bitstrings were fake plans. P2's decodes to the cost-465 plan seen in 99.99% of Week94 samples. The full explanation is in `docs/problem-formulation.md`. The checker fix brings P3's cost in line with the energy: the best plan scores 29.4 (written as 29), not 39. Old Week95 CSVs still use 39.

**Checks**
- An exact evaluation of every bitstring (numpy, no QAOA) gives a real, best-cost plan as the lowest energy for P1–P3.
- The checker gives 15 / 315 / 29.4.
- `test_qubo_formulation.py` passes in the container. It first failed because `objective.evaluate` rejects tuples, so the test now passes `list(x)`.
- The first runs with the new formulation are random-start Week96–98 (`docs/RESULTS_INDEX.md`, `docs/RESULTS_INDEX.md`, "Findings").

---

## 2026-09-30: Optimal-ratio tables for the seeded multi-start runs

**Files:** `graphs/seeded-multi-spiq.rmd`

**What changed:** for each of P1–P3 (Week93–95), there are `qcdkm.rmd`-style
`cost_energy_boxplot_prob` chunks for the final readout and for the
first-iteration readout. Each is run twice, with raw decoding
(`used_fallback = FALSE`) and with fallback decoding (`TRUE`). The file ends
with a `knitr::kable` summary of the optimal ratio for every problem, stage and
decoding. `target` is each problem's true optimal cost, brute-forced over all
left-deep orders with `Postprocessing.get_costs_for_leftdeep_tree`:
P1 = 15, P2 = 315, P3 = 39.

**Why:** join-order quality (share of samples at the optimal plan) is the
paper's headline metric, alongside energy. The `qcdkm.rmd` targets were
hard-coded and don't match the current problems; for example, it uses 39 for
problem 2, whose optimum is 315.

**Result (share of samples at the optimal cost; raw = fallback in every case):**

| Problem | First iteration (SPIQ start) | Final |
|---|---|---|
| P1 | 0.502 | 0.507 (the rest is cost 30) |
| P2 | 0.000 | 0.0001 (99.99% at cost 465, the second-best plan) |
| P3 | 0.121 | 0.126 |

**Checks:** the whole file knits with `rmarkdown::render` without errors.

---

## 2026-09-29: Multi-start picks starting points from different regions of the landscape

**Files:** `clapton/clapton.py`, `base/spiq_initialization.py`, `base/test_select_diverse.py`, README

**What changed**
- **Independent GA searches.** `genetic_algorithm` now takes `seed`, and each
  parallel GA `m` gets `random_seed = seed + m`. Previously every GA used
  `random_seed=0`. The main GA keeps seed 0, so its search is identical to before.
- **Candidate pool from every search.** `claptonize` returns `pool_xs` / `pool_src`:
  each GA's last-round elite plus its per-generation best solutions. These
  replace the old `xs, losses` (elite only), and the other GAs' histories are
  no longer thrown away.
- **Diversity-aware selection** (`_select_diverse`), replacing `_top_k_unique`:
  1. Merge k-vectors that prepare the same quantum state (stim
     `canonical_stabilizers()`), keeping the lowest-energy one.
  2. Keep states within `--energy_window` of the best
     (`E ≤ E_best + w·|E_best|`, default 0.25).
  3. Pick greedily to maximise the minimum Hamming distance in `k` to the points
     already chosen.
  Candidate 0 is always the global best.
- **New flags:** `--seed` (default 0) and `--energy_window` (default 0.25).
  `--n_starts` now really controls the number of independent searches.
- **New JSON fields:** `pool_size`, `pool_distinct_states`, `pool_in_energy_window`,
  `candidate_min_hamming`, `candidate_source_ga`, `seed`, `n_starts`, `energy_window`.

**Why**
- On P3, the 3 multi-start runs (Week92) all began at the same Ising energy
  (-11.93) and ended at 12.8–13.5 (QUBO). An earlier single-start run (Week60) on
  the *same* QUBO and circuit started from a different Clifford point at 9.87 and
  finished at 9.79. Starting quality dominated, because COBYLA only improved
  things by 0.3–1.0 from any start.
- Root cause: every GA used `random_seed=0` and none got an initial population
  in round 1, so the `n_starts` "independent" searches were the same search run
  several times. That is why P1's elite collapsed to one point at
  `n_gens=2000`, and why P3's candidates were near-copies of one optimum.
- Many candidates that tie on energy prepare the same state, so starts spent on
  them are wasted. Energy alone can't tell them apart; a canonical state ID can.
- Hamming distance in `k` is distance in the space COBYLA searches, so max–min
  selection spreads the starts across different local neighbourhoods.
- The energy window makes the quality/diversity trade-off explicit: a slightly
  worse Clifford point in another basin can win after optimisation.

**Checks:** see "Verification" below.

---

## 2026-09-24: Postprocessing re-simulates SPIQ runs on their own circuit

**Files:** `base/IBMQExperiments.py`, `base/postprocess_results.py`

**What changed:** SPIQ runs save `pcirc.qpy` into the trial directory.
`postprocess_results.py` loads it (or `--pcirc_qpy`) and binds all the per-gate
angles into it. If the parameter count doesn't match the circuit, it stops with
an error.

**Why:** postprocessing used to bind SPIQ's per-gate angles into the stock
`QAOAAnsatz`, using only the first `2·reps` of them. So `readout_summary_eval<k>.csv`
did not show the SPIQ state at all.

---

## 2026-09-23 / 24: Multi-start SPIQ → QAOA

**Files:** `clapton/clapton.py`, `base/spiq_initialization.py`, `base/IBMQExperiments.py`,
`scripts/run_ibmq.sh`, README

**What changed**
- SPIQ exports up to `--n_candidates` Clifford points (`relaxed_initial_points`,
  `candidate_energies`, `candidate_ks`).
- QAOA optimises from `--spiq_starts` of them, each with the full
  `--iterations`, and keeps the lowest-energy run.
- Per-start logs are written to `energy_per_iteration_…_start{j}.csv`, and the
  winning run is copied to the standard file name, so downstream code is
  unchanged.
- Both flags default to 1, which reproduces the old single-start behaviour.

**Why:** the SPIQ paper initialises from a *set* of good Clifford points rather
than only the best one. A single start is exposed to one bad basin.

**Known limitation found afterwards (fixed on 2026-09-29):** at `n_gens=2000` the
candidate set collapsed to one point on P1. Week90 ran 1 start even with
`--n_candidates 5`.

---

## Verification

### 2026-09-29 diversity changes

- `base/test_select_diverse.py` passes (run in the container). It checks: states
  are merged, the energy window is applied, max–min ordering, and that the best
  point comes first.
- All P1 runs below used `--reps 2`, output to `/tmp` in the container:

| Check | Command flags | Before | After |
|---|---|---|---|
| No regression | `--n_gens 2000 --n_starts 1 --n_proc 8 --n_candidates 1 --seed 0` | best Ising -2.503626 | **-2.503626** (identical) |
| Independent GAs | `--n_gens 200 --n_starts 4 --n_candidates 5` | 4 identical GAs | GA 2 found **-2.548935**, better than GA 0's -2.503626; picks came from GAs 2, 0, 1, 1, 2 |
| Collapse fixed | `--n_gens 2000 --n_starts 4 --n_candidates 5` | 1 candidate (80 elite, 1 distinct) | **5 candidates**. Pool: 544 k-vectors, **32 distinct states**, 27 in the window. Minimum Hamming distance between picks: 31, 30, 28, 28 of 40 gates. Source GAs: 2, 1, 2, 0, 3 |

**Behaviour change to be aware of:** with the default `--n_starts 4`, the SPIQ
best point is now the best of 4 *independent* searches. So even single-start
results can differ from, and be better than, earlier runs; P1 improved from
-2.5036 to -2.5489. To reproduce an old single-start result exactly, use
`--n_starts 1 --seed 0`.

**Existing bug found, not fixed:** `--n_starts 1` with the default
`--n_proc 32` crashes in `clapton` `eval_xs_terms_mp` / `n_to_dits`
("n cannot be represented in this basis"), because there are more processes
than work to split. Pass `--n_proc 8` or lower for single-GA runs.

### 2026-09-29/30 runs: diverse multi-start on all three problems (Week93–95)

Settings: `--n_starts 8 --seed 0 --n_gens 2000 --energy_window 0.25
--n_candidates 10`, then `--spiq_starts 3` with COBYLA at **1000 iterations**,
reps 2. The run logs are in `logs/`.

| Problem | Distinct states in pool | Spread of picks (min Hamming) | SPIQ best Ising (before → now) | QAOA best QUBO (before → now) | Exact |
|---|---|---|---|---|---|
| P1 | 123 | 37 … 19 of 40 gates | -2.504 → **-2.935** | 1.544 (Week90) → **1.125** | 1.031 |
| P2 | 1578 | 95 … 25 of 116 | -12.155 → **-14.918** | 8.254 (Week91) → **5.550** | 4.766 |
| P3 | 3143 | 209 … of 268 | -11.935 → **-13.372** | 12.825 (Week92) → **12.373** | 2.725 |

**Findings**
- The gain comes from the independent GA seeds: the best Clifford point
  improved on every problem, and every QAOA winner was start0, i.e. that best
  point. P1 and P2 now end much closer to the exact ground state.
- The spread-out starts (start1, start2) were valid and far apart, but none
  beat start0 on this landscape. On P3, start2 came close (12.52 vs 12.37).
- P3 is still above the earlier Week60 single-start run (9.79). That run began
  from a Clifford point at QUBO 9.87, and no search found anything that good
  here (best 12.41 at the start).
- P2 and P3 used the full 1000 evaluations, so they may not have converged.
  P1 converged in fewer than 800.
