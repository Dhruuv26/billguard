#!/usr/bin/env sh
# Smoke-test a running BillGuard:  sh scripts/smoke.sh http://localhost:8000
set -eu
BASE="${1:-http://localhost:8000}"
i=0
until curl -fsS "$BASE/api/health" >/dev/null 2>&1; do
  i=$((i+1)); [ "$i" -gt 60 ] && { echo "server did not come up"; exit 1; }
  sleep 2
done
curl -fsS "$BASE/api/health" | grep -q '"ocr":true'
curl -fsS "$BASE/" | grep -q "BillGuard"
python3 - "$BASE" <<'PY'
import json, sys, urllib.request
base = sys.argv[1]
def call(path, body=None):
    req = urllib.request.Request(base + path, data=json.dumps(body).encode() if body else None, headers={"content-type": "application/json"})
    return urllib.request.urlopen(req, timeout=60).read()
s = json.loads(call("/api/samples/overbilled-supplier"))
body = {"contract": s["contract"], "invoice": s["invoice"]}
res = json.loads(call("/api/audit", body))
assert res["total_overcharge"] == "33128.50", res["total_overcharge"]
assert call("/api/export/pdf", body).startswith(b"%PDF")
print("smoke test passed")
PY
