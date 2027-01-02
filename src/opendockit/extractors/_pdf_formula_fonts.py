"""The fonts TeX sets formulas in: which of them a font is, and what its characters are in LaTeX."""

from functools import lru_cache
import re
import unicodedata


# Math italic, the signs, the large signs, blackboard bold, Fraktur, script, and fonts of further signs. The name is asked without
# the prefix of a subset and without its size, in capitals
_ITALIC, _SIGNS, _LARGE, _BOARD, _FRAKTUR, _SCRIPT, _MORE = "italic", "signs", "large", "board", "fraktur", "script", "more"
_FONTS = tuple((kind, re.compile(names)) for kind, names in (
    (_ITALIC, r"(?:CMMIB?|CMBXMI|LMMATHITALIC|MLMMATHITALIC|PAZOMATH-(?:BOLD)?ITALIC|"
              r"(?:NEW|R|NEWR)?TXB?MI|(?:NEW|R)?PXB?MI|ZXB?MI|NTXMI|MTMI|EURM|EURB|"
              r"MATHDESIGN-.*-MATHITALIC|FOURIER-MATH-LETTERS|KPMATH|KP--M-(?:MEDIUM)?ITALIC|LIBERTINEMATHMI|NXLMI|STIXGENERAL-ITALIC)(?:$|[-\d])"),
    (_SIGNS, r"(?:CMB?SY|M?LMMATHSYMBOLS|(?:NEW|R|NEWR)?TXB?SYS?|(?:NEW|R)?PXB?SYS?|MTSY|"
             r"MATHDESIGN-.*-SYMBOL|FOURIER-MATH-SYMBOLS|NXLSYS?|KP--M-SY)(?:$|[-\d])"),
    (_LARGE, r"(?:CMEX|LMMATHEXTENSION|(?:NEW)?TXB?EXS?|(?:NEW)?PXB?EXS?|MTEX|"
             r"MATHDESIGN-.*-EXTENSION|FOURIER-MATH-EXTENSION|KP--M-EX|EUEX|YHEX|YHCMEX|TEX-MATHX|ESINT)(?:$|[-\d])"),
    (_BOARD, r"(?:MSBM|PAZOMATHBLACKBOARD\w*|BBOLD|BBM|BBMSS|BBMBX|DSROM|DSSS|TXMIAX)(?:$|[-\d])"),
    (_FRAKTUR, r"EUF[MB](?:$|[-\d])"),
    (_SCRIPT, r"(?:RSFS|RSFSO|EUS[MB]|STIXMATHCALLIGRAPHY)(?:$|[-\d])"),
    (_MORE, r"(?:MSAM|STANDARDSYML|STMARY|WASY|TEX-MATH[AB]|MNSYMBOL|MATHDESIGN-.*-MATHDESIGNSYMBOL[AB]|TXSY[ABC]|PXSY[ABC]|"
            r"KP--M-SY[ABC])(?:$|[-\d])"),
))
_GREEK_CAPITALS = frozenset("\u0393\u0394\u2206\u0398\u039b\u039e\u03a0\u03a3\u03a5\u03a6\u03a8\u03a9\u2126")
_WHOLE_MATH = re.compile(r"(?:LATINMODERNMATH|STIXTWOMATH|STIXMATH|XITSMATH|TEXGYRE\w+MATH|ASANA-?MATH|LIBERTINUS(?:T1)?MATH|FIRAMATH|NEWCMMATH|"
                         r"CAMBRIAMATH|GARAMOND-?MATH|NEWCOMPUTERMODERNMATH)")

# The upright fonts mathdesign and txfonts take the signs of a formula from, while the letters beside them are those of the italic of the text:
# `[X, Y]` with both in Charter was no formula. The text itself has its signs from elsewhere
_ROMAN_OF_FORMULAS = re.compile(r"(?:MATHDESIGN-.*-OT1|RTXB?R|RPXB?R)(?:$|[-\d])")


@lru_cache(maxsize=4096)
def _formula_font(name: str, text: str = "") -> str | None:
    """Which font of formulas this is; None for a font of text, and for an upright letter of a font that holds the alphabets of formulas
    as characters of their own: it sets the names of functions with those."""
    plain = str(name).rpartition("+")[2].upper()  # a broken document has a number there
    if _WHOLE_MATH.match(plain.replace(" ", "")):
        return None if text.isascii() and text.isalpha() else _MORE
    plain = re.sub(r"\d+$", "", re.sub(r"-REGULAR$", "", plain)) or plain
    if not text.isalnum() and _ROMAN_OF_FORMULAS.match(plain):
        return _MORE
    return next((kind for kind, names in _FONTS if names.match(plain)), None)


