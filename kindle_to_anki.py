#!/usr/bin/env python3
"""
kindle_to_anki.py - makes Lapis cards from the words saved in a Kindle's Vocabulary Builder.
On Windows, double-click "Kindle to Anki.bat". See README.md.
"""
import argparse
import base64
import concurrent.futures
import copy
import hashlib
import html
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request

import audio
import dictionaries
import kindle
import sentences

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG = os.path.join(HERE, "config.json")
DONE = os.path.join(HERE, "done.json")
DEFAULT_CONFIG = {
    "deck": "Mining Deck",
    "note_type": "Lapis",
    "fields": {
        "Expression": "{expression}",
        "ExpressionFurigana": "{furigana}",
        "ExpressionReading": "{reading}",
        "ExpressionAudio": "{audio}",
        "MainDefinition": "{definition}",
        "Sentence": "{sentence}",
        "Glossary": "{glossary}",
        "PitchPosition": "{pitch_position}",
        "PitchCategories": "{pitch_categories}",
        "Frequency": "{frequency}",
        "FreqSort": "{freq_sort}",
        "MiscInfo": "{book}",
    },
    "tags": ["kindle"],
    "skip_words_in": "deck:*",
    "word_fields": ["Expression", "Word", "Vocab", "Vocabulary", "Term", "Japanese", "Front"],
    "no_definition_tag": "no_definition",
    "no_audio_tag": "no_audio",
    "check_reading_tag": "check_reading",
    "flag_missing": 1,
    "dictionaries_folder": "dictionaries",
    "audio_sources": ["local", "jpod101", "jpod101-alt", "lingualibre", "forvo"],
    "forvo_key": "",
    "anki_connect": "http://127.0.0.1:8765",
    "start_anki": True,
}
RED, GREEN, DIM, OFF = "\033[91m", "\033[92m", "\033[90m", "\033[0m"


class Stop(Exception):
    """Something the user has to see to; its text says what."""


# ---------------------------------------------------------------------------
# files
# ---------------------------------------------------------------------------
def write_json(path, data):
    """Through a .tmp file: stopped halfway, the old file is still whole."""
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(path + ".tmp", path)


def load_config():
    path = CONFIG
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    if not os.path.exists(path):
        write_json(path, cfg)
        return cfg
    try:
        with open(path, encoding="utf-8-sig") as f:
            cfg.update(json.load(f))
    except ValueError as e:
        raise Stop(f"config.json has a typing mistake: {e}\n(In a path, write \\\\ or / instead of \\.)")
    return cfg


def load_done():
    try:
        with open(DONE, encoding="utf-8") as f:
            return set(json.load(f))
    except FileNotFoundError:
        return None


# ---------------------------------------------------------------------------
# Anki
# ---------------------------------------------------------------------------
class AnkiError(Exception):
    pass


def anki(cfg, action, **params):
    req = json.dumps({"action": action, "version": 6, "params": params}).encode()
    with urllib.request.urlopen(urllib.request.Request(cfg["anki_connect"], req), timeout=60) as r:
        resp = json.loads(r.read())
    if resp.get("error"):
        raise AnkiError(resp["error"])
    return resp.get("result")


def _anki_answers(cfg):
    try:
        anki(cfg, "version")
        return True
    except OSError:
        return False


def open_anki(cfg):
    """Makes sure Anki is there, starting it when it isn't, and that the deck and note type are."""
    if not _anki_answers(cfg):
        exe = next((p for p in (os.path.join(os.environ.get(v, ""), *rest, "Anki", "anki.exe") for v, rest in
                                (("LOCALAPPDATA", ["Programs"]), ("ProgramFiles", []))) if os.path.exists(p)), None)
        if cfg["start_anki"] and exe:
            print("Starting Anki...")
            subprocess.Popen([exe], close_fds=True)
            end = time.time() + 60
            while not _anki_answers(cfg):
                if time.time() > end:
                    raise Stop("Anki was started, but AnkiConnect doesn't answer. Choose your profile if Anki asks for "
                               "one,\nand check that the AnkiConnect add-on (2055492159) is installed.")
                time.sleep(0.5)
        else:
            raise Stop("Anki isn't open (or doesn't have the AnkiConnect add-on, 2055492159). Open it and run this again.")
    if cfg["note_type"] not in anki(cfg, "modelNames"):
        raise Stop(f'Anki has no note type "{cfg["note_type"]}". Lapis: https://github.com/donkuri/lapis/releases')
    have = anki(cfg, "modelFieldNames", modelName=cfg["note_type"])
    wrong = [f for f in cfg["fields"] if f not in have]
    if wrong:
        raise Stop(f'The note type "{cfg["note_type"]}" has no field {", ".join(wrong)}: correct "fields" in config.json.\n'
                   f'Its fields are: {", ".join(have)}')
    if cfg["deck"] not in anki(cfg, "deckNames"):
        anki(cfg, "createDeck", deck=cfg["deck"])
        print(f'Made the deck "{cfg["deck"]}".')


