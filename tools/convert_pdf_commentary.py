"""Turns the text of a Bible-Commentaries.com PDF (pdftotext -layout) into study-pack book files.

Output per book (same layout the app already reads, kind "comm"):
  {"<chapter>": {"<verse or a-b>": "commentary text ... References: ..."}, "_format": 2}
Only the commentary and its footnote references are kept (no Bible text).
"""
import json, os, re, sys

BOOKS = ["Genesis", "Exodus", "Leviticus", "Numbers", "Deuteronomy", "Joshua", "Judges", "Ruth", "1 Samuel", "2 Samuel", "1 Kings", "2 Kings", "1 Chronicles", "2 Chronicles", "Ezra", "Nehemiah", "Esther", "Job", "Psalms", "Proverbs", "Ecclesiastes", "Song of Solomon", "Isaiah", "Jeremiah", "Lamentations", "Ezekiel", "Daniel", "Hosea", "Joel", "Amos", "Obadiah", "Jonah", "Micah", "Nahum", "Habakkuk", "Zephaniah", "Haggai", "Zechariah", "Malachi", "Matthew", "Mark", "Luke", "John", "Acts", "Romans", "1 Corinthians", "2 Corinthians", "Galatians", "Ephesians", "Philippians", "Colossians", "1 Thessalonians", "2 Thessalonians", "1 Timothy", "2 Timothy", "Titus", "Philemon", "Hebrews", "James", "1 Peter", "2 Peter", "1 John", "2 John", "3 John", "Jude", "Revelation"]
CHAPTERS = [50, 40, 27, 36, 34, 24, 21, 4, 31, 24, 22, 25, 29, 36, 10, 13, 10, 42, 150, 31, 12, 8, 66, 52, 5, 48, 12, 14, 3, 9, 1, 4, 7, 3, 3, 3, 2, 14, 4, 28, 16, 24, 21, 28, 16, 16, 13, 6, 6, 4, 4, 5, 3, 6, 4, 3, 1, 13, 5, 5, 3, 5, 1, 1, 1, 22]

RANGE = r"(\d{1,3}):(\d{1,3})(?:\s*(?:-{1,2}|[–—])\s*(?:(\d{1,3}):)?(\d{1,3}))?"
HEADING = re.compile(r"^\s{0,6}([IVXLC]+|[A-Z]|\d{1,2})\.\s+(.*?)\s*\(?\s*(" + RANGE + r")\s*\)?\.?\s*$")
DOTTED_NOTE = re.compile(r"^\s{0,4}(\d{1,2})\.\s+(.+?)\s*$")
FOOTNOTE_LIKE = re.compile(r"^\s{0,4}\d{1,2}\.\s+(?:See\s+|[IVX]+\s+|\d\s+)?[A-Z][A-Za-z]*\.?\s+\d")
BARE_CHAPTER_HEADING = re.compile(r"^\s{0,6}(?:[IVXLC]+|[A-Z]|\d{1,2})\.\s+(.*?\S)\s{3,}(\d{1,3})\s*$")
BARE_NUM = re.compile(r"^\s{0,2}(\d{1,2})\s*$")
REF_TAIL = re.compile(r"\d+(:\d+)?([-–,;]\s*\d+(:\d+)?)*\s*$")
VERSE_LINE = re.compile(r"^\s{0,2}\d{1,3}\s+\S")
PAGE_NUM = re.compile(r"^\s{20,}\d+\s*$")
HEADER = re.compile(r"^\s*(?:\d\s+)?[A-Za-z][A-Za-z ]+\s{3,}\d+\s*$")
FOOTER_WORDS = ("PDCorp", "Bible‐Commentaries", "Bible-Commentaries", "All Rights Reserved", "Rev. John Schultz", "© John Schultz", "Commentary to the Book of")


ALIASES = {"firstsamuel": "1 Samuel", "secondsamuel": "2 Samuel", "firstkings": "1 Kings", "secondkings": "2 Kings",
           "firstchronicles": "1 Chronicles", "secondchronicles": "2 Chronicles", "firstcorinthians": "1 Corinthians",
           "secondcorinthians": "2 Corinthians", "firstthessalonians": "1 Thessalonians", "secondthessalonians": "2 Thessalonians",
           "firsttimothy": "1 Timothy", "secondtimothy": "2 Timothy", "firstpeter": "1 Peter", "secondpeter": "2 Peter",
           "firstjohn": "1 John", "secondjohn": "2 John", "thirdjohn": "3 John", "song": "Song of Solomon",
           "songofsongs": "Song of Solomon", "ecclesiastes": "Ecclesiastes", "psalm": "Psalms"}


