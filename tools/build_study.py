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
import argparse, json, os, sys, time, urllib.request, urllib.error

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
}


def get_json(url, tries=4):
    last = None
    for n in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "TheSpiritualMealStudyBuilder/1.0"})
            with urllib.request.urlopen(req, timeout=40) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None          # not published for this chapter
            last = e
        except Exception as e:      # network hiccup: wait and retry
            last = e
        time.sleep(2 + 3 * n)
    raise RuntimeError("could not fetch %s: %s" % (url, last))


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
    """Turns one commentary chapter into {key: text}. '0' is the chapter introduction."""
    blocks = {"0": []}
    current = ["0"]

    def walk(node):
        if isinstance(node, str):
            if node.strip():
                blocks[current[0]].append(node)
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
                current[0] = key
                blocks.setdefault(key, [])
                parts = []
                text_of(node.get("content", node.get("text", "")), parts)
                blocks[key].extend(parts)
                # nested items (sub-paragraphs) can carry more text for the same verse
                for k in ("items", "children"):
                    if k in node:
                        walk(node[k])
                return
        if "text" in node and isinstance(node["text"], str) and node.get("type") not in ("verse",):
            blocks[current[0]].append(node["text"])
        for k in ("content", "items", "children", "chapter"):
            if k in node:
                walk(node[k])

    root = chapter_json.get("chapter", chapter_json)
    walk(root)
    out = {}
    for k, parts in blocks.items():
        txt = " ".join(p.strip() for p in parts if p and p.strip())
        txt = " ".join(txt.split())
        if txt:
            out[k] = txt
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pack", required=True, choices=sorted(PACKS))
    ap.add_argument("--out", default="study")
    ap.add_argument("--only-book", type=int, default=None, help="book number 0-65 (testing)")
    ap.add_argument("--only-chapter", type=int, default=None, help="chapter number, 1-based (testing)")
    ap.add_argument("--inspect", action="store_true", help="print the raw JSON of one chapter and stop")
    ap.add_argument("--pause", type=float, default=0.25, help="seconds between requests (be polite)")
    a = ap.parse_args()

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
        book = {}
        for c in range(1, CHAPTERS[b] + 1):
            if a.only_chapter and c != a.only_chapter:
                continue
            data = get_json("%sc/%s/%s/%d.json" % (API, cid, CODES[b], c))
            time.sleep(a.pause)
            if data is None:
                missing.append("%s %d" % (CODES[b], c))
                continue
            notes = extract_comment(data)
            if notes:
                book[str(c)] = notes          # chapters are keyed by their real number (John 3 -> "3")
        if not book:
            continue
        path = os.path.join(out_dir, "%d.json" % b)
        if a.only_book is not None and a.only_chapter is not None and os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                old = json.load(f)
            old.update(book)
            book = old
        blob = json.dumps(book, ensure_ascii=False, separators=(",", ":"))
        with open(path, "w", encoding="utf-8") as f:
            f.write(blob)
        total_bytes += len(blob.encode("utf-8"))
        print("book %2d %-16s %d chapters, %d KB" % (b, CODES[b], len(book), len(blob) // 1024), flush=True)

    if missing:
        print("not published for: %s" % ", ".join(missing[:40]) + (" ..." if len(missing) > 40 else ""))

    # catalog: merge this pack in (keep the other packs)
    cat_path = os.path.join(a.out, "catalog.json")
    cat = load_catalog(cat_path)
    cat["packs"] = [p for p in cat.get("packs", []) if p.get("id") != a.pack]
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
