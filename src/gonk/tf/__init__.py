"""foobar2000 title formatting: turn a script and a track's tags into text.

docs/adr/0002-title-formatting-semantics.md lists the choices the reference leaves open.
"""

from gonk.tf.parser import TitleFormatError
from gonk.tf.script import Script

__all__ = ["Script", "TitleFormatError"]
