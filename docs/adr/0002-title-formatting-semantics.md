# ADR 0002: Follow the title-formatting reference, and keep the gaps simple

- **Status:** accepted
- **Date:** 2026-12-24

## Context
gonk maps tags with foobar2000 title-formatting scripts. The [Title Formatting Reference](https://wiki.hydrogenaudio.org/index.php?title=Foobar2000:Title_Formatting_Reference) describes the language, but leaves some behaviour open. In at least one case, a field inside quoted parentheses, foobar2000's iPod manager has been seen to behave differently from what the reference describes.

## Options considered
1. **Follow the reference,** and make a simple choice wherever it says nothing.
2. **Copy foobar2000's observed behaviour.** Closer to the original, but every rule would have to be tested in a closed-source Windows program, and exceptions would make the engine harder to understand.

## Decision
Follow the reference. Where it is silent, gonk does this:

**Fields**
- A missing field prints `?` and is false. So do `$meta` and `$meta_sep` for a missing tag. The reference hints at this, and an iPod synced with foo_dop has it. Put a field in brackets, such as `[%composer%]`, to print nothing instead. An iPod field without a script stays blank if its tag is missing, also as in foo_dop.
- `%track artist%` leaves out the album artist and ` & ` at the start of the artist, so `A & B` becomes `B` on an album by `A`. The reference doesn't mention this, but the same iPod has it. Other separators, such as `feat.`, are kept.
- Empty values count as missing, so `[ (%comment%)]` never prints `()`.
- Tag names that differ only in case are the same tag, and their values are combined.
- Several values are joined with `, `, as documented for `$meta`.
- `%year%` has no special meaning, and is only present if a file has a tag with that name. Scripts use `$year(%date%)`.

**Truth**
- `$if`, `$if2`, `$if3`, `$ifequal`, `$ifgreater` and `$iflonger` return the chosen argument with its own truth value.
- `$and`, `$or`, `$not`, `$strcmp` and `$stricmp` return a truth value with no text.
- Every other function except the `$meta` family is true if any of its arguments is, which matches the reference's `[$add(%rating%,1)]` example. An empty result is always false, so `[ ($year(%date%))]` never prints `()`.

**Syntax**
- Mistakes raise `TitleFormatError` with a position, instead of putting an error message in the output, which would end up on the iPod.
- Inside a function's arguments, parentheses must be quoted. Accepting `$upper(a (live))` would end the call at the first `)` and print something unexpected.
- Inside `[sections]`, commas and parentheses are plain text, even when the section is an argument.
- Line breaks are ignored inside quotes too.
- Function names ignore case.
- Scripts can be nested 50 levels deep.

**Functions**
- `$right` with a negative length returns the whole text, like `$left`.
- `$caps` treats only spaces as word separators.
- `$filename` drops the extension, like `%filename%`.
- `$year` accepts dates that start with a four-digit year, such as `1997-09-22`, and compact ones such as `19970922`. It returns nothing for other text.
- `$directory` returns nothing when there aren't enough folders.
- Numbers are capped at 10^18, and `$pad` and `$num` at 1000 characters, so a typo can't use up the memory.

## Comparison with foo_dop
gonk's results were compared with an iPod synced by foo_dop: 3,029 tracks, of which 2,966 had source files that hadn't changed since. This corrected an earlier version of this decision, which printed nothing for missing fields. Two differences are left as they are:
- foo_dop leaves a field blank if its tag exists but is empty. gonk treats the tag as missing, and prints `?`.
- foo_dop joins the values of `ALBUMARTIST` and `ALBUM ARTIST` when a file has both. gonk uses `ALBUM ARTIST`.

## Consequences
- Most foo_dop scripts work unchanged, but some need a small edit. `%title% ['(%field%)']` becomes `%title%[ (%field%)]`.
- `tests/test_tf.py` lists the documented behaviour and gonk's choices in separate tables, so it is clear which is which.
