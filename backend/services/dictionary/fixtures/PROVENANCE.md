# Synthetic EN/DE dictionary fixture: provenance and licence

File: `cloud_synthetic_en_de.json` (15 entries: 8 English, 7 German).

SHA-256: `c10ab22f9ac3ea70792e4caa10f5b7ff386b98ba3cb1588a1b1f9b72f930674b`

## Authorship

The project wrote every entry by hand as test data: lemmas, parts of speech,
forms, definitions, example sentences, and Chinese and cross-language
translations. The fixture is not a real dictionary. It contains no data taken
from Wiktionary, Wiktextract/Kaikki, WordNet, CC-CEDICT, dict.cc, Duden, Oxford
or any other third-party dictionary. Definitions are short paraphrases. They
have no pronunciations, IPA, audio, etymologies or source citations.
`source_url` is a placeholder on the reserved `.invalid` domain.

## Licence

CC0-1.0. To the extent possible under law, the authors dedicate this fixture
to the public domain
(<https://creativecommons.org/publicdomain/zero/1.0/>). The `license` field
inside the file says the same thing.

## Origin

- First authored in Phase 8 B-3A, commit
  `2b65c6738feebc8dbe766bbf53b053bcaf8dd0ae`, branch
  `claude/p8-b3-cloud-dictionary-chunks` (PR #83). That branch is frozen and
  will not be merged.
- Ported to `main` for V2-11 / P-1. The file is byte-identical to the blob at
  #83 head `c89b94bf5c49f045e3c67444e729577129e92a28`, and the SHA-256 above
  matches that blob.

## Generator and loader

The file has no generator script, because it was written by hand. The loader
is `services/dictionary/synthetic_fixture.py`. It validates the schema, size,
language tags, unique headwords and forms on every load. It also builds a
deterministic canonical digest. `tests/test_synthetic_dictionary_fixture.py`
pins both the file hash and that digest.

To change the fixture:

1. Edit the file by hand. Never copy text from a real dictionary.
2. Update the hash above and in the test.
3. Explain the change in the commit.

## Known linguistic simplifications

- `Mieterin` appears in the forms of `Mieter`. It is really the feminine
  counterpart noun, not an inflection. The entry stays unchanged so the file
  remains byte-identical to its origin.
- `Bänke` (bench) and `Banken` (bank) are both forms of the single German
  `Bank` entry, which has two senses.
