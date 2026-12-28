"""Elements of a tree of lxml moved to another place or taken out: what that costs and how it is kept in proportion."""

from lxml import etree

from opendockit.exceptions import DocumentTooLargeError
from opendockit.extractors._xml import LONGEST_NAMESPACE, TOO_MUCH_MARKUP, spend_markup


# The most prefixes that may be bound one after the other, with nothing else met between them, where a tree is walked with
# the prefixes as events (here and in `_alternate_content`). The root Word writes binds 37.
_MOST_BOUND_IN_A_ROW = 1024
# Namespace declarations around a place up to which what is moved there is not charged for them (`Moves`): a slide has 42 at
# most as they are counted
_NOT_CHARGED = 64


def take_out(element: etree._Element) -> None:
    """Take `element`, which nothing reads any more, and the text after it out of its parent, if it has one.

    Emptied first, from the inside out: an element that something of the program still names is moved to a document of its
    own when it is taken out, and lxml looks for the namespace of everything it holds in time that grows with the square of
    it, for the elements inside it too. An `epub:switch` whose branch that is not read held 200,000 elements took 5.1 s to
    take out, a drawing in ink of as many on a slide 5 s, and a document may hold five times as many (Pinned by: test_moves.py::TestTakingOut)."""
    parent = element.getparent()
    if isinstance(element.tag, str):   # not a comment, an instruction or an entity, which hold nothing
        for _, inner in etree.iterwalk(element, events=("end",)):
            inner.clear()
    if parent is not None:
        parent.remove(element)


def declared_around(root: etree._Element, *names: str) -> int:
    """The most namespace declarations around one of the elements of these names, those of the element among them. More than
    `_MOST_BOUND_IN_A_ROW` in a row are too much markup, for the reason `_alternate_content._settle_under` gives
    (Pinned by: test_moves.py::TestDeclaredAround)."""
    around = most = in_a_row = 0
    for event, _ in etree.iterwalk(root, events=("start-ns", "end-ns", "start"), tag=names):
        if event == "start-ns":
            around += 1
            in_a_row += 1
            if in_a_row > _MOST_BOUND_IN_A_ROW:
                raise DocumentTooLargeError(TOO_MUCH_MARKUP)
            continue
        in_a_row = 0
        if event == "end-ns":
            around -= 1
        else:
            most = max(most, around)
    return most


class Moves:
    """The elements of one tree that are moved to another place in it, charged to the conversion's budget of markup for what
    lxml does to move them. A tag of the budget stands for 3 us of it, so that the whole budget is 3 s. What is moved once
    is moved in time that follows the size of the tree, and is free where nothing of the following makes it long.

    - It looks at every element and attribute in what is moved: 8 to a tag beyond once for each of the tree. A wrapper
      inside a wrapper inside a wrapper is moved with each, and 900,000 elements in a hundred of them took 15 s in an EPUB
      of 5 KB.
    - It keeps a list of the namespaces met in what is moved, one for each declaration that is used, and goes through it
      for each element until it finds its own: 320,000 elements that each declare the namespace they are in, a slide of
      46 KB, took 15 s (`_steps_in_the_list`). 2^13 steps to a tag, beyond `_FREE_STEPS`.
    - For every declaration in what is moved, and for every one outside that it uses, it looks for one of the same name
      around the new place: it compares the name with each, and for each that is the same it looks through all of them for
      its prefix. At most `around` times (`around` + the letters of the name, 1,024 at most, `_xml.LONGEST_NAMESPACE`)
      steps of 0.2 ns, 2^14 to a tag: 57 us a search under 512. 2,000 branches of an EPUB chapter of 122 KB that bind 40 prefixes each,
      under 500, took 4.7 s. Where few are around (`_NOT_CHARGED`) only what is moved again is charged for this: 200
      elements of 1,000 declarations each in 50 wrappers took 21 s under 63.
    (Pinned by: test_moves.py::TestMoving)"""

    def __init__(self, root: etree._Element, around: int) -> None:
        self._around = around   # the most namespace declarations around a new place
        self._free = _held(root)
        self._free_declarations = len(_declared(root))
        self._free_steps = self._free * _FREE_STEPS

    def charge(self, element: etree._Element) -> None:
        """Before `element` is moved. Nothing for a comment, an instruction or an entity, which hold nothing."""
        if not isinstance(element.tag, str):
            return
        held, prefixes = _held(element), _declared(element)
        again = max(held - self._free, 0)
        self._free -= held - again
        searches = max(len(prefixes) - self._free_declarations, 0)
        self._free_declarations -= len(prefixes) - searches
        steps = 0
        at_most = len(prefixes) * held
        if self._around <= _NOT_CHARGED and at_most <= self._free_steps:
            self._free_steps -= at_most
        else:
            steps, outside = _steps_in_the_list(element, set(prefixes), len(prefixes) + self._around)
            if self._around > _NOT_CHARGED:
                searches = len(prefixes) + min(outside, self._around)
        compared = searches * self._around * (self._around + LONGEST_NAMESPACE)
        tags = (steps >> 13) + (compared >> 14) + (again >> 3)
        if tags:
            spend_markup(tags, 0)


# Steps through the list of namespaces that are free for each element and attribute of the tree, 0.2 to 0.4 us: what is moved with
# fewer declarations in it than this is not looked through to count them
_FREE_STEPS = 1024
# Counted by libxml2, 10 ns each: an element made for each in Python takes 60
_ELEMENTS_AND_ATTRIBUTES = etree.XPath("count(descendant-or-self::*) + count(descendant-or-self::*/@*)")
_QUALIFIED_ATTRIBUTES = etree.XPath("count(descendant-or-self::*/@*[namespace-uri()])")


def _held(element: etree._Element) -> int:
    """The elements and attributes of `element` and all in it."""
    try:
        return int(_ELEMENTS_AND_ATTRIBUTES(element))
    except etree.XPathError:   # libxml2 counts ten million at most
        raise DocumentTooLargeError(TOO_MUCH_MARKUP) from None


def _declared(element: etree._Element) -> list[str]:
    """The prefix of each namespace declaration in `element`; the empty one where it has none."""
    return [prefix for _, (prefix, _) in etree.iterwalk(element, events=("start-ns",))]


def _steps_in_the_list(element: etree._Element, declared: set[str], most: int) -> tuple[int, int]:
    """The steps lxml takes at most through its list of namespaces while `element` is moved, and the declarations outside
    `element` that it can use at most. `most` is the longest the list can be.

    An element whose prefix is declared somewhere in what is moved may use a declaration not met before, and is counted to
    the end of the list; one with another prefix as far as the list was when that was met first. Counted as all
    declarations times all elements, a map of 4,500 shapes, for each of which PowerPoint declares `a16` once more, was
    refused, where the thousands of points of each shape are found at the start of the list
    (Pinned by: test_moves.py::TestMoving::test_large_group_whose_shapes_declare_a_namespace_each_is_read)."""
    met: dict[str, int] = {}
    length = steps = attributes = 0
    qualified = _QUALIFIED_ATTRIBUTES(element) > 0   # an attribute mapping for each element took half the time of all this
    for inner in element.iter(etree.Element):
        prefix = inner.prefix or ""
        place = None if prefix in declared else met.get(prefix)
        if place is None:
            length = min(length + 1, most)
            place = met[prefix] = length
        steps += place
        for name in inner.attrib if qualified else ():
            if name.startswith("{"):   # its prefix is not told
                attributes += 1
                length = min(length + 1, most)
                steps += length
    return steps, len(met) + attributes