def note_of(cfg, fields, tags=()):
    # duplicates are looked for in the whole collection: a card may have been moved to another deck
    return {"deckName": cfg["deck"], "modelName": cfg["note_type"], "fields": fields, "tags": list(tags),
            "options": {"allowDuplicate": False, "duplicateScope": "collection"}}


def fill(cfg, values):
    return {f: re.sub(r"\{(\w+)\}", lambda m: values.get(m.group(1), m.group(0)), t) for f, t in cfg["fields"].items()}


def plain_word(value):
    """A card's field -> the word in it, without HTML and furigana (食[た]べる, <ruby>); "" when it's something else"""
    v = re.sub(r"<(rt|rp)\b.*?</\1>|<[^>]*>|\[[^\]]*\]", "", value, flags=re.S)
    v = re.sub(r"\s+", "", html.unescape(v))
    return v if len(v) <= 20 and re.search(r"[ぁ-ヿ㐀-鿿々]", v) else ""


def words_in_other_decks(cfg, dicts):
    """The words of the cards that aren't the note type made here, such as Kaishi's -> {word: its note type}"""
    if not cfg["skip_words_in"]:
        return {}
    ids = anki(cfg, "findNotes", query=f'({cfg["skip_words_in"]}) -"note:{cfg["note_type"]}"')
    out = {}
    for i in range(0, len(ids), 500):
        for note in anki(cfg, "notesInfo", notes=ids[i:i + 500]):
            fields = note.get("fields") or {}
            field = next((f for f in cfg["word_fields"] if f in fields), None)
            word = plain_word(fields[field]["value"]) if field else ""
            if word:
                out.setdefault(word, note["modelName"])
    for word in [w for w in out if dictionaries.is_kana(w)]:  # a card for きれい is one for 綺麗, unless it could be another word
        w = dicts.resolve(word, word)
        if w.found and not w.unsure:
            out.setdefault(w.expression, out[word])
    return out


def flag(cfg, note_id):
    """-> True when the note's cards got their flag"""
    try:
        for card in anki(cfg, "findCards", query=f"nid:{note_id}"):
            res = anki(cfg, "setSpecificValueOfCard", card=card, keys=["flags"], newValues=[cfg["flag_missing"]],
                       warning_check=True)
            if any(r is not True for r in res or []):  # e.g. open in the Browse window
                return False
        return True
    except AnkiError:
        return False


# ---------------------------------------------------------------------------
# cards
# ---------------------------------------------------------------------------
def sentence_html(dicts, item):
    """The sentence the word was looked up in, with the word in bold."""
    text, w = item["sentence"], item["w"]
    at = sentences.find(text, item["word"], dicts.spellings(w), w.reading, w.rules)
    if not at:  # not to be found, so which sentence it was isn't known: all of the text
        return html.escape(text, quote=False).replace("\n", "<br>")
    lo, hi = sentences.around(text, *at)
    a, b, c = (html.escape(t.replace("\n", ""), quote=False) for t in (text[lo:at[0]], text[at[0]:at[1]], text[at[1]:hi]))
    return f"{a}<b>{b}</b>{c}"


def card_values(dicts, item):
    w = item["w"]
    main, everything = dicts.definitions(w)
    pos, cats = dicts.pitch(w)
    freq, sort = dicts.frequency(w)
    return {"expression": w.expression, "reading": w.reading, "furigana": dictionaries.furigana(w.expression, w.reading),
            "definition": main, "glossary": everything, "sentence": sentence_html(dicts, item),
            "pitch_position": pos, "pitch_categories": cats, "frequency": freq, "freq_sort": sort, "audio": "",
            "book": html.escape(item["book"] or "", quote=False)}


