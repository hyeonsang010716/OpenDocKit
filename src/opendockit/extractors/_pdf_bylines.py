"""The names of the authors over the abstract of a paper, which are set larger than its text (`_bylines`)."""

from bisect import bisect_left, bisect_right, insort
from collections.abc import Collection, Sequence
from itertools import accumulate
from math import isfinite
import re
from typing import NamedTuple
import unicodedata

from opendockit._compat import sum
from opendockit.extractors._pdf_model import _Paragraph


# The line that opens the abstract of a paper: the word alone, or run in with a mark before the first sentence
# ('Abstract', 'ABSTRACT', 'Abstract.', 'Abstract: We show …', 'Abstract—This paper …', 'Abstract-This paper …'). A full
# stop or a hyphen that a small letter follows, and the first dot of a leader, open nothing ('Abstract-based methods',
# 'abstract.py', 'Abstract . . . . 3' in a list of contents); 'Abstract-Based Methods' in capitals is not told from
# 'Abstract-This paper'.
_ABSTRACT_OPENER = re.compile(
    r"\W{0,2}(?i:abstract|a b s t r a c t)\s*(?:$|[:\u2014\u2013]|\.(?!\s*\.)(?![a-z])|-(?![a-z]))")
# The title of the first section of a paper, with its number ('1 Introduction', '1. Introduction and motivation',
# 'I. INTRODUCTION'), not an entry of a list of contents
_FIRST_SECTION = re.compile(r"(?:1|I)\.?\s+(?i:introduction)\b(?!.*\.\s*\.)")

# What ties a name to its affiliation or to a note: raised text as the lines hold it ('^1', '^{2,3}'), the raised digits
# of Unicode (U+00B9, U+00B2, U+00B3, U+2070, U+2074 to U+2079) and the marks of notes (the asterisks U+002A, U+2217 and U+204E,
# the dagger U+2020, the double dagger U+2021, the section sign U+00A7, the pilcrow U+00B6, the double bar U+2016 and
# the envelope of the author to write to, U+2709, with the selector U+FE0F some fonts add), each with the letters and
# digits set right after it ('†a,b')
_NAME_MARK = re.compile(r"\^(?:\{[^{}]*\}|\S)"
                        r"|[*\u2217\u204e\u2020\u2021\u00a7\u00b6\u2016\u2709\u00b9\u00b2\u00b3\u2070\u2074-\u2079]+\ufe0f?"
                        r"(?:[a-z0-9](?:,[a-z0-9])*\b)?")

# A mark after a word, with no word right after it but 'and': the mark of a name in a list of them, not the one
# before an affiliation or a note ('^2 Duke University', '* Correspondence'). The hash, the stars U+2606 and U+22C6
# and the box U+2611 a page shows for a badge are marks here too
_MARK_AFTER = re.compile(r"(?<=[^\W\d_])[.)]?\s?(?:" + _NAME_MARK.pattern + r"|[#\u2606\u22c6\u2611])(?!\s?(?!and\b)[^\W\d_])")

# The things of such a list are this many words long at most
_LISTED_WORDS_MAX = 6

# Where one name ends and the next begins
_NAME_BREAK = re.compile(r"[,;&\u00b7]|\s[\u2013\u2014-]\s|\band\b")

# A word of a name: letters with the marks that join them ('Hai-Liang', "O'Brien", 'Al-Khafajy', 'Prof.')
_NAME_WORD = re.compile(r"[^\W\d_](?:[^\W\d_]|['\u2019.-])*")
_JOINS = "'\u2019.-"
_WITHOUT_JOINS = str.maketrans("", "", _JOINS)

# Initials: one letter, with or without its full stop, or several with theirs ('M.', 'H', 'M.H.', 'J.-P.')
_INITIAL = re.compile(r"[^\W\d_](?:\.-?[^\W\d_])*\.?")

