"""Lightweight regional English variety & slang detection from transcripts.

Works purely on text (zero extra VRAM or cloud calls) to detect common regional
English spellings, slang, and code-mixed phrases so Ultron can understand slang
in context and offer to switch languages when Indian English/code-mixing is used.

Note: acoustic accent recognition on neutral textbook English requires a
separate speech accent/language-ID model and is outside this module's scope.
"""

from __future__ import annotations

import re

_VARIETY_PATTERNS: dict[str, tuple[str, ...]] = {
    "en-IN": (
        r"\b(yaar|bhai|acha|accha|theek hai|thik hai|arre|namaste|chalo|jugaad)\b",
        r"\b(da|dei|machi|machan|seri|vanakkam|anna|akka|paavam|semma)\b",
        r"\b(prepone|do the needful|kindly revert|passout|lakh|crore|rupees)\b",
        r"\b(out of station|timepass|good name|same to same|what is your good name)\b",
    ),
    "en-GB": (
        r"\b(colour|favour|honour|centre|theatre|organisation|programme)\b",
        r"\b(innit|quid|bloody|bloke|cheeky|lorry|queue|loo|flatmate|fortnight)\b",
        r"\b(cheers mate|cuppa|biscuit|petrol|boot of the car|pavement)\b",
    ),
    "en-US": (
        r"\b(color|favor|honor|center|theater|organization|apartment|sidewalk)\b",
        r"\b(buddy|awesome|bucks|grocery store|parking lot|garbage|faucet)\b",
        r"\b(y'all|gonna|wanna|hella|dude|trash can)\b",
    ),
    "en-AU": (
        r"\b(arvo|brekkie|barbie|servo|bottle-o|bogan|strewth|crikey|fair dinkum)\b",
        r"\b(no worries mate|heaps good|this arvo|she'll be right|g'day)\b",
    ),
    "en-SG": (
        r"\b(lah|leh|lor|meh|sia|shiok|paiseh|kiasu|chope|dabao|makan|alamak)\b",
        r"\b(can or not|confirm plus chop|steady bom pi pi|wah lau)\b",
    ),
    "en-CN": (
        r"\b(aiyah|aiya|jiayou|jia you|guanxi|laowai|hongbao|weChat)\b",
        r"\b(add oil|lose face|give face|people mountain people sea|no why)\b",
    ),
}

_COMPILED = {
    code: tuple(re.compile(p, re.I) for p in pats)
    for code, pats in _VARIETY_PATTERNS.items()
}

_LABELS = {
    "en-IN": "Indian English (including Hinglish/Tanglish cues)",
    "en-GB": "British English",
    "en-US": "American English",
    "en-AU": "Australian English",
    "en-SG": "Singaporean/Malaysian English (Singlish)",
    "en-CN": "Chinese-influenced English (Chinglish)",
}


def detect_english_variety(text: str) -> str | None:
    """Return the best-matching regional English code, or None if neutral."""
    sample = (text or "").strip()
    if not sample:
        return None
    scores: dict[str, int] = {}
    for code, patterns in _COMPILED.items():
        hits = sum(len(pat.findall(sample)) for pat in patterns)
        if hits:
            scores[code] = hits
    if not scores:
        return None
    best_code, best_hits = max(scores.items(), key=lambda item: item[1])
    # Avoid guessing when two varieties tie with equal hits.
    if sum(1 for v in scores.values() if v == best_hits) > 1:
        return None
    return best_code


def language_switch_prompt(variety: str | None) -> str | None:
    """Return an optional one-time prompt offering a native-language switch."""
    if variety == "en-IN":
        return (
            "It sounds like you're using Indian English—would you like to "
            "continue in Hindi, Tamil, or another language, or stay in English?"
        )
    return None


def variety_hint(variety: str | None) -> str:
    """Return a concise LLM system-prompt hint for the detected variety."""
    label = _LABELS.get(variety or "")
    if not label:
        return ""
    return (
        f"The user appears to use {label} phrasing/slang. "
        "Understand it naturally and match their tone without correcting them."
    )
