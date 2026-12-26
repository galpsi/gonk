# AI-assisted workflow

gonk is built with Claude Code as a pair programmer. This document records how that works in practice: what was delegated, what was reviewed by hand, and where the AI got things wrong.

## Process
1. **Plan:** each milestone starts in plan mode. Claude proposes an approach, I review it and approve or change it before any code is written.
2. **Issue → branch → PR:** one issue per feature. The PR description states the plan, which parts were AI-generated, and how the change was verified.
3. **Guardrails:** `CLAUDE.md` holds the project rules (code principles, ctypes memory rules, no tests against real hardware). Ruff, strict mypy and pytest run in pre-commit and CI.
4. **Review:** `/code-review` runs on each PR, then I review it myself before merging.
5. **Attribution:** commits carry a `Co-Authored-By` trailer when Claude wrote code.

## Log
| Date | Milestone | Delegated to AI | Reviewed / changed by hand | AI mistakes caught |
|---|---|---|---|---|
| 2026-12-23 | M0 scaffold | pyproject, CI, CLAUDE.md, ADR 0001 drafts | project scope, binding choice, code principles | — |
| 2026-12-23 | M2 libgpod bindings, read-only (#1) | issue, plan, bindings and tests | plan approved before coding | The issue listed `Itdb_Device` as a struct to mirror, but `itdb.h` keeps it opaque. The first draft assumed libgpod always explains a failed parse; a test showed it gives no error for a file that isn't an iTunesDB. `/code-review` found that a damaged database could open with playlists missing, because libgpod can return a database and an error together. |
| 2026-12-24 | M2 `gonk ls` (#3) | issue, code and tests | tried by hand on a 4th gen iPod with about 3,000 tracks | `/code-review` found that a tag the terminal's encoding can't show crashed the listing, and that control characters in tags reached the terminal unescaped. |
| 2026-12-24 | M1 title-formatting engine (#5) | issue, code, tests and ADR 0002 drafts | issue reviewed before it was created; chose to follow the reference instead of copying foobar2000's undocumented behaviour | The milestone plan had incomplete fallbacks for `%artist%` and `%album artist%`; checking the reference corrected them. `/code-review` found that `$sub`, `$mul`, `$div` and `$mod` rejected the extra arguments the reference allows, that `$year` lost compact dates, and that a function with no answer could print empty parentheses. |
| 2026-12-24 | M1 `gonk preview` (#7) | issue, code and tests | asked for missing tags to print nothing; described the real pipeline of Picard-tagged FLAC files; tried it on albums with featured artists, compilations and a reissue, then had it run on their entire library: about 3,000 FLAC, MP3, M4A, M4B and Ogg files, all read without errors | The first issue draft rejected FLAC files, which are most of the maintainer's library. An earlier suggestion to blank any field whose script is false would have switched off every compilation flag. Feeding gonk damaged files showed that mutagen can raise errors that aren't its own. Two rounds of `/code-review` found ten tag-reading mistakes, such as a blank tag hiding a filled one and MP3 tags stored twice being shown twice. |
| 2026-12-26 | Match foo_dop (#9) | comparison scripts, issue, code and tests | connected an iPod synced with foo_dop, and chose its `?` over blank fields | ADR 0002 said synced iPods show empty fields, based on memory. Comparing 3,029 tracks with a real iPod showed `?` on most of them, and a rule for `%track artist%` that the reference doesn't mention. |
