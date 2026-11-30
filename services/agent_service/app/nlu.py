"""Rule-based English + Kannada + Hindi understanding. Always available (no keys), and the fallback
whenever the LLM is missing, slow or returns something unusable.
"""
import re
import unicodedata

from rapidfuzz import fuzz

CONFIRM_WORDS = [
    "yes", "yeah", "yep", "confirm", "confirmed", "ok", "okay", "sure", "correct", "right", "submit",
    "post", "send", "done", "go ahead", "post it", "submit it", "file it", "looks good", "haan", "ha",
    "haudu", "howdu", "sari", "ಹೌದು", "ಸರಿ", "ಖಚಿತ", "ಖಚಿತಪಡಿಸಿ", "ಪೋಸ್ಟ್", "ಕಳುಹಿಸಿ", "ಓಕೆ", "ಆಯ್ತು", "ಹಾಗೆ ಮಾಡಿ",
    "हाँ", "हां", "हाँ जी", "ठीक है", "पोस्ट", "भेजो", "भेज दो", "कन्फर्म", "सही", "बिल्कुल", "theek hai",
]
CANCEL_WORDS = [
    "no", "nope", "cancel", "stop", "don't", "dont", "do not", "wrong", "not now", "leave it", "illa", "beda",
    "ಬೇಡ", "ಇಲ್ಲ", "ಿಲ್ಲ", "ರದ್ದು", "ರದ್ದುಮಾಡಿ", "ನಿಲ್ಲಿಸಿ", "ತಪ್ಪು",
    "नहीं", "नही", "मत", "रद्द", "रुको", "गलत", "nahi",
]
LIST_PHRASES = [
    "my complaint", "my complaints", "my issue", "my issues", "my report", "my reports", "status", "list",
    "show", "what did i report", "track", "ನನ್ನ ದೂರು", "ನನ್ನ ದೂರುಗಳು", "ಸ್ಥಿತಿ", "ತೋರಿಸು", "ತೋರಿಸಿ", "ಪಟ್ಟಿ",
    "मेरी शिकायत", "मेरी शिकायतें", "स्थिति", "दिखाओ", "दिखाइए", "सूची",
]
# People mix English into Kannada/Hindi and speech-to-text writes it in the native script
# ("ನಾನು ರಿಪೋರ್ಟ್ ಮಾಡಿದ ಇಶ್ಯೂಸ್ ಲಿಸ್ಟ್ ಮಾಡಿ"), so "list my complaints" is recognised by its
# parts, not by exact phrases: (a list/show/status verb) + (me or a complaint word).
SELF_WORDS = [
    "my", "mine", "i", "me", "ನನ್ನ", "ನಾನು", "ನಂದು", "ನನ್ನದು", "ನನಗೆ", "ನಾವು", "ನಮ್ಮ",
    "मेरी", "मेरा", "मेरे", "मैंने", "मैं", "मुझे", "हमारी", "meri", "mera", "maine", "nanna", "naanu",
]
ITEM_WORDS = [
    "complaint", "complaints", "issue", "issues", "report", "reports", "reported", "problem", "problems",
    "ದೂರು", "ದೂರುಗಳ", "ಕಂಪ್ಲೇಂಟ್", "ಕಂಪ್ಲೈಂಟ್", "ಕಂಪ್ಲೆಂಟ್", "ಇಶ್ಯೂ", "ಇಶ್ಶ್ಯೂ", "ಇಷ್ಯೂ", "ಇಶ್ಯು", "ಇಶ್ಶ್ಯು",
    "ರಿಪೋರ್ಟ್", "ರಿಪೋರ್ಟ", "ಸಮಸ್ಯೆ", "dooru", "complaintu",
    "शिकायत", "कंप्लेंट", "कम्प्लेंट", "इश्यू", "इशू", "रिपोर्ट", "समस्या", "shikayat",
]
LIST_VERBS = [
    "list", "show", "status", "track", "see", "check", "tell", "what happened", "update", "updates",
    "ಲಿಸ್ಟ್", "ಲಿಸ್ಟು", "ತೋರಿಸ", "ತೋರ್ಸ", "ಹೇಳ", "ನೋಡ", "ಸ್ಟೇಟಸ್", "ಪಟ್ಟಿ", "ಸ್ಥಿತಿ", "ಏನಾಯ್ತು", "ಏನಾಯಿತು", "ಅಪ್ಡೇಟ್",
    "दिखा", "बता", "लिस्ट", "स्टेटस", "सूची", "स्थिति", "क्या हुआ", "अपडेट", "dikha", "batao",
]
# Words that mean the user wants to file something new, which beats a "my complaint" reading.
NEW_REPORT_WORDS = [
    "want to report", "new complaint", "register", "file a", "raise", "ದಾಖಲಿಸ", "ಹೊಸ", "ಕೊಡಬೇಕು", "ಮಾಡಬೇಕು",
    "दर्ज", "नई शिकायत", "करनी है", "करना है",
]
UNRESOLVED_PHRASES = [
    "not resolved", "unresolved", "not fixed", "not solved", "still there", "still not", "reopen", "came back",
    "again", "not repaired", "ಪರಿಹಾರವಾಗಿಲ್ಲ", "ಇನ್ನೂ", "ಆಗಿಲ್ಲ", "ಸರಿಯಾಗಿಲ್ಲ", "ಮತ್ತೆ",
    "हल नहीं", "ठीक नहीं", "अभी भी", "फिर से", "दोबारा",
]
RESOLVED_PHRASES = [
    "resolved", "fixed", "sold", "salved", "repaired", "solved", "cleared", "cleaned", "working now", "mark as done", "sorted",
    "taken care", "removed", "picked up", "filled", "closed", "no longer", "is gone", "has gone", "it's done",
    "ಪರಿಹಾರವಾಗಿದೆ", "ಪರಿಹಾರ", "ಸರಿಯಾಗಿದೆ", "ಸರಿಪಡಿಸಲಾಗಿದೆ", "ಸರಿಪಡಿಸಿದ್ದಾರೆ", "ಮುಗಿದಿದೆ", "ಸ್ವಚ್ಛ",
    # colloquial / code-mixed Kannada (speech-to-text writes English words in Kannada script)
    "ಬಗೆಹರಿ", "ಸರಿ ಆಗಿದೆ", "ಸರಿ ಆಯ್ತು", "ಸರಿಯಾಯ್ತು", "ಸರಿಯಾಯಿತು", "ಸರಿಹೋಗಿದೆ", "ಸರಿ ಹೋಗಿದೆ", "ಸರಿ ಮಾಡಿದ",
    "ಸರಿ ಮಾಡಿದ್ರು", "ಸರಿಪಡಿಸಿ", "ತೆಗೆದಿದ್ದಾರೆ", "ತೆಗೆದು ಹಾಕಿದ", "ತೆಗೆದ್ರು", "ಕ್ಲೀನ್", "ಕ್ಲಿಯರ್", "ರಿಸಾಲ್ವ್", "ರಿಸೊಲ್ವ್",
    "ರೆಸಲ್ವ್", "ರಿಸಾಲ್ವ", "ಸಾಲ್ವ್", "ಫಿಕ್ಸ್", "ರಿಪೇರಿ ಆಗಿದೆ", "ರಿಪೇರಿ ಮಾಡಿದ", "ಮುಚ್ಚಿದ್ದಾರೆ", "ತುಂಬಿಸಿದ್ದಾರೆ",
    "ಕೆಲಸ ಮಾಡುತ್ತಿದೆ", "ಕೆಲಸ ಮಾಡ್ತಿದೆ", "ವರ್ಕ್ ಆಗ್ತಿದೆ", "ಮುಗಿಯಿತು", "ಮುಗೀತು", "ಡನ್",
    "हल हो गई", "हल हो गया", "ठीक हो गया", "ठीक हो गई", "ठीक कर दिया", "साफ हो गया", "सुधार दिया",
    "सुलझ", "हल हो", "ठीक हो", "हटा दिया", "हट गया", "उठा लिया", "साफ कर", "साफ़", "रिपेयर", "फिक्स", "रिजॉल्व",
    "रिज़ॉल्व", "सॉल्व", "भर दिया", "बन गई", "बन गया", "चालू हो", "काम कर रही", "काम कर रहा", "ho gaya", "theek ho",
]
# A resolution word that is negated ("not fixed", "ಪರಿಹಾರವಾಗಿಲ್ಲ", "हल नहीं") means *still open*.
# Word stems of "fix/clear" that only show up negated as a different form ("ಸರಿ ಆಗಿಲ್ಲ", "ತೆಗೆದಿಲ್ಲ").
RESOLUTION_STEMS = ["ಬಗೆಹರಿ", "ಪರಿಹಾರ", "ಸರಿ ಆಗ", "ಸರಿ ಆಯ್ತ", "ಸರಿಯಾಯ್ತ", "ಸರಿಯಾಗಿದೆಯ", "ಸರಿ ಮಾಡ", "ಸರಿಪಡಿಸ", "ತೆಗೆದ", "ಕ್ಲೀನ್", "ರಿಸಾಲ್ವ್", "ಫಿಕ್ಸ್", "ರಿಪೇರಿ",
                    "हल", "साफ", "हटा", "fix", "clear", "clean", "resolve", "repair"]
