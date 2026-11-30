"""How particular words are said. The voice guesses unfamiliar words (invented names, words in
other languages) from their spelling; a pronunciation list (--pronunciations FILE) tells it
exactly. Each line is  word = how it sounds,  written as a respelling (SEAL-sin), as IPA
between slashes, or as "letters"."""
import difflib
import re
import sys
from collections import Counter
from pathlib import Path

WORD = r"[A-Za-z][A-Za-z0-9'’-]*"
VOWELS = set("aeiouæɐɑɒɔəɚɛɜɪʊʌᵻɨ")

# The respelling key, longest spellings first. A syllable in CAPITALS is stressed.
RESPELL_VOWELS = [
    ("eye", "aɪ"), ("igh", "aɪ"), ("air", "ɛɹ"), ("are", "ɛɹ"), ("ear", "ɪɹ"), ("ire", "aɪɹ"),
    ("ore", "ɔːɹ"),
    ("ay", "eɪ"), ("ai", "eɪ"), ("ah", "ɑː"), ("aw", "ɔː"), ("ow", "aʊ"), ("oy", "ɔɪ"), ("oi", "ɔɪ"),
    ("oo", "uː"), ("ew", "juː"), ("eu", "juː"), ("ee", "iː"), ("ea", "iː"), ("oh", "oʊ"), ("oa", "oʊ"),
    ("eh", "ɛ"), ("uh", "ʌ"), ("ih", "ɪ"), ("ye", "aɪ"), ("ar", "ɑːɹ"), ("or", "ɔːɹ"),
    ("er", "ɜːɹ"), ("ur", "ɜːɹ"), ("ir", "ɜːɹ"),
    ("a", "æ"), ("e", "ɛ"), ("i", "ɪ"), ("o", "ɑː"), ("u", "ʌ"),
]
MAGIC_E = {"a": "eɪ", "e": "iː", "i": "aɪ", "o": "oʊ", "u": "uː"}   # "vice", "ace", "rope"
RESPELL_CONSONANTS = [
    ("tch", "tʃ"), ("sh", "ʃ"), ("ch", "tʃ"), ("th", "θ"), ("dh", "ð"), ("zh", "ʒ"), ("kh", "x"),
    ("ng", "ŋ"), ("ph", "f"), ("wh", "w"), ("qu", "kw"), ("ck", "k"),
    ("j", "dʒ"), ("g", "ɡ"), ("c", "k"), ("x", "ks"), ("y", "j"), ("r", "ɹ"),
]


def respelling_to_ipa(said):
    """'SEAL-sin' -> 'sˈiːlsɪn'. Syllables are split by hyphens; a syllable in capitals is
    stressed (the first one most), and with none in capitals the first syllable is."""
    syllables = [s for s in said.split("-") if s]
    stressed = [i for i, s in enumerate(syllables) if len(s) > 1 and s.isupper()] or [0]
    out = []
    for i, syl in enumerate(syllables):
        mark = "ˈ" if i == stressed[0] else "ˌ" if i in stressed else ""
        out.append(syllable_ipa(syl.lower(), mark))
    return "".join(out)


def syllable_ipa(s, mark):
    """One respelled syllable as IPA, with the stress mark (if any) before its first vowel."""
    s = re.sub(r"([b-df-hj-np-tv-z])\1", r"\1", s)                     # "nn" is one n
    s = re.sub(r"c(?=[eiy])", "s", s)                                   # "ace", "cinder"
    magic = None
    if re.fullmatch(r"[^aeiouy]*[aeiou][^aeiouyr]e", s):                # magic e: "vice", "ace"
        s = s[:-1]
        magic = re.search(r"[aeiou]", s).start()
    if s.endswith("y") and not re.search(r"[aeiou]", s[:-1]):         # "fly", "my"
        s = s[:-1] + "ye"
    out, i, marked = [], 0, False
    while i < len(s):
        if i == magic:
            out.append(mark + MAGIC_E[s[i]])
            marked, i = True, i + 1
            continue
        for spelling, ipa in (RESPELL_VOWELS if s[i] in "aeiou" or s.startswith("ye", i) and i else []):
            if s.startswith(spelling, i):
                if spelling == "e" and s[i + 1:i + 2] in tuple("aiou"):  # "meoo": mee-oo
                    ipa = "iː"
                elif spelling == "uh" and not mark:
                    ipa = "ə"
                elif spelling in ("er", "ur", "ir") and not mark:
                    ipa = "ɚ"
                if mark and not marked:
                    ipa, marked = mark + ipa, True
                out.append(ipa)
                i += len(spelling)
                break
        else:
            for spelling, ipa in RESPELL_CONSONANTS:
                if s.startswith(spelling, i):
                    out.append(ipa)
                    i += len(spelling)
                    break
            else:
                out.append(s[i])
                i += 1
    return "".join(out)