_TEXT_OF_TEX = re.compile(r"(?:CMR|CMBX|SFRM|LMROMAN)(?:$|[-\d])")


def _is_a_capital_of_tex(text: str, name: str) -> bool:
    """Whether this is an upright Greek capital: TeX takes those of formulas from its font of text."""
    return text in _GREEK_CAPITALS and _TEXT_OF_TEX.match(str(name).rpartition("+")[2].upper()) is not None


# The large signs by their number in the font (cmex10): a character of it is read as '(cid:n)', or as the ASCII character of that number
_BRACKETS = {"(": (0, 16, 18, 32), ")": (1, 17, 19, 33), "[": (2, 20, 34, 104), "]": (3, 21, 35, 105), r"\lfloor": (4, 22, 36, 106),
             r"\rfloor": (5, 23, 37, 107), r"\lceil": (6, 24, 38, 108), r"\rceil": (7, 25, 39, 109), r"\{": (8, 26, 40, 110),
             r"\}": (9, 27, 41, 111), r"\langle": (10, 28, 42, 68), r"\rangle": (11, 29, 43, 69), "|": (12,), r"\|": (13,),
             "/": (14, 30, 44, 46), r"\backslash": (15, 31, 45, 47)}
# The pieces a bracket higher than those is put together of, one over the other: its ends, its middle and what lies between
_PIECES = {"(": (48, 64, 66), ")": (49, 65, 67), "[": (50, 52, 54), "]": (51, 53, 55), r"\{": (56, 58, 60), r"\}": (57, 59, 61),
           "|": (12,), r"\|": (13,)}
_PIECE_OF = {number: sign for sign, numbers in _PIECES.items() for number in numbers} | {62: ""}
# What a file says such a piece is: the characters Unicode has for them, and those Adobe gave them before (upper end, what lies between, lower end)
_PIECES_BY_NAME = {chr(first + place): number for first, numbers in (
    (0x239b, (48, 66, 64, 49, 67, 65, 50, 54, 52, 51, 55, 53, 56, 60, 58, 62, 57, 61, 59)),
    (0xf8eb, (48, 66, 64, 50, 54, 52, 56, 60, 58, 62)), (0xf8f6, (49, 67, 65, 51, 55, 53, 57, 61, 59))) for place, number in enumerate(numbers)}
# How high a piece is, in sizes; the others 0.6
_PIECE_HEIGHTS = {**dict.fromkeys((*range(48, 54), 64, 65), 1.8), **dict.fromkeys(range(56, 60), 0.9), 60: 1.8, 61: 1.8, 62: 0.3}
_OPERATORS = {r"\oint": (72, 73), r"\bigodot": (74, 75), r"\bigoplus": (76, 77), r"\bigotimes": (78, 79), r"\sum": (80, 88),
              r"\prod": (81, 89), r"\int": (82, 90), r"\bigcup": (83, 91), r"\bigcap": (84, 92), r"\biguplus": (85, 93),
              r"\bigwedge": (86, 94), r"\bigvee": (87, 95), r"\coprod": (96, 97)}
_WIDE_ACCENTS = {r"\widehat": (98, 99, 100), r"\widetilde": (101, 102, 103)}
_ROOTS = (112, 113, 114, 115, 116)
_BRACE_HEIGHTS = {26: 2.4, 40: 3.0}  # the left braces that two lines fit beside, in sizes
_LARGE_SIGNS = {number: sign for signs in (_BRACKETS, _OPERATORS, _WIDE_ACCENTS) for sign, numbers in signs.items() for number in numbers}
_LARGE_SIGNS |= dict.fromkeys(_ROOTS, r"\sqrt")
_AS_CHARACTERS = {"\u2211": r"\sum", "\u220f": r"\prod", "\u222b": r"\int", "\u222e": r"\oint", "\u222c": r"\iint", "\u222d": r"\iiint",
                  "\u22c3": r"\bigcup", "\u22c2": r"\bigcap",
                  "\u2a01": r"\bigoplus", "\u2a02": r"\bigotimes", "\u2210": r"\coprod", "\u22c0": r"\bigwedge", "\u22c1": r"\bigvee",
                  "\u221a": r"\sqrt"}
