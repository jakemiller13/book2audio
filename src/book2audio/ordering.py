"""Put pages in book order: match the many views of each page (video frames, repeat
photos), keep the clearest one, and settle each page's number by vote."""
import difflib
import functools
import re
import statistics
import sys
from collections import Counter

from . import layout


def shingles(page):
    words = re.findall(r"[a-z]+", " ".join(r["text"] for r in page["body"]).lower())
    return {tuple(words[i:i + 3]) for i in range(len(words) - 2)}


def order_pages(pages):
    """Group views of the same page (several photos / video frames) by shared text,
    keep the best view of each, and sort by page number (inferred where unreadable)."""
    # 1. Cluster by text: two views are the same page if they share most word triples.
    clusters = []
    for idx, p in enumerate(pages):
        p["shingles"] = shingles(p)
        if len(p["shingles"]) < 3:
            continue  # a sliver of a page mid-turn
        best, best_score = None, 0.0
        for c in clusters:
            score = len(p["shingles"] & c["shingles"]) / min(len(p["shingles"]), len(c["shingles"]))
            if score > best_score:
                best, best_score = c, score
        if best is not None and best_score > 0.4:
            best["members"].append(p)
            best["shingles"] |= p["shingles"]
        else:
            clusters.append({"members": [p], "shingles": set(p["shingles"]), "first": idx})
    clusters = drop_garbled_copies(clusters)
    for c in clusters:
        for m in c["members"]:
            m["cluster"] = c
    clusters = drop_turning_leaves(clusters, pages)

    fix_confused_digits(pages)

    # Misread page numbers ("867" for 267) would scramble the order. A real number has
    # support: some *other* page nearby in the numbering. (Not "close to the median":
    # several recordings can cover separate stretches of the book.)
    read = [(p["number"], id(p["cluster"])) for p in pages if p.get("cluster") and p["number"] is not None]
    if len({cid for _, cid in read}) > 1:
        for p in pages:
            if p.get("cluster") and p["number"] is not None and not any(
                    cid != id(p["cluster"]) and 0 < abs(n - p["number"]) <= 4 for n, cid in read):
                p["number"] = None

    # 2. Vote on each page's number: its own readings, plus the facing page's readings
    #    +/- 1 (a frame showing 276|277 is evidence for both).
    votes = {id(c): Counter() for c in clusters}
    for p in pages:
        if p.get("cluster") and p["number"] is not None:
            votes[id(p["cluster"])][p["number"]] += 1
    for p in pages:   # a page facing a blank one: the blank page's number, +/- 1
        if p.get("cluster") and p.get("facing_number") is not None:
            votes[id(p["cluster"])][p["facing_number"] + (1 if p["side"] == 1 else -1)] += 1
    frames = {}
    for p in pages:
        if p.get("cluster"):
            frames.setdefault((p["source"], p["time"]), []).append(p)
    for spread in frames.values():
        if len(spread) != 2:
            continue
        l, r = sorted(spread, key=lambda p: p["side"])
        if l["cluster"] is r["cluster"]:
            continue
        if r["number"] is not None:
            votes[id(l["cluster"])][r["number"] - 1] += 1
        if l["number"] is not None:
            votes[id(r["cluster"])][l["number"] + 1] += 1
    for c in clusters:
        v = votes[id(c)]
        c["number"] = v.most_common(1)[0][0] if v else None
    mates = spread_partners(frames)
    follow_facing_page(clusters, mates)
    out_of_sequence(clusters)
    later_twins(clusters)

    # 3. Anything still unnumbered: in a video, a spread follows the spread before it (its left
    #    page one after that spread's right page); anything else follows whatever came just
    #    before it in the input. Books that print the page number at the foot of the page get
    #    it read in only a few frames, so most spreads are numbered this way.
    clusters.sort(key=lambda c: c["first"])
    between_spreads(clusters, mates)
    if any(c["number"] is not None for c in clusters):
        last_spread = {}   # video -> the right-hand page number of the latest spread
        for prev, c in zip([None] + clusters, clusters):
            mate, side = mates.get(id(c), (None, None))
            if c["number"] is None and mate is not None:
                if mate["number"] is not None:
                    c["number"] = mate["number"] + (1 if side == 1 else -1)
                elif c["members"][0]["source"] in last_spread:
                    c["number"] = last_spread[c["members"][0]["source"]] + (1 if side == 0 else 2)
            if c["number"] is None and prev is not None and prev["number"] is not None:
                # A chapter page facing a blank one: the blank page has a number too.
                c["number"] = prev["number"] + (2 if best_view(c).get("blank_facing") else 1)
            if mate is not None and c["number"] is not None:
                last_spread[c["members"][0]["source"]] = c["number"] + (1 if side == 0 else 0)
        # Before the first numbered page, count down from the lowest number that follows (a
        # spread's right page is often read first: page 1 comes before 2, not before 3).
        # Count in spread order, left page before right: the order pages first appear on
        # screen isn't enough, as the right page can flash past alone mid-turn before the
        # spread settles.
        first_known = next(i for i, c in enumerate(clusters) if c["number"] is not None)
        lowest = min(c["number"] for c in clusters[first_known:first_known + 4] if c["number"] is not None)
        def spread_order(c):
            mate, side = mates.get(id(c), (None, None))
            if mate is None or mate["first"] >= clusters[first_known]["first"]:
                return c["first"], 0
            return min(c["first"], mate["first"]), side
        before = sorted(clusters[:first_known], key=spread_order)
        for c in reversed(before):
            lowest -= 1
            c["number"] = lowest
        clusters[:first_known] = before
        # Two pages can end up with one number. Usually one is a frame or two glimpsed in
        # motion (e.g. while paging back), numbered from a misread facing page: keep the
        # page whose own frames show that number most often, then the one seen in more
        # frames, then the clearer one. Pages each seen in several frames are both real
        # (two views of the same page would have been grouped by their text), so the
        # numbering is what's wrong: keep both, in the order they were first seen.
        def claim(c):
            reads = sum(1 for m in c["members"] if m["number"] == c["number"])
            return reads, len(c["members"]), best_view(c)["quality"]
        by_number = {}
        for c in clusters:
            by_number.setdefault(c["number"], []).append(c)
        for n, same in by_number.items():
            seen = [c for c in same if len(c["members"]) >= 3]
            by_number[n] = sorted(seen, key=lambda c: c["first"]) if len(seen) > 1 else [max(same, key=claim)]
        clusters = [c for n in sorted(by_number) for c in by_number[n]]
        # The blank page facing a chapter opening isn't missing.
        blank = {c["number"] + (-1 if best_view(c)["side"] == 1 else 1)
                 for c in clusters if best_view(c).get("blank_facing")}
        nums = sorted(set(by_number) | blank)
        gaps = [f"{a + 1}-{b - 1}" if b - a > 2 else str(a + 1)
                for a, b in zip(nums, nums[1:]) if b - a > 1]
        if gaps:
            print(f"Warning: missing page(s) {', '.join(gaps)}", file=sys.stderr)

    ordered = []
    for c in clusters:
        view = best_view(c)
        view["number"] = c["number"]
        restore_last_line(view, c["members"])
        restore_missing_lines(view, c["members"])
        ordered.append(view)
    return ordered