# IPA back to an everyday spelling, for a voice that only reads text (--emotion). Longest first.
SPELL_VOWELS = [
    ("aɪɚ", "ire"), ("aɪɹ", "ire"), ("aɪə", "ire"), ("ɛɹ", "are"), ("ɛə", "are"), ("eəɹ", "are"),
    ("ɪɹ", "eer"), ("ɪə", "eer"), ("ɑːɹ", "ar"), ("ɑɹ", "ar"), ("ɔːɹ", "or"), ("ɔɹ", "or"),
    ("oːɹ", "or"), ("ʊɹ", "oor"), ("ɜːɹ", "er"), ("ɜː", "er"), ("ɝ", "er"), ("ɚ", "er"),
    ("juː", "yoo"), ("eɪ", "ay"), ("aɪ", "eye"), ("oʊ", "oh"), ("əʊ", "oh"), ("aʊ", "ow"),
    ("ɔɪ", "oy"), ("iː", "ee"), ("uː", "oo"), ("ɑː", "ah"), ("ɔː", "aw"),
    ("æ", "a"), ("ɛ", "e"), ("ɪ", "i"), ("ᵻ", "i"), ("ɨ", "i"), ("ʊ", "oo"), ("ʌ", "u"),
    ("ə", "uh"), ("ɐ", "uh"), ("ɑ", "ah"), ("ɒ", "o"), ("ɔ", "aw"), ("i", "ee"), ("u", "oo"),
    ("e", "ay"), ("o", "oh"), ("a", "ah"),
]
SPELL_CONSONANTS = [
    ("dʒ", "j"), ("tʃ", "ch"), ("ʃ", "sh"), ("ʒ", "zh"), ("θ", "th"), ("ð", "th"), ("ŋ", "ng"),
    ("ɹ", "r"), ("r", "r"), ("ɡ", "g"), ("g", "g"), ("j", "y"), ("x", "kh"), ("ɾ", "t"), ("ɫ", "l"),
    ("ʔ", ""), ("ç", "h"),
]
SHORT_VOWELS = {"a", "e", "i", "u", "o", "oo"}   # read short only before a consonant ('Shan', 'Kim')


def ipa_to_respelling(ipa):
    """'zˈɑːɹəθɛl' -> 'Zahruhthel', 'vˈɛɹ' -> 'Vare', 'ˈvɛlɪndɔɹ' -> 'Vellindor': spellings a
    reader of English says the same way every time."""
    ipa = re.sub(r"[ˈˌ. ]", "", ipa)
    vowel_start = lambda j: j < len(ipa) and any(ipa.startswith(k, j) for k, _ in SPELL_VOWELS)
    tokens = []   # [spelling, is_vowel]
    i = 0
    while i < len(ipa):
        hit = None
        for k, v in SPELL_VOWELS:
            # an r-colored vowel before another vowel is a plain vowel and an r ('Terissuh')
            if ipa.startswith(k, i) and not (k[-1] in "ɹɚ" and len(k) > 1 and vowel_start(i + len(k))):
                hit = (k, v, True)
                break
        if not hit:
            hit = next(((k, v, False) for k, v in SPELL_CONSONANTS if ipa.startswith(k, i)), None)
        if not hit:
            hit = (ipa[i], ipa[i] if ipa[i].isascii() else "", False)
        tokens.append([hit[1], hit[2]])
        i += len(hit[0])
    tokens = [t for t in tokens if t[0]]
    n = len(tokens)
    out = []
    for k, (s, vowel) in enumerate(tokens):
        nxt = tokens[k + 1] if k + 1 < n else None
        after = tokens[k + 2] if k + 2 < n else None
        if s == "eye" and k > 0:
            # mid-word: 'Kogl-yne' with a silent e when one consonant ends the word, else 'y'
            if nxt and not nxt[1] and after is None:
                out.append("y" + nxt[0] + "e")
                tokens[k + 1][0] = ""
                continue
            s = "y"
        out.append(s)
        # a short vowel is read short only with a consonant after it: 'Shan-nuh', 'Ev-ven'
        if (vowel and s in SHORT_VOWELS and nxt and not nxt[1] and len(nxt[0]) == 1
                and nxt[0] not in "rwyh" and after and after[1]):
            out.append(nxt[0])
    word = "".join(out)
    if word.startswith("eye") and len(word) > 3:
        word = "I" + word[3:]
    return word[:1].upper() + word[1:]


def plural(ipa):
    """The sound of a possessive or plural ending after a word: s, z or iz."""
    last = ipa.rstrip("ː")[-1:]
    if ipa.endswith(("s", "z", "ʃ", "ʒ", "tʃ", "dʒ")):
        return "ɪz"
    return "s" if last in ("p", "t", "k", "f", "θ") else "z"


