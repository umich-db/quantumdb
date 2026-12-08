#!/usr/bin/env bash
# Old vs new formulation x SPIQ vs random start x optimizer, P1-P3, on the GPU pipeline
# (experiments/SPIQ_GPU_QAOA_GUIDE.md). Every run optimises the relaxed per-gate circuit (one angle per
# gate) from the SPIQ bundle, with exact statevector energies. SPIQ runs once per (formulation, depth,
# problem); every optimizer and start of that cell uses the same bundle, so runs differ only in the start
# and the optimizer.
#
# Run on the GPU machine from the repo root, after setting up .venv-spiq and .venv-gpu (guide section 3):
#   bash logs/run_gpu_matrix.sh
# Everything is overridable, e.g.  REPS="3" PROBLEMS="2" OPTIMIZERS="nft" MAXITER=200 bash logs/run_gpu_matrix.sh
set -euo pipefail
REPO="$(git rev-parse --show-toplevel)"
cd "$REPO"
CPU_PY="${SPIQ_PYTHON:-$REPO/.venv-spiq/bin/python}"
GPU_PY="${GPU_PYTHON:-$REPO/.venv-gpu/bin/python}"
FORMULATIONS="${FORMULATIONS:-qaoa q2o}"   # qaoa = new, q2o = old
PROBLEMS="${PROBLEMS:-0 1 2}"              # input_idx: 0=P1, 1=P2, 2=P3
REPS="${REPS:-2 3}"
RANDOM_SEEDS="${RANDOM_SEEDS:-1 2 3 4 5}"
OPTIMIZERS="${OPTIMIZERS:-nft cobyla}"
MAXITER="${MAXITER:-10000}"                # objective calls per run, same for every run
N_GENS="${N_GENS:-2000}"
# 8 as in all earlier runs: clapton splits S*P fitness tasks into ceil(S*P/n_proc) chunks and asserts
# if the last process starts past the end (n_proc=12 fails on P1: 66 tasks).
N_PROC="${N_PROC:-8}"
DEVICE="${DEVICE:-GPU}"
OUT="${OUT:-$REPO/experiments/results/gpu_matrix_${MAXITER}}"

for f in $FORMULATIONS; do
  for p in $REPS; do
    for idx in $PROBLEMS; do
      cell="$f/reps$p/input$idx"
      spiq_dir="$OUT/spiq/$cell"
      mkdir -p "$spiq_dir"
      if ! ls "$spiq_dir"/spiq_initial_point_*.json >/dev/null 2>&1; then
        echo "=== $cell: SPIQ (CPU)"
        QUBO_FORMULATION="$f" PYTHONPATH="$REPO/base:$REPO" "$CPU_PY" base/spiq_initialization.py \
          --input_idx "$idx" --reps "$p" --n_gens "$N_GENS" --n_starts 1 --n_proc "$N_PROC" --seed 0 \
          --out_dir "$spiq_dir" > "$spiq_dir/log.txt" 2>&1
      else
        echo "=== $cell: SPIQ bundle exists, reusing"
      fi
      json=$(ls "$spiq_dir"/spiq_initial_point_*.json)
      for opt in $OPTIMIZERS; do
        d="$OUT/$opt/$cell"
        mkdir -p "$d"
        run() {
          CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-0}" "$GPU_PY" experiments/gpu_qaoa_refinement.py \
            --spiq-json "$json" --device "$DEVICE" --optimizer "$opt" --maxiter "$MAXITER" --progress-every 1000 "$@"
        }
        echo "=== $cell $opt: QAOA from SPIQ ($DEVICE)"
        run --initialization spiq --output "$d/spiq.json" > "$d/spiq.log" 2>&1
        for s in $RANDOM_SEEDS; do
          echo "=== $cell $opt: QAOA from random seed $s ($DEVICE)"
          run --initialization random --seed "$s" --output "$d/random_seed$s.json" > "$d/random_seed$s.log" 2>&1
        done
      done
    done
  done
done
"$GPU_PY" experiments/summarize_gpu_matrix.py "$OUT"   # one row per run, all optimizers -> $OUT/summary.csv
