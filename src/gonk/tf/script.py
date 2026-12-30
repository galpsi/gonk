"""Run a parsed script on a track's tags."""

from gonk.tf.fields import Fields, Value, look_up_field
from gonk.tf.functions import FUNCTIONS
from gonk.tf.parser import Call, Field, Nodes, Section, Text, parse_script


class Script:
    """A title-formatting script, parsed once so it can run on many tracks."""

    def __init__(self, source: str) -> None:
        """Parse a script. Raises `TitleFormatError` if it has a mistake."""
        self._nodes = parse_script(source)

    def format(self, fields: Fields) -> str:
        """Return the script's text for a track.

        `fields` maps tag names, in any case, to their values. Empty values count as missing.
        """
        present: dict[str, list[str]] = {}
        for name, values in fields.items():
            if non_empty := [value for value in values if value]:
                present.setdefault(name.lower(), []).extend(non_empty)
        return _evaluate(self._nodes, present).text


def _evaluate(nodes: Nodes, fields: Fields) -> Value:
    """Join the text of nodes. The result is true if any of them is."""
    values = [_evaluate_node(node, fields) for node in nodes]
    return Value("".join(value.text for value in values), any(value.truth for value in values))


def _evaluate_node(node: Text | Field | Section | Call, fields: Fields) -> Value:
    """Evaluate a single node."""
    match node:
        case Text(text):
            return Value(text, False)
        case Field(name):
            return look_up_field(name, fields)
        case Section(body):
            value = _evaluate(body, fields)
            return value if value.truth else Value("", False)
        case Call(function, args):
            return FUNCTIONS[function].call([_evaluate(arg, fields) for arg in args], fields)
