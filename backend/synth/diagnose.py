"""Look inside a cached AI run: which terms were read wrongly, and which false findings that caused. No model needed.

    python -m synth.diagnose ollama --type volume_discount     # missing and spurious terms of one clause type
    python -m synth.diagnose ollama --fp                       # every false finding, with the terms that caused it
    python -m synth.diagnose ollama-pure --type fee_rule --limit 5

Reads synth/out (the test data) and synth/results/cache (what the model returned in your last evaluate run).
"""
from __future__ import annotations

import argparse
import json
import re
from decimal import Decimal
from pathlib import Path

from app.audit.engine import audit
from app.schemas import ContractTerms, Invoice
from synth.evaluate import CLAUSES, clause_keys

SHOW = {"flat_price": "₹|Rs|INR", "tiered": "tier|slab|units", "volume_discount": "discount|off|rebate|reduc|%",
        "fee_rule": "fee|charge|cost|free|inclusive", "gst": "GST|tax", "sla": "uptime|availability|credit"}


def find_cache(cache_dir: Path, backend: str) -> Path:
    files = [f for f in cache_dir.glob(f"{backend}-*.jsonl") if backend.endswith("-pure") or not f.name.startswith(f"{backend}-pure-")]
    if not files:
        have = sorted(f.name for f in cache_dir.glob("*.jsonl")) if cache_dir.exists() else []
        raise SystemExit(
            f"No cached results for '{backend}' in {cache_dir.resolve()}.\n"
            + (f"The cache holds: {', '.join(have)}\n" if have else "The cache folder is empty or missing (it is not part of the zip).\n")
            + f"Create it by running:  python -m synth.evaluate --backends {backend} --limit 30\n"
              "(needs synth\\out: python -m synth.generate --n 300 --out synth/out --seed 42)")
    return max(files, key=lambda f: f.stat().st_mtime)


def fmt(keys) -> str:
    return "; ".join(str(tuple(str(x) if isinstance(x, Decimal) else x for x in k)) for k in keys) or "-"


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("backend")
    ap.add_argument("--type", choices=CLAUSES)
    ap.add_argument("--fp", action="store_true", help="show false findings")
    ap.add_argument("--limit", type=int, default=12)
    ap.add_argument("--data", type=Path, default=Path("synth/out"))
    ap.add_argument("--cache-dir", type=Path, default=Path("synth/results/cache"))
    ap.add_argument("--file", type=Path, help="a specific cache file")
    a = ap.parse_args(argv)
    if not a.type and not a.fp:
        ap.error("choose --type CLAUSE_TYPE and/or --fp")

    cache = {}
    for line in (a.file or find_cache(a.cache_dir, a.backend)).read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            cache[r["id"]] = r  # later lines win
    cases = {c["id"]: c for c in map(json.loads, (a.data / "labels.jsonl").read_text(encoding="utf-8").splitlines()) if c}

    shown = 0
    for cid, r in sorted(cache.items()):
        case = cases[cid]
        truth_c, got_c = ContractTerms.model_validate(case["truth_contract"]), ContractTerms.model_validate(r["contract"])
        lines = []
        if a.type:
            tk, gk = clause_keys(truth_c)[a.type], clause_keys(got_c)[a.type]
            missing, spurious = tk - gk, gk - tk
            if missing or spurious:
                text = (a.data / case["contract_file"]).read_text(encoding="utf-8")
                lines.append(f"  {a.type}  MISSING: {fmt(missing)}\n  {a.type}  SPURIOUS: {fmt(spurious)}")
                lines += [f"    | {ln.strip()}" for ln in text.splitlines() if re.search(SHOW[a.type], ln, re.I)][:8]
        if a.fp:
            truth = {(e["type"], e["line_id"]) for e in case["errors"]}
            res = audit(got_c, Invoice.model_validate(r["invoice"]))
            for f in res.findings:
                if (f.type.value, f.line_id) not in truth:
                    lines.append(f"  FALSE FINDING {f.type.value} line {f.line_id} ₹{f.overcharge}: {f.explanation}")
                    if "discount" in f.type.value:
                        lines.append(f"    extracted discounts: {fmt(clause_keys(got_c)['volume_discount'])}")
                        lines.append(f"    true discounts:      {fmt(clause_keys(truth_c)['volume_discount'])}")
        if lines:
            print(f"case {cid}" + (f"  (model error: {r['error']})" if r.get("error") else ""))
            print("\n".join(lines))
            shown += 1
            if shown >= a.limit:
                print(f"... stopped after {a.limit} cases (use --limit)")
                break
    if not shown:
        print("Nothing to report for that selection.")


if __name__ == "__main__":
    main()
