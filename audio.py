"""
audio.py - finds a recording of a word. Taken from Kotoba3DS (tools/enrich.py).
"""
import hashlib
import html
import json
import re
import urllib.error
import urllib.parse
import urllib.request

JPOD_URL = "https://assets.languagepod101.com/dictionary/japanese/audiomp3.php"
# JapanesePod101 returns this "the audio for this clip is currently not available" clip
# instead of a 404 for unknown words.
JPOD_MISSING_MD5 = "7e2c2f954ef6051373ba916f000168dc"
JPOD_MISSING_SHA256 = "ae6398b5a27bc8c0a771df6c907ade794be15518174773c58c7c7ddd17098906"
_UA = {"User-Agent": "Mozilla/5.0 (kindle-lapis)"}


def _get(url, timeout=12):
    req = urllib.request.Request(url, headers=_UA)
    for last in (False, True):  # a slow answer gets a second chance
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read(), r.headers.get("Content-Type", "")
        except TimeoutError:
            if last:
                raise


def _is_kana(s):
    return bool(s) and all(0x3040 <= ord(c) <= 0x30FF for c in s)


def jpod_audio(expression, reading, base_url=JPOD_URL):
    params = {}
    if not (_is_kana(expression) and expression == reading):
        params["kanji"] = expression
    if reading:
        params["kana"] = reading
    data, ctype = _get(base_url + "?" + urllib.parse.urlencode(params))
    if len(data) < 1000 or "html" in ctype:
        return None
    if hashlib.md5(data).hexdigest() == JPOD_MISSING_MD5 or hashlib.sha256(data).hexdigest() == JPOD_MISSING_SHA256:
        return None
    return data, "mp3"


_AUDIO_EXTS = ("mp3", "ogg", "opus", "m4a", "aac", "wav", "flac")


def _ext_for(url, ctype):
    path = url.lower().split("?")[0]
    for ext in _AUDIO_EXTS:
        if path.endswith("." + ext):
            return ext
    for ext in _AUDIO_EXTS:
        if f"/{ext}" in (ctype or "") or (ext == "mp3" and "mpeg" in (ctype or "")):
            return ext
    return "mp3"


def custom_audio(template, expression, reading):
    """Custom URL like Yomitan's: either a direct audio file, or a JSON audio source list
    (the format used by "Local Audio Server for Yomitan")."""
    url = template.replace("{term}", urllib.parse.quote(expression)) \
                  .replace("{expression}", urllib.parse.quote(expression)) \
                  .replace("{reading}", urllib.parse.quote(reading or expression))
    data, ctype = _get(url)
    if "json" in ctype or data[:1] in (b"{", b"["):
        info = json.loads(data.decode("utf-8"))
        sources = info.get("audioSources", []) if isinstance(info, dict) else []
        for src in sources:
            u = src.get("url")
            if not u:
                continue
            u = urllib.parse.urljoin(url, u)
            try:
                d, ct = _get(u)
            except OSError:
                continue
            if d:
                return d, _ext_for(u, ct)
        return None
    if not data:
        return None
    return data, _ext_for(url, ctype)


JPOD_ALT_URL = "https://www.japanesepod101.com/learningcenter/reference/dictionary_post"
LOCAL_AUDIO_URL = "http://127.0.0.1:5050/?term={term}&reading={reading}"
COMMONS_API = "https://commons.wikimedia.org/w/api.php"
FORVO_API = "https://apifree.forvo.com"


def _good_jpod_clip(data, ctype):
    if not data or len(data) < 1000 or "html" in (ctype or ""):
        return False
    return not (hashlib.md5(data).hexdigest() == JPOD_MISSING_MD5
                or hashlib.sha256(data).hexdigest() == JPOD_MISSING_SHA256)


def jpod_alt_audio(expression, reading, url=JPOD_ALT_URL):
    """JapanesePod101's dictionary search page (Yomitan's "JapanesePod101 (Alternate)"): sometimes
    has words the plain audio URL doesn't. Picks the result row whose word and reading match."""
    body = urllib.parse.urlencode({"post": "dictionary_reference", "match_type": "exact",
                                   "search_query": expression, "vulgar": "true"}).encode()
    req = urllib.request.Request(url, data=body, headers=dict(_UA, **{
        "Content-Type": "application/x-www-form-urlencoded"}))
    with urllib.request.urlopen(req, timeout=12) as r:
        page = r.read().decode("utf-8", "replace")
    strip = lambda h: re.sub(r"<[^>]+>|\s+", "", html.unescape(h))
    for row in page.split('class="dc-result-row"')[1:]:
        src = re.search(r'<source[^>]*\ssrc="([^"]+)"', row) or re.search(r'<audio[^>]*\ssrc="([^"]+)"', row)
        if not src:
            continue
        kana = re.search(r'class="dc-vocab_kana"[^>]*>(.*?)</', row, re.S)
        word = re.search(r'class="dc-vocab"[^>]*>(.*?)</', row, re.S)
        kana = strip(kana.group(1)) if kana else ""
        word = strip(word.group(1)) if word else ""
        if reading and kana and kana != reading:
            continue
        if word and word != expression and not (kana and expression == kana):
            continue
        u = urllib.parse.urljoin(url, html.unescape(src.group(1)))
        data, ctype = _get(u)
        if _good_jpod_clip(data, ctype):
            return data, _ext_for(u, ctype)
    return None


