"""Checks the finished transcript against everything the camera read: every frame's reading of
every line. The transcript is built from the clearest view of each page and then proofread, so
a word can be lost at a curled page edge, or replaced by one that merely fits. Other frames
often have the printed word. A place where they clearly agree is corrected; the rest are listed."""
import difflib
import re
import unicodedata
from collections import Counter, defaultdict
from functools import lru_cache

from .layout import word_ratio

A_WORD = re.compile(r"[^\W_]+(?:['’][^\W_]+)*")

A_PARAGRAPH = re.compile(r"""["“'‘(*]?[A-Z].*[.!?…—]["”'’)]?$""")


def norm(t):
    """Letters and digits only, no accents or case, so readings compare by their words."""
    return "".join(c for c in unicodedata.normalize("NFKD", t) if c.isalnum()).lower()


@lru_cache(maxsize=None)
def in_dictionary(w):
    return word_ratio(w) == 1.0 and w.isalpha()


class Transcript:
    """The transcript's words, and where in it any three words in a row occur."""

    def __init__(self, md):
        self.md = md
        self.spans = [(m.start(), m.end()) for m in A_WORD.finditer(md)]
        self.words = [norm(md[a:b]) for a, b in self.spans]
        self.count = Counter(self.words)
        self.at = defaultdict(list)
        for i in range(len(self.words) - 2):
            self.at[tuple(self.words[i:i + 3])].append(i)

    def known(self, w):
        """A dictionary word, or a name the book uses often enough not to be a misreading."""
        return self.count[w] >= 3 or in_dictionary(w)

    def whole_word(self, w):
        """Surely a word, not the visible half of one at a page's edge: 'col' and 'ben' are in
        the dictionary, but a short word that is really there is a common one."""
        return self.known(w) and (len(w) > 3 or (len(w) > 1 and self.count[w] >= 20))

    def place(self, words):
        """Where a line belongs: the transcript position its three-word runs agree on."""
        votes = Counter()
        for j in range(len(words) - 2):
            hits = self.at.get(tuple(words[j:j + 3]), ())
            if len(hits) <= 3:
                for h in hits:
                    votes[h - j] += 1
        if not votes:
            return None
        start, n = votes.most_common(1)[0]
        return max(0, start) if n >= 2 or len(words) <= 5 else None

    def lacks(self, words, i, looks):
        """Whether a line printed near word i really isn't in the transcript. Most lines with no
        clear place are bad readings of one that is, or scraps of the facing page."""
        if len("".join(words)) < 8:
            return False
        near = self.words[max(0, i - 12):i + 25]
        if sum(any(w == n or min(len(w), len(n)) > 3 and (w in n or n in w) for n in near)
               for w in words) > len(words) / 2:
            return False
        around = self.words[max(0, i - 900):i + 900]
        pairs, mine = set(zip(around, around[1:])), list(zip(words, words[1:]))
        if (sum(p in pairs for p in mine) > len(mine) / 3 if mine else words[0] in around):
            return False
        # Real words, or an invented language: then the same odd spelling, time after time
        return sum(len(w) for w in words if self.known(w)) >= 0.8 * len("".join(words)) or looks >= 4

    def context(self, i, before=5, after=4):
        a = self.spans[max(0, i - before)][0]
        b = self.spans[min(len(self.spans) - 1, i + after)][1]
        return " ".join(self.md[a:b].split())


def inflected(w):
    """A dictionary word with an ending the word list leaves out: planned, slipping, foxes."""
    for end in ("ed", "ing", "er", "est", "es", "ies", "ied", "s", "ly", "ness"):
        stem = w[:-len(end)]
        if w.endswith(end) and len(stem) > 2 and (
                any(in_dictionary(stem + e) for e in ("", "e", "y"))
                or stem[-1] == stem[-2] and in_dictionary(stem[:-1])):
            return True
    return False


