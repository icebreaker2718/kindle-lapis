# Kindle to Lapis



Note from me (icebreaker):
I made this with claude for personal use and am not currently supporting it beyond what I need for my own use. I make no promises about any kind of functionality. 


Turns the Japanese words you look up on a Kindle into [Lapis](https://github.com/donkuri/lapis) Anki cards. Plug the Kindle in, double-click **Kindle to Anki.bat**, done.

Each card gets the word with furigana, its definition, pitch accent and frequency from your own Yomitan dictionaries, a recording of the word, and the sentence and book you found it in.

## Setup (once)

1. Install [Python 3.10+](https://www.python.org/downloads/). Nothing else needs installing.
2. In Anki, install the **AnkiConnect** add-on (`2055492159`) and the Lapis note type.
3. Put your Yomitan `.zip` files in `dictionaries/`, without extracting them.
4. On the Kindle, turn on **Vocabulary Builder** in the reading settings.

## Use

Connect the Kindle by USB, unlock it and run **Kindle to Anki.bat**. Anki is started if it isn't open. The first run indexes your dictionaries and asks how many of the Kindle's older words you want.

- Words that already have a card in any of your decks are skipped, also in decks with another note type (Kaishi 1.5k, Core 2k...). A word is handled once, so a card you delete doesn't come back (delete `done.json` to start over).
- A word without a definition or audio is still added, with a **red flag** and the tag `no_definition` or `no_audio`.
- The Kindle doesn't save readings. The most common one is used, and when another is about as likely (方: ほう / かた) the card gets the tag `check_reading`.
- If no audio site can be reached, the words wait for the next run.

If the Kindle can't be found, you can drop a `vocab.db` file onto the `.bat`. `python kindle_to_anki.py --dry-run` shows what would be added without changing anything.

## Changing dictionaries

Add, remove or replace zips in `dictionaries/`; the next run notices. The kind of each is detected. The main definition comes from the first dictionary that has the word, and Lapis's glossary shows all of them. Jitendex goes first unless you number the files: `1 Daijirin.zip`, `2 jitendex.zip`.

## Settings

`config.json` is made on the first run.

| Setting | |
|---|---|
| `deck`, `note_type`, `fields`, `tags` | where cards go and what fills them |
| `dictionaries_folder` | another folder to use (write `/`, not `\`) |
| `skip_words_in` | an Anki search for the other cards whose words are skipped: `deck:*` is every deck, `"deck:Kaishi 1.5k"` only that one, empty for none |
| `word_fields` | the fields those cards may have their word in, first match wins |
| `audio_sources` | tried in order: `local` ([Local Audio Server](https://github.com/yomidevs/local-audio-yomichan), if running), `jpod101`, `jpod101-alt`, `lingualibre`, `forvo` (needs `forvo_key`), or a URL with `{term}` and `{reading}` |
| `flag_missing` | flag color: 1 is red, 0 is off |
| `start_anki` | start Anki when it isn't open |

## Files

`kindle_to_anki.py` main program and cards · `kindle.py`, `copy_from_mtp.ps1` getting and reading `vocab.db` · `dictionaries.py` lookups, pitch, frequency · `deinflect.py` conjugated words · `sentences.py` the sentence a word is in · `yomitan.py` dictionary format · `audio.py` recordings · `tests/test_all.py` tests