def lingualibre_audio(expression, reading, api=COMMONS_API):
    """Native-speaker recordings from Lingua Libre on Wikimedia Commons
    (files named "LL-Q5287 (jpn)-<speaker>-<word>.wav")."""
    def query(params):
        params = dict(params, format="json")
        data, _ = _get(api + "?" + urllib.parse.urlencode(params))
        return json.loads(data.decode("utf-8"))
    term = expression
    esc = re.sub(r'([\\.^$|?*+()\[\]{}/"])', r"\\\1", term)
    titles = []
    # a title regex is exact; plain keywords are the fallback if regex search is unavailable
    for search in (f'intitle:/LL-Q5287 \\(jpn\\)-[^-]+-{esc}\\.wav/', f'"LL-Q5287 (jpn)" {term}'):
        try:
            found = query({"action": "query", "list": "search", "srnamespace": 6, "srlimit": 20,
                           "srsearch": search})
        except ValueError:
            continue
        titles = [h["title"] for h in found.get("query", {}).get("search", [])
                  if h.get("title", "").startswith("File:LL-Q5287 (jpn)-")
                  and h["title"].endswith(f"-{term}.wav")]
        if titles:
            break
    if titles:
        info = query({"action": "query", "prop": "imageinfo", "iiprop": "url", "titles": titles[0]})
        for page in info.get("query", {}).get("pages", {}).values():
            for ii in page.get("imageinfo", []):
                if ii.get("url"):
                    data, ctype = _get(ii["url"])
                    if data:
                        return data, _ext_for(ii["url"], ctype)
    return None


def forvo_audio(expression, reading, key, api=FORVO_API):
    """Forvo's official API (needs your own key from api.forvo.com). Best-rated recording first."""
    if not key:
        return None
    for term in dict.fromkeys(t for t in (expression, reading) if t):
        url = (f"{api}/key/{urllib.parse.quote(key)}/format/json/action/word-pronunciations/word/"
               f"{urllib.parse.quote(term)}/language/ja/order/rate-desc/limit/3")
        data, _ = _get(url)
        try:
            items = json.loads(data.decode("utf-8")).get("items", [])
        except ValueError:
            raise ValueError("Forvo did not return JSON (check the API key)")
        for it in items if isinstance(items, list) else []:
            u = it.get("pathmp3") or it.get("pathogg")
            if u:
                d, ctype = _get(u)
                if d:
                    return d, _ext_for(u, ctype) if not it.get("pathmp3") else "mp3"
        if term == expression and _is_kana(expression):
            break
    return None


class Offline(Exception):
    """No source could be reached, so nothing is known about the word's audio."""


# The Local Audio Server is skipped for the rest of the run once it turns out not to be running.
_unreachable = set()


def fetch(sources, expression, reading, log=print, forvo_key=""):
    """Tries each source in order -> (bytes, ext, source name) or None when none has the word.
    Sources: "local" (Local Audio Server for Yomitan), "jpod101", "jpod101-alt", "lingualibre", "forvo" (needs a key),
    a URL with {term} and {reading}, or {"name": ..., "url": ...}. Raises Offline when no source answered at all."""
    answered, down = False, False
    for src in sources:
        name = src if isinstance(src, str) else src.get("name") or src.get("url") or "?"
        url = src.get("url", "") if isinstance(src, dict) else src
        if name in _unreachable or (name == "forvo" and not forvo_key):
            continue
        try:
            if name == "jpod101":
                got = jpod_audio(expression, reading)
            elif name == "jpod101-alt":
                got = jpod_alt_audio(expression, reading)
            elif name == "lingualibre":
                got = lingualibre_audio(expression, reading)
            elif name == "forvo":
                got = forvo_audio(expression, reading, forvo_key)
            elif name == "local":
                got = custom_audio(LOCAL_AUDIO_URL, expression, reading)
            elif url.startswith(("http://", "https://")):
                got = custom_audio(url, expression, reading)
            else:
                log(f"  unknown audio source {name!r} in config.json")
                _unreachable.add(name)
                continue
        except (urllib.error.HTTPError, ValueError):
            answered = True  # it answered, without a recording
            continue
        except OSError:
            if name == "local":
                _unreachable.add(name)
            else:
                down = True
            continue
        if got:
            return got[0], got[1], re.sub(r"\W+", "", name)[:20] or "audio"
        answered = answered or name != "local"
    if down and not answered:
        raise Offline
    return None
