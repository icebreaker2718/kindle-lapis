"""
dictionaries.py - the Yomitan zips in the dictionaries folder: definitions, pitch accent, frequency, and finding which
dictionary word a Kindle lookup is.

A zip is indexed into a small SQLite file in cache/ the first time it is used, so later runs start at once.
"""
import hashlib
import json
import os
import re
import sqlite3

import deinflect
import yomitan

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE_DIR = os.path.join(HERE, "cache")
INDEX_VERSION = 1  # raise it when a table below changes
NO_RANK = 9999999  # like Yomitan: sorts words without a frequency last


def to_hira(s):
    return "".join(chr(ord(c) - 0x60) if 0x30A1 <= ord(c) <= 0x30F6 else c for c in s or "")


def is_kana(s):
    return bool(s) and all(0x3040 <= ord(c) <= 0x30FF for c in s)


# ---------------------------------------------------------------------------
# index cache
# ---------------------------------------------------------------------------
def _cache_path(zip_path):
    st = os.stat(zip_path)
    tag = hashlib.md5(f"{os.path.abspath(zip_path)}|{st.st_size}|{int(st.st_mtime)}|{INDEX_VERSION}"
                      .encode()).hexdigest()[:12]
    return os.path.join(CACHE_DIR, tag + ".sqlite")


class _Indexed:
    """A Yomitan zip and its index: (kind, title, css) in table info, the rest per kind."""

    def __init__(self, zip_path, log):
        self.path = zip_path
        cache = _cache_path(zip_path)
        if not os.path.exists(cache):
            self._make(cache, log)
        self.db = sqlite3.connect(cache)
        self.kind, self.title, self.css = self.db.execute("select kind, title, css from info").fetchone()

    def _make(self, cache, log):
        name = os.path.basename(self.path)
        kind = yomitan.dictionary_kind(self.path)
        title = yomitan.read_index(self.path).get("title") or os.path.splitext(name)[0]
        if kind != "unknown":
            log(f"  Indexing {name} (only the first time)...")
        os.makedirs(CACHE_DIR, exist_ok=True)
        tmp = cache + ".tmp"
        if os.path.exists(tmp):
            os.remove(tmp)
        db = sqlite3.connect(tmp)
        db.execute("create table info (kind text, title text, css text)")
        db.execute("insert into info values (?,?,?)", (kind, title, yomitan.read_styles(self.path)))
        if kind == "terms":
            db.execute("create table t (expr text, reading text, hira text, seq integer, tags text, rules text,"
                       " score real, redirect integer, gloss text)")
            db.executemany("insert into t values (?,?,?,?,?,?,?,?,?)", self._terms())
            for col in ("expr", "hira", "seq"):
                db.execute(f"create index t_{col} on t({col})")
        elif kind == "pitch":
            db.execute("create table p (expr text, hira text, positions text)")
            db.executemany("insert into p values (?,?,?)", self._pitches())
            db.execute("create index p_expr on p(expr)")
        elif kind == "freq":
            db.execute("create table f (expr text, hira text, value integer, display text)")
            db.executemany("insert into f values (?,?,?,?)", self._freqs())
            db.execute("create index f_expr on f(expr)")
        db.commit()
        db.close()
        os.replace(tmp, cache)

    def _terms(self):
        for expr, reading, tags, rules, score, glossary, seq, _ in yomitan.iter_terms(self.path):
            reading = reading or expr
            yield (expr, reading, to_hira(reading), seq if isinstance(seq, int) else 0, tags or "", rules or "",
                   score if isinstance(score, (int, float)) else 0, int(yomitan.is_redirect(glossary)),
                   json.dumps(glossary, ensure_ascii=False))

    def _pitches(self):
        for expr, mode, data in yomitan.iter_meta(self.path):
            if mode != "pitch" or not isinstance(data, dict):
                continue
            out = []
            for p in data.get("pitches", []):
                v = p.get("position")
                if isinstance(v, int):
                    out.append(v)
                elif isinstance(v, str) and re.fullmatch(r"[HL]+", v):  # the "LHHL" form
                    out.append(next((i for i in range(1, len(v)) if v[i - 1:i + 1] == "HL"), 0))
            if out:
                yield expr, to_hira(data.get("reading") or expr), json.dumps(out)

    def _freqs(self):
        for expr, mode, v in yomitan.iter_meta(self.path):
            if mode != "freq":
                continue
            reading, display = "", None
            if isinstance(v, dict) and "frequency" in v:
                reading, v = v.get("reading") or "", v["frequency"]
            if isinstance(v, dict):
                display, v = v.get("displayValue"), v.get("value")
            if isinstance(v, str):  # "123" or "123 (N3)"
                display = display or v
                m = re.search(r"\d+", v)
                v = int(m.group()) if m else None
            if isinstance(v, (int, float)):
                yield expr, to_hira(reading), int(v), str(display or int(v))

    # -- lookups ------------------------------------------------------------
    def rows(self, column, value):
        """[(expr, reading, hira, seq, tags, rules, score, redirect, gloss)]"""
        return self.db.execute(f"select * from t where {column} = ?", (value,)).fetchall()

    def entries(self, expression, reading):
        """This word's entries, best first -> [(tags, glossary)]"""
        rows = [r for r in self.rows("expr", expression) if r[2] == to_hira(reading)]
        real = [r for r in rows if not r[7]]
        if not real:  # only "see ..." entries: what they point at
            seqs = {abs(r[3]) for r in rows if r[3]}
            real = [t for s in seqs for t in self.rows("seq", s) if not t[7]][:1]
        real.sort(key=lambda r: -r[6])
        return [(r[4], json.loads(r[8])) for r in real]

    def positions(self, expression, reading):
        for e in dict.fromkeys((expression, reading)):
            out = []
            for hira, pos in self.db.execute("select hira, positions from p where expr = ?", (e,)):
                if hira == to_hira(reading):
                    out += [x for x in json.loads(pos) if x not in out]
            if out:
                return out
        return []

    def frequency(self, expression, reading):
        """-> (rank, how the dictionary writes it) or None"""
        rows = self.db.execute("select hira, value, display from f where expr = ?", (expression,)).fetchall()
        rows = [(v, d) for h, v, d in rows if not h or h == to_hira(reading)]
        return min(rows) if rows else None


