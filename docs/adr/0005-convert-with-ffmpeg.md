# ADR 0005: Convert music with ffmpeg's own AAC encoder

- **Status:** accepted
- **Date:** 2026-12-28

## Context
iPods can't play FLAC or Ogg files, so gonk has to convert them. [A guide for old iPods](https://github.com/Olsro/reddit-ipod-guides/blob/main/guides/encode-audio-tracks-oldapple.md) warns that files from modern AAC encoders crackle on them.

Other reports point to three features of ffmpeg's encoder, which are on by default: noise substitution (PNS), intensity stereo and temporal noise shaping (TNS). [Switching off PNS](https://github.com/rmcrackan/Libation/issues/947) helped on a Mini 2nd gen, and [switching off all three](https://github.com/ishiichan-dayo/ZenPod/issues/26) helped another developer.

We compared one loud song on a 4th gen. The names of the files didn't say how they were made:

| File | Result |
|---|---|
| AAC 160 kbps, ffmpeg's defaults | constant artifacts |
| AAC 160 kbps, three features off | good |
| AAC 256 kbps, three features off | good, hard to tell from 160 |
| Apple Lossless | okay, but less good than the two above. We don't know why: its sound is identical to the FLAC |

## Options considered
1. **ffmpeg's own AAC encoder, with the three features off.** Every ffmpeg has it. Its quality is generally rated below the other two.
2. **`fdk-aac`.** Rated higher, but most Linux distributions leave it out of ffmpeg, so it needs another program.
3. **Apple's old encoder, with `qaac`.** What the guide recommends, but it needs Wine and files from Apple that gonk can't include.
4. **Apple Lossless.** No loss, but files are over three times as large, and the guide says that it drains the battery.

## Decision
Use option 1 at 256 kbps by default, and offer Apple Lossless as a setting. The three features are always off.

The guide advises 256 kbps for modern encoders. Our test doesn't show that it is needed, so it is a safety margin.

## Consequences
- gonk needs ffmpeg, but only to convert.
- By default, ffmpeg plays over some damage without a message. In a test with 60 FLACs that were damaged in random places, it missed 15. gonk makes ffmpeg check the checksums, which found all of them, and compares the length with the original.
- For a damaged Ogg file, ffmpeg prints an error but reports success, so gonk looks for that message. Some damage isn't noticed. In the same test, 3 of 60 Ogg files were missed, all with a piece cut out. A file that is cut short at the end isn't noticed either, because Ogg files don't say how long they should be.
- gonk refuses two kinds of files that play fine. A FLAC with an ID3v1 tag at the end looks damaged to ffmpeg. An Ogg file with several joined recordings, such as saved web radio, is longer than it says.
- 24-bit files get dither when they become 16-bit Apple Lossless. The sound of 16-bit files stays exactly the same.
- The listening test was one song, one listener and one iPod, with ffmpeg 8.0.1. ffmpeg 9.1 has a reworked AAC encoder that needs its own listening test.