# Words of a family name that are written small, and the ones joined to it ("d'Alessandro", 'al-Khwarizmi')
_PARTICLES = frozenset({"af", "al", "av", "bin", "da", "das", "de", "del", "della", "den", "der", "di", "do", "dos", "du",
                        "el", "ibn", "la", "le", "ten", "ter", "van", "von", "zu"})
_JOINED_PARTICLE = re.compile(r"(?:d['\u2019]|al-|el-)(?=[^\W\d_])")

# Words of a title that no name is written with, however they are capitalised (articles, prepositions, the words of a
# question, 'its' and its like), and the ones that begin a title and no name ('On Liberty', 'An Empirical Study'; 'An'
# and 'To' are names after another)
_NEVER_IN_A_NAME = frozenset({
    "about", "against", "among", "as", "at", "between", "beyond", "by", "during", "for", "from", "how", "into", "its",
    "not", "of", "onto", "our", "the", "their", "these", "this", "those", "through", "toward", "towards", "upon",
    "versus", "via", "what", "when", "where", "which", "whose", "why", "with", "within", "without"})
_NEVER_FIRST_IN_A_NAME = frozenset({"an", "in", "on", "to"})

# The words of one name that are no initial and no particle
_NAME_WORDS_MAX = 4

# A paragraph longer than this is not read for names
_NAMES_LENGTH_MAX = 1000

# A number of one or two digits at the end of a word, where the mark of a name was not raised ('Mary Smith1, John Doe2')
_GLUED_NUMBER = re.compile(r"(?<=[^\W\d_])\d{1,2}(?!\w)")

# The word some journals set before the names ('by Mary Smith and John Doe')
_BY = re.compile(r"\s*by\s", re.IGNORECASE)

# The address of mail from its sign on, as papers write it ('name@example.org', '{first,second}@example.org',
# 'first,second@example.org', 'name [@] example.org'), and what stands before the sign: a name, or several between
# braces or with commas and no space
_MAIL = re.compile(r"(?:@|\s?\[@\]\s?)[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}\b")
_MAIL_NAME = re.compile(r"(?:\{[^{}]*\}\s?|[\w.+-]+(?:,[\w.+-]+)*)$")
_MAIL_NAME_LENGTH = 200

# Names before the sign that are an office and no person
_OFFICES = frozenset({"admin", "contact", "editor", "editorial", "editors", "enquiries", "help", "info", "information",
                      "inquiries", "journal", "journals", "mail", "office", "permissions", "press", "secretariat",
                      "secretary", "support"})

# What is no small letter of the alphabet of an address
_NO_LETTERS = re.compile(r"[^a-z]+")

# The words of the addresses under a name that are tried against it, the nearest first
_REACH = 16

# A word of a name this long may stand in a word of an address beside letters that are not all first letters of the
# name's other words ('lang' in 'ejlang'), and a word of an address this long may be the start of one of a name cut
# short ('nikolaid' for 'Nikolaidis')
_WHOLE_MIN = 3
_CUT_MIN = 7

# A paragraph is set larger than another by this many points at least
_LARGER_BY = 0.3

# Two paragraphs stand on one row when their tops are this many points apart at most
_LEVEL = 2.0

# A paragraph stands over the opener of the abstract when it ends this many points under the opener's top at most
_OVER_SLACK = 1.0


class _Reading(NamedTuple):
    """What a line reads as (`_read_names`)."""

    names: bool = False  # it reads as the names of people
    marked: bool = False  # it holds a mark of a note or an affiliation
    loosely: bool = False  # it would read as names after 'by', in capitals, with numbers not raised, or by one name
    words: tuple[tuple[str, ...], ...] = ()  # the words of each name, folded (`_fold`); of an initial its letter


