"""The $functions a script can call.

To add one, write it here, list it in FUNCTIONS, and add rows to the table in
tests/test_tf.py.
"""

import operator
import re
from collections.abc import Callable, Container
from functools import reduce
from typing import NamedTuple

from gonk.tf.fields import MISSING, Fields, Value, join_values

# Limits that keep a typo in a script from using up all the memory.
MAX_NUMBER = 10**18
MAX_WIDTH = 1000

FALSE = Value("", False)

Implementation = Callable[[list[Value], Fields], Value]


class Function(NamedTuple):
    """A function, and how many arguments it accepts."""

    call: Implementation
    arg_counts: Container[int]


def _leading_number(text: str) -> int:
    """Read the whole number at the start of a text, or 0 if there isn't one."""
    match = re.match(r"\s*(-?)([0-9]+)", text)
    if not match:
        return 0
    digits = match[2].lstrip("0") or "0"
    number = int(digits) if len(digits) <= 18 else MAX_NUMBER
    return -number if match[1] else number


def _truth_value(is_true: bool) -> Value:
    """Return a truth value, which has no text of its own."""
    return Value("", is_true)


def _if(args: list[Value], fields: Fields) -> Value:
    """$if(condition,then) or $if(condition,then,else)"""
    if args[0].truth:
        return args[1]
    return args[2] if len(args) == 3 else FALSE


def _first_true(args: list[Value], fields: Fields) -> Value:
    """$if2(a,else) and $if3(a,b,...,else): the first true argument, or else the last."""
    return next((arg for arg in args if arg.truth), args[-1])


def _if_equal(args: list[Value], fields: Fields) -> Value:
    """$ifequal(number,number,then,else)"""
    return args[2] if _leading_number(args[0].text) == _leading_number(args[1].text) else args[3]


def _if_greater(args: list[Value], fields: Fields) -> Value:
    """$ifgreater(number,number,then,else)"""
    return args[2] if _leading_number(args[0].text) > _leading_number(args[1].text) else args[3]


def _if_longer(args: list[Value], fields: Fields) -> Value:
    """$iflonger(text,length,then,else)"""
    return args[2] if len(args[0].text) > _leading_number(args[1].text) else args[3]


def _and(args: list[Value], fields: Fields) -> Value:
    """$and(a,b,...)"""
    return _truth_value(all(arg.truth for arg in args))


def _or(args: list[Value], fields: Fields) -> Value:
    """$or(a,b,...)"""
    return _truth_value(any(arg.truth for arg in args))


def _not(args: list[Value], fields: Fields) -> Value:
    """$not(a)"""
    return _truth_value(not args[0].truth)


def _strcmp(args: list[Value], fields: Fields) -> Value:
    """$strcmp(a,b): whether two texts are the same."""
    return _truth_value(args[0].text == args[1].text)


def _stricmp(args: list[Value], fields: Fields) -> Value:
    """$stricmp(a,b): whether two texts are the same, ignoring case."""
    return _truth_value(args[0].text.casefold() == args[1].text.casefold())


def _meta(args: list[Value], fields: Fields) -> Value:
    """$meta(name) or $meta(name,index): a tag's own values, without any fallback."""
    values = fields.get(args[0].text.lower(), [])
    if len(args) == 1:
        return join_values(values)
    index = _leading_number(args[1].text)
    return Value(values[index], True) if 0 <= index < len(values) else MISSING


def _meta_sep(args: list[Value], fields: Fields) -> Value:
    """$meta_sep(name,separator) or $meta_sep(name,separator,last separator)"""
    values = fields.get(args[0].text.lower(), [])
    if not values:
        return MISSING
    separator, last_separator = args[1].text, args[-1].text
    if len(values) == 1:
        return Value(values[0], True)
    return Value(separator.join(values[:-1]) + last_separator + values[-1], True)


def _meta_test(args: list[Value], fields: Fields) -> Value:
    """$meta_test(name,...): 1 if the track has all of these tags."""
    return Value("1", True) if all(arg.text.lower() in fields for arg in args) else FALSE


def _left(text: str, length: str) -> str:
    """$left(text,length) and $cut(text,length)"""
    count = _leading_number(length)
    return text if count < 0 else text[:count]


def _right(text: str, length: str) -> str:
    """$right(text,length)"""
    count = _leading_number(length)
    return text if count < 0 else text[max(len(text) - count, 0) :]


def _pad(text: str, length: str, char: str = " ") -> str:
    """$pad(text,length) or $pad(text,length,char)"""
    return text.ljust(min(_leading_number(length), MAX_WIDTH), char[:1] or " ")


def _num(number: str, length: str) -> str:
    """$num(number,length)"""
    return str(_leading_number(number)).zfill(min(_leading_number(length), MAX_WIDTH))


def _trim(text: str) -> str:
    """$trim(text)"""
    return text.strip(" ")


def _caps(text: str) -> str:
    """$caps(text): capitalize each word, where only spaces separate words."""
    return " ".join(word[:1].upper() + word[1:].lower() for word in text.split(" "))


