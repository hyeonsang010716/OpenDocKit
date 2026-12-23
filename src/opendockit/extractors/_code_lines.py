"""Whether lines of text are lines of code, by their words, and the code block they are written as.

Shared by the readers that find listings by something else first: a PDF by the font (`_pdf_code`), DOCX and ODT by the style of
the paragraphs (`_code_styles`)."""

import re

from opendockit._compat import sum


# The share of the lines of a block that read as code
_CODE_LINES_MIN = 0.3
_CJK_LETTERS_MAX = 0.4
_CJK = re.compile(r"[\u1100-\u11ff\u3040-\u30ff\u3400-\u9fff\uac00-\ud7a3\uff66-\uff9f]")
# The prompt of a session: what the program answers under it is part of the listing
_PROMPT = re.compile(r"(?:>>> ?\S|(?:[\w.-]+@[\w.-]+[^$#\n]{0,40}|\[[^\]\n]{1,60}\])[$#] [a-z./~]"
                     r"|[A-Z]:\\[^>\n]{0,80}> ?\S|PS [A-Z]:|In \[\d+\]: \S)")
_SHELL_PROMPT = re.compile(r"[$%#] (?=[a-z./~])")
# Programs run from a shell, and the first words after them that no sentence has there
_PROGRAM = (r"(?:sudo\s+)?(?:git|pip3?|npm|npx|yarn|apt(?:-get)?|yum|dnf|brew|docker|kubectl|curl|wget|cd|mkdir|chmod|chown|cp|mv|rm|ls|cat|echo"
            r"|export|python3?|java|javac|gcc|make|cmake|cargo|systemctl|ssh|scp|tar|rpm|conda|uv|source|grep|sed|awk|find|ps|kill)")
_COMMAND = re.compile(
    _PROGRAM + r"(?:\s+(?:add|branch|checkout|clean|clone|commit|compose|config|create|diff|exec|fetch|init|install|log|merge|pull|push|rebase"
    r"|remote|reset|run|show|stash|status|sync|tag|uninstall|update|upgrade)\b(?!\s+[a-z]+\s+[a-z]+\s+[a-z]+)"
    r"|\s(?:.*\s)?(?:--?\w|[./~$\"'*<>|&]|[\w-]+[./=:@_]\w).*)")
# A line of code no line of text looks like
_STATEMENT = re.compile(r"""
    def\s\w+\s*\(|class\s(?:[A-Z_]\w*\s*:$|\w+\()                         # Python
    |(?:else|try|finally):$
    |import\s+[\w.]+(?:\s+as\s+\w+)?(?:\s*,\s*[\w.]+(?:\s+as\s+\w+)?)*;?$|import\s*[{*].*
    |from\s+[\w.]+\s+import\s+(?:\w+(?:\s+as\s+\w+)?(?:\s*,\s*\w+(?:\s+as\s+\w+)?)*,?|\*|\(.*)$
    |(?:if|for|while|switch|catch|foreach|else\s+if|\}\s*else)\s*\(.*[;{)]$
    |\}?\s*(?:else|do|try|finally)\s*\{$
    |\#\s*include\s*[<"]|\#(?:define|ifdef|ifndef|endif|pragma)\b|\#!\s*/
    |</[A-Za-z][\w:.-]*>|<[A-Za-z][\w:.-]*(?:\s+[\w:.@-]+\s*=\s*["'{][^<>]*)\s*/?>|<[A-Za-z][\w:.-]*\s*/>|<!--|<!DOCTYPE|<\?\w   # markup
    |\\(?:begin|end|usepackage|documentclass|includegraphics|newcommand|section|label|cite)\b\s*[\[{]
    |SELECT\s+(?:.*[*(?].*|[\w.,"\s]+\sFROM\s+[\w."]+\s*(?:[;,)]|(?:WHERE|JOIN|LEFT|INNER|ORDER|GROUP|LIMIT|AS)\b.*|$)[^\n]*)
    |INSERT\s+INTO\s+\S+\s*(?:\(|VALUES\b).*|UPDATE\s+\S+\s+SET\s+\S+\s*=.*|DELETE\s+FROM\s+\S+(?:;|\s+WHERE\b.*)
    |(?:CREATE|ALTER|DROP)\s+(?:TABLE|INDEX|VIEW|DATABASE|FUNCTION)\s+\S+\s*(?:[;(].*|(?:IF|ADD|ON|AS)\b.*|$)
    |"[\w$.-]+"\s*:\s*[\[{"'\d\-tfn]                                         # JSON
    """, re.VERBOSE)
