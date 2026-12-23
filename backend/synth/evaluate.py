"""Evaluate extraction backends end to end against the synthetic ground truth.

    python -m synth.generate --n 300 --out synth/out
    python -m synth.evaluate --data synth/out --backends oracle,rules

Backends:
  oracle   audit engine on the TRUE terms (no extraction). Should score 100%: it proves the audit step is
           correct, so any loss in the other rows is extraction error.
  rules    regex extractor
  ollama / hosted   LLM backends, switched on by OLLAMA_URL or GEMINI_API_KEY / GROQ_API_KEY. Skipped if not configured.

Reported per backend:
  - clause extraction accuracy (per clause type: correct terms / true terms, plus spurious terms)
  - invoice extraction accuracy (lines, totals)
  - detection precision / recall per error type, case-level false-positive rate on clean invoices
  - total-overcharge accuracy, average latency per contract+invoice pair
Writes results.json, results.md and results.png to --out-dir.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from collections import Counter
from decimal import Decimal
from pathlib import Path

from app.audit.engine import audit
from app.config import Settings
from app.extraction import router
from app.schemas import ContractTerms, Invoice

D = Decimal
ERROR_TYPES = ["price_mismatch", "discount_missed", "discount_wrong", "unauthorized_fee", "excess_fee",
               "duplicate_line", "arithmetic_error", "tax_error", "sla_credit_missing"]
CLAUSES = ["flat_price", "tiered", "volume_discount", "fee_rule", "gst", "sla"]


def nm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def fee_key(name: str) -> str:
    return nm(re.sub(r"(?i)\b(charges?|fees?|surcharges?)\b", "", name))


def dec(x) -> Decimal | None:
    return None if x is None else D(str(x))


# ---------- clause keys: a term counts as correct only if every field matches ----------

def clause_keys(t: ContractTerms) -> dict[str, Counter]:
    k = {c: Counter() for c in CLAUSES}
    for p in t.prices:
        k["flat_price"][(nm(p.item), dec(p.unit_price))] += 1
    for x in t.tiered:
        k["tiered"][(nm(x.item), tuple((tr.from_qty, tr.to_qty, dec(tr.unit_price)) for tr in sorted(x.tiers, key=lambda z: z.from_qty)))] += 1
    for d in t.volume_discounts:
        k["volume_discount"][(nm(d.item) if d.item else None, d.min_qty, d.inclusive, dec(d.percent))] += 1
    for r in t.fee_rules:
        k["fee_rule"][(fee_key(r.name), r.allowed, dec(r.max_amount))] += 1
    if t.gst_percent is not None:
        k["gst"][dec(t.gst_percent)] += 1
    if t.sla:
        k["sla"][(dec(t.sla.min_uptime_percent), dec(t.sla.credit_percent))] += 1
    return k


def invoice_keys(inv: Invoice) -> tuple[Counter, Counter]:
    lines = Counter((nm(l.description), dec(l.qty), dec(l.unit_price), dec(l.line_total)) for l in inv.lines)
    totals = Counter()
    for name in ("subtotal", "tax_amount", "tax_percent", "grand_total", "reported_uptime_percent"):
        v = getattr(inv, name)
        if v is not None:
            totals[(name, dec(v))] += 1
    return lines, totals


# ---------- backends ----------

class Oracle:
    name = "oracle"

    def __init__(self, truth_c: ContractTerms, truth_i: Invoice):
        self.c, self.i = truth_c, truth_i

    def run(self, contract_text: str, invoice_text: str):
        return self.c, self.i


def load_backend(name: str):
    """Fresh extractor for one case (LLM extractors keep per-document warnings, so never reuse one across cases)."""
    if name.removesuffix("-pure") not in router.FACTORIES:
        router.configure(Settings())
    try:
        if name.endswith("-pure"):  # the model reads everything itself, no Rules in front
            client = router.CLIENTS.get(name[:-5])
            if client is None:
                raise router.BackendUnavailable(f"backend '{name[:-5]}' is not available. Set OLLAMA_URL, or GEMINI_API_KEY / GROQ_API_KEY.")
            return router.LlmExtractor(client)
        return router.get_extractor(name)
    except router.BackendUnavailable as exc:
        print(f"[skip] {name}: {exc}", file=sys.stderr)
        return None


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


# ---------- evaluation ----------

def code_version() -> str:
    """Changes whenever extraction code changes, so cached model answers from older code are never reused."""
    h = hashlib.sha1()
    for f in sorted((Path(__file__).resolve().parent.parent / "app" / "extraction").glob("*.py")):
        h.update(f.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()[:8]


def evaluate(backend: str, cases: list[dict], root: Path, cache_dir: Path | None = None, delay: float = 0) -> dict:
    probe = None if backend == "oracle" else load_backend(backend)
    if backend != "oracle" and probe is None:
        return {}
    label = backend if backend == "oracle" else getattr(probe, "label", backend)
    llm_calls = 0
    cache_file = cache_dir / f"{slug(backend + '-' + label)}-{code_version()}.jsonl" if cache_dir and backend not in ("oracle", "rules") else None
    cache: dict[str, dict] = {}
    if cache_file and cache_file.exists():
        rows = [json.loads(x) for x in cache_file.read_text(encoding="utf-8").splitlines() if x.strip()]
        cache = {r["id"]: r for r in rows}                      # later lines win
        cache = {k: r for k, r in cache.items() if not r["error"]}  # failed cases (rate limits, timeouts) are retried on a re-run
    failures: Counter = Counter()
    dropped_terms = 0
    clause_ok, clause_true, clause_extra = Counter(), Counter(), Counter()
    line_ok = line_true = line_extra = 0
    tot_ok = tot_true = 0
    tp, fp, fn = Counter(), Counter(), Counter()
    amount_exact = amount_total = 0
    clean_cases = clean_with_findings = 0
    spurious_findings = 0
    total_exact = 0
    abs_err = D(0)
    latency = 0.0

    for case in cases:
        truth_c = ContractTerms.model_validate(case["truth_contract"])
        truth_i = Invoice.model_validate(case["truth_invoice"])
        ctext = (root / case["contract_file"]).read_text(encoding="utf-8")
        itext = (root / case["invoice_file"]).read_text(encoding="utf-8")
        if backend == "oracle":
            got_c, got_i = truth_c, truth_i
        elif case["id"] in cache:  # resumed run: reuse what was already extracted
            r = cache[case["id"]]
            got_c, got_i = ContractTerms.model_validate(r["contract"]), Invoice.model_validate(r["invoice"])
            latency += r["seconds"]; dropped_terms += r["dropped"]; llm_calls += r.get("llm_calls") or 0
            if r["error"]:
                failures[r["error"]] += 1
        else:
            ex = load_backend(backend)
            t0, error, message = time.perf_counter(), None, ""
            try:
                got_c, got_i = ex.extract_contract(ctext), ex.extract_invoice(itext)
                if getattr(ex, "llm_error", None) is not None:  # hybrid: the model failed, Rules' answer was kept
                    error, message = router.describe(ex.llm_error), str(ex.llm_error)[:160]
                    failures[error] += 1
            except Exception as exc:  # noqa: BLE001  in the app this is where Rules would take over
                got_c, got_i, error, message = ContractTerms(), Invoice(lines=[]), router.describe(exc), str(exc)[:160]
                failures[error] += 1
            seconds = time.perf_counter() - t0
            latency += seconds
            dropped = len(getattr(ex, "warnings", []))
            llm_calls += getattr(ex, "llm_calls", 0) or 0
            dropped_terms += dropped
            if cache_file:
                cache_file.parent.mkdir(parents=True, exist_ok=True)
                with open(cache_file, "a", encoding="utf-8") as fh:
                    fh.write(json.dumps({"id": case["id"], "contract": got_c.model_dump(mode="json"), "invoice": got_i.model_dump(mode="json"),
                                         "seconds": seconds, "dropped": dropped, "error": error, "message": message,
                                         "llm_calls": getattr(ex, "llm_calls", None)}) + "\n")
            if backend != "rules":
                print(f"[{backend}] case {case['id']} {seconds:.1f}s" + (f"  FAILED: {error} ({message})" if error else ""), file=sys.stderr)
            if delay and backend not in ("rules", "oracle"):
                time.sleep(delay)
        result = audit(got_c, got_i)

        tk, gk = clause_keys(truth_c), clause_keys(got_c)
        for c in CLAUSES:
            clause_true[c] += sum(tk[c].values())
            clause_ok[c] += sum((tk[c] & gk[c]).values())
            clause_extra[c] += sum((gk[c] - tk[c]).values())
        tl, tt = invoice_keys(truth_i)
        gl, gt = invoice_keys(got_i)
        line_true += sum(tl.values())
        line_ok += sum((tl & gl).values())
        line_extra += sum((gl - tl).values())
        tot_true += sum(tt.values())
        tot_ok += sum((tt & gt).values())

        truth_err = {(e["type"], e["line_id"]): D(e["overcharge"]) for e in case["errors"]}
        found = {(f.type.value, f.line_id): f.overcharge for f in result.findings}
        for key, amt in truth_err.items():
            if key in found:
                tp[key[0]] += 1
                amount_total += 1
                amount_exact += abs(found[key] - amt) <= D("0.01")
            else:
                fn[key[0]] += 1
        for key in found:
            if key not in truth_err:
                fp[key[0]] += 1
                spurious_findings += 1
        if not truth_err:
            clean_cases += 1
            clean_with_findings += bool(found)
        truth_total = sum(truth_err.values(), D(0))
        # truth overcharge incl. GST on the overbilled amounts, computed the same way the engine does
        oracle_total = audit(truth_c, truth_i).total_overcharge
        diff = abs(result.total_overcharge - oracle_total)
        abs_err += diff
        total_exact += diff <= D("0.01")
        del truth_total

    n = len(cases)
    per_type = {}
    for t in ERROR_TYPES:
        p = tp[t] / (tp[t] + fp[t]) if tp[t] + fp[t] else None
        r = tp[t] / (tp[t] + fn[t]) if tp[t] + fn[t] else None
        per_type[t] = {"tp": tp[t], "fp": fp[t], "fn": fn[t], "precision": p, "recall": r}
    all_tp, all_fp, all_fn = sum(tp.values()), sum(fp.values()), sum(fn.values())
    return {
        "backend": backend, "label": label, "cases": n,
        "llm_calls": llm_calls, "extraction_failures": sum(failures.values()), "failure_kinds": dict(failures), "dropped_terms": dropped_terms,
        "clause_accuracy": {c: (clause_ok[c] / clause_true[c] if clause_true[c] else None) for c in CLAUSES},
        "clause_true": dict(clause_true), "clause_spurious": dict(clause_extra),
        "clause_accuracy_overall": sum(clause_ok.values()) / sum(clause_true.values()),
        "invoice_line_accuracy": line_ok / line_true, "invoice_lines_spurious": line_extra,
        "invoice_totals_accuracy": tot_ok / tot_true,
        "per_type": per_type,
        "micro_precision": all_tp / (all_tp + all_fp) if all_tp + all_fp else None,
        "micro_recall": all_tp / (all_tp + all_fn) if all_tp + all_fn else None,
        "amount_exact_given_detected": amount_exact / amount_total if amount_total else None,
        "false_positive_rate_clean_invoices": clean_with_findings / clean_cases if clean_cases else None,
        "clean_cases": clean_cases, "spurious_findings": spurious_findings,
        "total_overcharge_exact_rate": total_exact / n,
        "total_overcharge_mean_abs_error_inr": float(abs_err / n),
        "avg_latency_ms": latency / n * 1000,
    }


# ---------- reporting ----------

def pct(x, d=1):
    return "n/a" if x is None else f"{x * 100:.{d}f}%"


def report_md(results: list[dict]) -> str:
    names = [r["backend"] if r["backend"] in ("oracle", "rules") else f"{r['backend']} ({r['label']})" for r in results]
    L = [f"Evaluated on {results[0]['cases']} synthetic contract/invoice pairs "
         f"({results[0]['clean_cases']} with no injected errors).\n"]
    L.append("### Summary\n")
    L.append("| Metric | " + " | ".join(names) + " |")
    L.append("|---|" + "---|" * len(names))
    rows = [
        ("Clause extraction accuracy (all clause types)", lambda r: pct(r["clause_accuracy_overall"])),
        ("Invoice line extraction accuracy", lambda r: pct(r["invoice_line_accuracy"])),
        ("Invoice totals extraction accuracy", lambda r: pct(r["invoice_totals_accuracy"])),
        ("Detection precision (micro)", lambda r: pct(r["micro_precision"])),
        ("Detection recall (micro)", lambda r: pct(r["micro_recall"])),
        ("Overcharge amount exact, when detected", lambda r: pct(r["amount_exact_given_detected"])),
        ("False-positive rate (clean invoices flagged)", lambda r: pct(r["false_positive_rate_clean_invoices"])),
        ("Total overcharge exactly right (per pair)", lambda r: pct(r["total_overcharge_exact_rate"])),
        ("Avg latency per contract+invoice pair", lambda r: f"{r['avg_latency_ms']:.1f} ms"),
        ("Extraction failures (the app would fall back to Rules)", lambda r: f"{r['extraction_failures']} of {r['cases']}"),
        ("Terms dropped or flagged for checking", lambda r: str(r["dropped_terms"])),
        ("Model calls", lambda r: str(r["llm_calls"]) if r["backend"] not in ("oracle", "rules") else "0"),
    ]
    for label, fn in rows:
        L.append(f"| {label} | " + " | ".join(fn(r) for r in results) + " |")
    L.append("\n### Clause extraction accuracy by type (correct / true terms)\n")
    L.append("| Clause type | " + " | ".join(names) + " |")
    L.append("|---|" + "---|" * len(names))
    for c in CLAUSES:
        L.append(f"| {c} ({results[0]['clause_true'][c]} terms) | " + " | ".join(pct(r["clause_accuracy"][c]) for r in results) + " |")
    L.append("\n### Detection precision / recall by error type\n")
    L.append("| Error type | " + " | ".join(f"{n} P / R (TP,FP,FN)" for n in names) + " |")
    L.append("|---|" + "---|" * len(names))
    for t in ERROR_TYPES:
        cells = []
        for r in results:
            m = r["per_type"][t]
            cells.append(f"{pct(m['precision'])} / {pct(m['recall'])} ({m['tp']},{m['fp']},{m['fn']})")
        L.append(f"| {t} | " + " | ".join(cells) + " |")
    return "\n".join(L) + "\n"


def chart(results: list[dict], path: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    colors = {"oracle": "#8a8a85", "rules": "#1f5a3d", "ollama": "#b5541c", "hosted": "#2d4a7a"}
    fig, axes = plt.subplots(1, 2, figsize=(13, 4.6), gridspec_kw={"width_ratios": [1.4, 1]})
    for ax, key, title in ((axes[0], "recall", "Recall by error type"), (axes[1], "clause", "Clause extraction accuracy")):
        labels = ERROR_TYPES if key == "recall" else CLAUSES
        width = 0.8 / len(results)
        for i, r in enumerate(results):
            vals = [(r["per_type"][t]["recall"] if key == "recall" else r["clause_accuracy"][t]) or 0 for t in labels]
            ax.bar([x + i * width for x in range(len(labels))], [v * 100 for v in vals], width,
                   label=r["backend"], color=colors.get(r["backend"], "#444"))
        ax.set_xticks([x + width * (len(results) - 1) / 2 for x in range(len(labels))])
        ax.set_xticklabels([l.replace("_", "\n") for l in labels], fontsize=8)
        ax.set_ylim(0, 105)
        ax.set_ylabel("%")
        ax.set_title(title, loc="left", fontsize=11)
        ax.spines[["top", "right"]].set_visible(False)
        ax.legend(frameon=False, fontsize=8, ncol=len(results), loc="lower right", bbox_to_anchor=(1, 1.0))
    fig.tight_layout()
    fig.savefig(path, dpi=160)
    plt.close(fig)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", type=Path, default=Path("synth/out"))
    ap.add_argument("--backends", default="oracle,rules")
    ap.add_argument("--out-dir", type=Path, default=Path("synth/results"))
    ap.add_argument("--limit", type=int, default=0, help="only the first N cases (local models are slow: try 30-50)")
    ap.add_argument("--skip", type=int, default=0, help="leave out the first N cases (e.g. the ones used to find and fix bugs)")
    ap.add_argument("--cache-dir", type=Path, default=Path("synth/results/cache"), help="LLM extractions are cached here so an interrupted run resumes")
    ap.add_argument("--no-cache", action="store_true")
    ap.add_argument("--delay", type=float, default=0, help="seconds to wait after each AI call (free tiers allow only a few requests a minute)")
    a = ap.parse_args()
    labels = a.data / "labels.jsonl"
    if not labels.exists():
        raise SystemExit(f"No test data at {labels}.\nCreate it first:  python -m synth.generate --n 300 --out {a.data} --seed 42")
    cases = [json.loads(line) for line in (a.data / "labels.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    cases = cases[a.skip:]
    if a.limit:
        cases = cases[:a.limit]
    results = [r for b in a.backends.split(",") if (r := evaluate(b.strip(), cases, a.data, None if a.no_cache else a.cache_dir, a.delay))]
    a.out_dir.mkdir(parents=True, exist_ok=True)
    (a.out_dir / "results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    md = report_md(results)
    (a.out_dir / "results.md").write_text(md, encoding="utf-8")
    chart(results, a.out_dir / "results.png")
    print(md)
    print(f"saved {a.out_dir}/results.md, results.json, results.png")


if __name__ == "__main__":
    main()
