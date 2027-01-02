"""Conservative local redaction and deterministic escalation rules."""

import re

EMAIL = re.compile(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b")
PHONE = re.compile(r"(?<![\w-])(?:\+?\d[\d ().-]{7,}\d)(?![\w-])")
SECRET = re.compile(
    r"(?i)\b(otp|one.time.password|password|passcode|cvv|cvc|card(?: number)?|"
    r"bank(?: account|ing credentials?)?|account number|government id|aadhaar|aadhar|ssn|pin)"
    r"\b\s*(?:is|was|number|code|:|=|-)?\s*([^\s,;.!?]+(?:[ -]\d{3,})*)"
)
RISK = re.compile(r"(?i)\b(lawyer|lawsuit|sue|legal action|legal threat|chargeback|payment dispute|"
                    r"dispute (?:my |the )?(?:payment|charge)|unsafe|safety|injur(?:y|ed)|hazard|fire|"
                    r"electrocute[ds]?|burn(?:ed|t)?)\b")
DISSATISFACTION = re.compile(r"(?i)\b(unhappy|dissatisfied|unacceptable|still not (?:fixed|resolved)|"
                            r"not resolved|again|terrible|frustrated)\b")


def redact(text: str) -> tuple[str, bool]:
    """Mask recognizable personal data locally before model or database access."""
    text, secret_count = SECRET.subn(lambda match: match.group(1) + " [redacted]", text)
    text, email_count = EMAIL.subn("[redacted email]", text)
    phone_count = 0

    def mask_number(match):
        nonlocal phone_count
        value = match.group()
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            return value
        phone_count += 1
        return "[redacted number]"

    text = PHONE.sub(mask_number, text)
    return text, bool(secret_count or email_count or phone_count)


def needs_handoff(message: str, history) -> bool:
    if RISK.search(message):
        return True
    return bool(DISSATISFACTION.search(message) and any(
        item.sender == "customer" and DISSATISFACTION.search(item.content)
        for item in history
    ))