def restore_last_line(view, members):
    """Even the clearest view of a page can miss a short last line (one word ending a
    sentence) that most of the page's other clear views read: add it back."""
    if not view["body"] or view["body"][-1].get("short"):
        return   # the page ends with the end of a paragraph: nothing missing

    def key(text):
        return re.sub(r"[^a-z]", "", text.lower())[-12:]

    last = key(view["body"][-1]["text"])
    good = [m for m in members if m is not view and m["body"] and m["quality"] >= 0.8 * view["quality"]]
    longer = [m for m in good if len(m["body"]) >= 2 and key(m["body"][-2]["text"]) == last]
    if last and good and len(longer) > len(good) / 2:
        best = max(longer, key=lambda m: m["quality"])
        view["body"] = view["body"] + [dict(best["body"][-1])]


def restore_missing_lines(view, members):
    """Even the clearest view of a page can miss a line in the middle of it, most often a
    paragraph's short last line ("asked."). Another clear view that reads a line between the
    same two neighbours shows what's missing: add it back. One view is enough when the
    clearest view has an empty line's height there; otherwise two must agree."""
    body = view["body"]
    if len(body) < 3:
        return

    def key(text):
        return re.sub(r"[^a-z]", "", text.lower())

    @functools.lru_cache(maxsize=None)
    def same(a, b):
        a, b = key(a), key(b)
        if len(a) < 8 or len(b) < 8:
            return False
        m = difflib.SequenceMatcher(None, a, b)
        # (the quick ratios are upper bounds, and rule out nearly every pair)
        return m.real_quick_ratio() >= 0.8 and m.quick_ratio() >= 0.8 and m.ratio() >= 0.8

    good = [m for m in members if m is not view and m["body"] and m["quality"] >= 0.6 * view["quality"]]
    spacing = view.get("spacing") or 0
    found = {}   # index in body -> [rows read between body[i] and body[i + 1]]
    for m in good:
        rows = m["body"]
        for j in range(len(rows) - 2):
            mid = rows[j + 1]
            if len(key(mid["text"])) < 2 or layout.word_ratio(mid["text"]) < 0.5:
                continue
            for i in range(len(body) - 1):
                if (same(rows[j]["text"], body[i]["text"]) and same(rows[j + 2]["text"], body[i + 1]["text"])
                        and not any(same(mid["text"], r["text"]) for r in body)):
                    found.setdefault(i, []).append(mid)
    for i in sorted(found, reverse=True):
        # A piece of a line already there is not a missing line: where the page curls, some
        # frames split a line's first or last words off into a line of their own.
        def words(text):
            return re.findall(r"[a-z]+", text.lower())
        near = [words(body[i]["text"]), words(body[i + 1]["text"])]
        reads = [r for r in found[i] if not any(
            (w := words(r["text"])) and (n[:len(w)] == w or n[-len(w):] == w) for n in near)]
        if not reads:
            continue
        slot = spacing and body[i + 1]["ly"] - body[i]["ly"] >= 1.6 * spacing
        common = Counter(key(r["text"]) for r in reads).most_common(1)[0]
        if slot or common[1] >= 2:
            row = dict(max((r for r in reads if key(r["text"]) == common[0]), key=lambda r: r["conf"]))
            row["para_start"] = bool(body[i].get("short"))
            row["scene_break"] = False
            row["ly"] = (body[i]["ly"] + body[i + 1]["ly"]) / 2
            body.insert(i + 1, row)