def choose_first_run(new):
    """The first time, a Kindle can hold years of words. -> the ones to make cards of"""
    print(f"\nThis is the first run, and the Kindle has {len(new)} words.\n"
          "  Enter          make cards of all of them\n"
          "  a number       only that many of the newest; the older ones are left out from now on\n"
          "  0              none: only words you look up from now on")
    while True:
        a = input("> ").strip()
        if not a:
            return new
        if a.isdigit():
            return new[-int(a):] if int(a) else []


def run(args):
    cfg = load_config()
    folder = os.path.expanduser(cfg["dictionaries_folder"])
    folder = folder if os.path.isabs(folder) else os.path.join(HERE, folder)

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        words = kindle.read(kindle.fetch(tmp, args.vocab))
    saved = load_done()
    done = saved or set()
    new = [x for x in words if x["id"] not in done]
    print(f"{len(words)} Japanese words, {len(new)} new")
    if not new:
        return

    dicts = dictionaries.Dictionaries(folder)
    if not dicts.terms:
        raise Stop(f"No dictionary with definitions. Put Yomitan dictionary .zip files (not extracted) in\n  {folder}\n"
                   "and run this again. Jitendex: https://jitendex.org")
    for label, titles in dicts.describe():
        print(f"{DIM}{label}: {titles}{OFF}")
    online = not args.dry_run or _anki_answers(cfg)
    if not args.dry_run:
        open_anki(cfg)
    elif not online:
        print("Anki isn't open, so words that already have a card are listed too.")
    if saved is None and len(new) > 30 and not args.dry_run and sys.stdin.isatty():
        chosen = choose_first_run(new)
        done |= {x["id"] for x in new} - {x["id"] for x in chosen}
        write_json(DONE, sorted(done))
        new = chosen
        if not new:
            print("Nothing to add now.")
            return

    # 食べ and 食べた are two words to the Kindle, but one card
    by_word = {}
    for x in new:
        x["w"] = dicts.resolve(x["word"], x["stem"], x["sentence"])
        by_word.setdefault(x["w"].expression, []).append(x)
    items = [dict(xs[-1], ids=[x["id"] for x in xs]) for xs in by_word.values()]

    if online:
        notes = [note_of(cfg, fill(cfg, {"expression": x["w"].expression})) for x in items]
        free = anki(cfg, "canAddNotes", notes=notes)
        skipped = {}  # where the cards are -> the words
        for x, ok in zip(items, free):
            if not ok:
                skipped.setdefault(cfg["note_type"], []).append(x)
        items = [x for x, ok in zip(items, free) if ok]
        others = words_in_other_decks(cfg, dicts) if items else {}
        for x in items:
            hit = next((others[s] for s in dicts.spellings(x["w"]) if s in others), None) if others else None
            if hit:
                skipped.setdefault(hit, []).append(x)
        gone = {id(x) for xs in skipped.values() for x in xs}
        items = [x for x in items if id(x) not in gone]
        for where, xs in skipped.items():
            print(f"{len(xs)} already in Anki ({where}), skipped: {DIM}{'、'.join(x['w'].expression for x in xs)}{OFF}")
            done.update(i for x in xs for i in x["ids"])
        if not args.dry_run:
            write_json(DONE, sorted(done))

    added = red = later = 0
    unflagged = []
    print()
    pool = concurrent.futures.ThreadPoolExecutor(8)
    try:
        sounds = [pool.submit(audio.fetch, cfg["audio_sources"], x["w"].expression, x["w"].reading, print,
                              cfg["forvo_key"]) for x in items]
        for x, sound in zip(items, sounds):
            w = x["w"]
            label = w.expression + (f"【{w.reading}】" if w.reading and w.reading != w.expression else "")
            try:
                clip = sound.result()
            except audio.Offline:
                print(f"{RED}  {label}: no audio site could be reached, so it is left for the next run{OFF}")
                later += 1
                continue
            values = card_values(dicts, x)
            if clip:
                data, ext, source = clip
                name = f"kindle_{source}_{hashlib.md5((w.expression + '|' + w.reading).encode()).hexdigest()[:12]}.{ext}"
                values["audio"] = f"[sound:{name}]"
            missing = ([] if values["definition"] else ["definition"]) + ([] if clip or not cfg["audio_sources"] else ["audio"])
            tags = cfg["tags"] + [cfg[f"no_{m}_tag"] for m in missing] + ([cfg["check_reading_tag"]] if w.unsure else [])
            note = f"  {DIM}(could also be {'、'.join(dict.fromkeys(w.unsure))}){OFF}" if w.unsure else ""
            if not args.dry_run:
                try:
                    if clip:
                        anki(cfg, "storeMediaFile", filename=name, data=base64.b64encode(data).decode())
                    note_id = anki(cfg, "addNote", note=note_of(cfg, fill(cfg, values), [t for t in tags if t]))
                except AnkiError as e:
                    if "duplicate" not in str(e).lower():
                        print(f"{RED}  {label}: Anki refused it ({e}){OFF}")
                        later += 1
                        continue
                    print(f"  {label}: already has a card")
                    done.update(x["ids"])
                    write_json(DONE, sorted(done))
                    continue
                if missing and cfg["flag_missing"] and not flag(cfg, note_id):
                    unflagged.append((note_id, label))
                done.update(x["ids"])
                write_json(DONE, sorted(done))
            added += 1
            red += bool(missing)
            print((f"{RED}! {label}: no {' and no '.join(missing)}{OFF}" if missing else f"{GREEN}+{OFF} {label}") + note)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    for note_id, label in unflagged:  # Anki had the card open in an editor: one more try
        if not flag(cfg, note_id):
            print(f"{RED}  {label} could not be flagged (is it open in Anki's Browse window?); it has its tag{OFF}")
    print(f"\n{'Would add' if args.dry_run else 'Added'} {added}" + (f", {red} of them flagged red" if red else "")
          + (f"; {later} left for the next run" if later else ""))


