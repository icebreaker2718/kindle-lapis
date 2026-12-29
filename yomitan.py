"""
yomitan.py - reads Yomitan dictionary .zip files and renders their entries as the HTML Yomitan puts on Anki cards.
Taken from Kotoba3DS (tools/yomitan.py), without the parts that are for the 3DS's screen.

Format: https://github.com/yomidevs/yomitan/tree/master/ext/data/schemas
  term_bank_N.json       [expression, reading, defTags, rules, score, glossary[], sequence, termTags]
  term_meta_bank_N.json  [expression, "freq"|"pitch"|"ipa", data]
"""
import html
import json
import re
import zipfile


_bank_num = re.compile(r"(\d+)\.json$")


def _read(z, name):
    """Reads a zip member without checking its CRC. Some popular dictionaries (e.g. the NHK2016
    pitch zip) ship with wrong checksums; Yomitan ignores them, so we do too."""
    with z.open(name) as f:
        f._expected_crc = None
        return f.read()


def _banks(z, prefix):
    names = [n for n in z.namelist() if n.split("/")[-1].startswith(prefix) and n.endswith(".json")]
    return sorted(names, key=lambda n: int(_bank_num.search(n).group(1)) if _bank_num.search(n) else 0)


def read_index(path):
    with zipfile.ZipFile(path) as z:
        name = next((n for n in z.namelist() if n.split("/")[-1] == "index.json"), None)
        return json.loads(_read(z, name)) if name else {}


def read_styles(path):
    with zipfile.ZipFile(path) as z:
        name = next((n for n in z.namelist() if n.split("/")[-1] == "styles.css"), None)
        return _read(z, name).decode("utf-8", "replace") if name else ""


def iter_terms(path):
    """Yields term rows: (expression, reading, defTags, rules, score, glossary, sequence, termTags)."""
    with zipfile.ZipFile(path) as z:
        for name in _banks(z, "term_bank_"):
            for row in json.loads(_read(z, name)):
                row = list(row) + [None] * (8 - len(row))
                yield row[:8]


def iter_meta(path):
    """Yields term meta rows: (expression, mode, data)."""
    with zipfile.ZipFile(path) as z:
        for name in _banks(z, "term_meta_bank_"):
            for row in json.loads(_read(z, name)):
                if len(row) >= 3:
                    yield row[0], row[1], row[2]


def dictionary_kind(path):
    """'terms', 'pitch', 'freq' or 'unknown' - by peeking at the banks."""
    with zipfile.ZipFile(path) as z:
        if _banks(z, "term_bank_"):
            return "terms"
        metas = _banks(z, "term_meta_bank_")
        if metas:
            rows = json.loads(_read(z, metas[0]))
            modes = {r[1] for r in rows[:200] if len(r) >= 2}
            if "pitch" in modes:
                return "pitch"
            if "freq" in modes:
                return "freq"
    return "unknown"


def _items(glossary):
    """Normalizes a glossary list into structured-content nodes / strings."""
    out = []
    for g in glossary or []:
        if isinstance(g, str):
            out.append(g)
        elif isinstance(g, dict):
            t = g.get("type")
            if t == "structured-content":
                out.append(g.get("content"))
            elif t == "text":
                out.append(g.get("text", ""))
            # images and other types are skipped
        elif isinstance(g, list):  # deinflection-style glossary [term, [rules]]
            continue
    return out


def _data(node, key):
    d = node.get("data") if isinstance(node, dict) else None
    return d.get(key) if isinstance(d, dict) else None


def _children(node):
    c = node.get("content") if isinstance(node, dict) else None
    if c is None:
        return []
    return c if isinstance(c, list) else [c]


def find_all(node, pred, out=None):
    if out is None:
        out = []
    if isinstance(node, list):
        for n in node:
            find_all(n, pred, out)
    elif isinstance(node, dict):
        if pred(node):
            out.append(node)
            return out
        for c in _children(node):
            find_all(c, pred, out)
    return out


def is_redirect(glossary):
    items = _items(glossary)
    return bool(find_all(items, lambda n: _data(n, "content") == "redirect-glossary")) and \
        not find_all(items, lambda n: _data(n, "content") == "glossary")


_CSS_COMMENT = re.compile(r"/\*.*?\*/", re.S)


_HTML_TAGS = {"ruby", "rt", "rp", "table", "thead", "tbody", "tfoot", "tr", "td", "th", "div", "span",
              "ol", "ul", "li", "details", "summary", "br", "a", "img"}


_STYLE_UNITLESS = {"fontWeight", "lineHeight", "opacity", "zIndex", "flexGrow", "flexShrink"}


def _css_name(k):
    return re.sub(r"[A-Z]", lambda m: "-" + m.group(0).lower(), k)


