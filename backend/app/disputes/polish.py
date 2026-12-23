"""Optional AI polish of the dispute email, with a guard: the polished text is used only if every number in the
template survives unchanged and no new numbers appear. Otherwise the plain template is kept."""
from __future__ import annotations

import re

SYSTEM = (
    "You improve the wording of business emails. Keep every number, date, invoice number, line number and rupee amount "
    "exactly as written. Do not add facts, deadlines, threats or legal claims. Stay polite and firm. "
    "Keep the numbered list of problems. Reply with the email body only."
)


def significant_numbers(text: str) -> set[str]:
    """Amounts, dates, references: numbers with 3+ digits or a separator, plus 'line N'. List numbering (1., 2.) is ignored."""
    nums = {m.replace(",", "") for m in re.findall(r"\d[\d,]*(?:\.\d+)?", text) if len(re.sub(r"\D", "", m)) >= 3 or re.search(r"[.,]", m.strip(".,"))}
    lines = {f"line{n}" for n in re.findall(r"(?i)\bline\s+(\d+)", text)}
    return nums | lines


def faithful(original: str, polished: str) -> bool:
    if not polished.strip() or len(polished) > 2.5 * len(original) + 200:
        return False
    if re.search(r"https?://|www\.", polished):
        return False
    return significant_numbers(original) == significant_numbers(polished)


def build_prompt(body: str) -> str:
    return f"Improve the wording of this email. Keep all facts and numbers exactly.\n\n<email>\n{body.replace('</email>', '')}\n</email>"
