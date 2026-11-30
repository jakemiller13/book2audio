"""The book's text as a list of blocks, and the Markdown transcript made from them.

A block is (kind, text): ("chapter", heading), ("para", paragraph) or ("break", "") for a
scene break."""
import datetime
import re

SCENE_BREAK = "* * *"
CONTINUED = "(continued)"


def clean_line(t):
    t = t.strip()
    t = t.replace("’", "'").replace("‘", "'").replace("İ", "I")   # OCR's dotted capital I
    t = re.sub("[“”«»„]", '"', t)
    t = re.sub(r"[©®*#•■]", "", t)
    t = re.sub(r'(^|\s)[iạ](?="[A-Z])', r"\1", t)   # OCR'd speck glued to an opening quote
    t = re.sub(r"\s+", " ", t)
    return t


def sentence_case_lead_in(t):
    """Chapters often open in small caps: 'IT WAS THE BEST of times' -> 'It was the best of times',
    '"HOLD ON!" ALICE CRIED, running' -> '"Hold on!" alice cried, running' (names lose their capital)."""
    # OCR often reads some small capitals as lowercase ('MORNiNG', 'SUmmER', 'wINTER'): the lead-in
    # runs to the last word with two or more capitals, if the line starts with such a word.
    words = t.strip().split(" ")
    capped = [i for i, w in enumerate(words) if sum(c.isupper() for c in w) >= 2]
    if capped and capped[0] == 0:
        words[:capped[-1] + 1] = [w.upper() for w in words[:capped[-1] + 1]]
    t = " ".join(words)
    if t.endswith("-") and t[-2:-1].isalpha():   # a word carried over to the next line
        return sentence_case_lead_in(t[:-1]) + "-"
    if not re.search("[a-z]", t) and sum(c.isalpha() for c in t) >= 4:
        t += " x"   # the whole first line is in capitals: treat it all as the lead-in
        return sentence_case_lead_in(t)[:-2]
    m = re.match(r"""^((?:["']?[A-Z][A-Z'!?,.;:]*["']?\s+)*["']?[A-Z][A-Z'!?,.;:]+["']?)(?=\s+[a-z])""", t)
    if not m or sum(c.isalpha() for c in m.group(1)) < 4:
        return t
    lead = re.sub(r"\bi\b", "I", m.group(1).lower())
    lead = re.sub(r"^([\"']?)([a-z])", lambda x: x.group(1) + x.group(2).upper(), lead)
    lead = re.sub(r"([.!?][\"']?\s+[\"']?)([a-z])", lambda x: x.group(1) + x.group(2).upper(), lead)
    return lead + t[m.end():]


def build_text(pages):
    """Return list of (kind, text) blocks: ('chapter', title) or ('para', text). A row marked
    with a 'section' (see cut_pages) starts a chapter of that name."""
    blocks = []
    para = ""

    def flush():
        nonlocal para
        if para.strip():
            blocks.append(("para", para.strip()))
        para = ""

    prev_short = False
    for p in pages:
        if p["chapter"]:
            flush()
            blocks.append(("chapter", p["chapter"]))
            if p["body"]:
                p["body"][0]["text"] = sentence_case_lead_in(clean_line(p["body"][0]["text"]))
        for i, r in enumerate(p["body"]):
            t = clean_line(r["text"])
            if r.get("section"):
                flush()
                blocks.append(("chapter", r["section"]))
            elif r.get("para_start") or (i == 0 and prev_short):
                flush()
            if r.get("scene_break") and not r.get("section"):
                blocks.append(("break", ""))
            if para.endswith("-") and t[:1].islower():
                para = para[:-1] + t          # re-join hyphenated word
            elif para:
                para += " " + t
            else:
                para = t
        if p["body"]:
            prev_short = p["body"][-1].get("short", False)
    flush()
    return blocks


