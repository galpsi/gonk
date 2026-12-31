# ADR 0006: Remember which file each song came from, and the mappings that were used

- **Status:** accepted
- **Date:** 2026-12-29

## Context
After a mapping change, songs on the iPod should get new tags without being added again, which would lose their play counts, ratings and places in playlists. A new mapping needs the original tags, and those are only in the music files. The iPod's database doesn't say which file a song came from.

Songs that another program added can only be found by comparing tags. That only works with the mapping they were added with. If gonk only knew the newest mapping, the user would have to run `gonk update` once before each mapping change.

## Options considered
1. **Keep the record on the iPod,** as foo_dop does with `dopdb`. It works from any computer, but the paths in it only make sense on one, and gonk would write another file to the iPod.
2. **Use foo_dop's `dopdb`.** gonk would have to work out its format, and also has to work for iPods that foo_dop never synced.
3. **Keep the record on the computer.** The paths belong to that computer anyway.
4. **Keep no record, and always compare tags.** Simpler, but it needs the folder and the old mapping every time, and similar songs stay unclear.

## Decision
Use option 3: one JSON file for each iPod, `~/.local/share/gonk/ipods/<iPod ID>.json`. It has the source file and its length for each song, by `dbid`, and every mapping that was used on the iPod.

`gonk add` and `gonk update` write it, and `gonk rm` takes out the songs it removes.

**Finding a song's file**
1. Use the recorded file if it is among the files the user gave.
2. Otherwise, compare the given files with the song by title, artist, album, disc, track number and length. Upper and lower case don't count, because they often change when tags are corrected. Neither do spaces at the ends of texts, because scripts such as `%title% [(%track artist%)]` leave one that nobody can see. No disc number is the same as disc 1, because Picard numbers the disc of an album with only one, and other programs may not. gonk tries the current mapping, `--old-map`, every remembered mapping, and the default one.
3. Otherwise, use the recorded file from elsewhere.

A recorded file only counts if its length is within 0.1 seconds of what it was, because another song can be saved under the same name. The length can't be compared exactly: some MP3s don't say how long they are, so tags added at their end count as a little more music. A wrong match would give a song the tags of another one, so it stays the same if several files fit it and would give it different tags, or if one file fits songs that have different tags on the iPod.

If all of them have the same tags, it doesn't matter which file a song gets now, but it can later: different songs can have the same tags by mistake, until someone corrects them. gonk therefore takes the file that is closest in length, and then in size. Songs only share a file if they are equally close to it, within 0.1 seconds.

**Changing the tags**
- A song without a known file gets the sort artist of the updated songs by the same artist, if they all have the same one. Compilations are left out, because theirs can be "Various Artists". The iPod sorts by it, so it would otherwise list the artist twice. Nothing else about the song changes.
- Only the fields that a mapping fills in can change. The check in [ADR 0003](0003-back-up-and-replace-the-ipod-database.md) stops if anything else about a song is different.
- Matches are recorded before the tags change, because they stay right if the change fails.

## Consequences
- One run is enough after a mapping change. Songs from another program may need `--old-map` once, if their mapping was neither the default nor one that gonk knows.
- If the record can't be read or saved, or the iPod has no ID, gonk says so and still does its work. It then finds songs only by comparing tags.
- Moving the music folder makes the recorded paths wrong. Giving the new folder finds the songs again.
- If a music file's tags were corrected before gonk recorded the file, the song may no longer match.
- The record has file paths, so it says something about the user's folders. It never leaves the computer.
- On a copy of a real database with 3,031 songs, and a made-up music file for each, one run found 3,023 songs. The other 8 were unclear. The record took about 450 kB.