# ---------------------------------------------------------------------------
# the folder
# ---------------------------------------------------------------------------
def _order(name):
    """Definitions: files that start with a number first, in that order, then Jitendex / JMdict, then the rest."""
    m = re.match(r"\d+", name)
    if m:
        return 0, int(m.group()), name.lower()
    return (1 if re.search(r"jitendex|jmdict", name, re.I) else 2), 0, name.lower()


class Word:
    def __init__(self, expression, reading="", rules=(), found=False, unsure=()):
        self.expression, self.reading, self.rules, self.found = expression, reading, rules, found
        self.unsure = unsure  # other readings (or words, for a kana lookup) that it could just as well be


class Dictionaries:
    def __init__(self, folder, log=print):
        self.terms, self.pitches, self.freqs = [], [], []
        used = set()
        for name in sorted(os.listdir(folder), key=_order) if os.path.isdir(folder) else []:
            if not name.lower().endswith(".zip"):
                continue
            path = os.path.join(folder, name)
            try:
                d = _Indexed(path, log)
            except Exception as e:  # one broken zip shouldn't stop the others
                log(f"  {name} could not be read, so it is not used ({e})")
                continue
            used.add(os.path.basename(_cache_path(path)))
            if d.kind == "unknown":
                log(f"  {name} is not a term, pitch accent or frequency dictionary, so it is not used")
                continue
            {"terms": self.terms, "pitch": self.pitches, "freq": self.freqs}[d.kind].append(d)
        if os.path.isdir(CACHE_DIR):  # indexes of zips that were taken out or replaced
            for n in os.listdir(CACHE_DIR):
                if n.split(".")[0] + ".sqlite" not in used:
                    try:
                        os.remove(os.path.join(CACHE_DIR, n))
                    except OSError:
                        pass

    def describe(self):
        return [(label, ", ".join(d.title for d in ds) or "none") for label, ds in
                (("Definitions", self.terms), ("Pitch accent", self.pitches), ("Frequency", self.freqs))]

    # -- which word is it ---------------------------------------------------
    def _rank(self, expression, reading, kana):
        """How common the word is. kana: when it's written in kana (JPDB lists that apart: "8447, 14㋕")."""
        for d in self.freqs:
            hit = d.frequency(expression, reading)
            if hit:
                m = re.search(r"(\d+)㋕", hit[1]) if kana else None
                return int(m.group(1)) if m else hit[0]
        return NO_RANK

    def _pick(self, d, rows, kana):
        """The likeliest of these dictionary rows -> Word."""
        best = {}  # (expression, hiragana reading) -> its row with the highest score
        for r in rows:
            k = r[0], r[2]
            if k not in best or r[6] > best[k][6]:
                best[k] = r
        rows = list(best.values())
        rows = [r for r in rows if r[6] >= 0] or rows  # without obsolete and rare forms
        ranked = sorted(((self._rank(r[0], r[1], kana), -r[6], i, r) for i, r in enumerate(rows)))
        rank, score, _, r = ranked[0]
        others = [x[3] for x in ranked[1:] if not (r[3] and x[3][3] == r[3])  # not other spellings of the same entry
                  and (x[0] <= max(rank * 10, 1000) if rank < NO_RANK else x[1] - score <= 5)]
        rules = {c for x in d.rows("expr", r[0]) if x[2] == r[2] for c in x[5].split()}
        return Word(r[0], r[1], rules, True, [x[0] if kana else x[1] for x in others])

    def _find(self, text, rules=None):
        """text as a dictionary word. rules: the word classes it must have (from deinflecting), or None."""
        ok = lambda r: rules is None or any(c.startswith(x) for c in r[5].split() for x in rules)
        for column in ("expr", "hira"):  # as written; then, for kana, as the reading of a word with kanji
            if column == "hira" and not is_kana(text):
                break
            for d in self.terms:
                rows = [r for r in d.rows(column, text if column == "expr" else to_hira(text)) if ok(r)]
                if rows:
                    return self._pick(d, rows, column == "hira")
        return None

    def resolve(self, word, stem, sentence=""):
        """The dictionary word a Kindle lookup is. stem is the Kindle's idea of its dictionary form, which isn't
        always one: then the text is deinflected here, longest match first, like Yomitan does."""
        for text in dict.fromkeys(t for t in (stem, word) if t):
            hit = self._find(text)
            if hit:
                return hit
        at = sentence.find(word)
        text = sentence[at:at + len(word) + 8] if at >= 0 else word
        for n in range(len(text), len(word) - 1, -1):  # never less than the word: 田中 isn't 田
            hits = [h for base, rules in deinflect.candidates(text[:n]) for h in [self._find(base, rules)] if h]
            if hits:  # わかった can be 分かる or 分かつ: the more common one
                return min(hits, key=lambda h: self._rank(h.expression, h.reading, is_kana(word)))
        text = stem or word
        return Word(text, text if is_kana(text) else "")

    def spellings(self, w):
        """The word and the other ways its dictionary entry writes it: 見つける, 見付ける"""
        out = {w.expression}
        for d in self.terms:
            seqs = {r[3] for r in d.rows("expr", w.expression) if r[2] == to_hira(w.reading) and r[3]}
            out |= {r[0] for s in seqs for r in d.rows("seq", s) if r[2] == to_hira(w.reading)}
        return out

    # -- what goes on the card ----------------------------------------------
    def definitions(self, w):
        """-> (HTML of the first dictionary that has the word, HTML of all of them)"""
        per = []
        for d in self.terms:
            entries = [(d.title, tags, gloss, d.css) for tags, gloss in d.entries(w.expression, w.reading)]
            if entries:
                per.append(entries)
        if not per:
            return "", ""
        return yomitan.glossary_html(per[0]), yomitan.glossary_html([e for entries in per for e in entries])

    def pitch(self, w):
        for d in self.pitches:
            pos = d.positions(w.expression, w.reading) if w.reading else []
            if pos:
                return pitch_fields(pos, w)
        return "", ""

    def frequency(self, w):
        """-> (HTML list, the harmonic mean Lapis sorts by)"""
        import html
        found = [(d.title, *hit) for d in self.freqs for hit in [d.frequency(w.expression, w.reading)] if hit]
        if not found:
            return "", str(NO_RANK) if self.freqs else ""
        items = "".join(f"<li>{html.escape(t)}: {html.escape(show)}</li>" for t, _, show in found)
        mean = round(len(found) / sum(1 / max(1, v) for _, v, _ in found))
        return f'<ul style="text-align: left;">{items}</ul>', str(mean)