class _Head(NamedTuple):
    """The paragraphs over the opener of an abstract, each by its index on the page."""

    above: list[int]  # in the order they are read
    headings: frozenset[int]  # the would-be headings
    texts: dict[int, str]
    read: dict[int, _Reading]
    sizes: dict[int, float]
    tops: dict[int, float]
    begun: frozenset[int]  # those of several lines whose first reads as names, loosely too ('Mary Smith' over her university)


def _fold(text: str) -> str:
    """`text` in small letters without their accents, as an address of mail writes a name ('Chèze' as 'cheze')."""
    return "".join(char for char in unicodedata.normalize("NFKD", text) if not unicodedata.combining(char)).casefold()


def _read_names(text: str) -> _Reading:
    """Whether a line reads as the names of people. Between the marks (`_NAME_MARK`) and the breaks (`_NAME_BREAK`),
    every word is a word of a name (`_NAME_WORD`) that begins with a capital and holds a small letter, initials
    (`_INITIAL`) or a particle written small; each name has one to `_NAME_WORDS_MAX` words that are neither, and the
    names written with two words or more, initials among them, outnumber the others.

    Deliberate, each a title that read as names (Pinned by: test_pdf_bylines.py::TestReadsAsNames):

    - The word 'A' before a word that is no initial is an article ('A Survey*'), and so are the words no name is
      written with (`_NEVER_IN_A_NAME`, `_NEVER_FIRST_IN_A_NAME`: 'The Welfare State', 'On Liberty').
    - A small letter without a full stop is no initial ('Cinema, a Fluid Dualist Continuum').
    - One name of two words beside others of one is a list of things ('Zeolite and Neurodegenerative Diseases', 'Body,
      Possibility and Biographical Interpretation'): such a line reads only `loosely`, which is enough for the names
      under a title, not for a line to be taken for names. So does a line in capitals ('MARY SMITH and JOHN DOE'), one
      whose numbers were not raised ('Mary Smith1, John Doe2') and one that begins with 'by' ('By Mary Smith')."""
    plain, marks = _NAME_MARK.subn(",", text)
    marked = bool(marks)
    found = _names_in(plain)
    if found is None:
        by = _BY.match(plain)
        loose = _GLUED_NUMBER.sub("", plain[by.end():] if by else plain)
        if _NAME_BREAK.sub("", loose).isupper():
            loose = loose.title().replace(" And ", " and ")
        found = _names_in(loose) if loose != plain else None
        if found is None or not any(len(name) >= 2 for name in found):
            return _Reading(marked=marked)
        return _Reading(marked=marked, loosely=True, words=tuple(found))
    several = sum(len(name) >= 2 for name in found)
    if not several:
        return _Reading(marked=marked)
    return _Reading(several > len(found) - several, marked, True, tuple(found))


def _names_in(plain: str) -> list[tuple[str, ...]] | None:
    """The words of each name of a line without its marks, or None when a piece of it is no name."""
    found: list[tuple[str, ...]] = []
    for piece in _NAME_BREAK.split(plain):
        words = piece.split()
        if not words:
            continue
        name = _one_name(words)
        if name is None:
            return None
        found.append(name)
    return found


def _one_name(words: list[str]) -> tuple[str, ...] | None:
    """The words of one name without its particles, folded (of initials the first letter), or None when `words` are no
    name."""
    name: list[str] = []
    full = 0
    for place, word in enumerate(words):
        if not _NAME_WORD.fullmatch(word) or not all(char.isalpha() or char in _JOINS for char in word):
            return None  # '[^\W\d_]' takes the digits that are no decimal digit too ('½', a circled number)
        if word in _PARTICLES:
            continue
        folded = _fold(word)
        if folded in _NEVER_IN_A_NAME or (not place and folded in _NEVER_FIRST_IN_A_NAME):
            return None
        if _INITIAL.fullmatch(word) and (word[0].isupper() or "." in word):
            if word == "A" and place == 0 and not (len(words) > 2 and _INITIAL.fullmatch(words[1])):
                return None
            if letter := _fold(word[0]):  # a letter that is all mark folds to nothing (U+FF9E)
                name.append(letter)
            continue
        word = _JOINED_PARTICLE.sub("", word, count=1)
        if not word[0].isupper() or word.isupper():
            return None
        full += 1
        name.append(_fold(word))
    return tuple(name) if 1 <= full <= _NAME_WORDS_MAX else None