# TeX of today says with a mark nobody sees (U+FE00 to U+FE0F) which size of a large sign it is. Before one the character is meant as itself,
# not as a number of the font (Pinned by: test_pdf_formulas.py::TestLargeSignsWithTheirSize)
_WITH_ITS_SIZE = re.compile("(.)[\ufe00-\ufe0f]")
_OF_ANY_SIZE = _AS_CHARACTERS | {"\u02c6": r"\widehat", "\u02dc": r"\widetilde"} | {sign: sign for sign in "()[]|/"} | {
    "{": r"\{", "}": r"\}", "\u2016": r"\|", "\u2225": r"\|", "\u27e8": r"\langle", "\u27e9": r"\rangle", "\u230a": r"\lfloor", "\u230b": r"\rfloor",
    "\u2308": r"\lceil", "\u2309": r"\rceil"}
_CODE = re.compile(r"\(cid:(\d+)\)")
# The large signs newtx has past those of TeX, each a little smaller than the one of TeX it is: the number of that one. A file says the
# number, or the character of Latin-1 that stands there (Pinned by: test_pdf_formulas.py::TestTheSmallerSignsOfNewtx)
_OF_NEWTX = re.compile(r"TXB?EXS(?:$|[-\d])")
_SMALLER_SIGNS = {199: 74, 200: 75, 201: 76, 202: 77, 203: 78, 204: 79, 205: 80, 206: 81, 208: 83, 209: 84, 210: 85, 211: 86, 212: 87, 213: 88,
                  214: 89, 216: 91, 217: 92, 218: 93, 219: 94, 220: 95, 221: 96, 222: 97}

