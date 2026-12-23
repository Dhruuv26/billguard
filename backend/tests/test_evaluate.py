"""The evaluation harness: failures are counted, results are cached, and failed cases are retried on a re-run."""
import json

import pytest

from app.extraction import router
from app.extraction.clients import ExtractionError
from app.extraction.rules import RulesExtractor
from synth import evaluate as ev
from synth.generate import write_all


class Flaky(RulesExtractor):
    """Behaves like Rules, but fails the first time it sees a given contract (like a rate-limited API)."""
    label = "Flaky test model"
    seen: set = set()
    calls = 0

    def __init__(self):
        self.warnings = ["dropped one term"]

    def extract_contract(self, text):
        Flaky.calls += 1
        if text not in Flaky.seen:
            Flaky.seen.add(text)
            raise ExtractionError("rate_limited")
        return super().extract_contract(text)


@pytest.fixture()
def data(tmp_path):
    write_all(5, tmp_path, seed=42, pdf=False)
    return tmp_path, [json.loads(x) for x in (tmp_path / "labels.jsonl").read_text(encoding="utf-8").splitlines()]


def test_failures_are_counted_cached_and_retried(data, monkeypatch):
    root, cases = data
    Flaky.seen, Flaky.calls = set(), 0
    monkeypatch.setitem(router.FACTORIES, "flaky", Flaky)
    cache = root / "cache"

    first = ev.evaluate("flaky", cases, root, cache)
    assert first["extraction_failures"] == 5 and first["failure_kinds"] == {"rate_limited": 5}
    assert first["label"] == "Flaky test model" and first["dropped_terms"] == 5
    assert first["micro_recall"] == 0  # a failed extraction finds nothing; in the app, Rules would take over

    second = ev.evaluate("flaky", cases, root, cache)      # same cases: all five failures are retried and now succeed
    assert Flaky.calls == 10 and second["extraction_failures"] == 0 and second["micro_recall"] > 0.5

    calls = Flaky.calls
    third = ev.evaluate("flaky", cases, root, cache)       # now everything is served from the cache
    assert Flaky.calls == calls and third["micro_recall"] == second["micro_recall"]


def test_unconfigured_backends_are_skipped_not_crashed(data):
    root, cases = data
    router.configure(ev.Settings(ollama_url=None, gemini_api_key=None, groq_api_key=None))
    assert ev.evaluate("ollama", cases, root) == {}


def test_report_labels_llm_columns_with_the_model(data, monkeypatch):
    root, cases = data
    Flaky.seen, Flaky.calls = set(), 0
    monkeypatch.setitem(router.FACTORIES, "flaky", Flaky)
    md = ev.report_md([ev.evaluate("oracle", cases, root), ev.evaluate("flaky", cases, root)])
    assert "flaky (Flaky test model)" in md and "Extraction failures" in md


def test_missing_data_gives_a_helpful_message(tmp_path, monkeypatch):
    monkeypatch.setattr("sys.argv", ["evaluate", "--data", str(tmp_path / "nope")])
    with pytest.raises(SystemExit) as e:
        ev.main()
    assert "python -m synth.generate" in str(e.value)


def test_skip_leaves_out_the_cases_used_for_debugging(data, monkeypatch, capsys):
    root, _ = data
    monkeypatch.setattr("sys.argv", ["evaluate", "--data", str(root), "--backends", "oracle", "--skip", "3", "--out-dir", str(root / "r")])
    ev.main()
    assert "Evaluated on 2 synthetic" in capsys.readouterr().out
