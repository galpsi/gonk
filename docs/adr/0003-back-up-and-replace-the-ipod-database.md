# ADR 0003: Change a copy of the iPod's database, back up the original, and replace it in one step

- **Status:** accepted
- **Date:** 2026-12-26

## Context
A bad write can make an iPod look empty, or lose play counts and playlists. The iPod can also be unplugged at any moment, and FAT32 has no journal. libgpod replaces `iTunesDB` in one step, but makes no backup, doesn't check the result, and leaves out data it doesn't recognise. The iPod can also hold tracks and playlists from other programs, which gonk has to keep.

`Play Counts` and `OTGPlaylistInfo` (on-the-go playlists) refer to tracks by position. Next to another database, they would point at the wrong songs.

## Options considered
1. **Back up on the iPod,** as foo_dop does. It works from any computer, but is lost if the iPod's disk fails.
2. **Back up on the computer.** It survives a failing or unplugged iPod, but can only be restored from that computer.
3. **Both.** Safest, but there are two copies to keep in step.

## Decision
Back up on the computer, and treat the database, play counts and on-the-go playlists as one set.

**Backups**
- Each iPod has a folder named after the ID in its `SysInfo`, so one iPod can't get another's database. If the iPod gives no ID, gonk lists every iPod's backups, and restoring needs a name.
- `gonk backup` refuses a database that is empty or isn't an iPod database, so that it can't become the newest backup. It doesn't notice every kind of damage.
- A backup is made in a hidden folder, checked, and only then given its name. Checksums are compared again before it is restored.
- gonk backs up the iPod before every change. These automatic backups are only restored by name. Otherwise, a second `gonk restore` would bring back the database that the first one replaced.
- For each iPod, gonk keeps the newest 20 automatic backups and the oldest, which is the closest to how the iPod was before gonk changed it. Each has a full copy of the database, about 5 MB for 3,000 songs, so they would pile up. Backups without a database are small and can't be restored, so they don't count and stay.
- Old backups are only deleted after a change has succeeded. If that fails, gonk warns, but the change still counts as successful.
- gonk never deletes backups made with `gonk backup`, or those of iPods without an ID, because they could belong to different iPods.

**Changing the database**
1. Copy the database files and device information to a temporary folder. The music isn't needed.
2. Stop unless the iPod is a 3rd gen, 4th gen or Mini. Later models need files that gonk doesn't handle, such as ArtworkDB.
3. Stop if the file has damaged text that libgpod would drop when it opens it. gonk reads the file itself for this, because the comparison below can't see that loss.
4. Make the change in the copy with libgpod. It says which tracks it meant to add, edit and remove, and which ones it put at the end of a playlist.
5. Open the result again, and compare every track and playlist field in libgpod's public structures, except those it sets anew each time. Stop if other tracks were added, edited or removed, if a playlist or a smart playlist rule is different, or if a track that already existed left a playlist, or joined one without the change saying so. Also stop if the change itself wasn't written correctly.
6. A dry run ends here, so it finds the same problems as a real one without writing to the iPod.
7. Back up the iPod, and replace its files as described below.

**Adding music**
1. Read and check every music file and the free space, and try the change as a dry run.
2. Copy the music to the iPod under names that no other file has, and read it back.
3. Make the change for real. The database never lists a song that isn't there yet.
4. If anything fails, delete the copied files, except those that the iPod's database lists. If the database can't be read, keep them all.

**Replacing the files**
1. Write the new files next to the old ones, and read them back.
2. Stop if the iPod's files aren't the ones gonk read earlier.
3. Move the old play counts and on-the-go playlists aside, and sync the disk, because FAT32 can write renames in any order.
4. Replace the database, which is a single rename, and sync again.
5. Put the new play counts and on-the-go playlists in place.

If anything fails before step 4, the old files are put back. A file that can't be put back keeps its temporary name, ending in `.gonk-old`.

## Consequences
- After a failure between steps 3 and 5, such as pulling the cable, the iPod has a complete database but may be missing its recent play counts. They are in the backup. The other order could have given them to the wrong songs.
- If gonk is killed or the iPod is unplugged while adding music, copied files can stay on the iPod without being listed. They only take up space. Undoing `gonk add` leaves files like that too, so gonk checks the disk before it chooses a name.
- Music files aren't backed up. A restored database can list songs that have been deleted, and doesn't list songs added since.
- Backups work without libgpod.
- After a change, new plays are part of the database, and an on-the-go playlist is a normal playlist. libgpod does this whenever it opens a database.
- The comparison can't see data that libgpod ignores when it opens a file. Rewriting copies of two real databases showed two such losses, both in the one written by foo_dop: chapter lists without any chapters, and a playlist setting (type 102). The other database, from a 4th gen, already lacks that setting since another libgpod program wrote it. Two real iPods were tested after gonk changed their databases. A Mini 2nd gen synced by foo_dop played its old songs and playlists, and a new Apple Lossless song. A 4th gen played its old songs, playlists and podcasts, and new Apple Lossless and AAC songs. New MP3 files and other models haven't been tried yet.
- An iPod can keep an empty on-the-go playlist file, which libgpod rejects. gonk leaves empty files out of the copy it opens, and numbers the other playlists again so that libgpod still reads them. The backup has the original files.
- libgpod adds on-the-go playlists until a file number is missing. gonk doesn't add the rest, because after another libgpod program has written the database, they are leftovers of playlists that are already in it. They are kept in the backup.
- libgpod adds new skips to the database, but not their dates. This only matters for iPods that record skips, and the 4th gen and Mini 2nd gen used for testing don't.
- One byte of each playlist (0x53) may say whether it is sorted in descending order, but this isn't confirmed. libgpod ignores it, so a change would reset it to 0, and the comparison can't see that. It is already 0 in every playlist of the two real databases.
- gonk refuses to change a database that has a smart playlist rule such as "Compilation is set", if the rule has the value that libgpod's own header describes. libgpod clears it on every write, and it isn't known whether iPods use it. Neither real database has such a rule.
- A change can add, edit or remove tracks, create a playlist, and add tracks to the end of one. It can't take tracks out of a playlist, or rename, reorder or delete playlists yet.
