"""End to end, with a made-up vocab.db, dictionaries, AnkiConnect and audio site.    python tests/test_all.py"""
import contextlib, io, json, os, shutil, sqlite3, sys, tempfile, threading, zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
import audio, deinflect, dictionaries, kindle, kindle_to_anki as app

fails = 0
def check(ok, what):
    global fails
    print(("ok   " if ok else "FAIL ") + what)
    fails += not ok

tmp = tempfile.mkdtemp()
app.CONFIG, app.DONE = os.path.join(tmp, "config.json"), os.path.join(tmp, "done.json")
dictionaries.CACHE_DIR = os.path.join(tmp, "cache")
folder = os.path.join(tmp, "dicts"); os.mkdir(folder)

def make_zip(name, title, bank, rows):
    with zipfile.ZipFile(os.path.join(folder, name), "w") as z:
        z.writestr("index.json", json.dumps({"title": title, "format": 3}))
        z.writestr(bank, json.dumps(rows))

T = lambda e, r, rules, score, text, seq: [e, r, "★ priority\xa0form", rules, score, [text], seq, ""]
make_zip("main.zip", "Main", "term_bank_1.json", [
    T("食べる", "たべる", "v1", 200, "to eat <b>", 1), T("上手", "じょうず", "", 200, "skillful", 2),
    T("上手", "うわて", "", 0, "upper part", 3), T("分かる", "わかる", "v5", 200, "to understand", 4),
    T("猫", "ねこ", "", 200, "cat", 5), T("分かつ", "わかつ", "v5", 200, "to divide", 11), T("田", "た", "", 200, "field", 12), T("綺麗", "きれい", "", 200, "pretty", 13),
    T("見つける", "みつける", "v1", 200, "to find", 14), T("見付ける", "みつける", "v1", 100, "to find", 14), T("コーヒー", "コーヒー", "", 200, "coffee", 6), T("高い", "たかい", "adj-i", 200, "high", 7),
    T("箸", "はし", "", 200, "chopsticks", 8), T("橋", "はし", "", 200, "bridge", 9), T("犬", "いぬ", "", 200, "dog", 10)])
make_zip("other.zip", "Other", "term_bank_1.json", [T("猫", "ねこ", "", 0, "ネコ科", 1)])
make_zip("pitch.zip", "Pitch", "term_meta_bank_1.json", [["食べる", "pitch", {"reading": "たべる", "pitches": [{"position": 2}]}],
    ["猫", "pitch", {"reading": "ねこ", "pitches": [{"position": 1}]}]])
make_zip("freq.zip", "Freq", "term_meta_bank_1.json", [["上手", "freq", {"reading": "じょうず", "frequency": {"value": 2499, "displayValue": "2499"}}],
    ["上手", "freq", {"reading": "うわて", "frequency": 90000}], ["箸", "freq", {"reading": "はし", "frequency": 9000}],
    ["橋", "freq", {"reading": "はし", "frequency": 1500}], ["猫", "freq", 800], ["分かる", "freq", {"reading": "わかる", "frequency": 465}], ["分かつ", "freq", {"reading": "わかつ", "frequency": 18689}]])

def vocab(rows):
    path = os.path.join(tmp, "vocab.db")
    if os.path.exists(path): os.remove(path)
    db = sqlite3.connect(path)
    db.executescript("""create table WORDS (id text, word text, stem text, lang text, category integer, timestamp integer, profileid text);
        create table LOOKUPS (id text, word_key text, book_key text, dict_key text, pos text, usage text, timestamp integer);
        create table BOOK_INFO (id text, asin text, guid text, lang text, title text, authors text);
        insert into BOOK_INFO values ('b1','','','ja','A & B','x');""")
    for i, (lang, word, stem, usage) in enumerate(rows):
        db.execute("insert or ignore into WORDS values (?,?,?,?,0,?,'')", (f"{lang}:{word}", word, stem, lang, i))
        db.execute("insert into LOOKUPS values (?,?,'b1','','',?,?)", (str(i), f"{lang}:{word}", usage, i))
    db.commit(); db.close()
    return path