def book_for(filename):
    """Maps a PDF name such as '9a034dd9-BC_Deuteronomy' or 'e57b204d-BC_1_Timothy' to a book index."""
    stem = re.sub(r"^[0-9a-f]{8}-", "", os.path.splitext(os.path.basename(filename))[0])
    stem = re.sub(r"^BC[_-]", "", stem, flags=re.I)
    norm = re.sub(r"[^a-z0-9]", "", stem.lower())
    names = {re.sub(r"[^a-z0-9]", "", b.lower()): i for i, b in enumerate(BOOKS)}
    if norm in ALIASES:
        return BOOKS.index(ALIASES[norm])
    if norm in names:
        return names[norm]
    raise SystemExit("unknown book for " + filename)


def parse_heading_range(text):
    """'1:13—2:12' -> (1,13,2,12); '3:1-8' -> (3,1,3,8); '1-3' (single chapter) -> (1,1,1,3)."""
    m = re.search(RANGE, text)
    if m:
        c1, v1, c2, v2 = m.group(1), m.group(2), m.group(3), m.group(4)
        if v2 is None:
            return int(c1), int(v1), int(c1), int(v1)
        return int(c1), int(v1), int(c2 or c1), int(v2)
    m = re.search(r"(\d{1,3})(?:\s*[-–—]\s*(\d{1,3}))?\s*$", text)
    if m:
        v1 = int(m.group(1)); v2 = int(m.group(2) or v1)
        return 1, v1, 1, v2
    return None


def clean(text):
    text = re.sub(r"\bCommentary to [A-Za-z ]+ [-–] (?:Rev\. John Schultz|© John Schultz)", " ", text)   # running headers
    text = re.sub(r"\b\d{1,3}/\d{2,3}\b", " ", text)        # page counters such as 19/74
    text = re.sub(r"(?<=[.”\"’,;:!?)])\d{1,2}(?=\s|$)", "", text)   # footnote markers glued to punctuation
    text = re.sub(r"\s+", " ", text).strip()
    return text


def join_lines(lines):
    out = ""
    for ln in lines:
        s = ln.strip()
        if not s:
            continue
        if out and out.endswith("-") and s[:1].islower():
            out = out[:-1] + s
        else:
            out = (out + " " + s) if out else s
    return clean(out)


def parse(text_path, chapter_count=999):
    """Splits the PDF text into sections: {"range", "paras", "refs"}.

    Inside a section the printed Bible text (numbered verse lines, in order) is skipped;
    the commentary is the prose that follows the last verse of the section's range
    (or indented prose, where the layout indents it).
    """
    lines = open(text_path, encoding="utf-8").read().split("\n")
    sections = []
    cur = {"range": None, "paras": [], "refs": []}
    state = "intro"          # intro | bible | comm
    verse_last = 0           # last Bible verse number seen in this section
    verse_end = 999          # last verse of the heading's range (999 = open)
    prev_text = ""

    def start_section(rng):
        nonlocal cur, state, verse_last, verse_end, prev_text
        sections.append(cur)
        cur = {"range": rng, "paras": [], "refs": []}
        state = "bible"
        verse_last = (rng[1] - 1) if rng else 0
        verse_end = (rng[3] if rng and rng[2] == rng[0] else 999) if rng else 999
        prev_text = ""

    def in_order(num):
        return verse_last + 1 == num and num <= verse_end

    i = 0
    while i < len(lines):
        raw = lines[i]
        s = raw.strip()
        i += 1
        if not s:
            continue
        if any(w in raw for w in FOOTER_WORDS) or PAGE_NUM.match(raw) or HEADER.match(raw):
            continue
        if FOOTNOTE_LIKE.match(raw) and REF_TAIL.search(s) and len(s) < 90:
            cur["refs"].append(DOTTED_NOTE.match(raw).group(2).strip())
            continue
        def valid(rng):
            return rng and 1 <= rng[0] <= rng[2] <= chapter_count

        h = HEADING.match(raw)
        if h and valid(parse_heading_range(h.group(3))):
            start_section(parse_heading_range(h.group(3)))
            continue
        next_raw = lines[i] if i < len(lines) else ""
        if next_raw.strip() == "" and not raw.startswith(" ") and len(s) < 100:
            pm = re.match(r"^([A-Z][^.!?]{2,90}?)\s*\(?\s*(" + RANGE + r")\s*\)?\.?\s*$", s)
            if pm and valid(parse_heading_range(pm.group(2))):      # title line with no number: "Timothy's Responsibility (1:18-20)"
                start_section(parse_heading_range(pm.group(2)))
                continue
        bh = BARE_CHAPTER_HEADING.match(raw)
        if bh and not VERSE_LINE.match(raw) and 1 <= int(bh.group(2)) <= chapter_count:
            n = int(bh.group(2))
            start_section((n, 1, n, 999))          # "On Incest      5" = all of chapter 5
            continue
        bn = BARE_NUM.match(raw)
        if bn and i < len(lines) and re.match(r"^\s{2,6}\S", lines[i]):
            cur["refs"].append(lines[i].strip())   # footnote: number, then the reference
            i += 1
            continue
        indented = len(raw) - len(raw.lstrip(" ")) >= 5
        vm = VERSE_LINE.match(raw)
        if state == "intro":
            if not indented and cur["range"] is None and not cur["paras"] and vm:
                pass
            if indented or not cur["paras"] or True:
                if not cur["paras"]:
                    cur["paras"].append([s])
                else:
                    cur["paras"][-1].append(s) if not indented else cur["paras"].append([s])
            prev_text = s
            continue
        if vm and in_order(int(vm.group(0).strip().split()[0])):
            verse_last = int(vm.group(0).strip().split()[0])
            state = "bible"
            prev_text = s
            continue
        if state == "bible":
            if indented:
                state = "comm"
                cur["paras"].append([s])
            elif verse_last >= verse_end and re.search(r"[.!?”\"’]$", prev_text or ""):
                state = "comm"
                cur["paras"].append([s])
            prev_text = s
            continue
        # state == "comm"
        short_prev = len(prev_text) < 88          # a short line ends a paragraph in the layout
        if indented or short_prev or not cur["paras"]:
            cur["paras"].append([s])
        else:
            cur["paras"][-1].append(s)
        prev_text = s
    sections.append(cur)
    return sections


