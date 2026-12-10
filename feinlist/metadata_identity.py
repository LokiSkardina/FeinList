"""Conservative identity checks shared by the automatic fill queue.

No fuzzy/translated guesses: aliases must come from a saved record or catalog.
Numbers and edition words remain part of the exact normalized title.
"""
import re
import unicodedata


def title_key(value):
    value=unicodedata.normalize("NFKC",re.sub(r"[®™©]","",value or "")).casefold()
    value=value.replace("’", "'")
    return " ".join(re.findall(r"[^\W_]+|[+]",value,flags=re.UNICODE))


def suspicious_title(value):
    return bool(re.search(r"\d[A-Za-z]{3,}(?:19|20)\d{2}\b",value or ""))


def compatible(item,candidate,aliases=()):
    """Return a human-readable reason for review, or an empty string."""
    saved=[item.get("title",""),item.get("original_title",""),*aliases]
    if any(suspicious_title(name) for name in saved):
        return "The imported title appears to combine a title and year. Check it manually."
    names={title_key(name) for name in saved if name}
    offered={title_key(name) for name in [candidate.get("title",""),candidate.get("original_title",""),*candidate.get("_aliases",[])] if name}
    if not names.intersection(offered):return "The catalog title or edition differs from your saved title."
    kind=candidate.get("_kind");category=item["category"]
    if category=="game":valid=kind=="game"
    elif category=="movie":valid=kind=="movie"
    elif category=="series":valid=kind in ("tv","series")
    else:valid=kind in ("movie","tv","series") and candidate.get("_animation") is True and (category!="anime" or candidate.get("_japanese") is True)
    if not valid:return "The work type or animation category is not verified."
    if item.get("release_year") and candidate.get("release_year")!=item["release_year"]:
        return "The release year differs or is unavailable. Check the release or edition."
    return ""
