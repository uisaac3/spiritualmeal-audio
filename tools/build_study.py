#!/usr/bin/env python3
"""
Builds the Study Library packs for The Spiritual Meal and writes them into study/ of this repo.

It runs on GitHub (Actions), which can reach bible.helloao.org (the Free Use Bible API).
Run it from the workflow "Build study packs", or on a computer:
    python3 tools/build_study.py --pack matthew-henry
    python3 tools/build_study.py --pack matthew-henry --only-book 42 --only-chapter 3   (quick test: John 3)
    python3 tools/build_study.py --pack matthew-henry --inspect   (prints the raw structure, for checking)

Output (read by StudyStore.java):
    study/catalog.json                 list of packs (merged with existing entries)
    study/<pack>/<book 0-65>.json      {"<chapter>": {"0": intro, "<verse or a-b>": "note"}}
Book numbers follow the app order: 0 = Genesis ... 65 = Revelation.
"""
import argparse, json, os, re, sys, time, unicodedata, urllib.request, urllib.error

API = "https://bible.helloao.org/api/"
# Standard 3-letter book codes used by the API, in app order (Genesis = 0 ... Revelation = 65)
CODES = ["GEN","EXO","LEV","NUM","DEU","JOS","JDG","RUT","1SA","2SA","1KI","2KI","1CH","2CH","EZR","NEH","EST",
         "JOB","PSA","PRO","ECC","SNG","ISA","JER","LAM","EZK","DAN","HOS","JOL","AMO","OBA","JON","MIC","NAM",
         "HAB","ZEP","HAG","ZEC","MAL","MAT","MRK","LUK","JHN","ACT","ROM","1CO","2CO","GAL","EPH","PHP","COL",
         "1TH","2TH","1TI","2TI","TIT","PHM","HEB","JAS","1PE","2PE","1JN","2JN","3JN","JUD","REV"]
# Chapters per book, app order (matches the app's bible.json)
CHAPTERS = [50, 40, 27, 36, 34, 24, 21, 4, 31, 24, 22, 25, 29, 36, 10, 13, 10, 42, 150, 31, 12, 8, 66, 52, 5, 48, 12, 14, 3, 9, 1, 4, 7, 3, 3, 3, 2, 14, 4, 28, 16, 24, 21, 28, 16, 16, 13, 6, 6, 4, 4, 5, 3, 6, 4, 3, 1, 13, 5, 5, 3, 5, 1, 1, 1, 22]

PACKS = {
    "matthew-henry": {
        "title": "Matthew Henry's Commentary",
        "desc": "A full verse-by-verse commentary (1706–1721), classic and public domain. Loved by pastors and teachers.",
        "kind": "comm",
        "license": "Public domain (Matthew Henry, 1706–1721). Text via the Free Use Bible API.",
        "commentary_id": "matthew-henry",
    },
    "jfb": {
        "title": "Jamieson, Fausset & Brown Commentary",
        "desc": "A complete verse-by-verse commentary on the whole Bible (1871), a classic for pastors, teachers and students.",
        "kind": "comm",
        "license": "Public domain (Jamieson, Fausset & Brown, 1871). Text via the Free Use Bible API.",
        "commentary_id": "jamieson-fausset-brown",
    },
}


FORMAT = 2      # bump when the file layout changes: old book files are rebuilt
FAILED = []   # chapters that could not be fetched (reported at the end, never fatal)


def get_json(url, tries=6):
    """Returns the parsed JSON, None when the chapter is not published (404), or FAILED on repeated errors."""
    last = None
    for n in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "TheSpiritualMealStudyBuilder/1.0"})
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None          # not published for this chapter
            last = "HTTP %d" % e.code
        except Exception as e:      # timeout, reset, bad JSON: wait longer each time
            last = repr(e)[:120]
        time.sleep(min(60, 5 + 8 * n))
    print("  giving up on %s (%s)" % (url, last), flush=True)
    return FAILED