def cut_pages(pages, n):
    """--pages-per-chapter N, for a book without chapters: a new chapter every N pages, named
    'Pages 11-20'. Cuts fall at pages 1, N+1, 2N+1, ... of the book's own numbering, so separate
    recordings of one book agree, each moved to the nearest place a paragraph starts (a scene
    break if there is one within a page), so no sentence is cut in two. A piece under half of N
    pages at the start or end of the recording joins its neighbour. Marks the rows where the
    chapters start (build_text reads the marks) and returns the chapter names."""
    pages = [p for p in pages if p["body"]]
    if not pages:
        return []
    numbered = all(p["number"] is not None for p in pages)
    num = [p["number"] if numbered else i + 1 for i, p in enumerate(pages)]

    # Where a paragraph starts, as a position in pages: 11.0 is the top of page 11.
    starts, prev_short = [], False
    for i, p in enumerate(pages):
        rows = p["body"]
        for j, r in enumerate(rows):
            if r.get("para_start") or (j == 0 and prev_short):
                starts.append((num[i] + j / len(rows), r))
        prev_short = rows[-1].get("short", False)

    first, last = num[0], num[-1]
    cuts, after = [], first
    for b in range(n + 1, last + 1, n):
        if b - first < n / 2 or last + 1 - b < n / 2:
            continue
        near = [(pos, r) for pos, r in starts if pos > after and abs(pos - b) <= n / 2]
        scenes = [(pos, r) for pos, r in near if r.get("scene_break") and abs(pos - b) <= 1]
        if near:
            pos, row = min(scenes or near, key=lambda c: abs(c[0] - b))
            cuts.append((b, row))
            after = pos

    bounds = [first] + [b for b, _ in cuts] + [last + 1]
    names = [f"Pages {a}-{b - 1}" if b - 1 > a else f"Page {a}" for a, b in zip(bounds, bounds[1:])]
    for name, row in zip(names, [pages[0]["body"][0]] + [r for _, r in cuts]):
        row["section"] = name
    return names


PAGE_SECTION = re.compile(r"Pages? (\d+)(?:-(\d+))?")


def is_page_section(title):
    """A chapter made by --pages-per-chapter: 'Pages 11-20'."""
    return PAGE_SECTION.fullmatch(title) is not None


def label_continued(blocks):
    """A recording usually starts partway through a chapter. Give that opening text a
    heading, "Chapter 32 (continued)", worked out from the next chapter's number."""
    if not blocks or blocks[0][0] == "chapter":
        return blocks
    nums = [chapter_number(t) for k, t in blocks if k == "chapter"]
    n = next((n for n in nums if n is not None), None)
    title = f"Chapter {n - 1} {CONTINUED}" if n and n > 1 else f"Previous chapter {CONTINUED}"
    return [("chapter", title)] + blocks


def chapter_number(title):
    m = re.match(r"(?i)chapter\s+(\d+)\b", title)
    return int(m.group(1)) if m else None


def is_continued(title):
    return title.endswith(CONTINUED)


def short_label(title):
    """'Chapter 33: Living the Lie' -> 'Chapter 33'."""
    return title if is_continued(title) else title.split(":")[0].strip()


def sections(blocks):
    """Group blocks by chapter: [(heading, [paragraph or SCENE_BREAK, ...])]."""
    out = []
    for kind, text in blocks:
        if kind == "chapter":
            out.append((text, []))
        else:
            if not out:
                out.append((f"Previous chapter {CONTINUED}", []))
            out[-1][1].append(SCENE_BREAK if kind == "break" else text)
    return out


def blocks_to_markdown(blocks):
    out = {"chapter": "## {}", "break": SCENE_BREAK, "para": "{}"}
    return "\n\n".join(out[k].format(t) for k, t in blocks) + "\n"


def markdown_to_blocks(md_text):
    blocks = []
    for para in md_text.strip().split("\n\n"):
        para = para.strip()
        if para.startswith("## "):
            blocks.append(("chapter", para[3:].strip()))
        elif para == SCENE_BREAK:
            blocks.append(("break", ""))
        elif para:
            blocks.append(("para", " ".join(para.split())))
    return blocks


def describe_contents(blocks, pages):
    """Short label for what a run covers: 'Ch 20-21', 'Ch 32', or 'p266-277'."""
    nums = [n for k, t in blocks if k == "chapter" for n in [chapter_number(t)] if n is not None]
    if nums:
        return f"Ch {min(nums)}" if min(nums) == max(nums) else f"Ch {min(nums)}-{max(nums)}"
    pnums = [p["number"] for p in pages if p["number"] is not None]
    if pnums:
        return f"p{min(pnums)}-{max(pnums)}"
    return datetime.datetime.now().strftime("%Y-%m-%d %H%M")