def read_list(path):
    """{word: sounds} from a pronunciation list. Sounds are IPA, or 'LETTERS'."""
    entries = {}
    for n, line in enumerate(Path(path).expanduser().read_text().splitlines(), 1):
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        word, sep, said = (s.strip() for s in line.partition("="))
        if not sep or not re.fullmatch(WORD, word) or not said:
            print(f"  {Path(path).name} line {n}: expected  word = how it sounds", file=sys.stderr)
            continue
        if said.lower() == "letters":
            entries[word.lower()] = "LETTERS"
        elif said.startswith("/"):
            entries[word.lower()] = said.strip("/ ").replace("'", "ˈ")
        elif re.fullmatch(r"[A-Za-z]+(-[A-Za-z]+)*", said):
            entries[word.lower()] = respelling_to_ipa(said)
        else:
            print(f"  {Path(path).name} line {n}: write the sounds with letters and hyphens "
                  f"(SEAL-sin), or as IPA between slashes", file=sys.stderr)
    return entries


class Pronouncer:
    """Turns a paragraph into the voice's phonemes: the listed sounds for listed words (and their
    possessives and plurals), the voice's own guess for everything else."""

    def __init__(self, entries):
        self.entries = entries
        self.ready = None
        keys = sorted(entries, key=len, reverse=True)
        self.pattern = re.compile(r"(?<![A-Za-z0-9'’-])(" + "|".join(map(re.escape, keys)) +
                                  r")(['’]s|s)?(?![A-Za-z0-9])", re.I) if keys else None

    def sounds(self, word, tokenizer):
        if self.ready is None:
            self.ready = {w: "".join(c for c in stress_before_vowel(p) if c in tokenizer.vocab) if p != "LETTERS" else p
                          for w, p in self.entries.items()}
        return self.ready[word.lower()]

    def phonemes(self, text, tokenizer, lang):
        if not self.pattern:
            return tokenizer.phonemize(text, lang)
        parts, last = [], 0
        for m in self.pattern.finditer(text):
            parts.append(guess(text[last:m.start()], tokenizer, lang))
            ipa = self.sounds(m.group(1), tokenizer)
            if ipa == "LETTERS":
                ipa = tokenizer.phonemize(" ".join(m.group(1).upper()), lang).strip(" .")
            if m.group(2):
                ipa += plural(ipa)
            parts.append(ipa)
            last = m.end()
        parts.append(guess(text[last:], tokenizer, lang))
        return re.sub(r"\s+([,.;:!?…)])", r"\1", " ".join(p for p in parts if p and p != "-"))

    def respell(self, text):
        """The text with each listed word written the way it sounds ('Vare' for a name that
        rhymes with 'chair'), for a voice that reads plain text rather than phonemes (--emotion)."""
        if not self.pattern:
            return text
        def sub(m):
            ipa = self.entries[m.group(1).lower()]
            said = (" ".join(m.group(1).upper()) if ipa == "LETTERS" else ipa_to_respelling(ipa))
            return said + (m.group(2) or "")
        return self.pattern.sub(sub, text)

    def used_in(self, text):
        """The listed words that appear in the text."""
        return sorted({m.group(1).lower() for m in self.pattern.finditer(text)}) if self.pattern else []


DICTIONARY = Path("/usr/share/dict/words")   # the word list that comes with macOS


def ordinary_words():
    """The macOS word list, lowercased (empty if it's missing)."""
    try:
        return {w.strip().lower() for w in DICTIONARY.read_text().split()}
    except OSError:
        return set()


def is_ordinary(word, ordinary):
    w = word.lower()
    stems = {w, re.sub(r"s$", "", w), re.sub(r"es$", "", w)}
    for end in ("ed", "ing", "ly"):   # the word list has no inflected forms
        if w.endswith(end):
            stem = w[:-len(end)]
            stems |= {stem, stem + "e", stem[:-1] if stem[-2:-1] == stem[-1:] else stem}
    return bool(stems & ordinary)


def name_counts(text, ordinary):
    """{name: count}: capitalized words that aren't ordinary English words."""
    counts = Counter()
    for w in re.findall(r"(?<![A-Za-z'’-])[A-Z][a-z]{2,}(?![A-Za-z]|['’]t)", text):
        base = re.sub(r"['’]s$", "", w)
        if not is_ordinary(base, ordinary):
            counts[base] += 1
    return counts


def new_names(text, pron=None, least=2):
    """[(word, count)]: capitalized words, seen at least `least` times, that aren't ordinary
    English words and aren't in the pronunciation lists, most frequent first. These are the
    invented names the voice is most likely to say wrongly."""
    ordinary = ordinary_words()
    if not ordinary:
        return []
    listed = set(pron.entries) if pron else set()
    counts = {w: n for w, n in name_counts(text, ordinary).items()
              if w.lower() not in listed and re.sub(r"s$", "", w.lower()) not in listed}
    return sorted(((w, n) for w, n in counts.items() if n >= least), key=lambda x: (-x[1], x[0]))