# A line of code that begins as a sentence may: it is one when what follows is no run of words (`_prose`)
_KEYWORD = re.compile(r"""
    (?:async\s+)?(?:if|elif|while|for|with|except|match|case)\s(?P<head>.+):$
    |(?:return|raise|yield|await|throw|goto|del|assert)\s(?P<value>[^!?]*[;)\]}'"\w])$
    |(?:export\s+)?(?:let|const|var|function|func|fn|public|private|protected|static|struct|enum|interface|namespace|package|typedef|void|int|char
        |double|float|bool|auto|unsigned|extern)\s+(?P<declared>[\w*&<>\[\]:.]+.*[;{(=,)}])$
    |(?:[a-z_$][\w.$]*|[A-Za-z_$][\w$]*[.\[_][\w.$\[\]'"]*|[A-Z])\s*(?:=|\+=|-=|\*=|/=|:=|<-|==|=>)\s*(?P<set>[^\s=].*)   # an assignment
    |[A-Za-z_$][\w$]*(?:(?:\.|::|->)[A-Za-z_$][\w$]*)*\((?P<call>[^()]*(?:\([^()]*\)[^()]*)*)\)\s*[;:{,]?$
    """, re.VERBOSE)
_IN_QUOTES = re.compile(r"\"[^\"]*\"|'[^']*'")
_COMMENT_AT_END = re.compile(r"\s(?:#|//|/\*).*$")
_WORDS_OF_CODE = (r"(?:if|elif|else|and|or|not|in|is|for|from|as|await|new|lambda|return|const|static|final|void|int|char|double|float|bool"
                  r"|boolean|string|unsigned|long|short|public|private|protected|class|struct|enum|abstract|async|function|extends|implements|throws)")
_TWO_WORDS = re.compile(rf"(?<![\w.$-])(?!{_WORDS_OF_CODE}\s)[A-Za-z]{{2,}}\s+(?!{_WORDS_OF_CODE}\b)[A-Za-z]{{2,}}(?![\w(\[.=:-])")
# Four words in a row: a line of text, which a block that holds no statement must not be made of
_SENTENCE = re.compile(r"(?:[A-Za-z]{2,},?\s+){3}[A-Za-z]{2,}")
_MARKS_OF_CODE = re.compile(r"[()\[\]{}=+*<>_\"'|&%]|\w\.\w|\d|\bin\b")
# Signs that stand in code more than in text, anywhere in the line: they count only in a block that holds a statement
_SIGNS = re.compile(r"[;{]$|::|\w->\w|=>|&&|\|\||[!=]=|\s=\s|\w\(\)|\w\.\w+\("
                    r"|\s--?[a-z][\w-]*(?:\s|=|$)|^(?:#|//|/\*|\*/|\.\.\. |\.\.\.$|@\w|[}\])]+[;,)]*$|<\w"
                    r"|(?:return|raise|yield|import|pass|break|continue)\b)"
                    r"|\[['\"\w]+\]|^[\[{]")
# A line of a file of settings (YAML), its key in `key`; a block of nothing else, on more than one indentation, is one
_SETTING = re.compile(r"(?:- )?(?P<key>[a-z_][\w.-]*:)(?: \S.*)?$|- \S")
# A longer line is no statement: the patterns look at every place of it more than once
_STATEMENT_MAX = 400
# The text a line of code holds for its reader: what stands in quotes and behind the sign of a comment (`_mostly_cjk`)
_STRING_OR_COMMENT = re.compile(r"\"[^\"]*\"|'[^']*'|(?:^|\s)(?:#|//).*", re.DOTALL)


def _prose(text: str) -> bool:
    """Whether two words stand side by side as in a sentence, outside quotes and comments and other than words of a programming language."""
    return bool(_TWO_WORDS.search(_IN_QUOTES.sub("0", _COMMENT_AT_END.sub("", text))))