def _listed_with_marks(text: str) -> bool:
    """Whether a line is a list of short things with a mark after one of them (`_MARK_AFTER`): the names of authors
    that do not read as names ('Mary Smith, MD^1; John Doe, PhD^2', 'Mary Smith ^1 (ID) and John Doe ^2')."""
    if len(text) > _NAMES_LENGTH_MAX or not _MARK_AFTER.search(text):
        return False
    return all(len(piece.split()) <= _LISTED_WORDS_MAX for piece in _NAME_BREAK.split(_NAME_MARK.sub(",", text)))


def _opening_of_the_text(paragraphs: list[_Paragraph]) -> int | None:
    """The index of the paragraph the title and the authors of a paper stand over: the line that opens the abstract, or
    where the page has none the title of the first section (`_FIRST_SECTION`), which the papers of some journals and
    workshops begin with, their abstract without a name. None for a page that is not the first of a paper."""
    return next((index for pattern in (_ABSTRACT_OPENER, _FIRST_SECTION) for index, paragraph in enumerate(paragraphs)
                 if pattern.match(paragraph.lines[0].text.strip())), None)


def _bylines(paragraphs: list[_Paragraph], keys: Sequence[object | None]) -> frozenset[int]:
    """The indexes of the would-be headings of a page (`keys`, one for each paragraph, None for body text) that are the
    names of the authors of a paper. All of this is asked of one:

    - it stands over the line that opens the abstract, or the first section (`_opening_of_the_text`), and under a larger paragraph (the title,
      heading or text; by `_LARGER_BY` at least), by their heights on the page;
    - it reads as names (`_read_names`);
    - it has a sign of names (`_signed`): an address under it written with one of its names, a place on the row of
      such a name, or a mark of a note or an affiliation with nothing under it that could be the names of authors;
    - no smaller names with a sign stand under it (`_names_under`): over the names of its authors, a title that reads
      as names is set larger than they are ('Perforated Appendicitis' at 13pt under 'Case Report' at 14pt and over
      'Mary Smith^{1*}' at 11pt).

    A title of the author's own outline (`_Line.outline_level`) is never one.

    Deliberate, each a case that is left as it was:

    - No abstract on the page: the name on the cover of a report or at the head of a letter may be its title.
    - Nothing larger over it: the largest line over an abstract is the title, whatever it reads like.
    - Names with no sign: 'Graph Networks' reads as a name as much as 'Mary Smith'.
    - Names with a mark over more names, and names under the named ones: a title stands over its authors so, and a
      heading under them ('Mary Smith*' over 'John Doe*'; 'Yi Sun' under 'Mary Smith' and over both their addresses).
    - Names set in capitals: a title in small capitals has lines of their size that read the same ('VIA REASONING IN
      TABLES' under the larger first line of its title).

    Known, and not told apart, each under a larger line (the name of its journal) and over an abstract, and none met in
    13,000 documents:

    - a line that reads as names and holds a mark (a title with the mark of its note, 'Deep Residual Learning*'; the
      kind of an article with one, 'Open Access*'), when nothing under it reads as names, loosely either: its authors
      at the foot of the article, written with their degrees ('Mary Smith, MD'), with surnames in capitals, or after
      their marks ('^1Mary Smith'); and two such lines on one row;
    - a heading over an address written with one of its words ('Data Science' over 'data@example.org');
    - a title and its author in one paragraph ('Welcome Address' over 'Mary Smith*', a heading of two lines before):
      both are text.

    The line that opens the abstract is the first of the page that reads so, in a list of contents too.

    Everything between the title and the abstract taken for no heading lost the title itself on the first pages of
    journals, which set their own name larger than the title of the article, and the headings that stand there ('Key
    Points', an abstract in a second language). An address anywhere under the line for a sign, and the names over it
    sharing it, lost the title of three articles of 410: a title of two capitalised words over its author and her
    address, under the larger letters of the journal's mark. Pinned by: test_pdf_bylines.py::TestNamesOverAnAbstract,
    TestTitlesThatReadAsNames."""
    opener = _opening_of_the_text(paragraphs)
    if opener is None:
        return frozenset()
    limit = paragraphs[opener].top + _OVER_SLACK
    above = [index for index, paragraph in enumerate(paragraphs)
             if index != opener and max(line.bottom for line in paragraph.lines) <= limit]
    if not any(keys[index] is not None for index in above):
        return frozenset()
    texts = {index: " ".join(" ".join(line.text for line in paragraphs[index].lines).split()) for index in above}
    head = _Head(above, frozenset(index for index in above if keys[index] is not None), texts,
                 {index: _read_names(text) if len(text := texts[index]) <= _NAMES_LENGTH_MAX else _Reading() for index in above},
                 {index: max((line.size for line in paragraphs[index].lines if isfinite(line.size)), default=0.0)
                  for index in above},
                 {index: paragraphs[index].top for index in above},
                 frozenset(index for index in above if len(lines := paragraphs[index].lines) > 1
                           and len(first := " ".join(lines[0].text.split())) <= _NAMES_LENGTH_MAX
                           and _read_names(first).loosely))
    by_top = sorted(above, key=head.tops.__getitem__)
    tops = [head.tops[index] for index in by_top]
    addressed = _named_by_address(head)
    names = _signed(head, addressed, by_top, tops)
    # the largest size over each height of the page, and the smallest names under it
    largest = list(accumulate((head.sizes[index] for index in by_top), max))
    smallest = _smallest_under(head, by_top, _names_under(head, addressed))
    found: set[int] = set()
    for index in names & head.headings:
        paragraph = paragraphs[index]
        if all(line.outline_level for line in paragraph.lines):
            continue
        over = bisect_left(tops, paragraph.top)
        if not over or largest[over - 1] < head.sizes[index] + _LARGER_BY:
            continue
        if smallest[bisect_right(tops, paragraph.top)] <= head.sizes[index] - _LARGER_BY:
            continue
        found.add(index)
    return frozenset(found)


