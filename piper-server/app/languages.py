from dataclasses import dataclass
import re


SUPPORTED_LANGUAGES = {
    "ru_RU": "Русский",
    "en_US": "English (US)",
    "en_GB": "English (UK)",
    "de_DE": "Deutsch",
    "fr_FR": "Français",
    "es_ES": "Español",
}

DEFAULT_LANGUAGE_VOICES = {
    "ru_RU": "ru_RU-ruslan-medium",
    "en_US": "en_US-lessac-high",
    "en_GB": "en_GB-cori-high",
    "de_DE": "de_DE-thorsten-high",
    "fr_FR": "fr_FR-siwis-medium",
    "es_ES": "es_ES-sharvard-medium",
}

CYRILLIC_RE = re.compile(r"[А-Яа-яЁёІіЇїЄєҐґ]")
UKRAINIAN_RE = re.compile(r"[ІіЇїЄєҐґ]")
LATIN_RE = re.compile(r"[A-Za-zÀ-ÿ]")


@dataclass(frozen=True)
class LanguageChoice:
    code: str
    source: str


def detect_language(text: str, requested_language: str) -> LanguageChoice:
    requested_language = (requested_language or "auto").strip()
    if requested_language != "auto":
        return LanguageChoice(code=requested_language, source="manual")

    if UKRAINIAN_RE.search(text):
        return LanguageChoice(code="uk_UA", source="auto")

    if CYRILLIC_RE.search(text):
        return LanguageChoice(code="ru_RU", source="auto")

    lowered = " " + text.lower() + " "

    if any(ch in lowered for ch in ("ä", "ö", "ü", "ß")) or _has_any_word(lowered, (" und ", " ich ", " nicht ", " das ", " ist ")):
        return LanguageChoice(code="de_DE", source="auto")

    if any(ch in lowered for ch in ("é", "è", "ê", "ç", "à", "ù")) or _has_any_word(lowered, (" le ", " la ", " les ", " des ", " est ")):
        return LanguageChoice(code="fr_FR", source="auto")

    if any(ch in lowered for ch in ("ñ", "á", "é", "í", "ó", "ú", "¿", "¡")) or _has_any_word(lowered, (" el ", " la ", " los ", " que ", " para ")):
        return LanguageChoice(code="es_ES", source="auto")

    if LATIN_RE.search(text):
        return LanguageChoice(code="en_US", source="auto")

    return LanguageChoice(code="ru_RU", source="fallback")


def language_from_voice_id(voice_id: str) -> str | None:
    parts = (voice_id or "").split("-")[0].split("_")
    if len(parts) >= 2:
        return parts[0].lower() + "_" + parts[1].upper()
    return None


def parse_language_voice_map(value: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for item in (value or "").split(","):
        if "=" not in item:
            continue
        language, voice = item.split("=", 1)
        language = language.strip()
        voice = voice.strip()
        if language and voice:
            result[language] = voice
    return result


def _has_any_word(text: str, words: tuple[str, ...]) -> bool:
    return any(word in text for word in words)