def _style(style):
    if not isinstance(style, dict):
        return ""
    parts = []
    for k, v in style.items():
        if isinstance(v, (int, float)) and k not in _STYLE_UNITLESS and v != 0:
            v = f"{v}em"
        if isinstance(v, list):
            v = " ".join(str(x) for x in v)
        parts.append(f"{_css_name(k)}:{v}")
    return ";".join(parts)


def render_html(node):
    if node is None:
        return ""
    if isinstance(node, str):
        return html.escape(node, quote=False).replace("\n", "<br>")
    if isinstance(node, list):
        return "".join(render_html(n) for n in node)
    if not isinstance(node, dict):
        return ""
    tag = node.get("tag")
    if tag not in _HTML_TAGS:
        return render_html(node.get("content"))
    if tag == "br":
        return "<br>"
    if tag == "img":
        return ""  # dictionary images aren't copied to Anki
    attrs = []
    if tag == "a":
        href = node.get("href", "")
        if not href.startswith(("http://", "https://")):
            # internal Yomitan search link: keep the text only
            return f'<span class="gloss-link">{render_html(node.get("content"))}</span>'
        attrs.append(f'href="{html.escape(href)}"')
    data = node.get("data")
    if isinstance(data, dict):
        for k, v in data.items():
            attrs.append(f'data-sc-{_css_name(k)}="{html.escape(str(v))}"')
    for k in ("lang", "title"):
        if node.get(k):
            attrs.append(f'{k}="{html.escape(str(node[k]))}"')
    st = _style(node.get("style"))
    if st:
        attrs.append(f'style="{html.escape(st)}"')
    for k in ("colSpan", "rowSpan"):
        if node.get(k):
            attrs.append(f'{k.lower()}="{node[k]}"')
    a = (" " + " ".join(attrs)) if attrs else ""
    return f"<{tag}{a}>{render_html(node.get('content'))}</{tag}>"


def _css_find(css, i, end, chars):
    """The next of `chars` from i on that isn't in a quoted string, () or [], or `end`."""
    inside = 0
    while i < end:
        c = css[i]
        if c == "\\":
            i += 1
        elif c in "\"'":
            i += 1
            while i < end and css[i] != c:
                i += 2 if css[i] == "\\" else 1
        elif not inside and c in chars:
            return i
        elif c in "([":
            inside += 1
        elif c in ")]" and inside:
            inside -= 1
        i += 1
    return end


def scope_css(css, scope):
    """Prefixes every rule's selectors with `scope`, those in @media, @supports, ... too. What is in a rule (nested
    rules too) and the other at-rules (@font-face, @keyframes, ...) stay as they are."""
    css = _CSS_COMMENT.sub("", css)

    def walk(i, end):
        out = []
        while i < end:
            j = _css_find(css, i, end, "{};")
            head = css[i:j].strip()
            if j == end:
                break
            if css[j] != "{":  # @import ...; or a stray } or ;
                if css[j] == ";" and head.startswith("@"):
                    out.append(head + ";")
                i = j + 1
                continue
            close, depth = j, 1
            while depth and close < end:
                close = _css_find(css, close + 1, end, "{}")
                if close < end:
                    depth += 1 if css[close] == "{" else -1
            if re.match(r"@(media|supports|container|layer|starting-style)\b", head, re.I):
                out.append(head + "{" + walk(j + 1, close) + "}")
            elif head.startswith("@"):
                out.append(head + "{" + css[j + 1:close] + "}")
            else:
                sels, k = [], i
                while k < j:
                    comma = _css_find(css, k, j, ",")
                    if css[k:comma].strip():
                        sels.append(f"{scope} {css[k:comma].strip()}")
                    k = comma + 1
                out.append(",".join(sels) + "{" + css[j + 1:close] + "}")
            i = close + 1
        return "".join(out)

    return walk(0, len(css))


def glossary_html(entries):
    """Markup like Yomitan's {glossary}, which Lapis expects.
    entries: a list of (dictionary title, definition tags, glossary, dictionary css)."""
    items, styles = [], {}
    for title, def_tags, glossary, css in entries:
        # only plain spaces separate tags: Jitendex has no-break spaces inside them ("priority form")
        tags = ", ".join([t for t in (def_tags or "").split(" ") if t] + [title])
        body = [render_html(item) for item in _items(glossary)]
        content = "".join(body) if len(body) <= 1 else "<ul>" + "".join(f"<li>{b}</li>" for b in body) + "</ul>"
        items.append(f'<li data-dictionary="{html.escape(title)}"><i>({html.escape(tags)})</i> <span>{content}</span></li>')
        if css:
            styles[title] = css
    if not items:
        return ""
    style = ""
    for title, css in styles.items():
        name = title.replace("\\", "\\\\").replace('"', '\\"')  # as a CSS string
        style += "<style>" + scope_css(css, f'.yomitan-glossary [data-dictionary="{name}"]') + "</style>"
    return f'<div style="text-align: left;" class="yomitan-glossary"><ol>{"".join(items)}</ol>{style}</div>'
