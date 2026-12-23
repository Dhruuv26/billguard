"""One interface, many backends. Extractors only turn text into structured data;
they never calculate or judge overcharges (that is app.audit)."""
from __future__ import annotations

from abc import ABC, abstractmethod

from ..schemas import ContractTerms, Invoice


class Extractor(ABC):
    name: str

    @abstractmethod
    def extract_contract(self, text: str) -> ContractTerms: ...

    @abstractmethod
    def extract_invoice(self, text: str) -> Invoice: ...
