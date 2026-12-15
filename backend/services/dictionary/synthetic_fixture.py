"""Synthetic EN/DE dictionary fixture (V2-11 / P-1, ported from Phase 8 B-3A).

The packaged fixture ``fixtures/cloud_synthetic_en_de.json`` holds a handful of
hand-written English and German entries dedicated to the public domain
(CC0-1.0) as test data. It is not a real dictionary and contains no third-party
dictionary data; see ``fixtures/PROVENANCE.md``.

``SyntheticFixtureDictionaryProvider`` validates the fixture strictly and serves
it through the same ``DictionaryProvider`` contract as the local SQLite
provider, so ``DictionaryService`` ranking, context selection and the response
shape are exercised without the real dictionary. It only ever reads the
packaged file (or an explicit path passed by a test); it never opens the
installed dictionary, the forms Sidecar or any configured dictionary path.

This module deliberately does not change any route: wiring it into the cloud
``/api/dictionary/lookup`` path is separate follow-up work.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from urllib.parse import urlparse

from services.dictionary.forms_sidecar import FormsLookupResult
from services.dictionary.provider import (
    ProviderEntry,
    ProviderSense,
    normalize_lexical,
)
from services.dictionary.service import DictionaryService
from services.schemas.dictionary import DictionaryPronunciation


FIXTURE_ID = "language-ai-cloud-synthetic-dictionary"
FIXTURE_VERSION = 1
SYNTHETIC_FIXTURE_PATH = Path(__file__).parent / "fixtures" / "cloud_synthetic_en_de.json"

LANGUAGES = frozenset({"en", "de"})
TARGET_LANGUAGE = "zh-CN"
MAX_FIXTURE_BYTES = 64 * 1024
MAX_ENTRIES = 200
MAX_SENSES = 10
MAX_FORMS = 30
MAX_EXAMPLES = 5
MAX_TRANSLATIONS = 10
MAX_LEMMA_LENGTH = 100
MAX_TEXT_LENGTH = 200

_TOP_LEVEL_KEYS = {"fixture", "version", "source_name", "source_url", "license", "entries"}
_ENTRY_KEYS = {"language", "lemma", "part_of_speech", "forms", "senses"}
_SENSE_KEYS = {"definition", "examples", "translations"}


class SyntheticFixtureError(ValueError):
    """The fixture does not match the synthetic dictionary fixture schema."""


def _exact_keys(value: object, expected: set[str], field: str) -> dict:
    if not isinstance(value, dict):
        raise SyntheticFixtureError(f"{field} must be an object")
    if set(value) != expected:
        raise SyntheticFixtureError(f"{field} has unexpected or missing keys")
    return value


def _text(value: object, field: str, *, max_length: int = MAX_TEXT_LENGTH) -> str:
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise SyntheticFixtureError(f"{field} must be a non-empty trimmed string")
    if len(value) > max_length:
        raise SyntheticFixtureError(f"{field} is longer than {max_length} characters")
    return value


def _text_list(
    value: object, field: str, *, minimum: int, maximum: int, max_length: int = MAX_TEXT_LENGTH
) -> tuple[str, ...]:
    if not isinstance(value, list) or not minimum <= len(value) <= maximum:
        raise SyntheticFixtureError(f"{field} must be a list of {minimum}..{maximum} strings")
    values = tuple(
        _text(item, f"{field}[{index}]", max_length=max_length) for index, item in enumerate(value)
    )
    if len(set(values)) != len(values):
        raise SyntheticFixtureError(f"{field} has duplicate values")
    return values


def _lexical(value: str, field: str) -> str:
    normalized = normalize_lexical(value)
    if not normalized:
        raise SyntheticFixtureError(f"{field} has no lexical characters")
    return normalized


def _sense(raw: object, language: str, field: str) -> ProviderSense:
    sense = _exact_keys(raw, _SENSE_KEYS, field)
    translations = sense["translations"]
    cross_language = "de" if language == "en" else "en"
    if not isinstance(translations, dict) or set(translations) != {TARGET_LANGUAGE, cross_language}:
        raise SyntheticFixtureError(
            f"{field}.translations must hold exactly {TARGET_LANGUAGE} and {cross_language}"
        )
    return ProviderSense(
        definition=_text(sense["definition"], f"{field}.definition"),
        examples=_text_list(sense["examples"], f"{field}.examples", minimum=1, maximum=MAX_EXAMPLES),
        translations={
            code: _text_list(
                translations[code],
                f"{field}.translations.{code}",
                minimum=1,
                maximum=MAX_TRANSLATIONS,
                max_length=MAX_LEMMA_LENGTH,
            )
            for code in (TARGET_LANGUAGE, cross_language)
        },
    )


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict:
    keys = [key for key, _ in pairs]
    if len(set(keys)) != len(keys):
        raise SyntheticFixtureError("Synthetic fixture has duplicate JSON keys")
    return dict(pairs)


def load_fixture_payload(path: Path = SYNTHETIC_FIXTURE_PATH) -> dict:
    """Read at most the size limit, then parse; the caller validates the shape.

    Every unreadable or malformed input surfaces as ``SyntheticFixtureError``
    with a fixed message that never includes the path or the file content.
    """

    try:
        if path.stat().st_size > MAX_FIXTURE_BYTES:
            raise SyntheticFixtureError("Synthetic fixture is larger than the allowed size")
        with path.open("rb") as handle:
            data = handle.read(MAX_FIXTURE_BYTES + 1)
    except OSError:
        raise SyntheticFixtureError("Synthetic fixture could not be read") from None
    if len(data) > MAX_FIXTURE_BYTES:
        raise SyntheticFixtureError("Synthetic fixture is larger than the allowed size")
    try:
        payload = json.loads(data.decode("utf-8"), object_pairs_hook=_reject_duplicate_keys)
    except SyntheticFixtureError:
        raise
    except (UnicodeDecodeError, ValueError, RecursionError):
        # ValueError covers JSONDecodeError and the integer digit limit.
        raise SyntheticFixtureError("Synthetic fixture is not valid UTF-8 JSON") from None
    return payload


class SyntheticFixtureDictionaryProvider:
    """In-memory, validated provider over the packaged synthetic fixture."""

    def __init__(self, path: Path = SYNTHETIC_FIXTURE_PATH):
        payload = _exact_keys(load_fixture_payload(path), _TOP_LEVEL_KEYS, "fixture")
        if payload["fixture"] != FIXTURE_ID or payload["version"] != FIXTURE_VERSION:
            raise SyntheticFixtureError("Not the synthetic dictionary fixture")
        source_name = _text(payload["source_name"], "source_name")
        source_url = _text(payload["source_url"], "source_url")
        parsed = urlparse(source_url)
        if parsed.scheme != "https" or not (parsed.hostname or "").endswith(".invalid"):
            raise SyntheticFixtureError("source_url must be a reserved .invalid placeholder")
        license_name = _text(payload["license"], "license")
        if not license_name.startswith("CC0-1.0") or "synthetic" not in license_name:
            raise SyntheticFixtureError("license must declare CC0-1.0 synthetic test data")
        raw_entries = payload["entries"]
        if not isinstance(raw_entries, list) or not 1 <= len(raw_entries) <= MAX_ENTRIES:
            raise SyntheticFixtureError(f"entries must be a list of 1..{MAX_ENTRIES} objects")

        self._entries: list[ProviderEntry] = []
        self._index: dict[tuple[str, str], list[tuple[int, str]]] = {}
        headwords: set[tuple[str, str]] = set()
        for entry_id, raw in enumerate(raw_entries, start=1):
            field = f"entries[{entry_id - 1}]"
            item = _exact_keys(raw, _ENTRY_KEYS, field)
            language = item["language"]
            if language not in LANGUAGES:
                raise SyntheticFixtureError(f"{field}.language must be en or de")
            lemma = _text(item["lemma"], f"{field}.lemma", max_length=MAX_LEMMA_LENGTH)
            lemma_key = _lexical(lemma, f"{field}.lemma")
            if (language, lemma_key) in headwords:
                raise SyntheticFixtureError(f"{field}.lemma duplicates another {language} headword")
            headwords.add((language, lemma_key))
            part_of_speech = _text(item["part_of_speech"], f"{field}.part_of_speech", max_length=40)
            forms = _text_list(
                item["forms"], f"{field}.forms", minimum=0, maximum=MAX_FORMS, max_length=MAX_LEMMA_LENGTH
            )
            form_keys = [_lexical(form, f"{field}.forms") for form in forms]
            if lemma_key in form_keys or len(set(form_keys)) != len(form_keys):
                raise SyntheticFixtureError(f"{field}.forms repeat the lemma or each other")
            senses_raw = item["senses"]
            if not isinstance(senses_raw, list) or not 1 <= len(senses_raw) <= MAX_SENSES:
                raise SyntheticFixtureError(f"{field}.senses must be a list of 1..{MAX_SENSES} senses")
            senses = tuple(
                _sense(sense, language, f"{field}.senses[{index}]")
                for index, sense in enumerate(senses_raw)
            )
            self._entries.append(ProviderEntry(
                entry_id=entry_id,
                language=language,
                lemma=lemma,
                part_of_speech=part_of_speech,
                definition_language=language,
                source_url=source_url,
                source_name=source_name,
                license=license_name,
                senses=senses,
                forms=forms,
                pronunciations=(),
                match_kind="lemma",
            ))
            self._index.setdefault((language, lemma_key), []).append((entry_id, "lemma"))
            for form_key in form_keys:
                matches = self._index.setdefault((language, form_key), [])
                if all(existing != entry_id for existing, _ in matches):
                    matches.append((entry_id, "inflection"))

    @property
    def configured(self) -> bool:
        return True

    @property
    def entries(self) -> tuple[ProviderEntry, ...]:
        return tuple(_with_match_kind(entry, entry.match_kind) for entry in self._entries)

    def lookup(self, language: str, surface: str, sentence: str) -> list[ProviderEntry]:
        matches = self._index.get((language, normalize_lexical(surface)), [])
        return [
            _with_match_kind(self._entries[entry_id - 1], match_kind)
            for entry_id, match_kind in matches
        ]

    def forms_for_entry(self, entry_id: int) -> FormsLookupResult:
        if not 1 <= entry_id <= len(self._entries):
            return FormsLookupResult(forms=(), status="index_invalid", message="Unknown entry.")
        return FormsLookupResult(forms=self._entries[entry_id - 1].forms, status="available")

    def canonical_digest(self) -> str:
        """SHA-256 of the built entries and index in a canonical encoding."""

        document = {
            "entries": [
                {
                    "entry_id": entry.entry_id,
                    "language": entry.language,
                    "lemma": entry.lemma,
                    "part_of_speech": entry.part_of_speech,
                    "forms": list(entry.forms),
                    "senses": [
                        {
                            "definition": sense.definition,
                            "examples": list(sense.examples),
                            "translations": {code: list(values) for code, values in sense.translations.items()},
                        }
                        for sense in entry.senses
                    ],
                    "source": [entry.source_name, entry.source_url, entry.license],
                }
                for entry in self._entries
            ],
            "index": sorted(
                [language, key, [list(match) for match in matches]]
                for (language, key), matches in self._index.items()
            ),
        }
        encoded = json.dumps(document, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _with_match_kind(entry: ProviderEntry, match_kind: str) -> ProviderEntry:
    return ProviderEntry(
        entry_id=entry.entry_id,
        language=entry.language,
        lemma=entry.lemma,
        part_of_speech=entry.part_of_speech,
        definition_language=entry.definition_language,
        source_url=entry.source_url,
        source_name=entry.source_name,
        license=entry.license,
        # Fresh sense objects with copied translation dicts, so a caller that
        # mutates a returned entry cannot change the provider's own data.
        senses=tuple(
            ProviderSense(
                definition=sense.definition,
                examples=sense.examples,
                translations=dict(sense.translations),
            )
            for sense in entry.senses
        ),
        forms=entry.forms,
        pronunciations=entry.pronunciations,
        match_kind=match_kind,
    )


class NoPronunciationProvider:
    """The fixture has no recordings, and it never offers a TTS fallback."""

    def options(self, entry: ProviderEntry) -> list[DictionaryPronunciation]:
        return []


def synthetic_dictionary_service(path: Path = SYNTHETIC_FIXTURE_PATH) -> DictionaryService:
    """A ``DictionaryService`` that can only answer from the synthetic fixture."""

    return DictionaryService(
        SyntheticFixtureDictionaryProvider(path),
        pronunciation_provider=NoPronunciationProvider(),
    )
