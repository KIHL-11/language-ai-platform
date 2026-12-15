"""V2-11 / P-1: the synthetic EN/DE dictionary fixture (ported from #83 B-3A).

Runs with only the packaged fixture. It never reads the installed dictionary,
its forms Sidecar or any configured dictionary path.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re

import pytest

from services.dictionary import provider as provider_module
from services.dictionary.provider import normalize_lexical
from services.dictionary.service import DictionaryService
from services.dictionary.synthetic_fixture import (
    MAX_FIXTURE_BYTES,
    SYNTHETIC_FIXTURE_PATH,
    NoPronunciationProvider,
    SyntheticFixtureDictionaryProvider,
    SyntheticFixtureError,
    synthetic_dictionary_service,
)
from services.schemas.dictionary import DictionaryLookupResponse


FIXTURE_SHA256 = "c10ab22f9ac3ea70792e4caa10f5b7ff386b98ba3cb1588a1b1f9b72f930674b"
CANONICAL_DIGEST = "850b741fa0b307988339d4b34d489f4cfbb0a83d9727950177a2fb20b2be117d"


@pytest.fixture(autouse=True)
def no_real_dictionary(monkeypatch, tmp_path):
    """Point every real-dictionary path at nothing and forbid the SQLite provider."""

    monkeypatch.setenv("DICTIONARY_DB_PATH", str(tmp_path / "must-not-exist.sqlite3"))
    monkeypatch.setenv("DICTIONARY_FORMS_INDEX_PATH", str(tmp_path / "must-not-exist.forms.sqlite3"))

    def refuse(*args, **kwargs):
        raise AssertionError("the synthetic fixture reached the real SQLite dictionary")

    monkeypatch.setattr(provider_module.SQLiteDictionaryProvider, "_connect", refuse)
    yield
    assert not (tmp_path / "must-not-exist.sqlite3").exists()


@pytest.fixture
def synthetic() -> DictionaryService:
    return synthetic_dictionary_service()


def _payload() -> dict:
    return json.loads(SYNTHETIC_FIXTURE_PATH.read_text(encoding="utf-8"))


def _write(tmp_path, payload) -> object:
    path = tmp_path / "fixture.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


# --- provenance and licence --------------------------------------------------


def test_fixture_is_the_pinned_synthetic_cc0_file():
    data = SYNTHETIC_FIXTURE_PATH.read_bytes()
    payload = _payload()

    assert hashlib.sha256(data).hexdigest() == FIXTURE_SHA256
    assert payload["fixture"] == "language-ai-cloud-synthetic-dictionary"
    assert payload["license"].startswith("CC0-1.0")
    assert "synthetic" in payload["license"]
    assert payload["source_url"].startswith("https://example.invalid/")
    provenance = (SYNTHETIC_FIXTURE_PATH.parent / "PROVENANCE.md").read_text(encoding="utf-8")
    assert FIXTURE_SHA256 in provenance and "CC0-1.0" in provenance


def test_fixture_has_no_signs_of_copied_real_dictionary_data():
    text = SYNTHETIC_FIXTURE_PATH.read_text(encoding="utf-8")
    folded = text.casefold()

    for marker in (
        "kaikki", "wiktionary", "wiktextract", "wordnet", "cc-cedict", "cedict",
        "dict.cc", "duden", "oxford", "merriam", "collins", "langenscheidt", "pons",
        "copyright", "©", "ipa", "etymology", "audio",
    ):
        assert marker not in folded, marker
    # The only URL is the reserved placeholder; IPA brackets never appear.
    assert re.findall(r"https?://[^\s\"]+", text) == [_payload()["source_url"]]
    assert not re.search(r"/[^/\s\"]*[ˈˌəɪʊæɑɔʃʒθðŋː][^/\s\"]*/", text)


# --- schema, languages and data quality ---------------------------------------


def test_every_entry_matches_the_dictionary_schema():
    entries = SyntheticFixtureDictionaryProvider().entries

    assert len(entries) == 15
    assert {entry.language for entry in entries} == {"en", "de"}
    assert sum(entry.language == "en" for entry in entries) == 8
    for entry in entries:
        cross = "de" if entry.language == "en" else "en"
        assert entry.definition_language == entry.language
        assert entry.part_of_speech in {"verb", "noun", "adjective", "phrase"}
        assert entry.pronunciations == ()
        assert entry.senses
        for sense in entry.senses:
            assert sense.definition.strip() and len(sense.definition) <= 200
            assert sense.examples and all(example.strip() for example in sense.examples)
            assert set(sense.translations) == {"zh-CN", cross}
            assert all(values and all(v.strip() for v in values) for values in sense.translations.values())


def test_headwords_are_unique_per_language():
    entries = SyntheticFixtureDictionaryProvider().entries
    keys = [(entry.language, normalize_lexical(entry.lemma)) for entry in entries]

    assert len(keys) == len(set(keys))


def test_every_lemma_and_form_resolves_back_to_its_entry():
    fixture = SyntheticFixtureDictionaryProvider()

    for entry in fixture.entries:
        lemma_hits = fixture.lookup(entry.language, entry.lemma, "")
        assert (entry.entry_id, "lemma") in {(hit.entry_id, hit.match_kind) for hit in lemma_hits}
        for form in entry.forms:
            hits = fixture.lookup(entry.language, form, "")
            assert entry.entry_id in {hit.entry_id for hit in hits}, (entry.lemma, form)
        assert fixture.forms_for_entry(entry.entry_id).forms == entry.forms


def test_every_lookup_response_validates_against_the_api_schema(synthetic):
    for entry in SyntheticFixtureDictionaryProvider().entries:
        for surface in (entry.lemma, *entry.forms):
            # The service only offers a phrase entry when the sentence contains
            # it, so each surface is looked up inside a sentence of its own.
            result = synthetic.lookup(entry.language, surface, surface, include_inflections=True)
            DictionaryLookupResponse.model_validate(result.model_dump())
            assert result.pronunciations == []
            if len(entry.lemma.split()) > 1 and surface != entry.lemma:
                # Existing DictionaryService behaviour (unchanged here): a
                # multi-word entry is only offered when the sentence contains
                # its lemma, so an inflected phrase form alone is not found.
                assert result.status == "not_found", surface
                continue
            assert result.status in {"found", "ambiguous"}, surface
            assert entry.lemma in result.lemma_candidates


def test_build_is_deterministic():
    first = SyntheticFixtureDictionaryProvider()
    second = SyntheticFixtureDictionaryProvider()

    assert first.canonical_digest() == first.canonical_digest() == second.canonical_digest()
    assert first.canonical_digest() == CANONICAL_DIGEST


def test_size_is_bounded():
    assert SYNTHETIC_FIXTURE_PATH.stat().st_size <= 16 * 1024 < MAX_FIXTURE_BYTES


# --- the loader rejects malformed fixtures -----------------------------------


def _mutations():
    def mutate(change):
        payload = _payload()
        change(payload)
        return payload

    first = lambda payload: payload["entries"][0]  # noqa: E731
    sense = lambda payload: payload["entries"][0]["senses"][0]  # noqa: E731
    return {
        "wrong fixture id": mutate(lambda p: p.update(fixture="kaikki-release")),
        "unknown top-level key": mutate(lambda p: p.update(extra=1)),
        "real source url": mutate(lambda p: p.update(source_url="https://kaikki.org/dictionary/")),
        "non-cc0 licence": mutate(lambda p: p.update(license="CC-BY-SA-4.0")),
        "no entries": mutate(lambda p: p.update(entries=[])),
        "unsupported language": mutate(lambda p: first(p).update(language="fr")),
        "empty lemma": mutate(lambda p: first(p).update(lemma=" ")),
        "duplicate headword": mutate(lambda p: p["entries"].append(copy.deepcopy(first(p)))),
        "form repeats lemma": mutate(lambda p: first(p)["forms"].append("Run")),
        "duplicate form": mutate(lambda p: first(p)["forms"].append("runs")),
        "no senses": mutate(lambda p: first(p).update(senses=[])),
        "empty gloss": mutate(lambda p: sense(p).update(definition="")),
        "overlong gloss": mutate(lambda p: sense(p).update(definition="x" * 201)),
        "no examples": mutate(lambda p: sense(p).update(examples=[])),
        "missing chinese": mutate(lambda p: sense(p)["translations"].pop("zh-CN")),
        "same-language translation": mutate(lambda p: sense(p)["translations"].update(en=["sprint"])),
        "empty translation": mutate(lambda p: sense(p)["translations"].update(de=[])),
        "pronunciation smuggled in": mutate(lambda p: first(p).update(ipa="/rʌn/")),
    }


@pytest.mark.parametrize("name", sorted(_mutations()))
def test_malformed_fixture_is_rejected(tmp_path, name):
    with pytest.raises(SyntheticFixtureError):
        SyntheticFixtureDictionaryProvider(_write(tmp_path, _mutations()[name]))


def _valid_oversized_fixture(tmp_path, size: int):
    payload = _payload()
    payload["entries"][0]["senses"][0]["examples"] = ["x" * 150] * 5
    text = json.dumps(payload, ensure_ascii=False)
    path = tmp_path / "fixture.json"
    path.write_text(text + " " * (size - len(text.encode("utf-8"))), encoding="utf-8")
    return path


def test_oversized_valid_json_is_rejected_without_reading_it(tmp_path, monkeypatch):
    path = _valid_oversized_fixture(tmp_path, 1024 * 1024)
    opened = []
    real_open = type(path).open
    monkeypatch.setattr(type(path), "open", lambda self, *a, **k: opened.append(self) or real_open(self, *a, **k))

    with pytest.raises(SyntheticFixtureError, match="larger than the allowed size"):
        SyntheticFixtureDictionaryProvider(path)
    assert opened == []


def test_read_is_bounded_even_if_the_file_grows_after_stat(tmp_path, monkeypatch):
    """A file larger than its stat() size (growing, or a FIFO) is read at most
    MAX + 1 bytes before rejection, so memory stays bounded."""

    path = _valid_oversized_fixture(tmp_path, 1024 * 1024)
    real_stat = type(path).stat
    real_open = type(path).open
    read_sizes = []

    class SmallStat:
        st_size = 10

    class CountingHandle:
        def __init__(self, handle):
            self._handle = handle

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self._handle.close()

        def read(self, size=-1):
            data = self._handle.read(size)
            read_sizes.append(len(data))
            return data

    monkeypatch.setattr(type(path), "stat", lambda self, **k: SmallStat() if self == path else real_stat(self, **k))
    monkeypatch.setattr(type(path), "open", lambda self, *a, **k: CountingHandle(real_open(self, *a, **k)))

    with pytest.raises(SyntheticFixtureError, match="larger than the allowed size"):
        SyntheticFixtureDictionaryProvider(path)
    assert read_sizes and sum(read_sizes) <= MAX_FIXTURE_BYTES + 1


def test_duplicate_json_keys_are_rejected(tmp_path):
    text = SYNTHETIC_FIXTURE_PATH.read_text(encoding="utf-8")
    licence_line = '"license": "CC0-1.0 (synthetic test data, not a real dictionary)",'
    assert licence_line in text
    path = tmp_path / "fixture.json"
    path.write_text(
        text.replace(licence_line, '"license": "CC-BY-SA-4.0",\n  ' + licence_line), encoding="utf-8"
    )

    with pytest.raises(SyntheticFixtureError, match="duplicate JSON keys"):
        SyntheticFixtureDictionaryProvider(path)


@pytest.mark.parametrize(
    "name,content",
    [
        ("invalid utf-8", b'{"fixture": "\xff\xfe"}'),
        ("truncated json", SYNTHETIC_FIXTURE_PATH.read_bytes()[:500]),
        ("not json", b"not a fixture"),
        ("deep nesting", b"[" * 32000 + b"]" * 32000),
        ("huge integer", b'{"version": ' + b"9" * 5000 + b"}"),
    ],
    ids=lambda value: value if isinstance(value, str) else "",
)
def test_unreadable_content_fails_with_the_fixture_error_only(tmp_path, name, content):
    path = tmp_path / "secret-location" / "fixture.json"
    path.parent.mkdir()
    path.write_bytes(content)

    with pytest.raises(SyntheticFixtureError) as caught:
        SyntheticFixtureDictionaryProvider(path)
    assert "secret-location" not in str(caught.value)
    assert caught.value.__cause__ is None and caught.value.__suppress_context__


@pytest.mark.parametrize("kind", ["missing", "directory"])
def test_missing_or_unreadable_path_fails_without_leaking_it(tmp_path, kind):
    path = tmp_path / "secret-location" / "fixture.json"
    if kind == "directory":
        path.mkdir(parents=True)

    with pytest.raises(SyntheticFixtureError, match="could not be read") as caught:
        SyntheticFixtureDictionaryProvider(path)
    assert "secret-location" not in str(caught.value)


def test_returned_entries_cannot_mutate_the_provider():
    fixture = SyntheticFixtureDictionaryProvider()
    fixture.entries[0].senses[0].translations["de"] = ("x",)
    fixture.lookup("en", "run", "")[0].senses[0].translations["de"] = ("y",)

    assert fixture.lookup("en", "run", "")[0].senses[0].translations["de"] == ("laufen", "rennen")
    assert fixture.canonical_digest() == CANONICAL_DIGEST


# --- behaviour through the shared DictionaryService (from #83 B-3A) ----------


@pytest.mark.parametrize(
    "language,word,sentence,lemma,pos,chinese,cross",
    [
        ("en", "runs", "She runs to the station every morning.", "run", "verb", "跑", "laufen"),
        ("en", "ran", "They ran a small bakery.", "run", "verb", "经营", "führen"),
        ("en", "better", "", "good", "adjective", "好的", "gut"),
        ("en", "Tenants", "", "tenant", "noun", "租户", "Mieter"),
        ("de", "geht", "", "gehen", "verb", "走", "to go"),
        ("de", "Häuser", "", "Haus", "noun", "房子", "house"),
        ("de", "sprach", "", "sprechen", "verb", "说", "to speak"),
    ],
)
def test_words_and_inflections_resolve_with_meanings_and_examples(
    synthetic, language, word, sentence, lemma, pos, chinese, cross
):
    result = synthetic.lookup(language, word, sentence, include_inflections=True)

    assert (result.status, result.lemma, result.part_of_speech) == ("found", lemma, pos)
    assert chinese in result.explanations.chinese.value
    assert cross in result.explanations.cross_language.value
    assert result.explanations.monolingual.status == "available"
    assert result.examples
    assert result.inflections_status == "available"
    assert result.pronunciations == []
    assert result.source_attribution[0].source == "Language AI synthetic fixture"
    assert "synthetic" in result.source_attribution[0].license


def test_context_selects_the_sense_used_in_the_sentence(synthetic):
    river = synthetic.lookup("en", "bank", "We sat on the river bank.")
    money = synthetic.lookup("en", "bank", "I opened an account at the bank.")
    bench = synthetic.lookup("de", "Bank", "Wir sitzen auf der Bank im Park.")

    assert "河岸" in river.explanations.chinese.value
    assert "银行" in money.explanations.chinese.value
    assert "长椅" in bench.explanations.chinese.value


def test_a_multi_sense_word_without_context_is_ambiguous(synthetic):
    assert synthetic.lookup("en", "run", "").status == "ambiguous"


def test_a_form_shared_by_two_lemmas_lists_both(synthetic):
    result = synthetic.lookup("en", "leaves", "He leaves the office at six.")

    assert set(result.lemma_candidates) == {"leaf", "leave"}


def test_phrases_separable_verbs_and_unknown_words(synthetic):
    phrase = synthetic.lookup("en", "take part in", "Many students take part in the debate.")
    separable = synthetic.lookup("de", "steht auf", "Er steht um sieben Uhr auf.")
    unknown = synthetic.lookup("de", "Quantencomputer", "")

    assert (phrase.status, phrase.lemma) == ("found", "take part in")
    assert (separable.status, separable.lemma) == ("found", "aufstehen")
    assert unknown.status == "not_found"


def test_languages_never_cross(synthetic):
    assert synthetic.lookup("de", "run", "").status == "not_found"
    assert synthetic.lookup("en", "gehen", "").status == "not_found"


def test_no_tts_fallback_is_offered():
    entry = SyntheticFixtureDictionaryProvider().entries[0]

    assert NoPronunciationProvider().options(entry) == []