NEGATIONS = ["not", "never", "isn't", "hasn't", "haven't", "didn't", "nobody", "नहीं", "नही", "nahi", "illa", "ಬೇಡ"]


def negated(t: str) -> bool:
    # Kannada negation is a suffix (ಆಗಿಲ್ಲ, ಮಾಡಿಲ್ಲ) or the word ಇಲ್ಲ; plain substring search would also hit
    # ಇಲ್ಲಿ "here" and ಎಲ್ಲ "all", so check per word.
    if any("ಿಲ್ಲ" in tok or tok in {"ಇಲ್ಲ", "ಇಲ್ಲಾ", "ಇಲ್ಲವೇ"} for tok in t.split()):
        return True
    return _contains(t, NEGATIONS)


REPORT_PHRASES = [
    "complaint", "report", "register", "problem", "issue", "there is", "there's", "broken", "not working",
    "ದೂರು", "ಸಮಸ್ಯೆ", "ದಾಖಲಿಸಿ", "ಇದೆ", "शिकायत", "समस्या", "दर्ज", "है",
]
HIGH_SEVERITY = [
    "danger", "dangerous", "accident", "urgent", "injury", "injured", "deep", "children", "kids", "emergency",
    "ಅಪಾಯ", "ತುರ್ತು", "ಅಪಘಾತ", "ಮಕ್ಕಳು", "खतरनाक", "खतरा", "दुर्घटना", "तुरंत", "बच्चे",
]
ORDINALS = {
    "1": 1, "one": 1, "first": 1, "ಒಂದು": 1, "ಮೊದಲ": 1, "ಮೊದಲನೇ": 1, "೧": 1,
    "2": 2, "two": 2, "second": 2, "ಎರಡು": 2, "ಎರಡನೇ": 2, "೨": 2,
    "3": 3, "three": 3, "third": 3, "ಮೂರು": 3, "ಮೂರನೇ": 3, "೩": 3,
    "4": 4, "four": 4, "fourth": 4, "ನಾಲ್ಕು": 4, "ನಾಲ್ಕನೇ": 4, "೪": 4,
    "5": 5, "five": 5, "fifth": 5, "ಐದು": 5, "ಐದನೇ": 5, "೫": 5,
    "एक": 1, "पहला": 1, "पहली": 1, "दो": 2, "दूसरा": 2, "दूसरी": 2, "तीन": 3, "तीसरा": 3, "तीसरी": 3,
    "चार": 4, "पांच": 5, "पाँच": 5,
    "ಎರಡನೆಯ": 2, "ಮೂರನೆಯ": 3, "ನಾಲ್ಕನೆಯ": 4, "ಐದನೆಯ": 5, "चौथी": 4, "पाँचवीं": 5, "पांचवीं": 5,
}
NON_LATIN_RE = re.compile(r"[^\x00-\x7F]")


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFC", text or "").lower().strip()
    text = re.sub(r"[\.\,\!\?।\"'“”‘’]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _contains(text: str, phrases: list[str]) -> bool:
    padded = f" {text} "
    for p in phrases:
        # Indic words inflect/agglutinate: substring match. Latin words: whole-word match.
        if NON_LATIN_RE.search(p):
            if p in text:
                return True
        elif f" {p} " in padded:
            return True
    return False


def _fuzzy_hit(text: str, words: list[str], threshold: int = 86) -> bool:
    if _contains(text, words):
        return True
    tokens = text.split()
    if len(tokens) > 6:  # long utterances are not bare yes/no answers
        return False
    for w in words:
        if " " in w:
            if fuzz.token_set_ratio(w, text) >= threshold:
                return True
            continue
        if len(w) < 4:  # short words must match exactly ("ok", "no")
            continue
        if any(fuzz.ratio(w, t) >= threshold for t in tokens):
            return True
    return False


def is_cancel(text: str) -> bool:
    return _fuzzy_hit(normalize(text), CANCEL_WORDS)


def is_confirm(text: str) -> bool:
    """Fuzzy 'yes'. Negations win: 'don't post it' is not a confirmation."""
    t = normalize(text)
    if not t or is_cancel(t):
        return False
    return _fuzzy_hit(t, CONFIRM_WORDS)


def parse_choice(text: str, n: int) -> int | None:
    t = normalize(text)
    for token in t.split():
        if token in ORDINALS and ORDINALS[token] <= n:
            return ORDINALS[token]
    for k, v in ORDINALS.items():
        if NON_LATIN_RE.search(k) and k in t and v <= n:
            return v
    return None


# Words that usually say *where* a problem is, not *what* it is ("garbage on the road side").
# They still count, but any real problem word outweighs them.
LOCATION_WORDS = {"road", "street", "ರಸ್ತೆ", "raste", "ಬೀದಿ", "सड़क", "रास्ता", "sadak"}


def classify_category(text: str, categories: list[dict]) -> tuple[str, float]:
    """Return (category_id, score). Longer keyword matches weigh more; location words weigh little.

    A score below 1 means only a location word matched (e.g. just "road")."""
    t = normalize(text)
    best, best_score = "other", 0.0
    for c in categories:
        score = 0.0
        for kw in c.get("keywords", []):
            kw_n = normalize(kw)
            if kw_n and _contains(t, [kw_n]):
                score += 0.5 if kw_n in LOCATION_WORDS else 1 + len(kw_n) // 4
        if score > best_score:
            best, best_score = c["id"], score
    return best, best_score


def is_list_request(t: str, categories: list[dict]) -> bool:
    """'list/show/status' + (me | complaint word), or 'my complaints' with no problem described."""
    if _contains(t, NEW_REPORT_WORDS):
        return False
    me, item = _contains(t, SELF_WORDS), _contains(t, ITEM_WORDS)
    describes_problem = classify_category(t, categories)[1] >= 1  # "I see a pothole" is a new report
    if _contains(t, LIST_VERBS) and (me or item) and (not describes_problem or (me and item)):
        return True
    return me and item and not describes_problem and not _contains(t, ["ಇದೆ", "है", "there is", "there's"])


# "Has any of my complaints been solved?" / "which are still pending?" asks about status: it's a
# filtered list, not a vote.
QUESTION_WORDS = [
    "is there", "are there", "any", "which", "how many", "has any", "have any", "did any", "what", "whether",
    "ಯಾವುದಾದರೂ", "ಯಾವುದು", "ಯಾವ", "ಎಷ್ಟು", "ಏನಾದರೂ", "ಏನಾದ್ರೂ",
    "क्या", "कोई", "कौन", "कितनी", "कितने", "kya", "koi",
]
OPEN_WORDS = ["pending", "still open", "not yet fixed", "remaining", "unresolved", "ಬಾಕಿ", "ಇನ್ನೂ", "बाकी", "खुली", "लंबित"]


def is_question(t: str, raw: str = "") -> bool:
    if "?" in raw or _contains(t, QUESTION_WORDS):
        return True
    # Kannada yes/no questions end in -ಆ/-ಏ: ಆಗಿದೆಯಾ, ಆಯ್ತಾ, ಆಯಿತೇ
    return any(tok.endswith(("ದೆಯಾ", "ದೆಯೇ", "ಯ್ತಾ", "ಯಿತಾ", "ಯಿತೇ")) for tok in t.split())


def status_filter(t: str) -> str | None:
    """Which statuses a list request asks about, if any."""
    if _contains(t, OPEN_WORDS) or (negated(t) and (_contains(t, RESOLVED_PHRASES) or _contains(t, RESOLUTION_STEMS))):
        return "open"
    if _contains(t, RESOLVED_PHRASES) or _contains(t, RESOLUTION_STEMS):  # stems: "ಸರಿ ಆಯ್ತಾ?", "हल हुई?"
        return "resolved"
    return None


def is_status_question(t: str, raw: str = "") -> bool:
    return is_question(t, raw) and status_filter(t) is not None and not _contains(t, NEW_REPORT_WORDS)


def detect_intent(text: str, stage: str, categories: list[dict]) -> str:
    raw, t = text, normalize(text)
    if not t:
        return "unknown"
    if stage in {"confirm_report", "confirm_vote"}:
        if is_cancel(t):
            return "cancel"
        if is_confirm(t):
            return "confirm"
        return "edit" if stage == "confirm_report" else "unknown"
    if stage == "confirm_own":  # "you already reported this one nearby"
        if _contains(t, RESOLVED_PHRASES) and not negated(t):
            return "mark_resolved"
        if _contains(t, ["new", "different", "another", "separate", "ಹೊಸ", "ಬೇರೆ", "नई", "नया", "दूसरी", "अलग"]):
            return "new"
        if is_cancel(t):
            return "cancel"
        return "confirm" if is_confirm(t) else "unknown"
    if stage == "choose_issue":
        if is_cancel(t):
            return "cancel"
        return "choose"
    if is_status_question(t, raw):
        return "list"
    if _contains(t, UNRESOLVED_PHRASES) and _contains(t, ["my", "ನನ್ನ", "मेरी", "मेरा", "complaint", "ದೂರು", "शिकायत", "issue", "marked"]):
        return "mark_unresolved"
    if _contains(t, RESOLVED_PHRASES) or _contains(t, RESOLUTION_STEMS):
        if negated(t):
            return "mark_unresolved"
        if _contains(t, RESOLVED_PHRASES):
            return "mark_resolved"
    if _contains(t, LIST_PHRASES) or is_list_request(t, categories):
        return "list"
    _, score = classify_category(t, categories)
    if score > 0 or _contains(t, REPORT_PHRASES):
        return "report"
    return "unknown"


def severity_of(text: str) -> str:
    return "high" if _contains(normalize(text), HIGH_SEVERITY) else "medium"


def make_title(text: str, category_name: str, place: str | None, language: str) -> str:
    if language == "en":
        first = re.split(r"(?<=[.!?])\s+", text.strip())[0].strip(" .")
        first = re.sub(r"^(there is|there's|i want to (report|complain about)|please|hi|hello)\s+", "", first, flags=re.I)
        if 8 <= len(first) <= 90:
            return first[0].upper() + first[1:]
    return f"{category_name} near {place}" if place else category_name


def fuzzy_pick(text: str, items: list[dict], key=lambda i: i["title"]) -> tuple[int | None, int]:
    """Best fuzzy match index and its score (0-100)."""
    t = normalize(text)
    scored = [(i, fuzz.token_set_ratio(t, normalize(key(it)))) for i, it in enumerate(items)]
    if not scored:
        return None, 0
    idx, score = max(scored, key=lambda x: x[1])
    return idx, int(score)
