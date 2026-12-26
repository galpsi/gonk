"""Compare the ctypes struct mirrors with the layout a C compiler gives itdb.h."""

import ctypes
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from gonk.gpod import structs

MIRRORED: list[type[ctypes.Structure]] = [
    structs.GList,
    structs.GError,
    structs.Itdb_IpodInfo,
    structs.Itdb_Chapter,
    structs.Itdb_Chapterdata,
    structs.Itdb_SPLRule,
    structs.Itdb_SPLPref,
    structs.Itdb_SPLRules,
    structs.Itdb_iTunesDB,
    structs.Itdb_Playlist,
    structs.Itdb_Track,
]


def python_layout(struct: type[ctypes.Structure]) -> list[str]:
    """List the size of a mirror, then the offset and size of each of its fields."""
    name = struct.__name__
    lines = [f"{name} {ctypes.sizeof(struct)}"]
    for field in struct._fields_:
        descriptor = getattr(struct, field[0])
        lines.append(f"{name}.{field[0]} {descriptor.offset} {descriptor.size}")
    return lines


def c_source() -> str:
    """Write a C program that prints the same lines as `python_layout` for every mirror."""
    prints = []
    for struct in MIRRORED:
        name = struct.__name__
        prints.append(f'printf("{name} %zu\\n", sizeof({name}));')
        for field in struct._fields_:
            member = f"{name}, {field[0]}"
            size = f"sizeof((({name} *)0)->{field[0]})"
            prints.append(f'printf("{name}.{field[0]} %zu %zu\\n", offsetof({member}), {size});')
    body = "\n    ".join(prints)
    return (
        "#include <stddef.h>\n#include <stdio.h>\n#include <gpod/itdb.h>\n"
        f"int main(void) {{\n    {body}\n    return 0;\n}}\n"
    )


def header_flags() -> list[str]:
    """Return the compiler flags for itdb.h, or skip if this machine can't compile against it."""
    if shutil.which("cc") and shutil.which("pkg-config"):
        command = ["pkg-config", "--cflags", "libgpod-1.0"]
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode == 0:
            return result.stdout.split()
    message = "needs a C compiler, pkg-config and libgpod-dev"
    if os.environ.get("CI"):
        # A skip in CI would hide a broken layout behind a green build.
        pytest.fail(message)
    pytest.skip(message)


def test_mirrors_match_header(tmp_path: Path) -> None:
    """Every mirror has the size, field offsets and field sizes the C compiler gives it."""
    flags = header_flags()
    source = tmp_path / "layout.c"
    program = tmp_path / "layout"
    source.write_text(c_source())
    subprocess.run(["cc", *flags, str(source), "-o", str(program)], check=True)
    output = subprocess.run([str(program)], check=True, capture_output=True, text=True).stdout

    expected = [line for struct in MIRRORED for line in python_layout(struct)]
    assert output.splitlines() == expected
