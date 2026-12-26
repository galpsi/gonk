# ADR 0003: Back up the iPod's database, and replace it in one step

- **Status:** accepted
- **Date:** 2026-12-26

## Context
A bad write can make an iPod look empty, or lose play counts and playlists. The iPod can also be unplugged at any moment, and FAT32 has no journal. libgpod replaces `iTunesDB` in one step, but makes no backup.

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
- gonk never deletes a backup.

**Replacing the files**
1. Write the new files next to the old ones, and read them back.
2. Stop if the iPod's files aren't the ones gonk read earlier.
3. Move the old play counts and on-the-go playlists aside, and sync the disk, because FAT32 can write renames in any order.
4. Replace the database, which is a single rename, and sync again.
5. Put the new play counts and on-the-go playlists in place.

If anything fails before step 4, the old files are put back. A file that can't be put back keeps its temporary name, ending in `.gonk-old`.

## Consequences
- After a failure between steps 3 and 5, such as pulling the cable, the iPod has a complete database but may be missing its recent play counts. They are in the backup. The other order could have given them to the wrong songs.
- Music files aren't backed up. A restored database can list songs that have been deleted, and doesn't list songs added since.
- Backups work without libgpod.