def to_pack_book(sections, book_index):
    book = {}
    intro_text = ""
    for sec in sections:
        text = join_lines([ln for p in sec["paras"] for ln in p]) if sec["paras"] else ""
        if not text:
            continue
        refs = "; ".join(dict.fromkeys(r for r in sec["refs"] if r))
        if refs:
            text = text + " References: " + refs + "."
        if sec["range"] is None:
            intro_text = (intro_text + " " + text).strip()
            continue
        c1, v1, c2, v2 = sec["range"]
        for ch in range(c1, c2 + 1):
            vs = v1 if ch == c1 else 1
            ve = v2 if ch == c2 else 999
            key = str(vs) if vs == ve else "%d-%d" % (vs, ve)
            ch_map = book.setdefault(str(ch), {})
            ch_map[key] = (ch_map[key] + " " + text).strip() if key in ch_map else text
    if intro_text:
        # the book introduction is shown on the opening verses (or on the whole letter when the book has one chapter)
        ch1 = book.setdefault("1", {})
        key = "1-999" if CHAPTERS[book_index] == 1 else "1-3"
        ch1[key] = (intro_text + " " + ch1[key]).strip() if key in ch1 else intro_text
    book["_format"] = 2
    return book


def main():
    src, out_root = sys.argv[1], sys.argv[2]
    pack_id = sys.argv[3]
    title = sys.argv[4]
    desc = sys.argv[5]
    license_text = sys.argv[6]
    out_dir = os.path.join(out_root, "study", pack_id)
    os.makedirs(out_dir, exist_ok=True)
    total = 0
    for name in sorted(os.listdir(src)):
        if not name.endswith(".txt"):
            continue
        bi = book_for(name)
        sections = parse(os.path.join(src, name), CHAPTERS[bi])
        book = to_pack_book(sections, bi)
        blob = json.dumps(book, ensure_ascii=False, separators=(",", ":"))
        with open(os.path.join(out_dir, "%d.json" % bi), "w", encoding="utf-8") as f:
            f.write(blob)
        keys = sum(len(v) for k, v in book.items() if k != "_format")
        total += len(blob)
        chapters_with_notes = len([k for k in book if k != "_format"])
        print("%2d %-16s sections=%d keys=%d chapters_covered=%d/%d KB=%d" % (bi, BOOKS[bi], len(sections), keys, chapters_with_notes, CHAPTERS[bi], len(blob) // 1024))
    cat = {"packs": [{"id": pack_id, "title": title, "desc": desc, "kind": "comm",
                      "license": license_text, "source": "Bible-Commentaries.com (Rev. John Schultz)",
                      "kb": int(total / 1024 / 13)}]}
    with open(os.path.join(out_root, "study", "catalog.json.part"), "w", encoding="utf-8") as f:
        json.dump(cat, f, ensure_ascii=False, indent=1)
    print("total KB", total // 1024)


if __name__ == "__main__":
    main()