def verse_key(num):
    """'3' -> '3', '3-5' or [3,5] -> '3-5'. Returns None when it is not a verse number."""
    if isinstance(num, bool):
        return None
    if isinstance(num, int):
        return str(num)
    if isinstance(num, str):
        s = num.strip().replace("–", "-").replace("—", "-")
        if s.replace("-", "").isdigit():
            return s
        return None
    if isinstance(num, list) and num and all(isinstance(x, int) for x in num):
        return "%d-%d" % (num[0], num[-1]) if len(num) > 1 else str(num[0])
    return None


def text_of(node, out):
    """Collects readable text from strings and 'text' fields, ignoring verse markers."""
    if isinstance(node, str):
        out.append(node)
    elif isinstance(node, list):
        for x in node:
            text_of(x, out)
    elif isinstance(node, dict):
        if node.get("type") == "verse":
            return
        if "text" in node and isinstance(node["text"], str):
            out.append(node["text"])
        for k in ("content", "items", "children"):
            if k in node:
                text_of(node[k], out)


def extract_comment(chapter_json):
    """Turns one commentary chapter into {key: text}.

    The source gives one block per run of verses, keyed by its FIRST verse; the block
    covers the verses up to the next block (the last one runs to the end of the chapter). So each block becomes a range key "a-b"
    (the app looks up the narrowest range that contains the verse). '0' is the chapter intro.
    """
    root = chapter_json.get("chapter", chapter_json)
    blocks = {}            # first verse -> list of text parts
    intro = []
    current = [None]       # None = not inside a verse block yet

    def add(text):
        if current[0] is None:
            intro.append(text)
        else:
            blocks[current[0]].append(text)

    def walk(node):
        if isinstance(node, str):
            if node.strip():
                add(node)
            return
        if isinstance(node, list):
            for x in node:
                walk(x)
            return
        if not isinstance(node, dict):
            return
        if node.get("type") == "verse":
            key = verse_key(node.get("number"))
            if key is not None:
                start = int(key.split("-")[0])
                current[0] = start
                blocks.setdefault(start, [])
                parts = []
                text_of(node.get("content", node.get("text", "")), parts)
                blocks[start].extend(parts)
                for k in ("items", "children"):
                    if k in node:
                        walk(node[k])
                return
        if "text" in node and isinstance(node["text"], str) and node.get("type") not in ("verse",):
            add(node["text"])
        for k in ("content", "items", "children", "chapter"):
            if k in node:
                walk(node[k])

    walk(root)

    def clean(parts):
        return " ".join(" ".join(p.split()) for p in parts if p and p.strip()).strip()

    out = {}
    if root.get("introduction") or intro:
        intro_text = clean([root.get("introduction", "")] + intro)
        if intro_text:
            out["0"] = intro_text
    starts = sorted(k for k in blocks if clean(blocks[k]))
    # the last block runs to the end of the chapter; its real length is not in the source
    # (numberOfVerses there counts blocks, not verses), so it is left open-ended
    for i, a in enumerate(starts):
        b = starts[i + 1] - 1 if i + 1 < len(starts) else 999
        b = max(b, a)
        out[str(a) if b == a else "%d-%d" % (a, b)] = clean(blocks[a])
    return out


def inspect(chapter_json, limit=2200):
    s = json.dumps(chapter_json, ensure_ascii=False, indent=1)
    print(s[:limit])
    print("... (%d characters in total)" % len(s))


def load_catalog(path):
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return {"packs": []}