def _smallest_under(head: _Head, by_top: list[int], counted: Collection[int]) -> list[float]:
    """For each place in `by_top` (the paragraphs down the page), the smallest size of those of `counted` from there
    on, and infinity after the last. A paragraph that begins with its mark is not counted: the affiliations under names
    read as names as often ('^1Fudan University, ^2Duke University')."""
    sizes = [head.sizes[index] if index in counted and not _NAME_MARK.match(head.texts[index]) else float("inf")
             for index in by_top]
    return [*list(accumulate(reversed(sizes), min))[::-1], float("inf")]


def _names_under(head: _Head, addressed: frozenset[int]) -> set[int]:
    """The paragraphs that make the line over them a title when they are smaller than it: what reads as names, loosely
    too, with a mark or an address written with one of them, and a list with a mark after one of its things
    (`_listed_with_marks`)."""
    return {index for index in head.above
            if (head.read[index].loosely and (head.read[index].marked or index in addressed))
            or _listed_with_marks(head.texts[index])}


def _signed(head: _Head, addressed: frozenset[int], by_top: list[int], tops: list[float]) -> set[int]:
    """The paragraphs that read as names and have a sign of it:

    - an address under them is written with one of their names, or they stand beside such a one (`_named_by_address`);
    - they hold a mark of a note or an affiliation ('Mary Smith*', 'Mary Smith^1, John Doe^2'), and another marked
      line of names of their size stands on their row, or nothing under them could be names: no paragraph that reads
      as names, loosely too (`_Reading.loosely`), or begins with a line that does (`_Head.begun`), unless it begins
      with a mark.

    Deliberate: a mark is what the title of an article carries for its note, so by itself it is no sign. 'Time Series
    Sampling †' under the larger name of its journal stays a heading over 'Mary Smith and John Doe', over 'MARY SMITH
    and JOHN DOE', over 'By Mary Smith' and over 'Mary Smith' with her university in one paragraph, and so does a title
    at the size of the marked names under it. The names under it count at any size, and a mark between two names is a
    mark like one at the end ('Vitamin B^{12} Deficiency Anemia' over 'Mary Smith and John Doe'): asked only of names
    at its size or smaller, or not at all of a line with a mark between its names, no name of 421 more was taken
    (Pinned by: test_pdf_bylines.py::TestTitlesThatReadAsNames)."""
    read = head.read
    names = {index for index in head.above if read[index].names and index in addressed}
    marked = {index for index in head.above if read[index].names and read[index].marked}
    least = _smallest_under(head, by_top, {index for index in head.above if read[index].loosely or index in head.begun})
    beside = _beside(marked, marked, head)
    for index in marked - names:
        if index in beside or least[bisect_right(tops, head.tops[index] + _LEVEL)] == float("inf"):
            names.add(index)
    return names