def japanese_console():
    """The classic Windows console shows ? for Japanese unless it has a Japanese font, and only offers those with the
    Japanese code page. (Windows Terminal and VS Code find a font themselves.)"""
    if os.environ.get("WT_SESSION") or os.environ.get("TERM_PROGRAM"):
        return
    import ctypes
    from ctypes import wintypes

    class FontInfo(ctypes.Structure):  # CONSOLE_FONT_INFOEX
        _fields_ = [("cbSize", wintypes.ULONG), ("nFont", wintypes.DWORD), ("size", wintypes._COORD),
                    ("family", wintypes.UINT), ("weight", wintypes.UINT), ("face", wintypes.WCHAR * 32)]

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.GetStdHandle.argtypes, k.GetStdHandle.restype = [wintypes.DWORD], wintypes.HANDLE
    k.GetConsoleMode.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    for f in (k.GetCurrentConsoleFontEx, k.SetCurrentConsoleFontEx):
        f.argtypes = [wintypes.HANDLE, wintypes.BOOL, ctypes.POINTER(FontInfo)]
    out = k.GetStdHandle(-11 & 0xFFFFFFFF)
    if not k.GetConsoleMode(out, ctypes.byref(wintypes.DWORD())):
        return  # going to a file
    k.SetConsoleOutputCP(932)
    info = FontInfo(cbSize=ctypes.sizeof(FontInfo))
    k.GetCurrentConsoleFontEx(out, False, ctypes.byref(info))
    height = max(info.size.Y, 18)
    for face in ("MS Gothic", "BIZ UDGothic", "NSimSun"):
        font = FontInfo(cbSize=ctypes.sizeof(FontInfo), size=wintypes._COORD(0, height), family=54, weight=400, face=face)
        k.SetCurrentConsoleFontEx(out, False, ctypes.byref(font))
        k.GetCurrentConsoleFontEx(out, False, ctypes.byref(info))
        if info.face == face:
            return


def main(argv=None):
    if os.name == "nt":
        os.system("")  # turns on colors in the Windows console
        try:
            japanese_console()
        except Exception:  # only looks: never a reason to stop
            pass
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description="Makes Lapis cards from a Kindle's Vocabulary Builder words.")
    ap.add_argument("vocab", nargs="?", default="", help="a vocab.db to read instead of looking for the Kindle")
    ap.add_argument("--dry-run", action="store_true", help="show what would be added, without changing anything")
    try:
        run(ap.parse_args(argv))
        return 0
    except (Stop, kindle.KindleError, AnkiError) as e:
        print(f"\n{RED}{e}{OFF}")
    except OSError as e:
        print(f"\n{RED}Stopped: {e}{OFF}\nCards made so far are kept; run this again to go on.")
    except KeyboardInterrupt:
        print("\nStopped. Cards made so far are kept; run this again to go on.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