# ---------------------------------------------------------------- cross-references (OpenBible.info, CC BY 4.0)
BOOK_NAMES = ["Genesis", "Exodus", "Leviticus", "Numbers", "Deuteronomy", "Joshua", "Judges", "Ruth", "1 Samuel", "2 Samuel", "1 Kings", "2 Kings", "1 Chronicles", "2 Chronicles", "Ezra", "Nehemiah", "Esther", "Job", "Psalms", "Proverbs", "Ecclesiastes", "Song of Solomon", "Isaiah", "Jeremiah", "Lamentations", "Ezekiel", "Daniel", "Hosea", "Joel", "Amos", "Obadiah", "Jonah", "Micah", "Nahum", "Habakkuk", "Zephaniah", "Haggai", "Zechariah", "Malachi", "Matthew", "Mark", "Luke", "John", "Acts", "Romans", "1 Corinthians", "2 Corinthians", "Galatians", "Ephesians", "Philippians", "Colossians", "1 Thessalonians", "2 Thessalonians", "1 Timothy", "2 Timothy", "Titus", "Philemon", "Hebrews", "James", "1 Peter", "2 Peter", "1 John", "2 John", "3 John", "Jude", "Revelation"]
OSIS = ["Gen", "Exod", "Lev", "Num", "Deut", "Josh", "Judg", "Ruth", "1Sam", "2Sam", "1Kgs", "2Kgs", "1Chr", "2Chr", "Ezra", "Neh", "Esth", "Job", "Ps", "Prov", "Eccl", "Song", "Isa", "Jer", "Lam", "Ezek", "Dan", "Hos", "Joel", "Amos", "Obad", "Jonah", "Mic", "Nah", "Hab", "Zeph", "Hag", "Zech", "Mal", "Matt", "Mark", "Luke", "John", "Acts", "Rom", "1Cor", "2Cor", "Gal", "Eph", "Phil", "Col", "1Thess", "2Thess", "1Tim", "2Tim", "Titus", "Phlm", "Heb", "Jas", "1Pet", "2Pet", "1John", "2John", "3John", "Jude", "Rev"]
XREF_ZIP = "https://a.openbible.info/data/cross-references.zip"
XREF_PACK = {
    "id": "openbible-xref",
    "title": "Cross-references (OpenBible.info)",
    "desc": "About 340,000 links between related verses, ranked by how often scholars linked them. Tap a verse, then Cross-refs.",
    "kind": "xref",
    "license": "CC BY 4.0. Cross-references from OpenBible.info (openbible.info/labs/cross-references).",
}
TOKEN = re.compile(r"^([1-3]?[A-Za-z]+)\.(\d+)\.(\d+)$")


def parse_side(text):
    """'Gen.1.1' -> (book, ch, v1, v2); 'Gen.1.1-Gen.1.3' or 'Gen.1.1-3' -> v2 = 3. None if unreadable."""
    parts = text.strip().split("-")
    m = TOKEN.match(parts[0].strip())
    if not m:
        return None
    v2 = int(m.group(3))
    if len(parts) > 1:
        last = parts[-1].strip()
        m2 = TOKEN.match(last)
        if m2:
            v2 = int(m2.group(3))
        elif last.isdigit():
            v2 = int(last)
    return m.group(1), int(m.group(2)), int(m.group(3)), v2


def ref_text(b, ch, v1, v2):
    return "%s %d:%d" % (BOOK_NAMES[b], ch, v1) + ("-%d" % v2 if v2 > v1 else "")


