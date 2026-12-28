# gonk

A terminal (Textual) iPod manager for classic monochrome iPods: the 3rd gen, 4th gen and Mini 2nd gen. It uses libgpod through ctypes. Its headline feature is a port of foobar2000 foo_dop's field mapping, written in fb2k title-formatting syntax.

## Commands
- `uv sync`: install the dependencies and dev tools
- `uv run pytest`: run the tests
- `uv run ruff check . && uv run ruff format --check .`: lint and check formatting
- `uv run mypy`: type check (strict)
- `uv run gonk --help`: run the CLI

The system needs `libgpod4t64`. Converting music, and testing that, needs `ffmpeg`. The struct-layout test also needs `libgpod-dev` and a C compiler.

## Code principles
- **Readable, simple and maintainable first.** Prefer plain, obvious code to clever code: small functions, clear names, few layers of indirection. Comments explain *why*, not *what*.
- **Extensibility without over-engineering.** Other iPod models may be added later, but they aren't the focus. Model-specific details (the supported-model table, format support, quirks) live in one place, `device.py`, so adding a model is a small, local change. Don't add plugin systems or abstractions for models that don't exist yet.
- Keep layers separate:
  - `tf/` (title formatting) and `mapping.py` are pure Python and never import `gpod/`.
  - Only `gpod/` imports ctypes.
  - The UI (`cli.py`, `tui/`) calls `ops.py`, not `gpod/` directly.

## ctypes and libgpod rules
- Mirror structs exactly as in `itdb.h` 0.8.3. Any change to `gpod/structs.py` must keep the struct-layout test passing.
- libgpod frees strings with `g_free`. Strings written into libgpod structs must be allocated with `g_strdup`. Never assign Python-owned buffers.
- Free a database only through `itdb_free`, called from `Database.close()` and the context manager.

## Safety
- **Never write to a real iPod in tests.** Use the fake-iPod fixture, a temp dir set up with `itdb_init_ipod`.
- Every operation that writes the database backs up `iTunesDB` first and supports `--dry-run`.

## Workflow
- One GitHub issue per feature, then a branch, then a PR. The PR description covers the plan, which parts were AI-assisted, and how the change was verified.
- Conventional Commits (`feat:`, `fix:`, `docs:`, `test:`, `chore:`).
- Every commit message has a title, a blank line, a `Problem:` list, then a `Solution:` section saying what was done to fix the problems:

  ```
  fix: short title

  Problem:
  - What was wrong or missing.

  Solution:
  - What was done to fix it.
  ```
- Record notable decisions in `docs/adr/` and AI-workflow lessons in `docs/ai-workflow.md`.
- Record every difference from foo_dop's behaviour in `docs/foo_dop-differences.md`.
- Record undocumented libgpod behaviour, and any change to libgpod itself, in `docs/libgpod-notes.md`.