_SIGN_NAMES = {
    "\u221a": r"\sqrt", "\u0338": r"\not", "\u2236": ":",
    "\u2212": "-", "\u2217": "*", "\u22c5": r"\cdot", "\u00b7": r"\cdot", "\u00d7": r"\times", "\u00f7": r"\div", "\u00b1": r"\pm",
    "\u2213": r"\mp", "\u2264": r"\le", "\u2265": r"\ge", "\u2a7d": r"\le", "\u2a7e": r"\ge", "\u2260": r"\ne", "\u2262": r"\not\equiv",
    "\u2241": r"\nsim", "\u2244": r"\not\simeq", "\u2247": r"\ncong", "\u2249": r"\not\approx", "\u2284": r"\not\subset",
    "\u2285": r"\not\supset", "\u2289": r"\nsupseteq", "\u220c": r"\not\ni", "\u2204": r"\nexists", "\u226e": r"\nless", "\u226f": r"\ngtr",
    "\u2270": r"\nleq", "\u2271": r"\ngeq", "\u2226": r"\nparallel", "\u2224": r"\nmid", "\u22ac": r"\nvdash", "\u22ad": r"\nvDash",
    "\u2254": ":=", "\u2255": "=:", "\u21dd": r"\leadsto", "\u225c": r"\triangleq", "\u25a0": r"\blacksquare", "\u22a9": r"\Vdash",
    "\u2240": r"\wr", "\u2291": r"\sqsubseteq", "\u2292": r"\sqsupseteq", "\u27e6": r"\llbracket", "\u27e7": r"\rrbracket", "\u0127": r"\hbar",
    "\u2261": r"\equiv",
    "\u2248": r"\approx", "\u2243": r"\simeq", "\u2245": r"\cong", "\u223c": r"\sim", "\u221d": r"\propto", "\u226a": r"\ll",
    "\u226b": r"\gg", "\u227a": r"\prec", "\u227b": r"\succ", "\u2aaf": r"\preceq", "\u2ab0": r"\succeq", "\u2208": r"\in",
    "\u2209": r"\notin", "\u220b": r"\ni", "\u2282": r"\subset", "\u2283": r"\supset", "\u2286": r"\subseteq", "\u2287": r"\supseteq",
    "\u2288": r"\nsubseteq", "\u228a": r"\subsetneq", "\u222a": r"\cup", "\u2229": r"\cap", "\u2216": r"\setminus", "\u2205": r"\emptyset",
    "\u2200": r"\forall", "\u2203": r"\exists", "\u00ac": r"\neg", "\u2227": r"\wedge", "\u2228": r"\vee", "\u2192": r"\to",
    "\u2190": r"\leftarrow", "\u2194": r"\leftrightarrow", "\u21d2": r"\Rightarrow", "\u21d0": r"\Leftarrow", "\u21d4": r"\Leftrightarrow",
    "\u21a6": r"\mapsto", "\u27f6": r"\longrightarrow", "\u27f5": r"\longleftarrow", "\u27f9": r"\Longrightarrow",
    "\u21aa": r"\hookrightarrow", "\u2191": r"\uparrow", "\u2193": r"\downarrow", "\u21c0": r"\rightharpoonup",
    "\u221e": r"\infty", "\u2202": r"\partial", "\u2207": r"\nabla", "\u2032": "'", "\u2113": r"\ell", "\u210f": r"\hbar",
    "\u2297": r"\otimes", "\u2295": r"\oplus", "\u2296": r"\ominus", "\u2299": r"\odot", "\u25e6": r"\circ", "\u2218": r"\circ",
    "\u25cb": r"\circ", "\u266f": r"\sharp", "\u266d": r"\flat", "\u266e": r"\natural",
    "\u2022": r"\bullet", "\u2219": r"\bullet", "\u22c6": r"\star", "\u2020": r"\dagger", "\u2021": r"\ddagger", "\u22a5": r"\perp",
    "\u22a4": r"\top", "\u2225": r"\|", "\u2016": r"\|", "\u2223": "|", "\u27e8": r"\langle", "\u27e9": r"\rangle", "\u2329": r"\langle",
    "\u232a": r"\rangle", "\u230a": r"\lfloor", "\u230b": r"\rfloor", "\u2308": r"\lceil", "\u2309": r"\rceil", "\u2026": r"\ldots",
    "\u22ef": r"\cdots", "\u22ee": r"\vdots", "\u22f1": r"\ddots", "\u22a2": r"\vdash", "\u22a8": r"\models", "\u25b3": r"\triangle",
    "\u2206": r"\Delta", "\u2126": r"\Omega", "\u00b5": r"\mu", "\u2135": r"\aleph", "\u211c": r"\Re", "\u2111": r"\Im", "\u2118": r"\wp",
    "\u25a1": r"\square", "\u2272": r"\lesssim", "\u2273": r"\gtrsim", "\u22b2": r"\triangleleft", "\u22b3": r"\triangleright",
    "\u22c9": r"\ltimes", "\u22ca": r"\rtimes", "\u2294": r"\sqcup", "\u2293": r"\sqcap", "\u228e": r"\uplus", "\u224d": r"\asymp",
    "\u2215": "/", "\u2044": "/", "\u02c6": r"\hat", "\u02dc": r"\tilde", "\u0131": r"\imath", "\u0237": r"\jmath",
    "{": r"\{", "}": r"\}", "\\": r"\setminus", "#": r"\#", "%": r"\%", "&": r"\&", "$": r"\$", "\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl",
}
_IN_TEXT = {sign: "\\" + sign for sign in "{}%#&$_"} | {"\\": r"\backslash", "\u2212": "-", "\u2019": "'", "\u2032": "'"}
_GREEK = {"epsilon": r"\varepsilon", "phi": r"\varphi", "final sigma": r"\varsigma"}
_VARIANTS = {"\u03f5": r"\epsilon", "\u01eb": r"\epsilon", "\u03d5": r"\phi", "\u03d1": r"\vartheta", "\u03d6": r"\varpi",
             "\u03f1": r"\varrho", "\u03f0": r"\varkappa"}
_LATIN_CAPITALS = frozenset("ALPHA BETA EPSILON ZETA ETA IOTA KAPPA MU NU OMICRON RHO TAU CHI".split())
# Signs the fonts of signs draw under the number of an ASCII character
_SIGNS_BY_LETTER = {"k": r"\|", "h": r"\langle", "i": r"\rangle", "j": "|", "b": r"\lfloor", "c": r"\rfloor", "d": r"\lceil", "e": r"\rceil",
                    "f": r"\{", "g": r"\}", "n": r"\setminus", "p": r"\sqrt", "r": r"\nabla", "\u0338": r"\not", "6": r"\not", "7": r"\mapsto",
                    "8": r"\forall", "9": r"\exists", "0": "'", "1": r"\infty", "2": r"\in", "3": r"\ni", ";": r"\emptyset", "?": r"\perp",
                    "[": r"\cup", r"\\": r"\cap", "^": r"\wedge", "_": r"\vee", "!": r"\to"}
