# gonk

A terminal iPod manager for classic monochrome iPods, with foobar2000-style tag mapping.

> **Status:** early development (pre-v0.1). Not yet safe for real devices.

## Why
foobar2000's iPod manager (foo_dop) let you control how each tag shows up on the iPod. For example:

| iPod field | Mapping script | Result |
|---|---|---|
| Album | `[$year(%date%): ]%album%` | `1969: Abbey Road` |
| Artist | `[%album artist%]` | groups compilations under the album artist |
| Title | `[%track artist% - ][%title%]` | keeps the track artist visible |

gonk allows that same functionality but with a keyboard-driven TUI. It uses [libgpod](https://github.com/gtkpod/libgpod) to read and write the iPod's database.

## Supported devices
| Device | Status |
|---|---|
| iPod 3rd generation | planned (test hardware available) |
| iPod 4th generation (monochrome) | planned (test hardware available) |
| iPod mini 2nd generation | planned (test hardware available) |

## Planned features (v0.1)
- Detect a mounted iPod and browse its library by artist, album and track
- Add and delete MP3, AAC and ALAC tracks, with mapping applied
- Update metadata on the iPod after you change a mapping
- Create, rename and edit playlists
- `gonk preview`: test mapping scripts against files without a device
- Automatic `iTunesDB` backup before every write, and `--dry-run`

Later: artwork, Sound Check from ReplayGain.

## Requirements
- Linux, Python 3.12.7+, [uv](https://docs.astral.sh/uv/)
- libgpod 0.8.3 (`sudo apt install libgpod4t64`)
- ffmpeg, only to convert FLAC and Ogg files (`sudo apt install ffmpeg`)

## Usage
List the playlists and tracks on a mounted iPod. This only reads from the iPod:

```sh
uv run gonk ls /media/ipod
```

See what the iPod would get from your FLAC, MP3, M4A, M4B or Ogg files, without needing an iPod or changing the files:

```sh
uv run gonk preview song.flac --map 'album=[$year(%date%): ]%album%'
```

`--map` can be repeated, and takes an iPod field and a [title-formatting script](docs/adr/0002-title-formatting-semantics.md). As in foobar2000, a missing tag prints `?` unless it is in brackets.

To use the same scripts every time, put them in `~/.config/gonk/config.toml`:

```toml
[mapping]
# Year first, so albums sort by date
album = "[$year(%date%): ]%album%"
"album artist" = "%album artist%"
```

A field name with a space needs quotes. `--map` is used instead of the file's script for the same field.

Add MP3, M4A, FLAC, Ogg Vorbis or Opus files. This uses the same scripts and `--map` options, skips songs the iPod already has, and backs up its database first:

```sh
uv run gonk add /media/ipod *.flac --dry-run
uv run gonk add /media/ipod *.flac
```

iPods can't play FLAC and Ogg files, so gonk converts them with [ffmpeg](https://ffmpeg.org), which has to be installed. Your own files aren't changed. The config file can choose the format:

```toml
[conversion]
format = "aac"   # or "alac", for Apple Lossless
bitrate = 256    # for AAC. 160 saves space
```

gonk switches off the features of ffmpeg's encoder that crackle on old iPods ([ADR 0005](docs/adr/0005-convert-with-ffmpeg.md)).

Update the tags of songs that are already on the iPod, for example after you change the mapping. Play counts, ratings, playlists and the music itself stay the same:

```sh
uv run gonk update /media/ipod ~/Music --dry-run
uv run gonk update /media/ipod ~/Music
```

gonk looks for the file of each song in the folders you give, and remembers it. After that, `gonk update /media/ipod` is enough. gonk prints how many songs change and groups the changes they have in common, and `--verbose` lists every song. Songs without a clear match keep their tags. Only their sort artist can change, to that of the artist's other songs, so that the iPod doesn't list the artist twice. Podcasts stay the same too. Audiobooks (M4B) are updated like songs, although `gonk add` can't add them yet. If another program added your songs with a mapping of its own, give its scripts once, with `--old-map 'album=%date% %album%'`. The record of files and mappings is kept in `~/.local/share/gonk/ipods` ([ADR 0006](docs/adr/0006-remember-source-files-and-mappings.md)).

Remove songs by artist, album or title. gonk lists the songs that match every option, and asks before it removes them:

```sh
uv run gonk rm /media/ipod --artist "Björk" --album "Homogenic" --dry-run
uv run gonk rm /media/ipod --artist "Björk" --album "Homogenic"
```

The whole text has to match what `gonk ls` shows, but upper and lower case, and spaces at the ends, don't matter. `Unknown artist`, `Unknown album` and `Untitled` only stand for missing tags, so they can't be searched for. Podcasts are left alone. This deletes the music files for good: `gonk restore` can't bring them back. For scripts, `--yes` skips the question.

List the playlists on the iPod, or the songs in one of them:

```sh
uv run gonk playlist ls /media/ipod
uv run gonk playlist ls /media/ipod "Road trip"
```

Add songs that are already on the iPod to a playlist. gonk creates the playlist if there is none with that name:

```sh
uv run gonk playlist add /media/ipod "Road trip" --artist "Portishead" --album "Dummy" --dry-run
uv run gonk playlist add /media/ipod "Road trip" --artist "Portishead" --album "Dummy"
```

The options find songs in the same way as for `gonk rm`. The songs go at the end, sorted by artist, album, disc and track number, and those already in the playlist are skipped. gonk doesn't add to smart playlists or the podcast playlist.

Save the iPod's database on your computer, and put it back if something goes wrong:

```sh
uv run gonk backup /media/ipod
uv run gonk restore /media/ipod --list
uv run gonk restore /media/ipod --dry-run
uv run gonk restore /media/ipod
```

Backups are kept in `~/.local/share/gonk/backups`. They hold the database, play counts and on-the-go playlists, but not the music. gonk also makes one before every change, and keeps the newest 20 of these automatic backups for each iPod, plus the oldest. It never deletes those you make with `gonk backup`. Eject the iPod before you unplug it.

Don't change an iPod with gonk while another program, such as gPodder, is syncing it. That program can write back the database it read earlier, and then gonk's changes are lost.

gonk aims to work like foo_dop. [Differences from foo_dop](docs/foo_dop-differences.md) lists where it doesn't.

## Development
```sh
uv sync
uv run pytest
uv run gonk --help
```

See `CLAUDE.md` for project conventions, and `docs/` for design decisions, [notes on libgpod](docs/libgpod-notes.md) and notes on the AI-assisted workflow.

## License
MIT
