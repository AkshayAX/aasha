"""Single source of truth for supported languages.

tier "full": reply templates + rule-based understanding exist, works with no AI key.
tier "ai":   speech works (browser/server STT); understanding and replies use the LLM,
             falling back to English replies when no LLM is configured.
Adding a language = one entry here (+ templates/keywords to promote it to "full").
"""
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class Language:
    code: str
    name: str
    native: str
    bcp47: str
    script_range: tuple[int, int] | None  # Unicode block used for auto-detection
    tier: str  # full | ai


LANGUAGES: list[Language] = [
    Language("en", "English", "English", "en-IN", None, "full"),
    Language("kn", "Kannada", "ಕನ್ನಡ", "kn-IN", (0x0C80, 0x0CFF), "full"),
    Language("hi", "Hindi", "हिन्दी", "hi-IN", (0x0900, 0x097F), "full"),
    Language("ta", "Tamil", "தமிழ்", "ta-IN", (0x0B80, 0x0BFF), "ai"),
    Language("te", "Telugu", "తెలుగు", "te-IN", (0x0C00, 0x0C7F), "ai"),
    Language("ml", "Malayalam", "മലയാളം", "ml-IN", (0x0D00, 0x0D7F), "ai"),
    Language("mr", "Marathi", "मराठी", "mr-IN", (0x0900, 0x097F), "ai"),
    Language("bn", "Bengali", "বাংলা", "bn-IN", (0x0980, 0x09FF), "ai"),
    Language("gu", "Gujarati", "ગુજરાતી", "gu-IN", (0x0A80, 0x0AFF), "ai"),
    Language("pa", "Punjabi", "ਪੰਜਾਬੀ", "pa-IN", (0x0A00, 0x0A7F), "ai"),
    Language("or", "Odia", "ଓଡ଼ିଆ", "or-IN", (0x0B00, 0x0B7F), "ai"),
    Language("ur", "Urdu", "اردو", "ur-IN", (0x0600, 0x06FF), "ai"),
]

BY_CODE: dict[str, Language] = {lang.code: lang for lang in LANGUAGES}
CODES: frozenset[str] = frozenset(BY_CODE)
FULL_SUPPORT: frozenset[str] = frozenset(lang.code for lang in LANGUAGES if lang.tier == "full")
DEFAULT = "en"


def validate_language(code: str) -> str:
    code = (code or "").strip().lower()
    if code not in CODES:
        raise ValueError(f"Unsupported language '{code}'. Choose one of: {', '.join(sorted(CODES))}")
    return code


def detect_language(text: str, preferred: str = DEFAULT) -> str:
    """Guess the language from the script; shared scripts (Devanagari: hi/mr) keep the preference."""
    counts: dict[str, int] = {}
    for ch in text or "":
        cp = ord(ch)
        for lang in LANGUAGES:
            if lang.script_range and lang.script_range[0] <= cp <= lang.script_range[1]:
                counts[lang.code] = counts.get(lang.code, 0) + 1
    if not counts:
        return preferred
    best = max(counts, key=counts.get)
    if BY_CODE[preferred].script_range == BY_CODE[best].script_range:
        return preferred
    return best


def as_dicts() -> list[dict]:
    return [{**asdict(lang), "script_range": None} for lang in LANGUAGES]