# The fonts of signs of newtx draw their union under that number and say so; a bracket they name is one, at a number past those of TeX
# (Pinned by: test_pdf_formulas.py::TestBracketsOfNewtx)
_WITH_BRACKETS = re.compile(r"(?:.*\+)?TXB?SYS(?:$|[-\d])", re.IGNORECASE)
# The letters and signs of the italic font of formulas and of the font of signs by their number (the encodings OML and OMS), for a font
# that does not say what they are
_BY_NUMBER = {
    "CMMI": dict(enumerate("\u0393\u0394\u0398\u039b\u039e\u03a0\u03a3\u03a5\u03a6\u03a8\u03a9\u03b1\u03b2\u03b3\u03b4\u03f5"
                           "\u03b6\u03b7\u03b8\u03b9\u03ba"
                           "\u03bb\u03bc\u03bd\u03be\u03c0\u03c1\u03c3\u03c4\u03c5\u03d5\u03c7\u03c8\u03c9\u03b5\u03d1\u03d6\u03f1\u03c2\u03c6"))
            | {58: ".", 59: ",", 60: "<", 61: "/", 62: ">", 63: "\u22c6", 64: "\u2202", 91: "\u266d", 92: "\u266e", 93: "\u266f", 96: "\u2113",
               123: "\u0131", 124: "\u0237", 125: "\u2118"},
    "CMSY": dict(enumerate("\u2212\u00b7\u00d7\u2217\u00f7\u22c4\u00b1\u2213\u2295\u2296\u2297\u2298\u2299\u25cb\u2218\u2022"
                           "\u224d\u2261\u2286\u2287\u2264"
                           "\u2265\u2aaf\u2ab0\u223c\u2248\u2282\u2283\u226a\u226b\u227a\u227b\u2190\u2192\u2191\u2193\u2194\u2197\u2198\u2243\u21d0\u21d2"
                           "\u21d1\u21d3\u21d4\u2196\u2199\u221d\u2032\u221e\u2208\u220b\u25b3\u25bd"))
            | {54: "\u0338", 55: "\u21a6", 56: "\u2200", 57: "\u2203", 58: "\u00ac", 59: "\u2205",
               60: "\u211c", 61: "\u2111", 62: "\u22a4", 63: "\u22a5", 64: "\u2135",
               91: "\u222a", 92: "\u2229", 93: "\u228e", 94: "\u2227", 95: "\u2228", 96: "\u22a2", 97: "\u22a3", 98: "\u230a", 99: "\u230b",
               100: "\u2308", 101: "\u2309", 102: "{", 103: "}", 104: "\u27e8", 105: "\u27e9", 106: "|", 107: "\u2225", 110: "\\",
               112: "\u221a", 114: "\u2207", 115: "\u222b", 116: "\u2294", 117: "\u2293", 120: "\u00a7", 121: "\u2020", 122: "\u2021",
               123: "\u00b6"}}
_BY_NUMBER_IN = re.compile(r"(?:[A-Z]{6}\+)?(CM(?:MI|SY))\d*$")


# TeX draws these as two characters on one spot: the stroke that negates a sign and then the sign, the foot of a "maps to" and then its
# arrow. What the font of signs calls the first one (a file may say its number, 6 or 7, or call the stroke a division), and what both are
_STROKES = frozenset(("\u0338", "\u2215", "6"))
_FEET = frozenset(("\u21a6", "7"))
_STRUCK = {sign: struck for sign in "=\u2208\u220b\u2261\u223c\u2243\u2245\u2248\u2282\u2283\u2286\u2287\u2203<>\u2264\u2265\u2225\u2223\u22a2\u22a8"
           if len(struck := unicodedata.normalize("NFC", sign + "\u0338")) == 1}


def _both_as_one(first: str, name: str, second: str) -> str | None:
    """The one sign that two characters on one spot are, the first in the font of that name; None for any two others."""
    if second == "\u2192":
        return "\u21a6" if first in _FEET and _formula_font(name) == _SIGNS else None
    return _STRUCK[second] if first in _STROKES and _formula_font(name) == _SIGNS else None


