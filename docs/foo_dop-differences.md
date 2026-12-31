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
| Songs already on the iPod | recognised by their source file | skipped if title, artist, album, disc and track number match, and the length is within 2 seconds. Case and spaces at the ends don't matter, and no disc number is the same as disc 1. Without an artist and album, the file size has to match too, so a converted song without them is added again | `gonk add` doesn't use its record of source files for this yet, so a song can be added again after its tags or the mapping change |
| Where scripts are kept | foobar2000's preferences | `config.toml`, or `--map` on the command line | gonk works without foobar2000 ([ADR 0004](adr/0004-config-file.md)) |
| Converting FLAC and Ogg | uses the encoder chosen in its preferences, such as Apple's | uses ffmpeg, for AAC at 256 kbps or Apple Lossless, before anything is copied | ffmpeg is easy to install on Linux, and a damaged file stops everything before the iPod is changed ([ADR 0005](adr/0005-convert-with-ffmpeg.md)) |
| Names of music files | mostly the start of the title | `gonk` and a random number | the iPod doesn't show them, and titles can have characters that FAT32 doesn't allow |
| Removing songs | songs are picked in its own list of the iPod's library | `gonk rm` finds songs by artist, album or title, and leaves podcasts alone | gonk has no library view yet, and podcasts belong to the program that added them |
| Record of source files | `dopdb`, on the iPod | one file for each iPod, on the computer. It also has every mapping that was used | the paths only make sense on that computer ([ADR 0006](adr/0006-remember-source-files-and-mappings.md)) |
| Updating tags | "Update Metadata" | `gonk update` also finds songs that it didn't add, by comparing their tags. It leaves out podcasts and unclear songs | a wrong match would give a song the tags of another one |
| Playlists | copies playlists from foobar2000 | `gonk playlist add` adds songs that are already on the iPod to a playlist there | gonk has no playlists of its own to copy |

## Not built yet
| Area | foo_dop |
|---|---|
| Sort artist, sort album artist and sort composer | left blank when they are the same as the main field |
| Sound Check and gapless playback | fills in the volume and the silence around each track |
| Cover images | [can add them](https://wiki.yuo.be/dop:config:ipod_features) to iPods that show them, from an image file or from the song itself. The 3rd gen, 4th gen and Mini can't show them |
| Audiobooks (M4B) | adds them as audiobooks. `gonk add` refuses them, but `gonk update` can update the tags of those already on the iPod |
| Orphaned music files (on the iPod, but not in its database) | [adds them back](https://wiki.yuo.be/dop:start) with "Recover orphaned files". `gonk rm` prints the files it may have left, but can't find older ones |
| Using foo_dop's record of source files (`dopdb`) | says which file each track came from. gonk doesn't read or update it, and it is untested whether foo_dop can sync an iPod after gonk has changed it |
