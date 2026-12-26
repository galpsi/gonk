# Differences from foo_dop

gonk aims to work like foo_dop. This page lists every known difference, so that each one is a decision and not a surprise. Add a row whenever gonk does something else on purpose, or a comparison finds something new.

The tag rows come from comparing gonk with a 4th gen iPod synced by foo_dop: 3,029 tracks, matched to their source files ([ADR 0002](adr/0002-title-formatting-semantics.md)).

## On purpose
| Area | foo_dop | gonk | Why |
|---|---|---|---|
| Backups | keeps a copy of the database on the iPod | keeps dated backups on the computer, with play counts and on-the-go playlists | they survive a failing iPod ([ADR 0003](adr/0003-back-up-and-replace-the-ipod-database.md)) |
| Files with both `ALBUMARTIST` and `ALBUM ARTIST` | joins the two values | uses `ALBUM ARTIST` | joining gives one long name that groups with nothing else |
| Tags that exist but are empty | leaves the field blank | prints `?`, as for a missing tag | one rule for both cases; found on 26 genres |
| Year in scripts | `%year%` gives the year | `$year(%date%)` | the reference doesn't list `%year%` as a field |
| Compilation tag in scripts | `%ipod_compilation%` | `%itunescompilation%` | the name gonk gives the tag in every file format |
| Playlist setting of type 102 | writes it | leaves it out when it changes a database | libgpod doesn't know it. What it does is unknown ([ADR 0003](adr/0003-back-up-and-replace-the-ipod-database.md)) |

## Not built yet
| Area | foo_dop |
|---|---|
| Sort artist, sort album artist and sort composer | left blank when they are the same as the main field |
| Converting FLAC and Ogg | done while copying, with the tags of the original file |
| Record of source files (`dopdb`) | says which file each track came from. gonk doesn't read or update it, and it is untested whether foo_dop can sync an iPod after gonk has changed it |