def established(counts, listed, least):
    """Names to treat as correctly spelled: the listed words and names used at least `least`
    times, minus a frequent misreading of one of them ('Kethrim' beside listed 'Kethrin',
    'Dalvan' beside a far commoner 'Dalven')."""
    found = {w for w, n in counts.items() if n >= least or w.lower() in listed}
    found |= {w.capitalize() for w in listed if w.isalpha()
              and not any(f.lower() == w for f in found)}
    def outranks(a, b):
        return a.lower() in listed and b.lower() not in listed or counts.get(a, 0) >= 2 * counts.get(b, 0)
    return {w for w in found if not any(
        o != w and outranks(o, w) and difflib.SequenceMatcher(None, w, o).ratio() >= 0.8
        and not (o.startswith(w) or w.startswith(o)) for o in found)}


def known_names(text, pron=None, least=5, most=200):
    """The book's established names, for proofreading to spell them right: the listed words
    and names the text uses at least `least` times, most used first."""
    counts = name_counts(text, ordinary_words())
    listed = set(pron.entries) if pron else set()
    return sorted(established(counts, listed, least), key=lambda w: (-counts.get(w, 0), w))[:most]


def near_misses(text, pron=None):
    """[(rare spelling, count, established name)]: names seen once or twice that are a letter
    or two off a listed name or a name used far more often ('Zorvel' among hundreds of
    'Zarvel'). Likely recognition slips that the voice would say its own way; but some are
    real names ('Maren' beside 'Moren'), so they are reported, not changed."""
    ordinary = ordinary_words()
    counts = name_counts(text, ordinary)
    listed = set(pron.entries) if pron else set()
    targets = established(counts, listed, 10)
    out = []
    for w, n in counts.items():
        if n > 2 or len(w) < 5 or w in targets:
            continue
        close = [t for t in difflib.get_close_matches(w, targets, 3, 0.8)
                 if not (t.startswith(w) or w.startswith(t)) and counts.get(t, 0) >= 3 * n]
        if close:
            out.append((w, n, close[0]))
    return sorted(out)


def guess(text, tokenizer, lang):
    """The voice's own phonemes for a stretch of text (bare punctuation is kept as is)."""
    return tokenizer.phonemize(text, lang) if re.search(r"[A-Za-z0-9]", text) else text.strip()


def stress_before_vowel(ipa):
    """IPA in the voice's own symbols, with each stress mark right before its vowel (where the
    voice expects it) rather than at the start of the syllable: /ˈsiːl/ -> sˈiːl."""
    for a, b in (("g", "ɡ"), ("r", "ɹ"), ("ɝ", "ɜːɹ"), ("ɫ", "l"), ("ʧ", "tʃ"), ("ʤ", "dʒ"),
                 (".", ""), ("ˑ", ""), ("ʍ", "w")):
        ipa = ipa.replace(a, b)
    out, pending = [], ""
    for ch in ipa.strip():
        if ch in "ˈˌ":
            pending = ch
            continue
        if pending and ch in VOWELS:
            out.append(pending)
            pending = ""
        out.append(ch)
    return "".join(out)


def load(paths):
    """A Pronouncer from the --pronunciations files (a later file wins), or None."""
    entries = {}
    for path in paths or []:
        if not Path(path).expanduser().is_file():
            sys.exit(f"Not found: {path}")
        entries.update(read_list(path))
    return Pronouncer(entries) if entries else None


def check_list(path):
    """--check-pronunciations: each word in a list, how it's written there, and how the voice
    will say it, respelled plainly. A respelling can sound different from how it looks
    ('CALL' is said like the start of 'calendar': write 'KAWL' for the vowel in 'call')."""
    if not Path(path).expanduser().is_file():
        sys.exit(f"Not found: {path}")
    entries = read_list(path)
    written = {}
    for line in Path(path).expanduser().read_text().splitlines():
        word, sep, said = (s.strip() for s in line.split("#", 1)[0].partition("="))
        if sep and word.lower() in entries:
            written[word.lower()] = (word, said)
    width = max((len(w) for w, _ in written.values()), default=4)
    said_width = max((len(s) for _, s in written.values()), default=4)
    print(f"{'word':<{width}}  {'written':<{said_width}}  the voice says")
    for key, (word, said) in written.items():
        ipa = entries[key]
        sounds = "letter by letter" if ipa == "LETTERS" else f"{ipa_to_respelling(ipa)}   /{ipa}/"
        print(f"{word:<{width}}  {said:<{said_width}}  {sounds}")