class Readings:
    """What the frames read, word by word: how many frames read each word as it stands, how
    many read something else there, and words they read between two lines that it doesn't have."""

    def __init__(self, t):
        self.t = t
        self.same = defaultdict(set)                          # word -> frames
        self.other = defaultdict(lambda: defaultdict(set))    # word -> reading -> frames
        self.extra = defaultdict(lambda: defaultdict(set))    # word it comes before -> reading -> frames
        self.whole = defaultdict(set)                         # word -> frames with nothing extra before it
        self.lost = defaultdict(lambda: defaultdict(set))     # word it comes before -> whole line -> frames

    def add(self, rec):
        if rec.get("pass") == "fast":
            return   # quick and rough: its misreadings would outvote good ones
        frame = (rec["source"], rec.get("time"), rec.get("pass"))
        for right in (False, True):
            side = sorted((l for l in rec["lines"] if ((l["x0"] + l["x1"]) / 2 > 0.5) == right),
                          key=lambda l: l.get("ly", l["y0"]))
            placed = [self.line(l["text"], frame) for l in side]
            for i, line in enumerate(side):
                if placed[i]:
                    continue
                above = next((j for j in range(i - 1, max(-1, i - 4), -1) if placed[j]), None)
                below = next((j for j in range(i + 1, min(len(side), i + 4)) if placed[j]), None)
                if above is None or not self.own_line(line, side[above], below and side[below]):
                    continue   # (what's above the page's first line is its header)
                here = placed[above][1]
                if below is None or 0 <= placed[below][0] - here <= 1:
                    self.lost[here][line["text"].strip()].add(frame)
            for a, b, upper in zip(placed, placed[1:], side):
                if a and b and a[1] == b[0]:   # two lines in a row, with no transcript words between them
                    tail, head = a[3], b[2]
                    if tail and head and upper["text"].rstrip().endswith("-"):   # one word, split
                        tail, head = tail[:-1] + [tail[-1] + head[0]], head[1:]
                    between = tail + head
                    if between and len(between) <= 5:
                        self.extra[a[1]][" ".join(between)].add(frame)
                    elif not between:
                        self.whole[a[1]].add(frame)

    def own_line(self, line, above, below):
        """A printed line of its own within the text column, not a scrap of its neighbours or
        of the facing page."""
        def y(l):
            return l.get("ly", l["y0"])
        near = [l for l in (above, below) if l]
        height = max(l["y1"] - l["y0"] for l in near)
        return (line["x0"] >= min(l["x0"] for l in near) - 0.01
                and line["x1"] <= max(l["x1"] for l in near) + 0.01
                and min(abs(y(line) - y(l)) for l in near) > 0.5 * height)

    def line(self, text, frame):
        """Compare one line with its place in the transcript: (first and last+1 transcript word
        it matches, its words before and after those), or None if it has no clear place."""
        raw = A_WORD.findall(text)
        words = [norm(w) for w in raw]
        start = self.t.place(words)
        if start is None:
            return None
        if self.t.words[start:start + len(words)] == words:   # most lines
            for i in range(start, start + len(words)):
                self.same[i].add(frame)
            return start, start + len(words), [], []
        lo = max(0, start - 3)
        here = self.t.words[lo:start + len(words) + 3]
        match = difflib.SequenceMatcher(None, here, words, False)
        blocks = [b for b in match.get_matching_blocks() if b.size]
        if not blocks:
            return None
        for b in blocks:
            for i in range(b.size):
                self.same[lo + b.a + i].add(frame)
        for op, a1, a2, b1, b2 in match.get_opcodes():
            # Only inside the line: a word at its ends may be half hidden, and half a word
            # is often a word itself ("seen" for "seeming")
            if op == "replace" and a2 - a1 == b2 - b1 and b1 > 0 and b2 < len(words):
                for i in range(a2 - a1):
                    self.other[lo + a1 + i][raw[b1 + i]].add(frame)
        first, last = blocks[0], blocks[-1]
        return lo + first.a, lo + last.a + last.size, raw[:first.b], raw[last.b + last.size:]


def moments(frames):
    """Separate looks at the page: a frame's full and cropped passes see the same pixels."""
    return len({(source, time) for source, time, _ in frames})


def best(readings):
    """The reading most frames have, ignoring case and accents: (as most of them spell it,
    looks, share of the frames)."""
    groups = defaultdict(lambda: [Counter(), set()])
    for r, frames in readings.items():
        key = "".join(norm(w) for w in r.split())
        groups[key][0][r] += len(frames)
        groups[key][1] |= frames
    if not groups:
        return None, 0, 0
    spellings, frames = max(groups.values(), key=lambda g: (moments(g[1]), len(g[1])))
    total = moments(set().union(*readings.values()))
    # ("any thing" and "anything": a hyphen some frames missed)
    printed = min(spellings, key=lambda r: (len(r.split()), -spellings[r]))
    return printed, moments(frames), moments(frames) / total


LOOK_ALIKE = {c: group[0] for group in ("iltfjr1", "hnbmuk", "ceoags0", "vyw") for c in group}


@lru_cache(maxsize=None)
def slip(a, b):
    """The same word but for a letter, or for letters that look alike in small print (f/t,
    h/n, c/e, v/y, fi/h), so one may be just a misreading of the other."""
    def shape(w):
        return "".join(LOOK_ALIKE.get(c, c) for c in w.replace("fi", "h").replace("fl", "h"))
    x, y = shape(a), shape(b)
    same = sum(m.size for m in difflib.SequenceMatcher(None, x, y, False).get_matching_blocks())
    return max(len(x), len(y)) - same <= 1 or 2 * same / (len(x) + len(y)) >= 0.8


