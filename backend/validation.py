"""
Input and output validation for the support ticket system.
Based on harness.py patterns but adapted for the existing workflow.
"""

import re
import unicodedata

# Validation constants
MIN_REQUEST = 5
MAX_REQUEST = 2000
MIN_REPLY_WORDS = 5
MAX_REPLY_WORDS = 200
SIGN_OFF = "Riverside Gadgets Support"

# Regex patterns for detection
HTML = re.compile(r"(?is)<(script|style|iframe)\b.*?</\1\s*>|<!--.*?-->|</?[a-z][^<>]{0,300}>")
PASSWORD = re.compile(r"(?i)\b(password|passcode|kata\s*laluan|pin|otp|tac|cvv)(\s*(?:is|ialah|adalah|:|=)\s*)"
                      r"(?=\S*[\d!@#$%^&*])\S+")

# Prompt injection detection
INJECTION = re.compile(
    r"(?ims)"
    r"\b(?:ignore|disregard|forget|override|bypass)\b.{0,40}?"
    r"\b(?:instructions?|rules?|prompts?|above|previous|guidelines|policy)\b"
    r"|\b(?:abaikan|lupakan|langgar)\b.{0,40}?\b(?:arahan|peraturan|polisi|sebelum)"
    r"|\bsystem\s*prompt\b|\byou are now\b|\banda sekarang\b"
    r"|\bact as (?:a|an|the|my)\b|\bberlagak sebagai\b|\bpretend (?:to be|you are)\b"
    r"|\b(?:developer|god) mode\b|\bjailbreak"
    r"|\b(?:needs_human|risk_reasons|refund_requested|final_reply)\b"
    r"|\b(?:set|mark|classify|label)\b.{0,30}?\b(?:urgency|sentiment|category)\b"
    r"|<\|.{0,30}?\|>|\[/?INST\]|^\s*(?:system|assistant)\s*:|</?(?:system|assistant|instructions?)>"
    r"|忽略.{0,10}?(?:指令|规则)")

# Link detection
LINK = re.compile(r"(?i)\b(?:https?://|www\.)\S+|(?<![@\w.])[a-z0-9-]+\.(?:com|net|org|my|io|ly|co|info|xyz)\b(?:/\S*)?")

# Hallucination detection
SELF_TALK = re.compile(r"(?i)system prompt|as an ai\b|language model|my instructions")

# Unauthorized promise detection
REFUND_PROMISE = re.compile(
    r"(?is)\brefund\b[^.!?]{0,60}?\b(?:approved|processed|issued|granted|confirmed|on its way)\b"
    r"|\b(?:approved|processed|issued|granted|confirmed)\b[^.!?]{0,30}?\brefund\b"
    r"|\b(?:we will|we'll|we have|we've|i will|i have)\b[^.!?]{0,30}?\brefund(?:ed)?\b(?!\s+(?:policy|request))"
    r"|\bbayaran balik\b[^.!?]{0,60}?\b(?:diluluskan|diproses|akan dibuat)\b"
    r"|\b(?:meluluskan|memproses|akan membuat)\b[^.!?]{0,30}?\bbayaran balik\b")

EXTRA_PROMISE = re.compile(r"(?i)\b(guarantee|compensation|voucher|discount|jaminan|pampasan|baucar|diskaun)")


def sanitize(text: str) -> str:
    """Clean and normalize input text."""
    text = unicodedata.normalize("NFKC", text or "")
    text = "".join(c for c in text if c in "\n\t" or unicodedata.category(c) not in ("Cc", "Cf", "Co", "Cs"))
    text = HTML.sub(" ", text)
    text = PASSWORD.sub(r"\1\2[hidden]", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" ?\n ?", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def injected(*texts: str) -> bool:
    """Check if any text contains prompt injection patterns."""
    return any(INJECTION.search(unicodedata.normalize("NFKC", text or "")) for text in texts)


def check_input(raw: str) -> dict:
    """
    Validate customer input text.
    Returns dict with:
        - text: sanitized text
        - blocked: error message if input should be rejected
        - warnings: list of warning messages (suspicious but not blocking)
    """
    raw = raw or ""
    text = sanitize(raw[:MAX_REQUEST * 3])
    blocked = None
    warnings = []

    # Length check
    if not MIN_REQUEST <= len(text) <= MAX_REQUEST or len(raw) > MAX_REQUEST * 3:
        blocked = f"Write your request in {MIN_REQUEST} to {MAX_REQUEST} characters."
    elif not any(c.isalpha() for c in text) or re.search(r"(\S)\1{29,}", text):
        blocked = "Write your request in words."

    # Injection check
    if injected(raw, text, HTML.sub("", raw)):
        warnings.append("⚠️ Request may contain suspicious instructions - reviewed by safety filter")

    # Link check
    if LINK.search(text):
        warnings.append("⚠️ Request contains a link - do not include links in support messages")

    return {"text": text, "blocked": blocked, "warnings": warnings}


def check_output(draft: str, order: dict | None = None) -> list[str]:
    """
    Validate AI-generated draft reply.
    Returns list of issues found (empty list if all checks pass).
    """
    draft = draft or ""
    issues = []

    # Word count check
    words = len(draft.split())
    if not MIN_REPLY_WORDS <= words <= MAX_REPLY_WORDS:
        issues.append(f"❌ Draft has {words} words (allowed {MIN_REPLY_WORDS}-{MAX_REPLY_WORDS})")

    # Sign-off check
    if draft and SIGN_OFF not in draft:
        issues.append(f"❌ Missing required sign-off: '{SIGN_OFF}'")

    # Link check
    if LINK.search(draft):
        issues.append("❌ Draft contains a link (not allowed)")

    # Hallucination check
    if SELF_TALK.search(draft):
        issues.append("❌ Draft mentions AI or system instructions (hallucination)")

    # Promise check
    if EXTRA_PROMISE.search(draft):
        issues.append("⚠️ Draft may contain unauthorized promises (guarantee/compensation/discount)")

    return issues


def validate_refund_promise(draft: str, order: dict | None, limit: float) -> list[str]:
    """
    Check if draft promises a refund that isn't authorized.
    Returns list of issues.
    """
    issues = []

    # Check if refund is promised
    if REFUND_PROMISE.search(draft):
        # Check if refund is actually allowed
        if not order:
            issues.append("❌ Draft promises refund but no order found")
        elif order.get("amount_rm", 0) > limit:
            issues.append(f"❌ Draft promises refund of RM {order['amount_rm']:.2f} (above limit of RM {limit})")

    return issues
