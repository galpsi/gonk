# ADR 0001: Use ctypes bindings for libgpod

- **Status:** accepted
- **Date:** 2026-12-23

## Context
gonk needs to read and write the iTunesDB on classic iPods (3G, 4G, Mini 2G). libgpod 0.8.3 is the mature C library for this and is packaged on current Debian and Ubuntu (`libgpod4t64`). Its official Python bindings (`python-gpod`) were SWIG-generated, supported only Python 2, and are no longer packaged.

## Options considered
1. **ctypes over the system `libgpod.so.4`.** Part of the standard library, with no compile step. Only the structs and functions gonk uses need declaring.
2. **cffi in API mode.** Type-checked against the headers, but it needs `libgpod-dev` and a C compiler at install time, which makes packaging harder.
3. **Port the SWIG bindings to Python 3.** Means fighting old build tooling for a large binding surface we don't need.
4. **A pure-Python iTunesDB writer** (as in HeritagePod and iOpenPod). No native dependency, but it reimplements years of format knowledge and edge cases.

## Decision
Use ctypes. Keep all ctypes code inside `gonk/gpod/`, behind a small Pythonic `Database` API.

## Consequences
- Struct mirrors must match `itdb.h` exactly. A layout test compiles a small C program that prints `offsetof()` and `sizeof()`, then compares them with the ctypes definitions.
- Memory ownership has to be explicit. Strings handed to libgpod are allocated with `g_strdup`, because libgpod frees them with `g_free`.
- Users need `libgpod4t64` installed. That's acceptable for a Linux-first tool.
- If libgpod ever has to be replaced, only `gpod/` changes.