def _beside(asking: Collection[int], giving: Collection[int], head: _Head) -> set[int]:
    """Those of `asking` that have another paragraph of `giving` at their size (within `_LARGER_BY`) on their row
    (within `_LEVEL`)."""
    given = sorted((head.tops[index], head.sizes[index]) for index in giving)
    near: list[float] = []  # the sizes of the givers in reach, in order
    first = last = 0
    found: set[int] = set()
    for index in sorted(asking, key=head.tops.__getitem__):
        top, size = head.tops[index], head.sizes[index]
        while last < len(given) and given[last][0] <= top + _LEVEL:
            insort(near, given[last][1])
            last += 1
        while first < last and given[first][0] < top - _LEVEL:
            del near[bisect_left(near, given[first][1])]
            first += 1
        if bisect_left(near, size + _LARGER_BY) - bisect_right(near, size - _LARGER_BY) > (index in giving):
            found.add(index)
    return found


def _named_by_address(head: _Head) -> frozenset[int]:
    """The paragraphs of `head` that an address of mail under them names: they read as names, loosely too, and one of
    the nearest `_REACH` words of the addresses reached before a would-be heading that is no name is written with one
    of the names (`_written_with`: 'msmith', 'mary.smith', 'smith2', 'nikolaid' for 'Nikolaidis'). A would-be heading
    that holds an address itself, not an office's, ends nothing: the address of an author is set as large as her name
    on some pages.

    And the names beside such a one: where the would-be headings between two that are no names hold no more names than
    there are addresses (anywhere among them), a name on the row of one that is named, and at its size, is named too
    ('Yi Sun' over 'brian@…' beside 'Xiangdong Xie' over 'xiexd569@…').

    Deliberate: an address is no sign by standing there, and a line over or under the named one shares nothing. 'Contact
    Information' over 'Write to office@example.org', the title of a talk over or under its speaker and her address or
    her two addresses, a heading under the named authors at their size ('Graphical Abstract'), and the title of an
    article over its author's ('Frank Ramsey's Anti-Intellectualism' over 'Mary Smith', 'mary.smith@example.org') are no
    names. Sharing with the names under the named one too took three lines more of 330 (the names of a journal that
    sets each over the next with its address beside it), and the title of a talk set under its speaker (Pinned by:
    test_pdf_bylines.py::TestTitlesThatReadAsNames)."""
    read, headings = head.read, head.headings
    found: set[int] = set()
    reach: list[str] = []
    run: list[int] = []  # the would-be headings that read as names since the last one that does not, from the foot
    addresses = 0

    def close() -> None:
        if sum(len(read[index].words) for index in run) <= addresses:
            found.update(_beside(run, found.intersection(run), head))

    for index in reversed(head.above):
        if reach and any(_written_with(word, name) for name in read[index].words for word in reach):
            found.add(index)
        if index in headings and read[index].names:
            run.append(index)
        words, count = _addresses(head.texts[index]) if "@" in head.texts[index] else ([], 0)
        addresses += count
        if count:
            reach = (words + reach)[:_REACH]
        elif index in headings and not read[index].names:
            close()
            reach, run, addresses = [], [], 0
    close()
    return frozenset(found)


