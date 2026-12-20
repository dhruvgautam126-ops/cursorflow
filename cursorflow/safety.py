"""Strict safety guard for CursorFlow.

Prevents accidental data loss, wrong clicks, payments, or untrusted link
navigation by classifying every action into ``allow``, ``confirm``, or ``block``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from .config import CursorFlowConfig

DecisionKind = Literal["allow", "confirm", "block"]


@dataclass(frozen=True)
class Verdict:
    decision: DecisionKind
    category: str
    reason: str


_PAYMENT_RE = re.compile(
    r"\b(pay|payment|payments|checkout|purchase|buy\s+now|place\s+order|subscribe|billing|credit\s*card|debit\s*card|upi|paypal|stripe|wire\s+transfer|bank\s+transfer|refund|invoice\s+pay)\b",
    re.I,
)
_DELETE_RE = re.compile(
    r"\b(delete|remove|erase|wipe|format|trash|empty\s+trash|uninstall|destroy|drop\s+table|drop\s+database|truncate|purge|rm\s+-rf|del\s+/|rmdir|remove-item|shred)\b",
    re.I,
)
_SEND_RE = re.compile(
    r"\b(send\s+email|send\s+message|send\s+dm|send\s+mail|reply\s+all|publish|post\s+to|tweet|submit\s+form|share\s+publicly)\b",
    re.I,
)
_CRED_RE = re.compile(
    r"\b(password|passwd|api[\s_-]?key|secret[\s_-]?key|private[\s_-]?key|access[\s_-]?token|seed\s+phrase|mnemonic|otp|cvv|ssn)\b",
    re.I,
)
_BAD_SCHEME_RE = re.compile(r"(?:^|[\s\"'])(?:javascript|vbscript|data|file)://|(?:^|[\s\"'])javascript:", re.I)
_ADMIN_OR_RAW_RE = re.compile(
    r"https?://(?:\d{1,3}\.){3}\d{1,3}(?::\d+)?/(?:admin|delete|reset|drop)|"
    r"https?://\S+\.(?:exe|bat|cmd|ps1|scr|msi)(?:\?|$|\s)",
    re.I,
)


def evaluate_action(text: str, cfg: CursorFlowConfig | None = None) -> Verdict:
    """Inspect a command or UI action before anything is executed."""
    c = cfg or CursorFlowConfig()
    s = (text or "").strip()
    if not s:
        return Verdict("block", "empty", "Empty action rejected.")

    if c.block_untrusted_links:
        if _BAD_SCHEME_RE.search(s):
            return Verdict("block", "untrusted_link", "Blocked dangerous URL scheme (javascript/vbscript/data/file).")
        if _ADMIN_OR_RAW_RE.search(s):
            return Verdict("block", "untrusted_link", "Blocked suspicious raw IP admin URL or direct executable download.")

    if c.require_confirm_payment and _PAYMENT_RE.search(s):
        return Verdict(
            "confirm",
            "payment",
            "This action involves a payment, purchase, or financial transfer. Choose Allow to proceed or Cancel to stop.",
        )

    if c.require_confirm_delete and _DELETE_RE.search(s):
        return Verdict(
            "confirm",
            "delete",
            "This action deletes or permanently removes data. Choose Allow to delete or Cancel to keep your data safe.",
        )

    if c.require_confirm_credentials and _CRED_RE.search(s):
        return Verdict(
            "confirm",
            "credentials",
            "This action touches a password, API key, or secret. Choose Allow only if you trust the target window.",
        )

    if c.require_confirm_send and _SEND_RE.search(s):
        return Verdict(
            "confirm",
            "send",
            "This action sends or publishes content externally. Choose Allow to send or Cancel to review first.",
        )

    return Verdict("allow", "safe", "Safe action.")
