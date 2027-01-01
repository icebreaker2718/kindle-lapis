"""
sentences.py - the Kindle saves a whole stretch of text with a word: this finds the word in it, conjugated or not, and
the one sentence that it is in.
"""
import re

import deinflect

_PAIRS = {"「": "」", "『": "』", "（": "）", "(": ")", "【": "】", "〈": "〉", "《": "》", "［": "］", "“": "”"}
_CLOSE = {c: o for o, c in _PAIRS.items()}
_END = "。！？!?｡"
_OTHER_START = {"する": "しさせ", "くる": "きこ"}  # the verbs whose first kana changes


def find(text, word, spellings, reading="", rules=()):
    """Where the word is in text -> (start, end) with its conjugation (飢えた for 飢える), or None.
    When it's there more than once: the one nearest the middle, since the Kindle saves the text around the lookup."""
    for wanted in ({word, *spellings} - {""}, {reading} if len(reading) > 1 else set()):  # in kana only as a last resort
        starts = {c for s in wanted for c in s[0] + _OTHER_START.get(s, "")}
        found = []
        for i, c in enumerate(text):
            if c not in starts:
                continue
            end = i + len(word) if text.startswith(word, i) else 0
            for n in range(min(len(text) - i, max(map(len, wanted)) + 10), 0, -1):
                if any(base in wanted and (not kind or not rules or any(r.startswith(k) for r in rules for k in kind))
                       for base, kind in deinflect.candidates(text[i:i + n])):
                    end = max(end, i + n)
                    break
            if end:  # a single character may well be part of another word (来 in 将来): only when there's nothing better
                found.append((end - i == 1, abs((i + end) / 2 - len(text) / 2), i, end))
        if found:
            return min(found)[2:]
    return None


def _balance(text):
    """Adds the brackets that were cut off at either end -> (text, how many were added in front)"""
    before, still_open = "", []
    for c in text:
        if c in _PAIRS:
            still_open.append(c)
        elif c in _CLOSE:
            if still_open and still_open[-1] == _CLOSE[c]:
                still_open.pop()
            elif not still_open:
                before = _CLOSE[c] + before
    return before + text + "".join(_PAIRS[c] for c in reversed(still_open)), len(before)


def _closing(text, i, hi):
    """Where the bracket opened at i closes."""
    depth = 0
    for j in range(i, hi):
        depth += (text[j] == text[i]) - (text[j] == _PAIRS[text[i]])
        if not depth:
            return j
    return hi - 1


def _split(text, lo, hi):
    """The sentences in text[lo:hi] -> [(start, end, [(opening, closing bracket)])]. What's in brackets isn't split."""
    out, start, brackets, i = [], lo, [], lo
    while i < hi:
        c, ends = text[i], False
        if c in _PAIRS:
            j = _closing(text, i, hi)
            brackets.append((i, j))
            i = j
            # a line of dialogue stands by itself; 「行く」と言った doesn't
            ends = c in "「『" and (i + 1 >= hi or text[i + 1].isspace() or text[i + 1] in "「『")
        elif c in _END:
            while i + 1 < hi and text[i + 1] in _END:
                i += 1
            ends = not re.match("と|って", text[i + 1:hi])
        elif c == "\n":
            ends = True
        i += 1
        if ends:
            out.append((start, i, brackets))
            start, brackets = i, []
    if start < hi:
        out.append((start, hi, brackets))
    return [s for s in out if text[s[0]:s[1]].strip()]


def around(text, start, end):
    """The sentence that text[start:end] is in -> (start, end)"""
    full, added = _balance(text)
    at, lo, hi = start + added, 0, len(full)
    while True:
        s = next((s for s in _split(full, lo, hi) if s[0] <= at < s[1]), None)
        if not s:
            break
        lo, hi = s[0], s[1]
        quote = next(((o, c) for o, c in s[2] if o < at < c), None)
        if not quote:
            break
        alone = full[lo:hi].strip() == full[quote[0]:quote[1] + 1]
        if not alone and len(_split(full, quote[0] + 1, quote[1])) < 2:
            break  # a word or one sentence quoted inside a sentence: the whole of it
        lo, hi = quote[0] + 1, quote[1]
    lo, hi = max(lo - added, 0), min(hi - added, len(text))
    while lo < start and text[lo].isspace():
        lo += 1
    while hi > end and text[hi - 1].isspace():
        hi -= 1
    return lo, max(hi, end)