def spread_partners(frames):
    """In a video, the two pages of a spread are seen side by side in many frames; a page
    glimpsed mid-turn, in one or two. {id(cluster): (facing cluster, 0 for the left page or
    1 for the right)} for pages that are each other's most frequent neighbour in at least
    three frames."""
    pairs, clusters = Counter(), {}
    for views in frames.values():
        if len(views) != 2:
            continue
        l, r = sorted(views, key=lambda p: p["side"])
        if l["side"] == r["side"] or l["cluster"] is r["cluster"]:
            continue
        pairs[id(l["cluster"]), id(r["cluster"])] += 1
        clusters[id(l["cluster"])], clusters[id(r["cluster"])] = l["cluster"], r["cluster"]
    best = {}
    for (l, r), n in pairs.items():
        for me, other, side in ((l, r, 0), (r, l, 1)):
            if n > best.get(me, (None, None, 0))[2]:
                best[me] = (other, side, n)
    return {me: (clusters[other], side) for me, (other, side, n) in best.items()
            if n >= 3 and best.get(other, (None,))[0] == me}


def bigrams(page):
    words = re.findall(r"[a-z]+", " ".join(r["text"] for r in page["body"]).lower())
    return {tuple(words[i:i + 2]) for i in range(len(words) - 1)}


def drop_garbled_copies(clusters):
    """A page glimpsed in a frame or two while moving (mid-turn, camera shake) can be read so
    badly that it doesn't join the clear views of the same page; often with a misread page
    number too, so it lands in the wrong place as a garbled extra page. Drop such a cluster
    when much of its text is in a far clearer one."""
    keep = []
    for c in clusters:
        q = best_view(c)["quality"]
        mine = set().union(*(bigrams(m) for m in c["members"]))
        def copy_of(d):
            if d is c or best_view(d)["quality"] <= q:
                return False
            shared = len(mine & set().union(*(bigrams(m) for m in d["members"]))) / len(mine)
            return shared > 0.5 or (shared > 0.25 and best_view(d)["quality"] >= 2 * q)
        garbled = len(c["members"]) <= 2 and len(mine) >= 10 and any(copy_of(d) for d in clusters)
        if not garbled and not blurred_frame(c, clusters):
            keep.append(c)
    return keep


def follow_facing_page(clusters, mates):
    """A page whose own number was never read (a chapter opening has none) is numbered from the
    page it faces, once that page's number is settled. Counting each frame's reading of the
    facing page instead lets one misread frame (515 for 513) tie with a good one."""
    for c in clusters:
        mate, side = mates.get(id(c), (None, None))
        if mate is None or mate["number"] is None or any(m["number"] is not None for m in c["members"]):
            continue
        if any(m["number"] == mate["number"] for m in mate["members"]):
            c["number"] = mate["number"] + (1 if side == 1 else -1)


