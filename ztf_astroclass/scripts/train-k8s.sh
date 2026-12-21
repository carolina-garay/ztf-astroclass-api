#!/usr/bin/env bash
set -euo pipefail
: "${PROJECT_ID:?}" "${IMAGE:?}" "${MODEL_BUCKET:?}" "${DATA_URI:?}" "${VERSION:?}"
[[ "$VERSION" =~ ^v[0-9]{8}_[0-9]{6}(_[0-9]{6})?$ ]]
[[ "${TREES:-500}" =~ ^[0-9]+$ ]] && [[ "${LEAF:-2}" =~ ^[0-9]+$ ]]
[[ -z "${PREVIOUS:-}" || "$PREVIOUS" =~ ^v[0-9]{8}_[0-9]{6}(_[0-9]{6})?$ ]]
[[ "$DATA_URI" == "gs://$MODEL_BUCKET/"* ]]
kubectl create namespace astroclass --dry-run=client -o yaml | kubectl apply -f -
kubectl -n astroclass create serviceaccount astroclass-trainer --dry-run=client -o yaml | kubectl apply -f -
# Emit JSON, not interpolated YAML, for arbitrary dataset URI inputs.
export PROJECT_ID IMAGE MODEL_BUCKET DATA_URI VERSION
export TREES="${TREES:-500}" LEAF="${LEAF:-2}" PREVIOUS="${PREVIOUS:-}"
JOB="train-${VERSION//_/-}"
export JOB
python3 - <<'PY' | kubectl create -f -
import os,json
e=os.environ
args=["--data",e["DATA_URI"],"--version",e["VERSION"],"--trees",e["TREES"],"--leaf",e["LEAF"]]
if e["PREVIOUS"]:args+=["--previous",e["PREVIOUS"]]
env=dict(MODEL_BUCKET=e["MODEL_BUCKET"],GCP_PROJECT_ID=e["PROJECT_ID"],HISTORY_BACKEND="firestore",FIRESTORE_DATABASE="astroclass",GIT_SHA=e.get("GITHUB_SHA","unrecorded"))
print(json.dumps({"apiVersion":"batch/v1","kind":"Job","metadata":{"name":e["JOB"],"namespace":"astroclass"},"spec":{"backoffLimit":0,"activeDeadlineSeconds":1800,"ttlSecondsAfterFinished":86400,"template":{"spec":{"restartPolicy":"Never","serviceAccountName":"astroclass-trainer","nodeSelector":{"iam.gke.io/gke-metadata-server-enabled":"true"},"containers":[{"name":"train","image":e["IMAGE"],"command":["ztf-train"],"args":args,"env":[{"name":k,"value":v} for k,v in env.items()],"resources":{"requests":{"cpu":"500m","memory":"384Mi"},"limits":{"cpu":"1","memory":"1Gi"}}}]}}}}))
PY
if ! kubectl -n astroclass wait --for=condition=complete "job/$JOB" --timeout=1800s; then
  kubectl -n astroclass logs "job/$JOB" || true
  exit 1
fi
kubectl -n astroclass logs "job/$JOB"
