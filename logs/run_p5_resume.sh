#!/usr/bin/env bash
# Continue the P5 NFT random-start runs of run_gpu_matrix.sh from their best angles, so that depth 2 gets
# 30,000 and depth 3 gets 50,000 evaluations in total (docs/depthanalysis.md: 10,000 was too few for P5).
# All runs go in parallel on one GPU: a 24-qubit evaluation is mostly CPU-side overhead.
# Run on the GPU machine from the repo root:  bash logs/run_p5_resume.sh
set -euo pipefail
REPO="$(git rev-parse --show-toplevel)"
cd "$REPO"
GPU_PY="${GPU_PYTHON:-$REPO/.venv-gpu/bin/python}"
SRC="$REPO/experiments/results/gpu_matrix_10000"
OUT="$REPO/experiments/results/gpu_matrix_resume"
declare -A EXTRA=([2]=20000 [3]=40000)

for p in 2 3; do
  d="$OUT/nft/qaoa/reps$p/input4"
  mkdir -p "$d"
  json=$(ls "$SRC"/spiq/qaoa/reps$p/input4/spiq_initial_point_*.json)
  for s in ${SEEDS:-1 2 3 4 5}; do
    CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-0}" "$GPU_PY" experiments/gpu_qaoa_refinement.py \
      --spiq-json "$json" --device GPU --optimizer nft --maxiter "${EXTRA[$p]}" --progress-every 1000 \
      --initialization random --seed "$s" --resume-from "$SRC/nft/qaoa/reps$p/input4/random_seed$s.json" \
      --output "$d/random_seed$s.json" > "$d/random_seed$s.log" 2>&1 &
  done
done
wait
echo "all P5 resumes done"
