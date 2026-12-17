"""Language helpers for bilingual (English / French) ontology content."""
from __future__ import annotations

import re

_FR_WORDS = {"le", "la", "les", "des", "du", "une", "un", "est", "et", "ou", "pour", "dans", "sur", "avec", "par",
             "qui", "que", "au", "aux", "d", "l", "ses", "son", "sa", "ce", "cette", "personne", "entreprise",
             "détenant", "compte", "client", "montant", "solde", "date", "nombre"}
_EN_WORDS = {"the", "a", "an", "is", "and", "or", "for", "in", "on", "with", "by", "who", "that", "of", "to",
             "its", "this", "person", "business", "holding", "account", "customer", "amount", "number"}


def detect_language(text: str) -> str:
    """'fr' or 'en' for a short definition; accents and function words decide, English by default."""
    words = re.findall(r"[a-zàâçéèêëîïôûùüÿœ']+", text.lower().replace("'", " "))
    fr = sum(w in _FR_WORDS for w in words) + 2 * len(re.findall(r"[àâçéèêëîïôûùüÿœ]", text.lower()))
    en = sum(w in _EN_WORDS for w in words)
    return "fr" if fr > en else "en"
