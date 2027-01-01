"""
kindle.py - gets vocab.db (Vocabulary Builder's words) off the Kindle and reads it.

Older Kindles are a USB drive; newer ones (and the Scribe) are a "portable device" (MTP) without a drive letter, which
only Windows' own shell can read: copy_from_mtp.ps1 does that. The Kindle's file is only ever copied, never changed.
"""
import glob
import os
import re
import shutil
import sqlite3
import string
import subprocess
import time

HERE = os.path.dirname(os.path.abspath(__file__))
VOCAB = os.path.join("system", "vocabulary", "vocab.db")


class KindleError(Exception):
    pass


def _drives():
    if os.name == "nt":
        return [f"{c}:\\" for c in string.ascii_uppercase[2:]]
    return glob.glob("/Volumes/*") + glob.glob("/media/*/*") + glob.glob("/run/media/*/*")


def _copy(src, folder):
    dest = os.path.join(folder, "vocab.db")
    for end in ("", "-wal", "-journal"):  # with what the Kindle hadn't written into it yet
        if os.path.exists(src + end):
            shutil.copyfile(src + end, dest + end)
    return dest


def _from_mtp(folder):
    if os.name != "nt":
        return None, ""
    r = subprocess.run(["powershell", "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass", "-File",
                        os.path.join(HERE, "copy_from_mtp.ps1"), "-Dest", folder],
                       capture_output=True, text=True, errors="replace", timeout=180)
    path = os.path.join(folder, "vocab.db")
    if r.returncode == 0 and os.path.exists(path):
        return path, ""
    return None, {2: "none", 3: "hidden"}.get(r.returncode, (r.stderr or r.stdout).strip()[-300:])


def fetch(folder, given="", log=print):
    """Copies vocab.db into folder -> the copy's path."""
    if given:
        if os.path.isdir(given):
            given = os.path.join(given, VOCAB)
        if not os.path.exists(given):
            raise KindleError(f"There is no file {given}")
        return _copy(given, folder)
    for d in _drives():
        if os.path.exists(os.path.join(d, VOCAB)):
            log(f"Kindle found ({d})")
            return _copy(os.path.join(d, VOCAB), folder)
    path, why = _from_mtp(folder)
    if path:
        log("Kindle found")
        return path
    own = os.path.join(HERE, "vocab.db")
    if os.path.exists(own):
        log("No Kindle found: using the vocab.db in this folder, from "
            + time.strftime("%Y-%m-%d %H:%M", time.localtime(os.path.getmtime(own))))
        return _copy(own, folder)
    if why == "hidden":
        raise KindleError("The Kindle is connected, but it doesn't show its vocab.db to the PC.\n"
                          "Is Vocabulary Builder on, with a word in it? If so, this model or firmware hides its\n"
                          "system folder. (A vocab.db you get another way can be dropped onto the .bat file.)")
    raise KindleError("No Kindle found. Plug it in with a USB cable that carries data, unlock it, and run this again."
                      + (f"\n({why})" if why not in ("", "none") else ""))


def read(path):
    """The Japanese words -> [{id, word, stem, sentence, book, time}], oldest lookup first. A word that was looked up
    more than once has its latest sentence."""
    db = sqlite3.connect(path)
    try:
        rows = db.execute("""
            select w.id, w.word, w.stem, l.usage, b.title, coalesce(l.timestamp, w.timestamp, 0) as at
            from WORDS w left join LOOKUPS l on l.word_key = w.id left join BOOK_INFO b on b.id = l.book_key
            where w.lang like 'ja%' order by at""").fetchall()
    except sqlite3.DatabaseError as e:
        raise KindleError(f"vocab.db could not be read ({e}). Unplug the Kindle, plug it in again and retry.")
    finally:
        db.close()
    out = {}
    for id_, word, stem, usage, book, at in rows:
        old = out.pop(id_, None)
        if word or stem:
            out[id_] = {"id": id_, "word": (word or stem).strip(), "stem": (stem or "").strip(),
                        "sentence": re.sub(r"[\r\n]+", "\n", usage or "").strip() or (old or {}).get("sentence", ""),
                        "book": book or (old or {}).get("book", ""), "time": at}
    return list(out.values())
