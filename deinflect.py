"""
deinflect.py - a conjugated word -> the dictionary forms it could come from (食べなかった -> 食べる).
Only needed when the Kindle didn't work out the dictionary form itself.
"""
# (ending, what it becomes, what the text may be, what the result is). Classes are Yomitan's: v1, v5, vk, vs, adj-i,
# plus "te" (a て form), "ta" (a た form) and "stem" (the ます stem) in between.
_RULES = []


def _add(ending, base, is_a, becomes):
    _RULES.append((ending, base, is_a, becomes))


_GODAN = {  # う row: あ, い, え, お rows, て form, た form
    "う": "わいえおってった", "く": "かきけこいていた", "ぐ": "がぎげごいでいだ", "す": "さしせそしてした",
    "つ": "たちてとってった", "ぬ": "なにねのんでんだ", "ぶ": "ばびべぼんでんだ", "む": "まみめもんでんだ",
    "る": "らりれろってった",
}
for u, s in _GODAN.items():
    a, i, e, o, te, ta = s[0], s[1], s[2], s[3], s[4:6], s[6:8]
    _add(a + "ない", u, "adj-i", "v5")
    _add(a + "ず", u, "", "v5")
    _add(a + "ぬ", u, "", "v5")
    _add(a + "れる", u, "v1", "v5")
    _add(a + "せる", u, "v1", "v5")
    _add(i, u, "stem", "v5")
    _add(e + "る", u, "v1", "v5")
    _add(e + "ば", u, "", "v5")
    _add(e, u, "", "v5")
    _add(o + "う", u, "", "v5")
    _add(te, u, "te", "v5")
    _add(ta, u, "ta", "v5")
for te, ta, base in (("行って", "行った", "行く"), ("いって", "いった", "いく")):
    _add(te, base, "te", "v5")
    _add(ta, base, "ta", "v5")
for end, is_a in (("ない", "adj-i"), ("ず", ""), ("ぬ", ""), ("られる", "v1"), ("れる", "v1"), ("させる", "v1"), ("", "stem"),
                  ("れば", ""), ("ろ", ""), ("よ", ""), ("よう", ""), ("て", "te"), ("た", "ta")):
    _add(end, "る", is_a, "v1")
for ends, base, kind in ((("し", "し", "せ", "さ", "すれ"), "する", "vs"), (("来", "来", "来", "来", "来れ"), "来る", "vk"),
                         (("こ", "き", "こ", "こ", "くれ"), "くる", "vk")):
    nai, masu, zu, passive, ba = ends
    causative, potential = ("させる", "される") if kind == "vs" else (passive + "させる", passive + "られる")
    for end, is_a in ((nai + "ない", "adj-i"), (zu + "ず", ""), (zu + "ぬ", ""), (causative, "v1"), (potential, "v1"),
                      (masu, "stem"), (masu + "て", "te"), (masu + "た", "ta"), (ba + "ば", ""), (nai + "よう", "")):
        _add(end, base, is_a, kind)
_add("しろ", "する", "", "vs")
_add("せよ", "する", "", "vs")
for end, is_a in (("くない", "adj-i"), ("く", ""), ("くて", ""), ("かった", "ta"), ("ければ", ""), ("さ", ""), ("そう", ""),
                  ("すぎる", "v1"), ("み", "")):
    _add(end, "い", is_a, "adj-i")
# what is added to a ます stem, a て form or a た form
for end, is_a in (("ます", ""), ("ました", ""), ("ません", ""), ("ましょう", ""), ("たい", "adj-i"), ("そう", ""), ("ながら", ""),
                  ("なさい", ""), ("すぎる", "v1"), ("やすい", "adj-i"), ("にくい", "adj-i")):
    _add(end, "", is_a, "stem")
for t, d in (("て", "て"), ("で", "で")):
    for end, is_a in (("いる", "v1"), ("る", "v1"), ("ある", "v5"), ("おく", "v5"), ("しまう", "v5"), ("くる", "vk"), ("いく", "v5"),
                      ("ください", "")):
        _add(t + end, d, is_a, "te")
_add("ちゃう", "て", "v5", "te")
_add("じゃう", "で", "v5", "te")
for t in "ただ":
    _add(t + "ら", t, "", "ta")
    _add(t + "り", t, "", "ta")

_WORDS = ("v1", "v5", "vk", "vs", "adj-i")


def candidates(text):
    """-> [(possible dictionary form, {its word class} or None when the text is taken as it is)], likeliest first"""
    out, seen, todo = [(text, None)], set(), [(text, None, 0)]
    while todo:
        t, kind, depth = todo.pop(0)
        for ending, base, is_a, becomes in _RULES:
            if not t.endswith(ending) or (kind is not None and kind != is_a) or len(t) <= len(ending) - len(base):
                continue
            new = t[:len(t) - len(ending)] + base
            if new == t or not new or (new, becomes) in seen or depth > 6:
                continue
            seen.add((new, becomes))
            todo.append((new, becomes, depth + 1))
            if becomes in _WORDS:
                out.append((new, {becomes}))
    return out
