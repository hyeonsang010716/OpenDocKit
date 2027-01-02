"""The Symbol font's encoding: what its 8-bit codes stand for, for text written in that font in an equation of MathType 3
(`_mtef`), drawn in a picture (`_metafile`) or set in a PDF that names the font and nothing more (`_pdf_symbol_fonts`); and that of
ZapfDingbats, the other font of signs every PDF reader has."""

# The Symbol font's encoding (Adobe Symbol) → Unicode
SYMBOL = dict(zip(range(0x20, 0x7F), (
    " !\u2200#\u2203%&\u220b()\u2217+,\u2212./0123456789:;<=>?\u2245"
    "\u0391\u0392\u03a7\u0394\u0395\u03a6\u0393\u0397\u0399\u03d1\u039a\u039b\u039c\u039d\u039f\u03a0"
    "\u0398\u03a1\u03a3\u03a4\u03a5\u03c2\u03a9\u039e\u03a8\u0396[\u2234]\u22a5_\u203e"
    "\u03b1\u03b2\u03c7\u03b4\u03b5\u03c6\u03b3\u03b7\u03b9\u03d5\u03ba\u03bb\u03bc\u03bd\u03bf\u03c0"
    "\u03b8\u03c1\u03c3\u03c4\u03c5\u03d6\u03c9\u03be\u03c8\u03b6{|}\u223c"), strict=True))
SYMBOL.update(zip(range(0xA1, 0xFF), (
    "\u03d2\u2032\u2264\u2044\u221e\u0192\u2663\u2666\u2665\u2660\u2194\u2190\u2191\u2192\u2193"
    "\u00b0\u00b1\u2033\u2265\u00d7\u221d\u2202\u2022\u00f7\u2260\u2261\u2248\u2026\u23d0\u23af\u21b5"
    "\u2135\u2111\u211c\u2118\u2297\u2295\u2205\u2229\u222a\u2283\u2287\u2284\u2282\u2286\u2208\u2209"
    "\u2220\u2207\u00ae\u00a9\u2122\u220f\u221a\u22c5\u00ac\u2227\u2228\u21d4\u21d0\u21d1\u21d2\u21d3"
    "\u25ca\u27e8\u00ae\u00a9\u2122\u2211\u239b\u239c\u239d\u23a1\u23a2\u23a3\u23a7\u23a8\u23a9\u23aa"
    "\uf8ff\u27e9\u222b\u2320\u23ae\u2321\u239e\u239f\u23a0\u23a4\u23a5\u23a6\u23ab\u23ac\u23ad"), strict=True))


def _zapf_dingbats() -> dict[int, str]:
    """What the codes of the ZapfDingbats font stand for (PDF 32000-1, Annex D.6). Unicode took its block of dingbats over from this
    font in the order of its codes; the signs it had already are where they were."""
    characters = {0x20: " "}
    for first, last, start in ((0x21, 0x7E, 0x2701), (0x80, 0x8D, 0x2768), (0xA1, 0xA7, 0x2761), (0xAC, 0xB5, 0x2460),
                               (0xB6, 0xBF, 0x2776), (0xC0, 0xC9, 0x2780), (0xCA, 0xD4, 0x278A), (0xD8, 0xEF, 0x2798), (0xF1, 0xFE, 0x27B1)):
        characters.update((code, chr(start + code - first)) for code in range(first, last + 1))
    for code, character in ((0x25, 0x260E), (0x2A, 0x261B), (0x2B, 0x261E), (0x48, 0x2605), (0x6C, 0x25CF), (0x6E, 0x25A0), (0x73, 0x25B2),
                            (0x74, 0x25BC), (0x75, 0x25C6), (0x77, 0x25D7), (0xA8, 0x2663), (0xA9, 0x2666), (0xAA, 0x2665), (0xAB, 0x2660),
                            (0xD5, 0x2192), (0xD6, 0x2194), (0xD7, 0x2195)):
        characters[code] = chr(character)
    return characters


ZAPF_DINGBATS = _zapf_dingbats()
# The names of its glyphs, 'a1' to 'a206', in the order of their codes (the numbers alone; 0 for a code without a glyph)
_ZAPF_NAMES = (
    (0x21, (
        "1 2 202 3 4 5 119 118 117 11 12 13 14 15 16 105 17 18 19 20 21 22 23 24 25 26 27 28 6 7 8 9 10 29 30 31 32 33 34 35 36 "
        "37 38 39 40 41 42 43 44 45 46 47 48 49 50 51 52 53 54 55 56 57 58 59 60 61 62 63 64 65 66 67 68 69 70 71 72 73 74 203 75 "
        "204 76 77 78 79 81 82 83 84 97 98 99 100"
    )),
    (0x80, (
        "89 90 93 94 91 92 205 85 206 86 87 88 95 96"
    )),
    (0xA1, (
        "101 102 103 104 106 107 108 112 111 110 109 120 121 122 123 124 125 126 127 128 129 130 131 132 133 134 135 136 137 138 "
        "139 140 141 142 143 144 145 146 147 148 149 150 151 152 153 154 155 156 157 158 159 160 161 163 164 196 165 192 166 167 "
        "168 169 170 171 172 173 162 174 175 176 177 178 179 193 180 199 181 200 182 0 201 183 184 197 185 194 198 186 195 187 "
        "188 189 190 191"
    )),
)
# What each of those names stands for: a PDF that lists the glyphs of its font names them so, at codes of its own
ZAPF_DINGBATS_NAMED = {f"a{number}": ZAPF_DINGBATS[code] for first, numbers in _ZAPF_NAMES
                       for code, number in enumerate(numbers.split(), first) if number != "0"}