def _len(text: str) -> str:
    """$len(text)"""
    return str(len(text))


def _replace(text: str, *pairs: str) -> str:
    """$replace(text,search,replacement,...)"""
    replacements = {
        search: new for search, new in zip(pairs[::2], pairs[1::2], strict=True) if search
    }
    if not replacements:
        return text
    # One pass over the text, because the result of one pair must not be replaced by the next.
    pattern = "|".join(re.escape(search) for search in replacements)
    return re.sub(pattern, lambda match: replacements[match[0]], text)


def _div(a: int, b: int) -> int:
    """$div(a,b): rounds down. Dividing by zero returns a."""
    return a // b if b else a


def _mod(a: int, b: int) -> int:
    """$mod(a,b): the result has the sign of a. Dividing by zero returns a."""
    if not b:
        return a
    remainder = abs(a) % abs(b)
    return -remainder if a < 0 else remainder


def _year(date: str) -> str:
    """$year(date): the year that a date such as 1997, 1997-09-22 or 19970922 starts with."""
    match = re.match(r"([0-9]{4})([0-9]{4})?(?![0-9])", date)
    return match[1] if match else ""


def _directory(path: str, levels: str = "1") -> str:
    """$directory(path) or $directory(path,levels)"""
    folders = re.split(r"[\\/]", path)[:-1]
    level = _leading_number(levels)
    return folders[-level] if 1 <= level <= len(folders) else ""


def _filename(path: str) -> str:
    """$filename(path): without folders or extension, like %filename%."""
    name = re.split(r"[\\/]", path)[-1]
    return name.rpartition(".")[0] or name


def _on_text(change: Callable[..., str]) -> Implementation:
    """Wrap a function that only needs its arguments' text.

    The result is true if any argument is, so [$add(%rating%,1)] prints only with a rating.
    An empty result is false, so [ ($year(%date%))] can't print empty parentheses.
    """

    def call(args: list[Value], fields: Fields) -> Value:
        """Apply the function and carry over the arguments' truth."""
        text = change(*(arg.text for arg in args))
        return Value(text, text != "" and any(arg.truth for arg in args))

    return call


def _on_numbers(change: Callable[[int, int], int]) -> Implementation:
    """Wrap arithmetic on two numbers, applying it from left to right when there are more."""

    def step(a: int, b: int) -> int:
        """Apply the arithmetic once, within the limits."""
        return max(-MAX_NUMBER, min(MAX_NUMBER, change(a, b)))

    def calculate(*numbers: str) -> str:
        """Apply the arithmetic to all the numbers."""
        return str(reduce(step, map(_leading_number, numbers)))

    return _on_text(calculate)


AT_LEAST_ONE = range(1, 1000)
AT_LEAST_TWO = range(2, 1000)

FUNCTIONS = {
    "if": Function(_if, (2, 3)),
    "if2": Function(_first_true, (2,)),
    "if3": Function(_first_true, AT_LEAST_TWO),
    "ifequal": Function(_if_equal, (4,)),
    "ifgreater": Function(_if_greater, (4,)),
    "iflonger": Function(_if_longer, (4,)),
    "and": Function(_and, AT_LEAST_ONE),
    "or": Function(_or, AT_LEAST_ONE),
    "not": Function(_not, (1,)),
    "strcmp": Function(_strcmp, (2,)),
    "stricmp": Function(_stricmp, (2,)),
    "meta": Function(_meta, (1, 2)),
    "meta_sep": Function(_meta_sep, (2, 3)),
    "meta_test": Function(_meta_test, AT_LEAST_ONE),
    "left": Function(_on_text(_left), (2,)),
    "right": Function(_on_text(_right), (2,)),
    "cut": Function(_on_text(_left), (2,)),
    "pad": Function(_on_text(_pad), (2, 3)),
    "num": Function(_on_text(_num), (2,)),
    "trim": Function(_on_text(_trim), (1,)),
    "lower": Function(_on_text(str.lower), (1,)),
    "upper": Function(_on_text(str.upper), (1,)),
    "caps": Function(_on_text(_caps), (1,)),
    "len": Function(_on_text(_len), (1,)),
    "replace": Function(_on_text(_replace), range(3, 1000, 2)),
    "add": Function(_on_numbers(operator.add), AT_LEAST_TWO),
    "sub": Function(_on_numbers(operator.sub), AT_LEAST_TWO),
    "mul": Function(_on_numbers(operator.mul), AT_LEAST_TWO),
    "div": Function(_on_numbers(_div), AT_LEAST_TWO),
    "mod": Function(_on_numbers(_mod), AT_LEAST_TWO),
    "min": Function(_on_numbers(min), AT_LEAST_TWO),
    "max": Function(_on_numbers(max), AT_LEAST_TWO),
    "year": Function(_on_text(_year), (1,)),
    "directory": Function(_on_text(_directory), (1, 2)),
    "filename": Function(_on_text(_filename), (1,)),
}