def _is_statement(line: str) -> bool:
    """Whether a line is one only code holds. What a sentence may begin with as well (`return the form to the office`, `make sure`,
    `for example:`, `Name = John`) is none (Pinned by: test_pdf_code.py::TestNoListing::test_words_of_code_in_sentences)."""
    if len(line) > _STATEMENT_MAX:
        return False
    if _PROMPT.match(line) or _STATEMENT.match(line) or _COMMAND.match(line):
        return True
    if prompt := _SHELL_PROMPT.match(line):
        rest = line[prompt.end():]
        return bool(_COMMAND.match(rest) or re.match(_PROGRAM + "$", rest) or re.match(r"[./~]|[\w-]+\s+(?:.*\s)?--?\w", rest))
    found = _KEYWORD.match(line)
    if not found:
        return False
    kind, rest = next((kind, text) for kind, text in found.groupdict().items() if text is not None)
    if _prose(rest):
        return kind == "declared" and line.endswith("{")
    if kind == "call":
        return not re.match(r"[A-Z][a-z]+\(\w?\)", line)  # Section(a)
    return kind in ("set", "declared") or bool(_MARKS_OF_CODE.search(rest))


def _mostly_cjk(texts: list[str]) -> bool:
    """Whether the lines hold no letters, or many Hangul, kana and Han ones: a font of these scripts is of fixed pitch by nature.
    Where one of the lines is a statement, the letters are those outside the strings and comments of every line; and lines
    without a letter are the sums of a session when the first of them begins at its prompt and holds a figure.

    Deliberate: code written for readers of Korean prints Korean and is explained in Korean. Eleven statements in eleven
    lines, each a `print` with a sentence in its quotes, were mostly Hangul and so text without indentation, or a table of
    three columns; and `>>> 12 + 5` with `17` under it holds no letter: the seven blocks with a statement among the 658
    without a letter in 4,893 real PDFs all begin at a prompt. Without a statement nothing changes: a menu that a program printed
    in Korean is no more code than before, nor is a line of arrows (Pinned by: test_pdf_code.py::TestLimits::test_lines_of_another_script,
    test_pdf_code.py::TestLimits::test_text_of_another_script_in_the_pitch_of_the_code)."""
    letters = [char for text in texts for char in text if char.isalpha()]
    if not letters:
        return not (texts and _PROMPT.match(texts[0].strip()) and any(char.isdigit() for char in texts[0]))
    if sum(1 for char in letters if _CJK.match(char)) <= len(letters) * _CJK_LETTERS_MAX:
        return False
    if not any(_is_statement(text.strip()) for text in texts):
        return True
    letters = [char for text in texts for char in _STRING_OR_COMMENT.sub("", text) if char.isalpha()]
    return sum(1 for char in letters if _CJK.match(char)) > len(letters) * _CJK_LETTERS_MAX


def _read_as_code(texts: list[str], *, bold: bool = False) -> bool:
    """Whether lines are code: a session with a prompt, settings, or statements in enough of the lines. `bold` is whether the first
    line is set bold, which a single line of code is not."""
    if _mostly_cjk(texts):
        return False
    lines = [text.strip() for text in texts]
    statements = [_is_statement(line) for line in lines]
    if len(lines) == 1:
        return statements[0] and not bold and any(
            sign(lines[0]) for sign in (_MARKS_OF_CODE.search, _COMMAND.match, _SHELL_PROMPT.match, _PROMPT.match))
    if statements[0] and (_PROMPT.match(lines[0]) or _SHELL_PROMPT.match(lines[0])):
        return True
    if len(lines) > 2 and len({len(text) - len(line) for text, line in zip(texts, lines, strict=True)}) > 1:
        settings = [_SETTING.match(line) for line in lines]
        if all(settings) and sum(1 for setting in settings if setting["key"]) * 2 >= len(lines):
            return True
    signs = sum(1 for line, statement in zip(lines, statements, strict=True) if statement or _SIGNS.search(line[:_STATEMENT_MAX]))
    return any(statements) and signs >= max(2, len(lines) * _CODE_LINES_MIN)


def _fenced(code: str) -> str:
    """A code block, its fence longer than any run of backticks in it."""
    code = code.strip("\n")
    longest = max((len(run) for run in re.findall(r"`{3,}", code)), default=2)
    fence = "`" * (longest + 1)
    return f"{fence}\n{code}\n{fence}"
