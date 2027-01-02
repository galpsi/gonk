# libgpod notes

What libgpod 0.8.3 does that its documentation doesn't say, or that is easy to get wrong. Add a row whenever gonk runs into something new, and say how it is known. Also list any patch or change of libgpod version here.

gonk uses the unmodified library from Debian and Ubuntu (tested with 0.8.3-23).

**How it is known**
- **test**: one of gonk's tests covers this case.
- **real databases**: seen by comparing files from a 3rd gen, a 4th gen and a Mini 2nd gen before and after a write.
- **source**: read in `itdb.c` from libgpod's master branch, which can differ from 0.8.3.

## Opening a database
| What libgpod does | What gonk does | Known from |
|---|---|---|
| It can return a database and an error together, with playlists missing. The error can point at freed memory. | Refuses the database, and doesn't read the error | test |
| It gives no error for a file that is empty or isn't an iTunesDB. | Uses its own message | test |
| It rejects the whole database if `OTGPlaylistInfo` is empty or damaged. A Mini 2nd gen had an empty `OTGPlaylistInfo` after its on-the-go playlist was deleted. | Opens a copy without empty files, numbers the other playlists again, and names a damaged file | test, real iPod |
| It ignores an empty or damaged `Play Counts`, without an error. | Nothing. The backup has the file | test |
| It adds `Play Counts` to the tracks in memory. | Compares after this step, and lets the write remove the file | test |
| It adds new skips from `Play Counts`, but not their dates. It only reads skips if each entry has at least 28 bytes. Those of the 4th gen and Mini have 20. | Nothing. The backup has the file ([ADR 0003](adr/0003-back-up-and-replace-the-ipod-database.md)) | source |
| When the iPod has another rating for a track, it moves the old one to `app_rating`. | Nothing | source |
| It adds on-the-go playlists as normal ones, up to the first missing file number. | Leaves the rest out, as they are normally leftovers | test |
| It gives those playlists a new random ID each time, until the database is written. | Takes all its snapshots after the playlists are added | seen while testing |
| It drops text with a broken character, such as half an emoji. If a title was only cut off at the end, it keeps the rest. | Refuses to change the database if readable text would be lost | test |
| It gives a playlist without a creation date the current time, each time it opens the database. The next write saves that date. The library playlist of a 3rd gen had none. | Nothing | real iPod |
| It sets `transferred` on every track it reads. New tracks don't have it. | Doesn't compare it | test |

## Adding a track
| What libgpod does | What gonk does | Known from |
|---|---|---|
| `itdb_track_add` gives the track its `dbid`, and sets two unknown fields (`unk126`, `unk144`) from the name of the file type. The names have to be the ones iTunes uses, such as `MPEG audio file`. | Uses those names | test |
| It doesn't put the track in the library playlist. | Adds it there too | test |
| It doesn't set the file size, the dates, `type1` and `type2` (MP3 or not, variable bitrate), or that there is no artwork. | Fills them in as foo_dop does | test, real databases |

## Changing a track
| What libgpod does | What gonk does | Known from |
|---|---|---|
| It has no function for changing tags. Programs write to the fields of `Itdb_Track` themselves. | Frees the old text with `g_free`, and puts in a copy made with `g_strdup` | `itdb.h` |

## Removing a track
| What libgpod does | What gonk does | Known from |
|---|---|---|
| `itdb_track_remove` leaves the track in its playlists, which then point at freed memory. | Takes it out of every playlist first. If one were left, the check before saving would refuse the change | test |
| `itdb_playlist_remove_track` removes one entry, but a playlist can have a track more than once. | Calls it for each entry | test |
| It doesn't delete the music file. | Deletes it after the new database is on the iPod | test |

## Changing playlists
| What libgpod does | What gonk does | Known from |
|---|---|---|
| It opens a database in which two playlists have the same ID, and `itdb_playlist_by_id` returns the first one. | Refuses to add to a playlist if another one has its ID | test |

## Writing a database
| What libgpod does | What gonk does | Known from |
|---|---|---|
| It stores dates as 32-bit seconds since 1904, so one after early 2040 comes back as another date. | Leaves out a new song's file date if it is before 1970 or doesn't fit | test |
| It makes no backup, and doesn't check the result. | Does both ([ADR 0003](adr/0003-back-up-and-replace-the-ipod-database.md)) | source |
| `itdb_write` also renames `Play Counts` to `Play Counts.bak`, and deletes `OTGPlaylistInfo`, `iTunesShuffle` and `iTunesStats`. | Only calls it on a copy | source |
| It deletes only the first on-the-go file, and leaves `OTGPlaylistInfo_1` and later ones to the iPod. | Removes them all, after a backup | test |
| It groups podcasts by show, so their order changes. | Ignores the order of podcasts | test |
| It fills in the values that a smart playlist rule doesn't use. | Compares rules after doing the same, with `itdb_splr_validate` | test |
| In yes-or-no rules, such as "Compilation is set", it also clears the main value, although `itdb.h` says it should be 1. | Refuses to change the database | test |
| It writes `checked` and `checkrules` as 0 or 1, whatever the number was. | Treats every number but 0 as the same | test |
| Text that isn't valid UTF-8 makes it crash, or write a database that has lost tracks. | Only writes valid UTF-8. The check before saving finds lost tracks | seen while testing |
| It gives tracks new `id`s. `dbid` stays the same. | Identifies tracks by `dbid` | source |
| It puts the tracks in the same order as the library playlist. `Play Counts` and on-the-go files refer to tracks by position, so older ones can then point at the wrong songs. | Treats the three as one set ([ADR 0003](adr/0003-back-up-and-replace-the-ipod-database.md)) | source |

## Data it leaves out
gonk can't notice these losses by comparing, because libgpod drops the data when it opens the file.

| Data | Effect | Known from |
|---|---|---|
| Playlist setting of type 102, written by foo_dop | unknown | real databases |
| Chapter lists without any chapters | none expected, as they are empty | real databases, source |
| Byte 0x53 of each playlist, which may mean "in descending order" (not confirmed) | reset to 0. It is already 0 in both databases | source |

## Memory
| What libgpod does | What gonk does | Known from |
|---|---|---|
| It frees strings with `g_free`. | Allocates them with `g_strdup` ([ADR 0001](adr/0001-ctypes-bindings-for-libgpod.md)) | source |
| `Itdb_Device` is opaque: `itdb.h` doesn't show its fields. | Asks for the model with `itdb_device_get_ipod_info` | `itdb.h` |

## How gPodder uses it
gPodder also changes iPods with libgpod, through ctypes. This comes from the source of version 3.11.3, and from comparing a 4th gen before and after a sync that removed 21 podcasts and added 13. Every other track and playlist stayed the same, including their IDs.

| What gPodder does | What it means for gonk |
|---|---|
| It opens the database at the start of a sync and writes it at the end, without checking whether it changed in between. | A change that gonk makes during the sync is lost. The README warns about this |
| It copies new episodes before it writes the database. | If it is interrupted, the files stay on the iPod without being listed. gonk doesn't look for such files yet |
| It deletes the files of removed episodes before it writes the database. | If it is interrupted, the iPod lists episodes that don't play. gonk deletes files last |
| It takes a removed episode out of the podcast playlist and the library, but not out of other playlists. | In another playlist, the episode would point at freed memory. `gonk playlist add` leaves podcasts alone |
