"""Default Superset configuration baked into the custom container image.

Enables only the languages requested via ``SUPERSET_LANGUAGES`` (defaulting to
``en`` if unset) so Superset's language switcher matches the compiled
translations retained in the image. Users can override this file by mounting
their own ``superset_config.py`` or setting ``SUPERSET_CONFIG_PATH``.
"""

from __future__ import annotations

import os
import re

# Language metadata table aligned with upstream superset/config.py.
_ALL_LANGUAGES: dict[str, dict[str, str]] = {
    "en": {"flag": "us", "name": "English"},
    "es": {"flag": "es", "name": "Spanish"},
    "it": {"flag": "it", "name": "Italian"},
    "fr": {"flag": "fr", "name": "French"},
    "zh": {"flag": "cn", "name": "Chinese"},
    "zh_TW": {"flag": "tw", "name": "Traditional Chinese"},
    "ja": {"flag": "jp", "name": "Japanese"},
    "de": {"flag": "de", "name": "German"},
    "pl": {"flag": "pl", "name": "Polish"},
    "pt": {"flag": "pt", "name": "Portuguese"},
    "pt_BR": {"flag": "br", "name": "Brazilian Portuguese"},
    "ru": {"flag": "ru", "name": "Russian"},
    "ko": {"flag": "kr", "name": "Korean"},
    "cs": {"flag": "cz", "name": "Czech"},
    "sk": {"flag": "sk", "name": "Slovak"},
    "sl": {"flag": "si", "name": "Slovenian"},
    "sr": {"flag": "rs", "name": "Serbian (Cyrillic)"},
    "sr_Latn": {"flag": "rs", "name": "Serbian (Latin)"},
    "lv": {"flag": "lv", "name": "Latvian"},
    "nl": {"flag": "nl", "name": "Dutch"},
    "uk": {"flag": "ua", "name": "Ukrainian"},
    "mi": {"flag": "nz", "name": "Māori"},
    "ro": {"flag": "ro", "name": "Romanian"},
    "ar": {"flag": "sa", "name": "Arabic"},
    "ca": {"flag": "es", "name": "Catalan"},
    "fa": {"flag": "ir", "name": "Persian"},
    "fi": {"flag": "fi", "name": "Finnish"},
    "th": {"flag": "th", "name": "Thai"},
    "tr": {"flag": "tr", "name": "Turkish"},
    "ta": {"flag": "in", "name": "Tamil"},
}

_TRANSLATIONS_DIR = "/app/superset/translations"


def _parse_language_codes(raw_value: str) -> list[str]:
    """Split comma/whitespace-separated language codes while preserving order."""
    tokens = [tok for tok in re.split(r"[\s,]+", raw_value.strip()) if tok]
    if "en" not in tokens:
        tokens.append("en")
    seen: set[str] = set()
    ordered: list[str] = []
    for code in tokens:
        if code not in seen:
            seen.add(code)
            ordered.append(code)
    return ordered


def _build_languages_config(raw_value: str) -> dict[str, dict[str, str]]:
    """Build Superset's LANGUAGES mapping for installed translation locales."""
    has_translations_dir = os.path.isdir(_TRANSLATIONS_DIR)
    languages: dict[str, dict[str, str]] = {}

    for code in _parse_language_codes(raw_value):
        if code != "en" and has_translations_dir:
            if not os.path.isdir(os.path.join(_TRANSLATIONS_DIR, code)):
                continue
        meta = _ALL_LANGUAGES.get(
            code,
            {"flag": code.split("_")[-1].lower()[:2], "name": code},
        )
        languages[code] = meta

    if "en" not in languages:
        languages["en"] = _ALL_LANGUAGES["en"]
    return languages


BABEL_DEFAULT_LOCALE = os.environ.get("BABEL_DEFAULT_LOCALE", "en").strip() or "en"
LANGUAGES = _build_languages_config(os.environ.get("SUPERSET_LANGUAGES", "en"))