notes, media, flags, KAISHI = {}, {}, {}, []
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send(self, body, ct):
        self.send_response(200); self.send_header("Content-Type", ct); self.send_header("Content-Length", str(len(body)))
        self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        q = parse_qs(urlparse(self.path).query)
        self.send(b"" if q["t"][0] in ("上手",) else b"ID3" + bytes(2000), "audio/mpeg")
    def do_POST(self):
        r = json.loads(self.rfile.read(int(self.headers["Content-Length"]))); p, a = r["params"], r["action"]
        out, err = None, None
        expr = lambda n: n["fields"]["Expression"]
        have = {expr(n) for n in notes.values()}
        if a == "version": out = 6
        elif a == "modelNames": out = ["Lapis"]
        elif a == "modelFieldNames": out = list(app.DEFAULT_CONFIG["fields"]) + ["Picture"]
        elif a == "deckNames": out = ["Mining Deck"]
        elif a == "findNotes": out = list(range(len(KAISHI))) if "deck:" in p["query"] and '-"note:Lapis"' in p["query"] else []
        elif a == "notesInfo": out = [{"modelName": "Kaishi 1.5k", "fields": {"Word": {"value": KAISHI[i]}, "Sentence": {"value": "鳥だ"}}} for i in p["notes"]]
        elif a == "canAddNotes": out = [expr(n) not in have for n in p["notes"]]
        elif a == "storeMediaFile": media[p["filename"]] = p["data"]
        elif a == "addNote":
            if expr(p["note"]) in have: err = "cannot create note because it is a duplicate"
            else: out = len(notes) + 1; notes[out] = p["note"]
        elif a == "findCards": out = [int(p["query"][4:])]
        elif a == "setSpecificValueOfCard": flags[p["card"]] = p["newValues"][0]; out = [True]
        else: err = "unsupported action"
        self.send(json.dumps({"result": out, "error": err}).encode(), "application/json")
srv = ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
URL = f"http://127.0.0.1:{srv.server_port}"
def config(**k):
    app.write_json(app.CONFIG, {"dictionaries_folder": folder, "anki_connect": URL, "audio_sources": [URL + "/a?t={term}"], **k})

def go(rows, *args):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = app.main([vocab(rows), *args])
    return code, buf.getvalue()

config()
notes[1] = {"fields": {"Expression": "犬"}}
first = [("ja", "食べ", "食べ", "早く食べなかった。"), ("ja", "食べた", "食べる", "昨日<食べた>。"), ("ja", "上手", "上手", "上手だ"),
         ("en", "cat", "cat", "a cat"), ("ja", "猫", "猫", "古い文"), ("ja", "猫", "猫", "猫がいる"), ("ja", "わかっ", "", "よくわかった"),
         ("ja", "犬", "犬", "犬だ"), ("ja", "ぬるぽん", "ぬるぽん", "ぬるぽんだ"), ("ja", "はし", "はし", "はしだ")]
code, out = go(first, "--dry-run")
check(code == 0 and len(notes) == 1 and not os.path.exists(app.DONE), "a dry run changes nothing")
code, out = go(first)
got = {n["fields"]["Expression"]: (i, n) for i, n in notes.items()}
check(code == 0 and set(got) == {"犬", "食べる", "上手", "猫", "分かる", "ぬるぽん", "橋"}, f"one card per word: {list(got)}")
f = got["食べる"][1]["fields"]
check(f["ExpressionFurigana"] == "食[た]べる" and f["PitchCategories"] == "kifuku" and ">2<" in f["PitchPosition"], "furigana and pitch")
check(f["Sentence"] == "昨日&lt;<b>食べた</b>&gt;。" and f["MiscInfo"] == "A &amp; B", "sentence with the word bold, book title")
check("to eat &lt;b&gt;" in f["MainDefinition"] and "★, priority\xa0form, Main" in f["MainDefinition"], "definition and its tags")
c = got["猫"][1]["fields"]
check("Other" not in c["MainDefinition"] and "Main" in c["Glossary"] and "ネコ科" in c["Glossary"], "Glossary has every dictionary")
check(c["Sentence"] == "<b>猫</b>がいる" and c["FreqSort"] == "800" and "Freq: 800" in c["Frequency"], "latest sentence, frequency")
check(c["ExpressionAudio"][7:-1] in media, "audio stored")
check(got["上手"][1]["fields"]["ExpressionReading"] == "じょうず", "the common reading is taken")
i, n = got["上手"]; check(flags.get(i) == 1 and "no_audio" in n["tags"], "no audio: red flag and tag")
i, n = got["ぬるぽん"]; check(flags.get(i) == 1 and "no_definition" in n["tags"], "no definition: red flag and tag")
check(got["猫"][0] not in flags and "check_reading" in got["橋"][1]["tags"] and "箸" in out, "good cards aren't flagged; はし is marked unsure")
check("1 already in Anki (Lapis)" in out and "犬" in out, "existing card skipped")
n = len(notes); code, out = go(first); check(len(notes) == n and " 0 new" in out, "nothing twice")
os.remove(app.DONE); code, out = go(first); check(len(notes) == n and "7 already in Anki (Lapis)" in out, "not even when done.json is lost")

w = dictionaries.Dictionaries(folder).resolve("田中", "田中", "田中さん"); check(not w.found and w.expression == "田中", "田中 is not 田")

