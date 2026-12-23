"""Pick an extraction backend and fall back to rules if the chosen one fails.

mode "rules": the regex extractor.
mode "ai":    try the local model (Ollama) first, then the hosted one (Gemini/Groq), then Rules.
              Local first because the text then never leaves the machine.

A request never fails because an LLM is down, slow or rate-limited. A circuit breaker also stops every user from
waiting on a backend that has just failed several times in a row.
"""
from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field

from ..config import Settings
from ..schemas import ContractTerms, Invoice
from .base import Extractor
from .clients import ExtractionError, LlmClient, make_hosted, make_ollama, redact, secrets_of
from .hybrid import HybridExtractor
from .llm import LlmExtractor
from .rules import RulesExtractor


class BackendUnavailable(Exception):
    pass


@dataclass
class BackendInfo:
    label: str
    external: bool  # document text is sent to a third party
    strategy: str = "llm"  # hybrid: only the clauses Rules could not read are sent; llm: the whole document


class Breaker:
    """Opens after `threshold` consecutive failures; lets one try through again after `cooldown` seconds."""

    def __init__(self, threshold: int = 3, cooldown: float = 60, clock: Callable[[], float] = time.monotonic):
        self.threshold, self.cooldown, self.clock = threshold, cooldown, clock
        self.failures, self.opened_at = 0, None

    def allow(self) -> bool:
        if self.opened_at is None:
            return True
        if self.clock() - self.opened_at >= self.cooldown:
            self.opened_at = self.clock()  # half-open: one probe, and another cooldown if it fails
            return True
        return False

    def success(self) -> None:
        self.failures, self.opened_at = 0, None

    def failure(self) -> None:
        self.failures += 1
        if self.failures >= self.threshold:
            self.opened_at = self.clock()


# name -> factory. configure() fills these from settings; tests may patch FACTORIES directly.
FACTORIES: dict[str, Callable[[], Extractor]] = {"rules": RulesExtractor}
CLIENTS: dict[str, LlmClient] = {}
INFO: dict[str, BackendInfo] = {}
BREAKERS: dict[str, Breaker] = {}
AI_ORDER = ["ollama", "hosted"]
_SECRETS: list[str | None] = []


def configure(s: Settings) -> None:
    FACTORIES.clear(); CLIENTS.clear(); INFO.clear(); BREAKERS.clear()
    FACTORIES["rules"] = RulesExtractor
    INFO["rules"] = BackendInfo("Rules", False)
    _SECRETS[:] = secrets_of(s)
    for name, client in (("ollama", make_ollama(s)), ("hosted", make_hosted(s))):
        if client is not None:
            CLIENTS[name] = client
            hybrid = s.ai_strategy != "llm"
            FACTORIES[name] = (lambda c=client: HybridExtractor(c)) if hybrid else (lambda c=client: LlmExtractor(c))
            INFO[name] = BackendInfo(f"{client.label} + Rules" if hybrid else client.label, client.external, "hybrid" if hybrid else "llm")
            BREAKERS[name] = Breaker(s.breaker_failures, s.breaker_cooldown)


def breaker(name: str) -> Breaker:
    return BREAKERS.setdefault(name, Breaker())


def ai_backends() -> list[dict]:
    return [{"name": n, "label": INFO[n].label if n in INFO else n, "external": INFO[n].external if n in INFO else False,
             "strategy": INFO[n].strategy if n in INFO else "llm"}
            for n in AI_ORDER if n in FACTORIES]


def get_extractor(name: str) -> Extractor:
    factory = FACTORIES.get(name)
    if factory is None:
        raise BackendUnavailable(f"backend '{name}' is not available. Set OLLAMA_URL, or GEMINI_API_KEY / GROQ_API_KEY.")
    return factory()


@dataclass
class Outcome:
    contract: ContractTerms
    invoice: Invoice
    backend: str
    label: str = "Rules"
    fell_back: bool = False
    warnings: list[str] = field(default_factory=list)


def describe(exc: Exception) -> str:
    return exc.kind if isinstance(exc, ExtractionError) else type(exc).__name__


def extract(mode: str, contract_text: str, invoice_text: str) -> Outcome:
    if mode == "rules":
        ex = get_extractor("rules")
        return Outcome(ex.extract_contract(contract_text), ex.extract_invoice(invoice_text), "rules")

    warnings: list[str] = []
    for name in AI_ORDER:
        if name not in FACTORIES:
            continue
        br = breaker(name)
        if not br.allow():
            warnings.append(f"AI backend '{name}' is paused for a minute after repeated failures.")
            continue
        try:
            ex = get_extractor(name)
            c, i = ex.extract_contract(contract_text), ex.extract_invoice(invoice_text)
        except BackendUnavailable:
            continue
        except Exception as exc:  # noqa: BLE001  timeouts, rate limits, bad output, anything
            br.failure()
            warnings.append(redact(f"AI backend '{name}' failed ({describe(exc)}).", _SECRETS))
            continue
        notes = list(getattr(ex, "warnings", []))
        err = getattr(ex, "llm_error", None)
        if err is not None:  # hybrid: the model failed, so Rules' answer is what the user gets
            br.failure()
            warnings.append(redact(f"AI backend '{name}' failed ({describe(err)}), so Rules read the unclear parts.", _SECRETS))
            return Outcome(c, i, "rules", fell_back=True, warnings=[*warnings, *notes])
        if getattr(ex, "llm_calls", 1) == 0:  # hybrid, and Rules understood everything: say so rather than claim the AI read it
            return Outcome(c, i, "rules", label="Rules", warnings=notes)
        br.success()
        return Outcome(c, i, name, label=getattr(ex, "label", name), warnings=notes)

    rules = get_extractor("rules")
    warnings.append("AI mode is not available right now, so the rule-based extractor was used instead.")
    return Outcome(rules.extract_contract(contract_text), rules.extract_invoice(invoice_text), "rules", fell_back=True, warnings=warnings)


def complete_text(system: str, user: str) -> tuple[str | None, str | None]:
    """Free-text completion on the first healthy AI client (used to polish the dispute email). Returns (text, backend)."""
    for name in AI_ORDER:
        client = CLIENTS.get(name)
        if client is None or not breaker(name).allow():
            continue
        try:
            text = client.complete(system, user, json_mode=False, max_tokens=1500)
        except Exception:  # noqa: BLE001
            breaker(name).failure()
            continue
        breaker(name).success()
        return text, name
    return None, None