def _addresses(text: str) -> tuple[list[str], int]:
    """The words before the sign of each address of mail in `text`, folded (of 'Mary.Smith2@example.org' 'mary' and
    'smith'), and the number of addresses ('{mary,john}@example.org' is two). The address of an office (`_OFFICES`) is
    left out of both: 'Contact Information' is no name by standing over 'contact@example.org'."""
    words: list[str] = []
    count = 0
    for match in _MAIL.finditer(text):
        before = _MAIL_NAME.search(text, max(0, match.start() - _MAIL_NAME_LENGTH), match.start())
        if not before:
            continue  # the name of an account ('@smith.example.org') is no address
        for box in _fold(before.group()).split(","):
            mine = [word for word in _NO_LETTERS.split(box) if len(word) >= 2]
            if _OFFICES.isdisjoint(mine):
                count += 1
                words += mine
    return words, count


def _written_with(word: str, name: tuple[str, ...]) -> bool:
    """Whether a word of an address is written with a name: it is a word of the name of two letters or more ('li'),
    or one with letters before or after it that the name's other words account for (`_accounted`: 'tli', 'msmith',
    'smithm', 'marysmith', 'ejlang'); or it is the start of one cut short, of `_CUT_MIN` letters at least ('nikolaid'),
    or of three after the first letter of another word ('mfontain', 'xzhe' for 'Xianda Zheng').

    Deliberate: a word of the name inside the word is not enough. 'The Welfare State' is not written in 'theresa', nor
    'Deep Learning Applications' in 'sandeep', nor 'Changing Rainfall Patterns' in 'chang' (Pinned by:
    test_pdf_bylines.py::TestNamesInAddresses)."""
    for place, joined in enumerate(name):
        part = joined.translate(_WITHOUT_JOINS)  # "o'brien" in 'pobrien'
        if len(part) < 2:
            continue
        rests = [word[:-len(part)]] if word.endswith(part) else []
        if word.startswith(part):
            rests.append(word[len(part):])
        elif not rests and len(word) >= _CUT_MIN and part.startswith(word):
            return True
        elif not rests and len(word) > _WHOLE_MIN and part.startswith(word[1:]):
            rests.append(word[0])
        others = [piece for at, other in enumerate(name) if at != place for piece in _NO_LETTERS.split(other) if piece]
        if any(_accounted(rest, others, len(part) >= _WHOLE_MIN) for rest in rests):
            return True
    return False


def _accounted(rest: str, others: list[str], whole: bool) -> bool:
    """Whether the letters of a word of an address beside a word of a name are the name's other words: nothing, their
    first letters ('m' and 'mj' before 'smith'), another word ('li' after 'li', 'wei' after 'li'), and beside a word of
    `_WHOLE_MIN` letters (`whole`) two letters with one of the first letters (a second given name that is not printed:
    'ej' before 'lang') or the start of another word, or another word and more ('chris' before 'brown')."""
    firsts = {other[0] for other in others}
    if firsts.issuperset(rest) or (len(rest) >= 2 and rest in others):
        return True
    if not whole or len(rest) < 2:
        return False
    if len(rest) == 2 and not firsts.isdisjoint(rest):
        return True
    return any(other.startswith(rest) or (len(other) >= 2 and rest.startswith(other)) for other in others)