config(audio_sources=["http://127.0.0.1:9/{term}"])
code, out = go(first + [("ja", "高く", "高い", "高く飛ぶ")])
check(len(notes) == n and "next run" in out, "offline: the word waits instead of being flagged")
config(); go(first + [("ja", "高く", "高い", "高く飛ぶ")]); check(len(notes) == n + 1, "...and is added next time")
KAISHI += ["<div>食[た]べる</div>", "きれい", "見つける", "はし"]
kaishi = [("ja", w, w, w) for w in ("綺麗", "見付ける", "箸")]
code, out = go(first + kaishi, "--dry-run"); check("2 already in Anki (Kaishi 1.5k)" in out and "Would add 1" in out, "a dry run checks other decks too")
n = len(notes); code, out = go(first + kaishi)
check(len(notes) == n + 1 and notes[n + 1]["fields"]["Expression"] == "箸", "words in Kaishi are skipped, also spelled otherwise; はし alone doesn't rule out 箸")
check(app.plain_word("<ruby>食<rt>た</rt></ruby>べる") == "食べる" and app.plain_word("to eat") == "", "words read from other cards")

os.remove(os.path.join(folder, "main.zip")); os.remove(os.path.join(folder, "other.zip"))
code, out = go(first + [("ja", "x", "コーヒー", "")]); check(code == 1 and "No dictionary with definitions" in out, "no dictionaries: says so")

D = lambda t: {w for w, _ in deinflect.candidates(t)}
for t, w in (("食べなかった", "食べる"), ("行った", "行く"), ("読んでいる", "読む"), ("書かせられた", "書く"), ("しました", "する"), ("来ない", "来る"),
             ("高くなかった", "高い"), ("話し", "話す"), ("泳いで", "泳ぐ"), ("死んじゃった", "死ぬ"), ("待てば", "待つ"), ("食べたくない", "食べる"),
             ("飲もう", "飲む"), ("勉強した", "勉強する"), ("見せられる", "見せる"), ("買わない", "買う")):
    check(w in D(t), f"{t} -> {w}")
import sentences
P = ("たんだって！　その数なんと二〇以上！」\n　翼竜は名前の通り、翼を持った竜だ。竜の中でも知性の低い下位種だが、群れになると非常に手強い。狙われるのは家畜が多いのだが、"
     "飢えた翼竜が人間を襲うことも近年は珍しくなかった。\n「そんでね！　そんでね！　その翼竜達の群を統率していたのが、なんと！　伝説の黒竜だったんだって！　その名も悪名高いウォーガンの黒")
def S(text, word, *spell, rules=(), reading=""):
    at = sentences.find(text, word, spell or (word,), reading, rules)
    if not at: return None
    lo, hi = sentences.around(text, *at)
    return f"{text[lo:at[0]]}[{text[at[0]:at[1]]}]{text[at[1]:hi]}"
for got, want in (
    (S(P, "飢える", rules=["v1"]), "狙われるのは家畜が多いのだが、[飢えた]翼竜が人間を襲うことも近年は珍しくなかった。"),
    (S(P.replace("\n", ""), "飢え", "飢える", rules=["v1"]), "狙われるのは家畜が多いのだが、[飢えた]翼竜が人間を襲うことも近年は珍しくなかった。"),
    (S(P, "統率", "統率"), "その翼竜達の群を[統率]していたのが、なんと！"),
    (S(P, "数"), "その[数]なんと二〇以上！"), (S(P, "悪名高い", rules=["adj-i"]), "その名も[悪名高い]ウォーガンの黒"),
    (S("雨だ。「行くぞ！」と彼は叫んだ。暗い。", "叫ぶ", rules=["v5"]), "「行くぞ！」と彼は[叫んだ]。"),
    (S("雨だ。「待て。早く行くぞ！」と彼は叫んだ。", "早く", "早い", rules=["adj-i"]), "[早く]行くぞ！"),
    (S("あれは「翼竜」という竜だ。強い。", "翼竜"), "あれは「[翼竜]」という竜だ。"),
    (S("雨だ。\n「腹が減った」\n彼は言った。", "減る", rules=["v5"]), "腹が[減った]"),
    (S("章の題\n彼は走った。", "走る", rules=["v5"]), "彼は[走った]。"),
    (S("将来の夢だ。明日また来た。", "来る", rules=["vk"]), "明日また[来た]。"),
    (S("よくわかった。", "分かる", rules=["v5"], reading="わかる"), "よく[わかった]。"),
    (S("猫だ。犬だ。猫がいる。鳥だ。魚。", "猫"), "[猫]がいる。"), (S("鳥だ。", "猫"), None), (S("猫", "猫"), "[猫]")):
    check(got == want, f"sentence: {got}" + ("" if got == want else f"  (wanted {want})"))
names = ["b.zip", "2 x.zip", "jitendex.zip", "10 y.zip", "a.zip"]
check(sorted(names, key=dictionaries._order) == ["2 x.zip", "10 y.zip", "jitendex.zip", "a.zip", "b.zip"], "dictionary order")
shutil.rmtree(tmp, ignore_errors=True)
print("FAILED" if fails else "all passed"); sys.exit(bool(fails))