def build_xref(out_root, pause_free=True):
    import io, zipfile
    print("downloading %s" % XREF_ZIP, flush=True)
    raw = get_bytes(XREF_ZIP)
    z = zipfile.ZipFile(io.BytesIO(raw))
    member = [n for n in z.namelist() if n.endswith("cross_references.txt")]
    if not member:
        sys.exit("cross_references.txt not found in the zip: %s" % z.namelist())
    lines = z.read(member[0]).decode("utf-8", errors="replace").splitlines()
    code = {c.lower(): i for i, c in enumerate(OSIS)}
    # per book -> chapter -> verse -> list of (votes, text)
    table = [dict() for _ in range(66)]
    read = bad = 0
    for ln in lines:
        cols = ln.split("\t")
        if len(cols) < 2 or cols[0].startswith("From"):
            continue
        a, b2 = parse_side(cols[0]), parse_side(cols[1])
        if not a or not b2:
            bad += 1
            continue
        try:
            votes = int(cols[2]) if len(cols) > 2 and cols[2].strip().lstrip("-").isdigit() else 0
        except ValueError:
            votes = 0
        ia, ib = code.get(a[0].lower()), code.get(b2[0].lower())
        if ia is None or ib is None:
            bad += 1
            continue
        read += 1
        # store both directions: each verse of the first passage lists the second, and the reverse
        for (src, dst) in ((a, b2), (b2, a)):
            sb, sc, sv1, sv2 = src
            db, dc, dv1, dv2 = dst
            sbi = code[sb.lower()]
            dtext = ref_text(code[db.lower()], dc, dv1, dv2)
            for v in range(sv1, min(sv2, sv1 + 30) + 1):
                table[sbi].setdefault(sc, {}).setdefault(v, []).append((votes, dtext))
    if read < 10000:
        sys.exit("only %d links could be read (%d unreadable). The file layout may have changed; check the first lines." % (read, bad))
    print("read %d links (%d lines skipped)" % (read, bad), flush=True)
    out_dir = os.path.join(out_root, "openbible-xref")
    os.makedirs(out_dir, exist_ok=True)
    total = 0
    for b in range(66):
        book = {}
        for ch, verses in table[b].items():
            row = {}
            for v, items in verses.items():
                items.sort(key=lambda t: -t[0])
                seen, refs = set(), []
                for _, t in items:
                    if t not in seen:
                        seen.add(t)
                        refs.append(t)
                    if len(refs) >= 15:
                        break
                row[str(v)] = refs
            book[str(ch)] = row
        blob = json.dumps(book, ensure_ascii=False, separators=(",", ":"))
        with open(os.path.join(out_dir, "%d.json" % b), "w", encoding="utf-8") as f:
            f.write(blob)
        total += len(blob.encode("utf-8"))
    cat_path = os.path.join(out_root, "catalog.json")
    cat = load_catalog(cat_path)
    cat["packs"] = [p for p in cat.get("packs", []) if p.get("id") not in ("openbible-xref", "demo")]
    cat["packs"].append({
        "id": XREF_PACK["id"], "title": XREF_PACK["title"], "desc": XREF_PACK["desc"], "kind": "xref",
        "license": XREF_PACK["license"], "source": "openbible.info", "kb": int(total / 1024 / 66),
    })
    with open(cat_path, "w", encoding="utf-8") as f:
        json.dump(cat, f, ensure_ascii=False, indent=1)
    demo = os.path.join(out_root, "demo")
    if os.path.isdir(demo):
        import shutil
        shutil.rmtree(demo)
    print("done: cross-references written (%d KB)" % (total // 1024), flush=True)


def get_bytes(url, tries=4):
    last = None
    for n in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "TheSpiritualMealStudyBuilder/1.0"})
            with urllib.request.urlopen(req, timeout=120) as r:
                return r.read()
        except Exception as e:
            last = e
            time.sleep(3 + 3 * n)
    raise RuntimeError("could not download %s: %s" % (url, last))



# ---------------------------------------------------------------- Strong's dictionary and Hebrew word by word
# Open Scriptures: Strong's dictionaries (CC BY-SA, derived from Strong's 1894) and the Hebrew Bible
# (WLC with morphology, CC BY 4.0). The Greek New Testament word-by-word data is not built yet.
HEB_DICT_URL = "https://raw.githubusercontent.com/openscriptures/strongs/master/hebrew/strongs-hebrew-dictionary.js"
GRK_DICT_URL = "https://raw.githubusercontent.com/openscriptures/strongs/master/greek/strongs-greek-dictionary.js"
MORPH_URL = "https://raw.githubusercontent.com/openscriptures/morphhb/master/wlc/%s.xml"
OSHB_FILES = ["Gen", "Exod", "Lev", "Num", "Deut", "Josh", "Judg", "Ruth", "1Sam", "2Sam", "1Kgs", "2Kgs", "1Chr", "2Chr", "Ezra", "Neh", "Esth", "Job", "Ps", "Prov", "Eccl", "Song", "Isa", "Jer", "Lam", "Ezek", "Dan", "Hos", "Joel", "Amos", "Obad", "Jonah", "Mic", "Nah", "Hab", "Zeph", "Hag", "Zech", "Mal"]
DICT_ENTRY = re.compile(r'"([HG]\d+)":\{')
# a verse start, or a word:  <w lemma=".." morph=".." id="..">text</w>
MORPH_TOKEN = re.compile(r'<verse osisID="[^"]*?\.(\d+)\.(\d+)"|<w ([^>]*)>(.*?)</w>', re.S)
LEMMA = re.compile(r'lemma="([^"]*)"')


