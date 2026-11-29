"""--append-to: one running transcript and one summaries file for a whole book, built up one
recording at a time (each recording still gets its own audiobook)."""
import difflib
import re
import sys
from pathlib import Path

from . import text


def words(t):
    return re.findall(r"[a-z0-9]+", t.lower())


def shingles(ws, n=4):
    return {tuple(ws[i:i + n]) for i in range(len(ws) - n + 1)}


def summary_path(book_md):
    return book_md.with_name(re.sub(r"\.md$", "", book_md.name) + ".summary.md")


def trim_overlap(blocks, book_md):
    """Leave out the start of this recording that the book transcript already ends with: a
    recording usually starts a page or two before the last one stopped. Returns (blocks,
    joins, already): joins when the first paragraph left finishes the book's last one (the
    last recording stopped mid-paragraph); already when nearly all of this text is in the
    book (this recording was appended before), in which case nothing is left out."""
    if not book_md.is_file():
        return blocks, False, False
    book = [t for kind, t in text.markdown_to_blocks(book_md.read_text()) if kind == "para"]
    if not book:
        return blocks, False, False
    tail = shingles(words(" ".join(book[-40:])))
    everything = shingles(words(" ".join(book)))
    paras = [i for i, (kind, _) in enumerate(blocks) if kind == "para"]
    def inside(i, pool):
        s = shingles(words(blocks[i][1]))
        return bool(s) and len(s & pool) / len(s) >= 0.6
    if paras and sum(inside(i, everything) for i in paras) >= 0.9 * len(paras):
        return blocks, False, True
    last = max((i for i in paras[:60] if inside(i, tail)), default=None)
    joins = False
    after = [i for i in paras if last is None or i > last]
    if after:
        rest, cut = finish_of(book[-1], blocks[after[0]][1])
        if rest is not None:
            blocks = list(blocks)
            blocks[after[0]] = ("para", rest)
            joins = True
            last = after[0] - 1 if last is None else last
    if last is None:
        return blocks, joins, False
    dropped = sum(len(blocks[i][1].split()) for i in paras if i <= last)
    kept = [b for i, b in enumerate(blocks) if i > last or b[0] == "chapter"]
    while len(kept) > 1 and kept[0][0] == "chapter" and kept[1][0] == "break":
        kept.pop(1)   # a scene break left dangling at the top
    print(f"Left out {dropped} words at the start that {book_md.name} already has.", file=sys.stderr)
    return kept, joins, False


def finish_of(last_para, para):
    """When `para` repeats the book's (unfinished) last paragraph and goes on: (the rest of it,
    words cut). Otherwise (None, 0)."""
    have, new = last_para.split(), para.split()
    if len(new) <= len(have) or len(have) < 5:
        return None, 0
    m = difflib.SequenceMatcher(None, [w.lower() for w in have], [w.lower() for w in new[:len(have) + 10]])
    blocks = [b for b in m.get_matching_blocks() if b.size]
    end = max((b.b + b.size for b in blocks), default=0)
    if sum(b.size for b in blocks) < 0.8 * len(have) or end < 0.8 * len(have):
        return None, 0
    return " ".join(new[end:]), end


def append(book_md, md_text, joins, summaries_md=None):
    """Add this recording's transcript (and summaries) to the book's files: a chapter that the
    last recording already started carries on under its heading, and a paragraph it stopped
    in the middle of is finished."""
    new = text.markdown_to_blocks(md_text)
    book = text.markdown_to_blocks(book_md.read_text()) if book_md.is_file() else []
    last_heading = next((t for kind, t in reversed(book) if kind == "chapter"), None)
    if new and new[0][0] == "chapter" and last_heading and same_chapter(new[0][1], last_heading):
        new = new[1:]
    if joins and book and new and book[-1][0] == "para" and new[0][0] == "para":
        book[-1] = ("para", book[-1][1] + " " + new[0][1])
        new = new[1:]
    book_md.write_text(text.blocks_to_markdown(book + new))
    print(f"Added to the book transcript: {book_md}", file=sys.stderr)
    if summaries_md:
        add_summaries(summary_path(book_md), summaries_md, last_heading)


def same_chapter(a, b):
    """Two headings for one chapter ('Chapter 11: X' and 'Chapter 11: X (continued)')."""
    n = text.chapter_number(a)
    if n is not None:
        return n == text.chapter_number(b)
    def plain(h):
        return re.sub(r"\s*\(continued\)$", "", h).strip().lower()
    return plain(a) == plain(b)


def add_summaries(path, summaries_md, last_heading):
    """Add this recording's chapter summaries to the book's summaries file. The summary of a
    chapter the last recording already started is marked '(continued)'."""
    sections = re.split(r"(?m)^(?=## )", summaries_md)
    body = [s.strip() for s in sections if s.startswith("## ")]
    if body and last_heading and same_chapter(body[0].splitlines()[0][3:], last_heading):
        first, _, rest = body[0].partition("\n")
        if not first.endswith("(continued)"):
            body[0] = f"{first} (continued)\n{rest}"
    if path.is_file():
        old = path.read_text().rstrip() + "\n\n"
    else:
        old = f"# {re.sub(r'.summary$', '', path.stem)}: chapter summaries\n\n"
    path.write_text(old + "\n\n".join(body) + "\n")
    print(f"Added to the book's summaries: {path}", file=sys.stderr)
