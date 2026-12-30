"""Parse a title-formatting script into nodes."""

import re
from dataclasses import dataclass

from gonk.errors import GonkError
from gonk.tf.functions import FUNCTIONS

# Far more than a real script needs, but low enough to stay within Python's recursion limit.
MAX_DEPTH = 50

PLAIN_TEXT = re.compile(r"[^\r\n%'$\[\](),]+")
CALL_START = re.compile(r"\$([A-Za-z0-9_]+)\(")
COMMENT = re.compile(r"//[^\r\n]*")


class TitleFormatError(GonkError):
    """A script has a mistake. `position` counts from 0, and the message from 1."""

    def __init__(self, message: str, position: int) -> None:
        """Add the position to the message."""
        super().__init__(f"{message} (character {position + 1})")
        self.position = position


@dataclass(frozen=True)
class Text:
    """Text to output as it is."""

    text: str


@dataclass(frozen=True)
class Field:
    """A %field% reference, with its name in lower case."""

    name: str


@dataclass(frozen=True)
class Section:
    """A [section], which prints only if something in it is true."""

    body: "Nodes"


@dataclass(frozen=True)
class Call:
    """A $function(...) call."""

    function: str
    args: "tuple[Nodes, ...]"


Nodes = tuple[Text | Field | Section | Call, ...]


def parse_script(source: str) -> Nodes:
    """Parse a whole script. Raises `TitleFormatError` if it has a mistake."""
    return _Parser(source).parse_nodes(stop="")


class _Parser:
    """Reads a script from left to right. Each method starts at `position` and moves it on."""

    def __init__(self, source: str) -> None:
        """Start at the beginning of a script."""
        self.source = source
        self.position = 0
        self.depth = 0

    def parse_nodes(self, stop: str) -> Nodes:
        """Parse until one of the `stop` characters, or the end of the script."""
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise TitleFormatError("The script is nested too deeply", self.position)
        nodes: list[Text | Field | Section | Call] = []
        while self.position < len(self.source):
            char = self.source[self.position]
            if char in stop:
                break
            if char in "\r\n":
                self.position += 1
            elif self._skip_comment():
                continue
            elif char == "%":
                nodes.append(self._parse_field())
            elif char == "'":
                nodes.append(self._parse_quoted_text())
            elif char == "[":
                nodes.append(self._parse_section())
            elif char == "$":
                nodes.append(self._parse_call())
            elif char == "]":
                raise TitleFormatError("There is no [ before this ]", self.position)
            elif char == "(" and ")" in stop:
                raise TitleFormatError(
                    "Put parentheses inside a function in quotes, like '('", self.position
                )
            else:
                nodes.append(self._parse_plain_text())
        self.depth -= 1
        return tuple(nodes)

    def _skip_comment(self) -> bool:
        """Skip a comment, which must be at the start of a line. Return whether there was one."""
        if self.position > 0 and self.source[self.position - 1] not in "\r\n":
            return False
        match = COMMENT.match(self.source, self.position)
        if match:
            self.position = match.end()
        return match is not None

    def _parse_plain_text(self) -> Text:
        """Parse text up to the next special character, or a single comma or parenthesis."""
        match = PLAIN_TEXT.match(self.source, self.position)
        text = match[0] if match else self.source[self.position]
        self.position += len(text)
        return Text(text)

    def _text_between_marks(self, mark: str) -> str:
        """Read the text between two of the same mark, such as %...%."""
        start = self.position
        end = self.source.find(mark, start + 1)
        if end == -1:
            raise TitleFormatError(f"This {mark} is never closed", start)
        self.position = end + 1
        return self.source[start + 1 : end]

    def _parse_field(self) -> Field:
        """Parse a %field%."""
        start = self.position
        name = self._text_between_marks("%")
        if not name:
            raise TitleFormatError("To print a percent sign, write '%'", start)
        return Field(name.lower())

    def _parse_quoted_text(self) -> Text:
        """Parse 'quoted text', or the '' that stands for an apostrophe."""
        text = self._text_between_marks("'")
        return Text(re.sub(r"[\r\n]", "", text) if text else "'")

    def _parse_section(self) -> Section:
        """Parse a [section]."""
        start = self.position
        self.position += 1
        body = self.parse_nodes(stop="]")
        if self.position == len(self.source):
            raise TitleFormatError("This [ is never closed", start)
        self.position += 1
        return Section(body)

    def _parse_call(self) -> Call:
        """Parse a $function(...) call, and check that the function accepts its arguments."""
        start = self.position
        match = CALL_START.match(self.source, start)
        if not match:
            raise TitleFormatError(
                "$ must be followed by a function name and (. To print a dollar sign, write '$'",
                start,
            )
        name = match[1].lower()
        if name not in FUNCTIONS:
            raise TitleFormatError(f"Unknown function ${name}", start)
        self.position = match.end()
        args = self._parse_arguments(start)
        if len(args) not in FUNCTIONS[name].arg_counts:
            raise TitleFormatError(f"${name} can't take {len(args)} argument(s)", start)
        return Call(name, args)

    def _parse_arguments(self, start: int) -> tuple[Nodes, ...]:
        """Parse a call's arguments and closing parenthesis. The call began at `start`."""
        if self.source.startswith(")", self.position):
            self.position += 1
            return ()
        args = []
        while True:
            args.append(self.parse_nodes(stop=",)"))
            if self.position == len(self.source):
                raise TitleFormatError("This function's ( is never closed", start)
            self.position += 1
            if self.source[self.position - 1] == ")":
                return tuple(args)