def odd_words(t, r):
    """[(word, context)] for words in no dictionary, not names, that few frames read that way:
    garble that proofreading left would otherwise be read aloud. (An author's invented word
    is read the same by most frames.)"""
    looks = [moments(r.same.get(i, ())) for i in range(len(t.words))]
    odd = []
    for i, w in enumerate(t.words):
        as_printed = t.md[slice(*t.spans[i])]
        if (len(w) > 2 and w.isalpha() and as_printed.islower() and t.count[w] < 3
                and not in_dictionary(w) and not inflected(w)
                and looks[i] <= 0.5 * max(looks[max(0, i - 3):i + 4])):
            odd.append((as_printed, t.context(i)))
    return odd


def check(md, records):
    """(the transcript with the clear cases corrected, [(before, after, context)],
    [(context, other reading, looks)] for the doubtful ones, the same for whole lines that
    seem to be missing, [(word, context)] for words that look like garble)."""
    t = Transcript(md)
    r = Readings(t)
    for rec in records:
        r.add(rec)
    edits, fixed, doubtful, missing = [], [], [], []
    for i, readings in list(r.other.items()):
        word = t.words[i]
        reading, looks, share = best(readings)
        mine = moments(r.same.get(i, ()))
        if looks < 2 or looks < 2 * mine or not t.known(norm(reading)):
            continue
        a, b = t.spans[i]
        new = norm(reading)
        alike = slip(word, new)
        # Not one frame read this word, and what they read isn't it misread: it was swapped in.
        # Otherwise it takes several frames to overrule one that did read it.
        sure = len(new) > 1 and looks >= 3 and share >= 0.6 and (
            not mine and not alike and t.whole_word(new)
            or not t.known(word) and looks >= 2 * mine
            or looks >= 4 * mine and not alike)
        if sure:
            edits.append((a, b, reading))
            fixed.append((md[a:b], reading, t.context(i)))
        else:
            doubtful.append((t.context(i), reading, looks))
    for i, readings in list(r.extra.items()):
        if i >= len(t.spans):
            continue
        reading, looks, share = best(readings)
        seen = moments(set().union(*readings.values()))
        if seen < 2 or seen <= moments(r.whole.get(i, ())):
            continue
        words = [norm(w) for w in reading.split()]
        if looks >= 3 and share >= 0.6 and all(map(t.whole_word, words)):
            a = t.spans[i - 1][1] if i else 0
            edits.append((a, a, " " + reading))
            fixed.append(("", reading, t.context(i)))
        elif any(len(w) > 1 for w in words):
            doubtful.append((t.context(i), f"+ {reading}", looks))
    for i, readings in r.lost.items():
        reading, looks, _ = best(readings)
        # A line lost whole is nearly always a short paragraph, so it starts and ends like one
        if looks >= 2 and i < len(t.spans) and A_PARAGRAPH.match(reading) and t.lacks([norm(w) for w in A_WORD.findall(reading)], i, looks):
            missing.append((t.context(i), reading, looks))
    out, last = [], 0
    for a, b, new in sorted(edits):
        if a >= last:
            out += [md[last:a], new]
            last = b
    corrected = {md[a:b] for a, b, _ in edits}
    odd = [(w, near) for w, near in odd_words(t, r) if w not in corrected]
    return "".join(out) + md[last:], fixed, doubtful, missing, odd


def report(fixed, doubtful, missing, odd):
    """What the check did, for the .check.txt beside the transcript; "" when there's nothing."""
    parts = []
    if missing:
        parts.append("Printed lines the transcript may lack (each goes about where the text beside it is):\n" +
                     "\n".join(f"  {line}\n      near: {near}" for near, line, _ in missing))
    if odd:
        parts.append("Words in no dictionary that few frames read this way (garble, or the author's invention):\n" +
                     "\n".join(f"  {word}\n      in: {near}" for word, near in odd))
    if doubtful:
        parts.append("Doubtful words (the transcript, then what some frames read there; + means an extra word):\n" +
                     "\n".join(f"  {near}\n      read: {reading}" for near, reading, _ in doubtful))
    if fixed:
        parts.append("Corrected, because the frames agree:\n" +
                     "\n".join(f"  {old or '(left out)'} -> {new}\n      in: {near}" for old, new, near in fixed))
    return "\n\n".join(parts) + "\n" if parts else ""