# The names those fonts give to signs that the list of glyph names of Adobe does not hold
_BY_TEX_NAME = {
    "epsilon1": "\u03f5", "pi1": "\u03d6", "rho1": "\u03f1", "star": "\u22c6", "flat": "\u266d", "natural": "\u266e", "sharp": "\u266f",
    "lscript": "\u2113", "diamondmath": "\u22c4", "circleminus": "\u2296", "circledivide": "\u2298", "circledot": "\u2299",
    "circlecopyrt": "\u25cb", "equivasymptotic": "\u224d", "precedesequal": "\u2aaf", "followsequal": "\u2ab0", "lessmuch": "\u226a",
    "greatermuch": "\u226b", "follows": "\u227b", "arrownortheast": "\u2197", "arrowsoutheast": "\u2198", "similarequal": "\u2243",
    "arrownorthwest": "\u2196", "arrowsouthwest": "\u2199", "prime": "\u2032", "owner": "\u220b", "triangle": "\u25b3", "triangleinv": "\u25bd",
    "negationslash": "\u0338", "mapsto": "\u21a6", "Rfractur": "\u211c", "Ifractur": "\u2111", "latticetop": "\u22a4", "unionmulti": "\u228e",
    "turnstileleft": "\u22a2", "turnstileright": "\u22a3", "floorleft": "\u230a", "floorright": "\u230b", "ceilingleft": "\u2308",
    "ceilingright": "\u2309", "angbracketleft": "\u27e8", "angbracketright": "\u27e9", "bardbl": "\u2225", "unionsq": "\u2294",
    "intersectionsq": "\u2293"}
