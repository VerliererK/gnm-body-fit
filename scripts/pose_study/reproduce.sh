#!/usr/bin/env bash
# 從專案根目錄執行。正式測試只由 evaluate 在凍結後讀取。
set -euo pipefail
umask 077
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 PYTHONPATH=scripts
py=.venv/bin/python
output=outputs/evaluation/pose_study
training="$output/torch-env/bin/python"
workers=${WORKERS:-2}
folds=(fold-0 fold-1 fold-2 fold-3)

study() {
    local module=$1
    shift
    "$py" -u -m "pose_study.$module" "$@"
}

fit_study_split() {
    local split=$1
    study training.prepare --split "$split"
    study training.avatar_eval --split "$split"
    "$training" -u -m pose_study.recipes --split "$split"
}

action=${1:-help}
if [[ $# -gt 0 ]]; then shift; fi
case "$action" in
    prepare)
        study training.partitions --extract --folds dev 0 1 2 3 --workers "$workers"
        study data --workers "$workers"
        study training.avatar --workers "$workers"
        ;;
    train)
        if [[ ! -x $training ]]; then
            echo "請先依 docs/pose-study.md 建立獨立訓練環境。" >&2
            exit 1
        fi
        if [[ $# -eq 0 ]]; then set -- dev "${folds[@]}" full; fi
        for split in "$@"; do fit_study_split "$split"; done
        ;;
    development)
        study validation --baselines --splits dev "${folds[@]}"
        study validation --splits dev
        study validation --splits "${folds[@]}"
        "$py" -c 'from pose_study.estimator import bundle; print(bundle("dev"))'
        study audit
        study evaluate --splits dev --workers "$workers"
        ;;
    diagnostics)
        "$training" -u -m pose_study.training.registration --method learned --mode 1 --tag real-1
        "$training" -u -m pose_study.training.registration --method learned --mode 1 --transfer --labels-only --tag labels-1
        study validation --training-controls
        for name in diagnostics learning oracles stature offset mass_proxy conflict locations views projections optics sensitivity headroom; do
            study "analysis.$name"
        done
        study analysis.headroom --cv
        ;;
    pose)
        study geometry.experiment simulation --workers "$workers"
        study geometry.experiment development --workers "$workers"
        for name in angles angle_eval occlusion representability ambiguity; do
            study "geometry.$name" --workers "$workers"
        done
        ;;
    freeze)
        study freeze
        study freeze --verify
        ;;
    evaluate)
        study freeze --verify
        study evaluate --splits testB testA rgb --workers "$workers"
        study freeze --verify
        ;;
    external)
        study scan_drift --workers "$workers"
        study scan_sections --workers "$workers"
        study texel --workers "$workers"
        study audit --speed
        ;;
    *)
        echo "usage: bash scripts/pose_study/reproduce.sh {prepare|train [dev fold-N full]|development|diagnostics|pose|freeze|evaluate|external}" >&2
        exit 2
        ;;
esac