def parse_dictionary(text):
    """Reads every "H123":{...} entry of a Strong's dictionary .js file. Returns {"H123": {...}}."""
    dec = json.JSONDecoder()
    out = {}
    for m in DICT_ENTRY.finditer(text):
        try:
            obj, _ = dec.raw_decode(text, m.end() - 1)
        except ValueError:
            continue
        out[m.group(1)] = obj
    return out


def translit(e):
    return e.get("xlit") or e.get("translit") or ""


def definition(v):
    s, k = v.get("strongs_def", "") or "", v.get("kjv_def", "") or ""
    return (s + (" KJV: " + k if k else "")).strip()


def strongs_from_lemma(lemma, prefix="H"):
    """'b/7225' -> 'H7225', '1254 a' -> 'H1254', '1008+' -> 'H1008'. '' if there is no number."""
    m = re.search(r"\d+", lemma.split("/")[-1])
    return prefix + m.group(0) if m else ""


def parse_morph(xml, dictionary):
    """One OSHB book -> {chapter: {verse: [[original, transliteration, meaning, Strong's], ...]}}."""
    book = {}
    ch = vs = None
    words = 0
    for m in MORPH_TOKEN.finditer(xml):
        if m.group(1) is not None:
            ch, vs = m.group(1), m.group(2)
            book.setdefault(ch, {}).setdefault(vs, [])
            continue
        if ch is None:
            continue
        attrs = LEMMA.search(m.group(3))
        orig = re.sub(r"<[^>]+>", "", m.group(4)).replace("/", "").strip()
        num = strongs_from_lemma(attrs.group(1)) if attrs else ""
        e = dictionary.get(num, {})
        meaning = (e.get("kjv_def") or e.get("strongs_def") or "").strip()
        book[ch][vs].append([orig, translit(e), meaning, num])
        words += 1
    return book, words


# New Testament: MorphGNT (SBL Greek NT, CC BY-SA). One word per line:
# ref BBCCVV, parsing, text, word, normalized, lemma. Lemmas are matched to Strong's Greek numbers.
GNT_URL = "https://raw.githubusercontent.com/morphgnt/sblgnt/master/%s-morphgnt.txt"
GNT_FILES = ["61-Mt", "62-Mk", "63-Lk", "64-Jn", "65-Ac", "66-Ro", "67-1Co", "68-2Co", "69-Ga", "70-Eph", "71-Php", "72-Col", "73-1Th", "74-2Th", "75-1Ti", "76-2Ti", "77-Tit", "78-Phm", "79-Heb", "80-Jas", "81-1Pe", "82-2Pe", "83-1Jn", "84-2Jn", "85-3Jn", "86-Jud", "87-Re"]


def gnt_key(s):
    """Lower case, no accents, final sigma as sigma: so 'βίβλος' and 'Βίβλος' match."""
    s = unicodedata.normalize("NFD", s)
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return s.lower().replace("\u03c2", "\u03c3").strip()


def greek_index(gdict):
    idx = {}
    for k in sorted(gdict, key=lambda k: int(k[1:])):
        idx.setdefault(gnt_key(gdict[k].get("lemma", "")), k)
    return idx