# What the fonts of further signs (AMS, txfonts, newtx, Kpfonts, MathDesign, St Mary's Road) call theirs. A name of these two lists is read in any
# font, for it means one thing and the list of Adobe lacks it: a sentence lost its sign of inequality with nothing said
# (Pinned by: test_pdf_formulas.py::TestSignsByTheirNames). The square that ends a proof is left out: it stands at the margin, and was read
# before the line beside it
_NAMES_OF_SIGNS = _BY_TEX_NAME | {
    "nequal": "\u2260", "simequal": "\u2245", "nelement": "\u2209", "nowner": "\u220c", "colonequal": "\u2254", "equalcolon": "\u2255",
    "leadsto": "\u21dd", "napproxequal": "\u2249", "nequivalence": "\u2262", "nsimilar": "\u2241", "nsimilarequal": "\u2244",
    "npropersubset": "\u2284", "npropersuperset": "\u2285", "nexists": "\u2204", "defines": "\u225c",
    "lessorequalslant": "\u2a7d", "greaterorequalslant": "\u2a7e", "lessorsimilar": "\u2272",
    "greaterorsimilar": "\u2273", "planckover2pi1": "\u210f", "llbracket": "\u27e6", "rrbracket": "\u27e7", "dblbracketleft": "\u27e6",
    "dblbracketright": "\u27e7", "wreathproduct": "\u2240", "subsetsqequal": "\u2291", "supersetsqequal": "\u2292", "radicallow": "\u221a",
    "dotacc": "\u02d9", "ddotacc": "\u00a8", "vec": "\u20d7",
    **{letter + "cal": letter for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"},
    **{letter + "bbb": {"C": "\u2102", "H": "\u210d", "N": "\u2115", "P": "\u2119", "Q": "\u211a", "R": "\u211d", "Z": "\u2124"}.get(
        letter, chr(0x1d538 + ord(letter) - ord("A"))) for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"}}


def _is_numbered_by_tex(name: str) -> bool:
    return _BY_NUMBER_IN.match(name) is not None


def _sign_by_number(name: str, number: int, named: str | None = None) -> str | None:
    """What the character of that number is in Computer Modern's fonts of letters and signs of formulas; None in any other font. A
    file may give its numbers other glyphs, and says so by their names (`named`): then the name tells, or nothing does."""
    font = _BY_NUMBER_IN.match(name)
    if font is None:
        return None
    return _BY_NUMBER[font[1]].get(number) if named is None else _BY_TEX_NAME.get(named)


# How the letters of Greek and the signs of formulas are written in a text, by their names in LaTeX
_SHOWN = {command: sign for signs in (_SIGN_NAMES, _VARIANTS) for sign, command in reversed(signs.items()) if command.startswith("\\")} | {
    "\\" + name: chr(code) for code in (*range(0x391, 0x3aa), *range(0x3b1, 0x3ca)) if code not in (0x3a2, 0x3c2)
    for name in [unicodedata.name(chr(code)).rpartition(" ")[2].lower()] for name in [name.capitalize() if code < 0x3b1 else name]} | {
    r"\Lambda": "\u039b", r"\lambda": "\u03bb", r"\varepsilon": "\u03b5", r"\varphi": "\u03c6"}
_COMMAND = re.compile(r"\\(?:math[a-z]+|text|operatorname|frac|sqrt|overline|(?:wide)?(?:hat|tilde)|bar|vec|d?dot|check|breve)(?![a-z])"
                      r"|(\\[A-Za-z]+)")


def _shown(formula: str) -> str:
    """The letters of a formula as a page shows them: `α=1` for `\\alpha=1`."""
    return _COMMAND.sub(lambda found: _SHOWN.get(found[1], found[1][1:] if found[1][1:] in _FUNCTIONS else "") if found[1] else "", formula)


_FUNCTIONS = frozenset("log ln exp sin cos tan cot sec csc sinh cosh tanh coth arcsin arccos arctan max min sup inf lim limsup liminf det dim ker "
                       "deg gcd hom arg Pr".split())


# (msam10)
_MORE_BY_LETTER = {"6": "\u2264", ">": "\u2265", ".": "\u2272", "&": "\u2273"}
_OF_ASCII_NAMES = re.compile(r"(?:MSAM|TXSYA|PXSYA|(STMARY|WASY|MNSYMBOL))")  # fonts of nothing but signs: a letter there is a number nobody named
_COMBINED = {"\u0302": r"\hat", "\u0303": r"\tilde", "\u0304": r"\bar", "\u0305": r"\bar", "\u0307": r"\dot", "\u0308": r"\ddot",
             "\u030c": r"\check", "\u0306": r"\breve", "\u20d7": r"\vec"}
# The signs of mathabx, whose fonts name them by the letters of an encoding of text ('acute' is a minus): read on the pages of nine papers
_MATHABX = re.compile(r"TEX-MATH([ABX])\d*$")
_MATHABX_SIGNS = {
    "A": {"!": "\u226a", '"': "\u226b", "1": "\u2032", "6": "\u266e", "8": "\u221e", "@": "\u2200", "B": "\u2202", "K": "\u22a5", "P": "\u2208",
          "R": "\u2209", "X": "\u2229", "`": "+", "b": "\u2297", "p": "(", "q": ")", "r": "[", "s": "]", "t": "{", "u": "}", "z": "\u2216",
          "{": "/", "|": "|", "}": "\u2016", "\u00a8": "\u00b7", "\u00b4": "\u2212", "\u00d1": "\u2192", "\u00de": "\u21a6", "\u0102": "\u2282",
          "\u0103": "<", "\u0105": ">", "\u010e": "\u2286", "\u010f": "\u2264", "\u011b": "\u2265", "\u0179": "\u22b3", "\u02da": "\u2217",
          "\u02dd": "\u2218", "\u2013": "\u2245", "\u2018": "\u2295", "\u201a": "\u2022", "\u201c": "=", "\u201d": "\u2261", "\u2030": "\u2260"},
    "B": {"l": "\u25a1"},
    "X": {"\u0159": "\u2211", "\u00ff": "\u2211", "\u017c": "\u222b"},
}


# The integral signs of esint, which names them by the accents of a text: in a line and in a formula of its own. Read on the pages of
# three papers; its double, triple and closed integrals were on none of them, and are left unknown (Pinned by:
# test_pdf_formulas.py::TestTheIntegralsOfEsint)
_ESINT_SIGNS = {"\u00b4": "\u222b", "\u02c6": "\u222b"}


def _as_meant(text: str, name: str) -> str | None:
    """The sign a character of mathabx or esint is; the character itself for any other font, None for a sign of theirs nobody knows."""
    plain = str(name).rpartition("+")[2].upper()
    font = _MATHABX.match(plain)
    if font:
        return _MATHABX_SIGNS[font[1]].get(text)
    if re.match(r"ESINT(?:$|[-\d])", plain):
        return _ESINT_SIGNS.get(text)
    if _OF_NEWTX.match(plain):
        code = _CODE.fullmatch(text)
        number = _SMALLER_SIGNS.get(int(code[1]) if code else ord(text) if len(text) == 1 else -1)
        return f"(cid:{number})" if number else text
    if len(text) == 1 and "\ue22d" <= text <= "\ue246" and plain.startswith("STIX"):
        # the capitals of its calligraphic font, which Unicode had no place for; ACM sets `\mathcal` in it
        # (Pinned by: test_pdf_formulas.py::TestCalligraphicCapitalsOfStix)
        letter = f"MATHEMATICAL SCRIPT CAPITAL {chr(ord(text) - 0xE22D + ord('A'))}"
        return unicodedata.lookup(letter if letter[-1] not in "BEFHILMR" else letter.removeprefix("MATHEMATICAL "))
    signs = _OF_ASCII_NAMES.match(plain) if text.isascii() and not text.startswith("(cid:") else None
    if signs:
        return None if signs[1] else _MORE_BY_LETTER.get(text)
    return text


_ALPHABETS = {_BOARD: r"\mathbb", _FRAKTUR: r"\mathfrak", _SCRIPT: r"\mathscr", _SIGNS: r"\mathcal"}
_STYLES = (("DOUBLE-STRUCK", r"\mathbb"), ("FRAKTUR", r"\mathfrak"), ("SCRIPT", r"\mathcal"), ("SANS-SERIF BOLD", r"\mathbf"),
           ("BOLD", r"\mathbf"))


def _greek(text: str) -> str | None:
    if text in _VARIANTS:
        return _VARIANTS[text]
    name = unicodedata.name(text, "")
    found = re.fullmatch(r"GREEK (SMALL|CAPITAL) LETTER ([A-Z ]+)", name)
    if not found or " WITH" in name:
        return None
    letter = found[2].replace("LAMDA", "LAMBDA")
    if found[1] == "SMALL":
        return _GREEK.get(letter.lower(), "\\" + letter.lower())
    return unicodedata.normalize("NFKC", text) if letter in _LATIN_CAPITALS else "\\" + letter.capitalize()


@lru_cache(maxsize=8192)
def _piece_of(text: str) -> tuple[str, float] | None:
    """The bracket that a character of the large signs is a piece of, and the height of the piece in sizes; '' for the piece both
    braces are made longer with."""
    code = _CODE.fullmatch(text)
    number = int(code[1]) if code else _PIECES_BY_NAME.get(text, ord(text)) if len(text) == 1 else -1
    return (_PIECE_OF[number], _PIECE_HEIGHTS.get(number, 0.6)) if number in _PIECE_OF else None


def _height_of_a_brace(text: str) -> float:
    """How high the left brace is that is drawn as this character of the large signs, in sizes; 0 for any other and for a low one."""
    code = _CODE.fullmatch(text)
    return _BRACE_HEIGHTS.get(int(code[1]) if code else ord(text) if len(text) == 1 else -1, 3.0 if text[:1] == "{" and len(text) == 2 else 0.0)


def _in_latex(text: str, font: str | None) -> str | None:
    """A character of a formula in LaTeX; None when nobody can say what it is."""
    if font == _LARGE:
        sized = _WITH_ITS_SIZE.fullmatch(text)
        if sized:
            return _OF_ANY_SIZE.get(sized[1])
        code = _CODE.fullmatch(text)
        number = int(code[1]) if code else ord(text) if len(text) == 1 else -1
        return _AS_CHARACTERS.get(text) or _LARGE_SIGNS.get(number)
    if _CODE.search(text) or not text.strip():
        return None
    if font is None:
        return _IN_TEXT.get(text, text)
    if font == _SIGNS and text in _SIGNS_BY_LETTER:
        return _SIGNS_BY_LETTER[text]
    if unicodedata.category(text[0]) == "Co" or "\ufffd" in text:
        return None  # a place for a character, not one
    parts = unicodedata.normalize("NFD", text)
    if len(parts) == 2 and parts[1] in _COMBINED and (letter := _in_latex(parts[0], font)):
        return f"{_COMBINED[parts[1]]}{{{letter}}}"
    if font in _ALPHABETS and text.isascii() and text.isalpha() and (font != _SIGNS or text.isupper()):
        return f"{_ALPHABETS[font]}{{{text}}}"
    if len(text) == 1:
        if text in _SIGN_NAMES:
            return _SIGN_NAMES[text]
        plain = unicodedata.normalize("NFKC", text)
        style = unicodedata.name(text, "")
        if plain != text and ("MATHEMATICAL" in style or style.startswith(("DOUBLE-STRUCK", "SCRIPT", "BLACK-LETTER"))):
            inner = _greek(plain) or plain
            command = next((command for word, command in _STYLES if word in style), None)
            return f"{command}{{{inner}}}" if command else inner
        return _greek(text) or text
    return "".join(_SIGN_NAMES.get(letter, letter) for letter in text)