def between_spreads(clusters, mates):
    """Number a spread on which no number was read. It normally follows the spread filmed
    before it, but when pages were turned back and forth those numbers can belong to pages
    already seen; then it goes just before the spread filmed after it, if that place is free."""
    used = {c["number"] for c in clusters if c["number"] is not None}
    spreads, seen = [], set()   # (left page, right page) in the order filmed
    for c in clusters:
        mate, side = mates.get(id(c), (None, None))
        if mate is not None and id(c) not in seen:
            seen |= {id(c), id(mate)}
            spreads.append((c, mate) if side == 0 else (mate, c))

    def left_number(spread):
        l, r = spread
        return l["number"] if l["number"] is not None else r["number"] - 1 if r["number"] is not None else None

    for before, spread, after in zip(spreads, spreads[1:], spreads[2:]):
        if left_number(spread) is not None:
            continue
        b, a = left_number(before), left_number(after)
        if b is None or a is None or not {b + 2, b + 3} & used or {a - 2, a - 1} & used:
            continue
        spread[0]["number"], spread[1]["number"] = a - 2, a - 1
        used |= {a - 2, a - 1}


def out_of_sequence(clusters, around=3, far=12):
    """In a video, pages come in order. A page number that is far from those of the pages
    filmed just before and after it, while they agree with each other, is a misread (a 6
    read as 8, a dropped first digit): forget it, so the page is numbered from its place
    in the video. Neighbours that disagree among themselves (a jump to another part of
    the book) leave the number alone."""
    for c in clusters:
        # A page can also have photos among its views, which have no time: its place in the
        # video is where the video shows it.
        filmed = [m for m in c["members"] if m.get("time") is not None]
        c["seq_first"] = min((m["time"] for m in filmed), default=0)
        c["seq_source"] = filmed[0]["source"] if filmed else None
    by_source = {}
    for c in clusters:
        if c["number"] is not None and c["seq_source"] is not None:
            by_source.setdefault(c["seq_source"], []).append(c)
    wrong = []
    for seq in by_source.values():
        seq.sort(key=lambda c: c["seq_first"])
        for i, c in enumerate(seq):
            near = [d["number"] for d in seq[max(0, i - around):i] + seq[i + 1:i + 1 + around]]
            if len(near) < 4:
                continue
            middle = sorted(near)[len(near) // 2]
            agree = sum(1 for n in near if abs(n - middle) <= far)
            if agree >= len(near) - 1 and abs(c["number"] - middle) > far:
                wrong.append(c)   # (one other misread page nearby is allowed for)
    for c in wrong:
        c["number"] = None


def later_twins(clusters):
    """Two different pages on the same side of a video, each seen clearly in several frames,
    can read as one number when a digit is misread in every frame (418 as 416, a spread
    later). Pages come in order, so the one filmed after the other is the misread: forget its
    number, so it is numbered from the spread before it. (A page filmed again after paging
    back is grouped with its first views by text, so it is never its own twin.) Only a lone
    pair, and only when the page a spread later is missing: a book that numbers each
    section's pages anew brings the same small numbers round again and again."""
    by_key = {}
    for c in clusters:
        first = c["members"][0]
        if c["number"] is None or first.get("time") is None or len(c["members"]) < 3:
            continue
        by_key.setdefault((first["source"], first["side"], c["number"]), []).append(c)
    used = {c["number"] for c in clusters if c["number"] is not None}
    for (_, _, n), same in by_key.items():
        if len(same) != 2 or n + 2 in used:
            continue
        earlier, later = sorted(same, key=lambda c: min(m["time"] for m in c["members"]))
        if min(m["time"] for m in later["members"]) > max(m["time"] for m in earlier["members"]):
            later["number"] = None


def drop_turning_leaves(clusters, pages):
    """A page seen in a single video frame, beside a page that is seen in many frames with a
    different facing page, isn't a page of its own: it's the leaf being turned, caught in
    motion and read as garble. Drop it."""
    frames = {}
    for p in pages:
        if p.get("cluster") and p.get("time") is not None:
            frames.setdefault((p["source"], p["time"]), []).append(p)
    mates = spread_partners(frames)
    leaves = set()
    for c in clusters:
        me = c["members"][0]
        if len(c["members"]) != 1 or me.get("time") is None:
            continue
        for other in frames.get((me["source"], me["time"]), []):
            mate = mates.get(id(other["cluster"]))
            if other["side"] != me["side"] and mate is not None and mate[0] is not c:
                leaves.add(id(c))
    for c in clusters:
        if id(c) in leaves:
            c["members"][0]["cluster"] = None
    return [c for c in clusters if id(c) not in leaves]


def unclear_lines(view, most=4):
    """Lines of a page that its video frames read differently (blurred or covered in most of
    them), each with the other frames' readings: [(line, [other readings])]. Proofreading
    can often piece the printed words together from several bad readings."""
    def norm(t):
        return " ".join(t.split()).lower()
    others = sorted((m for m in view["cluster"]["members"]
                     if m is not view and m["quality"] >= 0.5 * view["quality"]),
                    key=lambda m: -m["quality"])[:8]
    out = []
    for i, row in enumerate(view["body"]):
        line = row["text"].strip()
        if len(line) < 20:
            continue
        readings = []
        for m in others:
            near = [r["text"].strip() for r in m["body"][max(0, i - 3):i + 4]]
            scored = [(difflib.SequenceMatcher(None, norm(line), norm(t)).ratio(), t) for t in near
                      if difflib.SequenceMatcher(None, norm(line), norm(t)).real_quick_ratio() >= 0.5]
            if scored:
                ratio, text = max(scored)
                if ratio >= 0.5:
                    readings.append((ratio, text))
        if len(readings) >= 2 and sum(r for r, _ in readings) / len(readings) < 0.85:
            alts = Counter(t for _, t in readings if norm(t) != norm(line))
            if alts:
                out.append((line, [t for t, _ in alts.most_common(most)]))
    return out


def blurred_frame(c, clusters):
    """A single video frame of a page in motion, read too badly to match its clear views
    by text: it's a copy if the page it shares most words with is shown, clearly and in
    several frames, on the same side of the screen within a second of it."""
    if len(c["members"]) != 1:
        return False
    me = c["members"][0]
    mine = bigrams(me)
    if me.get("time") is None or len(mine) < 10:
        return False
    def shared(d):
        return len(mine & set().union(*(bigrams(m) for m in d["members"]))) / len(mine)
    others = [d for d in clusters if d is not c and len(d["members"]) >= 3]
    if not others:
        return False
    d = max(others, key=shared)
    return shared(d) >= 0.2 and best_view(d)["quality"] > me["quality"] and any(
        m["source"] == me["source"] and m["side"] == me["side"] and abs(m["time"] - me["time"]) <= 1
        for m in d["members"])


def best_view(cluster):
    """The clearest view of the page. A small chapter numeral is often read in only one or two
    of a page's frames, so if any frame found a chapter heading the page keeps it: from the
    best of those frames if it is nearly as clear, otherwise carried over to the clearest one."""
    members = cluster["members"]
    view = max(members, key=lambda p: p["quality"])
    opened = [p for p in members if p.get("chapter")]
    if opened and not view.get("chapter"):
        label = Counter(p["chapter"] for p in opened).most_common(1)[0][0]
        best_opened = max(opened, key=lambda p: p["quality"])
        if best_opened["quality"] >= 0.8 * view["quality"]:
            view = best_opened
        view["chapter"] = label
    return view


# Digits the recognizer mixes up in page numbers, small and set in the corner: a run of
# frames where every "6xx" read as "8xx" put a hundred pages at the end of the book.
CONFUSED_DIGITS = {"6": "85", "8": "6309", "3": "8", "5": "6", "0": "8", "9": "8", "1": "7", "7": "1"}


def fix_confused_digits(pages, window=6.0):
    """In a video, frames a few seconds apart show pages a few apart. A number far from
    what the frames around it read, which one swapped or extra digit brings in line with
    them, is that digit misread: use the corrected number."""
    timed = sorted((p for p in pages if p.get("time") is not None and p["number"] is not None),
                   key=lambda p: (p["source"], p["time"]))
    for p in timed:
        n = p["number"]
        near = [q["number"] for q in timed if q["source"] == p["source"] and q["number"] != n
                and abs(q["time"] - p["time"]) <= window]
        if len(near) < 3:
            continue
        mid = statistics.median(near)
        if abs(n - mid) <= 10:
            continue
        s = str(n)
        variants = {int(s[:i] + d + s[i + 1:]) for i, c in enumerate(s) for d in CONFUSED_DIGITS.get(c, "")}
        variants |= {int(s[:i] + s[i + 1:]) for i in range(len(s)) if len(s) > 1}
        best = min(variants, key=lambda v: abs(v - mid), default=None)
        if best is not None and abs(best - mid) <= 6:
            p["number"] = best