def parse_greek(text, gdict, idx):
    """One MorphGNT book -> {chapter: {verse: [[word, transliteration, meaning, G#], ...]}}, word count."""
    book, words = {}, 0
    for line in text.splitlines():
        f = line.split()
        if len(f) < 7 or not f[0].isdigit():
            continue
        ch, vs = str(int(f[0][2:4])), str(int(f[0][4:6]))
        key = idx.get(gnt_key(f[-1]), "")
        e = gdict.get(key, {})
        meaning = (e.get("kjv_def") or e.get("strongs_def") or "").strip()
        book.setdefault(ch, {}).setdefault(vs, []).append([f[4], translit(e), meaning, key])
        words += 1
    return book, words


def write_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    blob = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    with open(path, "w", encoding="utf-8") as f:
        f.write(blob)
    return len(blob.encode("utf-8"))


def build_strongs(out_root):
    print("downloading the Strong's dictionaries", flush=True)
    heb = parse_dictionary(get_bytes(HEB_DICT_URL).decode("utf-8", errors="replace"))
    grk = parse_dictionary(get_bytes(GRK_DICT_URL).decode("utf-8", errors="replace"))
    if len(heb) < 8000:
        sys.exit("Hebrew dictionary: only %d entries read. The file layout may have changed." % len(heb))
    if len(grk) < 5000:
        sys.exit("Greek dictionary: only %d entries read. The file layout may have changed." % len(grk))
    gidx = greek_index(grk)
    total = 0
    for prefix, d in (("H", heb), ("G", grk)):
        lex = {k: {"w": v.get("lemma", ""), "t": translit(v), "d": definition(v)} for k, v in d.items()}
        total += write_json(os.path.join(out_root, "strongs", prefix + ".json"), lex)
    print("dictionaries written: %d Hebrew, %d Greek entries" % (len(heb), len(grk)), flush=True)
    wtotal = 0
    for b, name in enumerate(OSHB_FILES):
        xml = get_bytes(MORPH_URL % name).decode("utf-8")
        book, words = parse_morph(xml, heb)
        if words == 0:
            sys.exit("%s: no words found. The file layout may have changed." % name)
        wtotal += write_json(os.path.join(out_root, "strongs-words", "%d.json" % b), book)
        print("%2d %-6s words=%d" % (b, name, words), flush=True)
    for i, name in enumerate(GNT_FILES):
        text = get_bytes(GNT_URL % name).decode("utf-8")
        book, words = parse_greek(text, grk, gidx)
        if words == 0:
            sys.exit("%s: no words found. The file layout may have changed." % name)
        wtotal += write_json(os.path.join(out_root, "strongs-words", "%d.json" % (39 + i)), book)
        print("%2d %-6s words=%d" % (39 + i, name, words), flush=True)
    cat_path = os.path.join(out_root, "catalog.json")
    cat = load_catalog(cat_path)
    cat["packs"] = [p for p in cat.get("packs", []) if p.get("id") not in ("strongs", "strongs-words", "demo")]
    cat["packs"] += [
        {"id": "strongs", "title": "Strong's Dictionary", "kind": "lex",
         "desc": "Hebrew and Greek word meanings from Strong's Concordance (1894). Tap a word in Words to read its meaning.",
         "license": "Strong's Concordance (1894), public domain. Dictionary files: Open Scriptures, CC BY-SA.",
         "source": "openscriptures/strongs", "kb": int(total / 1024)},
        {"id": "strongs-words", "title": "Word by word (Hebrew and Greek Bible)", "kind": "words",
         "desc": "The original Hebrew (Old Testament) and Greek (New Testament), word by word, with Strong's numbers. Tap a verse, then Words.",
         "license": "Hebrew: Open Scriptures Hebrew Bible (WLC with morphology), CC BY 4.0. Greek: MorphGNT (SBL Greek New Testament), CC BY-SA 3.0.",
         "source": "openscriptures/morphhb", "kb": int(wtotal / 1024)},
    ]
    with open(cat_path, "w", encoding="utf-8") as f:
        json.dump(cat, f, ensure_ascii=False, indent=1)
    print("done: Strong's and Hebrew words written (%d KB)" % ((total + wtotal) // 1024), flush=True)


# ---------------------------------------------------------------- public-domain English Bibles (Free Use Bible API)
BIBLE_PACKS = [
    {"id": "bible-web", "api": "ENGWEBP", "title": "World English Bible (WEB)", "short": "WEB",
     "desc": "A modern, easy-to-read English Bible. Public domain. Change it in the Bible under WEB.",
     "license": "Public domain (World English Bible). Text via the Free Use Bible API."},
    {"id": "bible-bbe", "api": "eng_bbe", "title": "Bible in Basic English (BBE)", "short": "BBE",
     "desc": "The whole Bible in about 1,000 common English words. Public domain.",
     "license": "Public domain (Bible in Basic English, 1949/1965). Text via the Free Use Bible API."},
    {"id": "bible-asv", "api": "eng_asv", "title": "American Standard Version 1901 (ASV)", "short": "ASV",
     "desc": "A formal English Bible from 1901, close to the King James wording. Public domain.",
     "license": "Public domain (American Standard Version, 1901). Text via the Free Use Bible API."},
]


def bible_verses(api_id, b):
    """One book as [chapter][verse] text, read from the chapter API (verse text only, no notes)."""
    out = []
    for c in range(1, CHAPTERS[b] + 1):
        data = get_json("%s%s/%s/%d.json" % (API, api_id, CODES[b], c))
        if data is None or data is FAILED:
            sys.exit("%s %s %d: not available (%s). Try again later." % (api_id, CODES[b], c, "not published" if data is None else "network"))
        verses = {}
        for item in data["chapter"]["content"]:
            if item.get("type") != "verse":
                continue
            parts = [x for x in item.get("content", []) if isinstance(x, str)]
            verses[int(item["number"])] = " ".join(" ".join(parts).split())
        n = max(verses) if verses else 0
        if n == 0:
            sys.exit("%s %s %d: no verses found. The file layout may have changed." % (api_id, CODES[b], c))
        out.append([verses.get(v, "") for v in range(1, n + 1)])
    return out


def build_bibles(out_root):
    cat_path = os.path.join(out_root, "catalog.json")
    cat = load_catalog(cat_path)
    cat["packs"] = [p for p in cat.get("packs", []) if p.get("id") not in [b["id"] for b in BIBLE_PACKS] + ["demo"]]
    for bp in BIBLE_PACKS:
        out_dir = os.path.join(out_root, bp["id"])
        os.makedirs(out_dir, exist_ok=True)
        total = 0
        for b in range(66):
            print("%s %s" % (bp["short"], BOOK_NAMES[b]), flush=True)
            book = {"n": BOOK_NAMES[b], "c": bible_verses(bp["api"], b)}
            blob = json.dumps(book, ensure_ascii=False, separators=(",", ":"))
            with open(os.path.join(out_dir, "%d.json" % b), "w", encoding="utf-8") as f:
                f.write(blob)
            total += len(blob.encode("utf-8"))
        cat["packs"].append({"id": bp["id"], "title": bp["title"], "desc": bp["desc"], "kind": "bible",
                             "license": bp["license"], "source": "Free Use Bible API (bible.helloao.org)",
                             "kb": int(total / 1024)})
        print("done: %s (%d KB)" % (bp["short"], total // 1024), flush=True)
    with open(cat_path, "w", encoding="utf-8") as f:
        json.dump(cat, f, ensure_ascii=False, indent=1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pack", required=True, choices=sorted(PACKS) + ["openbible-xref", "strongs", "bibles"])
    ap.add_argument("--out", default="study")
    ap.add_argument("--only-book", type=int, default=None, help="book number 0-65 (testing)")
    ap.add_argument("--only-chapter", type=int, default=None, help="chapter number, 1-based (testing)")
    ap.add_argument("--inspect", action="store_true", help="print the raw JSON of one chapter and stop")
    ap.add_argument("--pause", type=float, default=0.25, help="seconds between requests (be polite)")
    a = ap.parse_args()

    if a.pack == "openbible-xref":
        build_xref(a.out)
        return
    if a.pack == "strongs":
        build_strongs(a.out)
        return
    if a.pack == "bibles":
        build_bibles(a.out)
        return
    info = PACKS[a.pack]
    cid = info["commentary_id"]

    if a.inspect:
        b = a.only_book if a.only_book is not None else 42
        c = a.only_chapter or 3
        data = get_json("%sc/%s/%s/%d.json" % (API, cid, CODES[b], c))
        inspect(data or {})
        return

    out_dir = os.path.join(a.out, a.pack)
    os.makedirs(out_dir, exist_ok=True)
    books = range(66) if a.only_book is None else [a.only_book]
    total_bytes = 0
    missing = []
    for b in books:
        path = os.path.join(out_dir, "%d.json" % b)
        book = {}
        if os.path.exists(path):          # resume: keep what an earlier run already saved
            with open(path, encoding="utf-8") as f:
                book = json.load(f)
            if book.get("_format") != FORMAT:   # saved by an older builder: rebuild this book
                book = {}
        changed = False
        for c in range(1, CHAPTERS[b] + 1):
            if a.only_chapter and c != a.only_chapter:
                continue
            if str(c) in book:
                continue
            data = get_json("%sc/%s/%s/%d.json" % (API, cid, CODES[b], c))
            time.sleep(a.pause)
            if data is FAILED:
                FAILED.append("%s %d" % (CODES[b], c))
                continue
            if data is None:
                missing.append("%s %d" % (CODES[b], c))
                continue
            notes = extract_comment(data)
            if notes:
                book[str(c)] = notes          # chapters are keyed by their real number (John 3 -> "3")
                changed = True
        if not any(k.isdigit() for k in book) and not changed:
            continue
        book["_format"] = FORMAT
        if changed or not os.path.exists(path):
            blob = json.dumps(book, ensure_ascii=False, separators=(",", ":"))
            with open(path, "w", encoding="utf-8") as f:
                f.write(blob)
        size = os.path.getsize(path)
        total_bytes += size
        print("book %2d %-16s %d chapters, %d KB" % (b, CODES[b], len(book), size // 1024), flush=True)

    if missing:
        print("not published (404) for: %s" % ", ".join(missing[:40]) + (" ..." if len(missing) > 40 else ""))
    if FAILED:
        print("WARNING: %d chapters could not be fetched and were skipped: %s" % (len(FAILED), ", ".join(FAILED[:60])))
        print("Run the workflow again: it resumes and fills in only what is missing.")

    # catalog: merge this pack in (keep the other packs)
    cat_path = os.path.join(a.out, "catalog.json")
    cat = load_catalog(cat_path)
    cat["packs"] = [p for p in cat.get("packs", []) if p.get("id") not in (a.pack, "demo")]
    demo_dir = os.path.join(a.out, "demo")          # the old test pack is removed on every build
    if os.path.isdir(demo_dir):
        import shutil
        shutil.rmtree(demo_dir)
        print("removed the old test pack (demo)")
    have_books = len([n for n in os.listdir(out_dir) if n.endswith(".json")])
    per_book_kb = int(total_bytes / 1024 / max(1, have_books)) if have_books else 0
    cat["packs"].append({
        "id": a.pack, "title": info["title"], "desc": info["desc"], "kind": info["kind"],
        "license": info["license"], "source": "bible.helloao.org", "kb": per_book_kb,
    })
    with open(cat_path, "w", encoding="utf-8") as f:
        json.dump(cat, f, ensure_ascii=False, indent=1)
    print("done: %d book files, catalog updated" % have_books)


if __name__ == "__main__":
    main()