# ---------------------------------------------------------------------------
# pitch accent (the categories of Yomitan's {pitch-accent-categories}) and furigana
# ---------------------------------------------------------------------------
def mora_count(kana):
    return sum(1 for c in kana if c not in "ゃゅょぁぃぅぇぉゎャュョァィゥェォヮ")


def pitch_category(position, w):
    if position == 0:
        return "heiban"
    conjugates = any(c.startswith(("v1", "v5", "vk", "vz", "adj-i")) for c in w.rules)
    if conjugates or w.reading.endswith("する"):  # "vs" alone is mostly nouns that take する
        return "kifuku"
    if position == 1:
        return "atamadaka"
    return "odaka" if position == mora_count(w.reading) else "nakadaka"


def pitch_fields(positions, w):
    span = '<span style="display:inline;"><span>[</span><span>{}</span><span>]</span></span>'
    shown = [span.format(p) for p in positions]
    text = shown[0] if len(shown) == 1 else "<ol>" + "".join(f"<li>{s}</li>" for s in shown) + "</ol>"
    return text, ",".join(dict.fromkeys(pitch_category(p, w) for p in positions))


_KANJI = "[㐀-鿿豈-﫿々ヶ]"


def furigana(expression, reading):
    """Anki's furigana format: 食[た]べる"""
    if not reading or expression == reading or not re.search(_KANJI, expression):
        return expression
    parts = re.findall(f"{_KANJI}+|(?:(?!{_KANJI}).)+", expression)
    pattern = "".join("(.+?)" if re.match(_KANJI, p) else f"({re.escape(to_hira(p))})" for p in parts)
    m = re.fullmatch(pattern, to_hira(reading))
    if not m:
        return f"{expression}[{reading}]"
    out = ""
    for p, kana in zip(parts, m.groups()):
        out += f"{' ' if out else ''}{p}[{kana}]" if re.match(_KANJI, p) else p
    return out
