"""Fail when a file in Nikki.app cannot run on the Macs Info.plist promises.

Usage: python scripts/ci/mac_bundle_check.py dist/Nikki.app arm64"""
from __future__ import annotations

import plistlib
import struct
import sys
from pathlib import Path

CPUS = {0x0100000C: "arm64", 0x01000007: "x86_64"}


def _slices(data: bytes) -> dict[str, int]:
    if data[:4] == b"\xcf\xfa\xed\xfe":
        cpu = struct.unpack_from("<I", data, 4)[0]
        return {CPUS.get(cpu, hex(cpu)): 0}
    if data[:4] == b"\xca\xfe\xba\xbe" and len(data) >= 8 and struct.unpack_from(">I", data, 4)[0] < 10:
        found = {}
        for index in range(struct.unpack_from(">I", data, 4)[0]):
            cpu, _sub, offset = struct.unpack_from(">3I", data, 8 + 20 * index)
            found[CPUS.get(cpu, hex(cpu))] = offset
        return found
    return {}


def _minimum(data: bytes, offset: int) -> tuple[int, int]:
    count = struct.unpack_from("<I", data, offset + 16)[0]
    at = offset + 32
    for _ in range(count):
        command, size = struct.unpack_from("<2I", data, at)
        if command in (0x32, 0x24):
            version = struct.unpack_from("<I", data, at + (12 if command == 0x32 else 8))[0]
            return version >> 16, (version >> 8) & 255
        at += size
    return 0, 0


def check(app: Path, arch: str) -> list[str]:
    plist = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
    promised = str(plist.get("LSMinimumSystemVersion") or "")
    if not promised:
        return ["Info.plist has no LSMinimumSystemVersion"]
    limit = tuple(int(part) for part in (promised + ".0").split(".")[:2])
    errors, seen = [], 0
    for path in sorted(app.rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        with path.open("rb") as handle:
            if handle.read(4) not in (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe"):
                continue
        data = path.read_bytes()
        slices = _slices(data)
        if not slices:
            continue
        seen += 1
        name = path.relative_to(app).as_posix()
        if arch not in slices:
            errors.append(f"{name} is built for {'/'.join(slices)}, not {arch}")
            continue
        needs = _minimum(data, slices[arch])
        if needs > limit:
            errors.append(f"{name} needs macOS {needs[0]}.{needs[1]}, Nikki promises {promised}")
    if not seen:
        errors.append("no programs or libraries found in the app")
    print(f"Checked {seen} programs and libraries against macOS {promised} on {arch}")
    return errors


if __name__ == "__main__":
    problems = check(Path(sys.argv[1]), sys.argv[2])
    for problem in problems:
        print(f"::error::{problem}")
    sys.exit(1 if problems else 0)
