#!/usr/bin/env bash
set -euo pipefail
: "${IMAGE:?Set the exact deployed image tag}"
SECONDS_PER_RUN="${SECONDS_PER_RUN:-30}"
mkdir -p results
RUN=$(date -u +%Y%m%dT%H%M%S)
OUT="results/load-$RUN.jsonl"
kubectl get nodes -o wide > "results/nodes-$RUN.txt"
kubectl -n astroclass get deploy,svc,pods -o wide > "results/deploy-$RUN.txt"
ORIGINAL=$(kubectl -n astroclass get deployment astroclass -o jsonpath='{.spec.replicas}')
trap 'kubectl -n astroclass scale deployment astroclass --replicas="$ORIGINAL" >/dev/null || true' EXIT
if kubectl -n astroclass get hpa -o name | grep -q .;then echo "Disable HPA for controlled replica experiments";exit 1;fi
for replicas in 1 3 5;do
  kubectl -n astroclass scale deployment astroclass --replicas="$replicas"
  kubectl -n astroclass rollout status deployment astroclass --timeout=300s
  for load in 1 2 5 10;do
    job="load-${replicas}-${load}-$(date +%s)"
    kubectl -n astroclass create job "$job" --image="$IMAGE" -- ztf-benchmark --url http://astroclass:8081/predict --replicas "$replicas" --concurrency "$load" --seconds "$SECONDS_PER_RUN"
    kubectl -n astroclass wait --for=condition=complete "job/$job" --timeout=180s
    kubectl -n astroclass logs "job/$job" | tee -a "$OUT"
    kubectl -n astroclass top pods -l app=astroclass >> "results/resources-$RUN.txt" 2>&1 || true
    kubectl -n astroclass delete job "$job"
  done
done
echo "Recorded: $OUT"
