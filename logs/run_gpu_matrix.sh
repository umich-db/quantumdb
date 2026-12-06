#!/usr/bin/env bash
# Old vs new formulation x SPIQ vs random start, P1-P3, on the GPU pipeline (experiments/SPIQ_GPU_QAOA_GUIDE.md).
# Every run optimises the relaxed per-gate circuit (one angle per gate) from the SPIQ bundle, with exact
# statevector energies; SPIQ and random runs of one cell share the same circuit and differ only in the start.
#
# Run on the GPU machine from the repo root, after setting up .venv-spiq and .venv-gpu (guide section 3):
#   bash logs/run_gpu_matrix.sh
# Everything is overridable, e.g.  REPS="3" PROBLEMS="2" MAXITER=200 bash logs/run_gpu_matrix.sh
set -euo pipefail
REPO="$(git rev-parse --show-toplevel)"
cd "$REPO"
CPU_PY="${SPIQ_PYTHON:-$REPO/.venv-spiq/bin/python}"
GPU_PY="${GPU_PYTHON:-$REPO/.venv-gpu/bin/python}"
FORMULATIONS="${FORMULATIONS:-qaoa q2o}"   # qaoa = new, q2o = old
PROBLEMS="${PROBLEMS:-0 1 2}"              # input_idx: 0=P1, 1=P2, 2=P3
REPS="${REPS:-2 3}"
RANDOM_SEEDS="${RANDOM_SEEDS:-1 2 3 4 5}"
OPTIMIZER="${OPTIMIZER:-nft}"              # nft (default for all runs) or cobyla
MAXITER="${MAXITER:-4000}"                 # objective calls per run, same for every cell
N_GENS="${N_GENS:-2000}"
N_PROC="${N_PROC:-8}"
DEVICE="${DEVICE:-GPU}"
OUT="${OUT:-$REPO/experiments/results/formulation_x_init_$OPTIMIZER}"

for f in $FORMULATIONS; do
  for p in $REPS; do
    for idx in $PROBLEMS; do
      d="$OUT/$f/reps$p/input$idx"
      mkdir -p "$d/spiq"
      echo "=== $f reps=$p input$idx: SPIQ (CPU)"
      QUBO_FORMULATION="$f" PYTHONPATH="$REPO/base:$REPO" "$CPU_PY" base/spiq_initialization.py \
        --input_idx "$idx" --reps "$p" --n_gens "$N_GENS" --n_starts 1 --n_proc "$N_PROC" --seed 0 \
        --out_dir "$d/spiq" > "$d/spiq/log.txt" 2>&1
      json=$(ls "$d"/spiq/spiq_initial_point_*.json)
      run() {
        CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-0}" "$GPU_PY" experiments/gpu_qaoa_refinement.py \
          --spiq-json "$json" --device "$DEVICE" --optimizer "$OPTIMIZER" --maxiter "$MAXITER" --progress-every 500 "$@"
      }
      echo "=== $f reps=$p input$idx: QAOA from SPIQ ($DEVICE)"
      run --initialization spiq --output "$d/spiq.json" > "$d/spiq.log" 2>&1
      for s in $RANDOM_SEEDS; do
        echo "=== $f reps=$p input$idx: QAOA from random seed $s ($DEVICE)"
        run --initialization random --seed "$s" --output "$d/random_seed$s.json" > "$d/random_seed$s.log" 2>&1
      done
    done
  done
done
"$GPU_PY" experiments/summarize_gpu_matrix.py "$OUT"   # one row per run -> $OUT/summary.csv
