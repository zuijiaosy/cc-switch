#!/usr/bin/env python3
"""Check the actual release payloads on Linux without launching any installer."""

import struct
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path


MAC_NOTICE = "CC Switch.app/Contents/Resources/LICENSE.txt"
LINUX_NOTICE = "usr/lib/cc-switch/LICENSE.txt"


def msi_notice(archive: Path) -> bytes:
    # WiX stores files under their File table IDs inside the embedded cabinet.
    with tempfile.TemporaryDirectory() as directory:
        msi = Path(directory) / "installer.msi"
        with zipfile.ZipFile(archive) as stream:
            (member,) = stream.namelist()
            msi.write_bytes(stream.read(member))
        table = subprocess.check_output(["msiinfo", "export", msi, "File"], text=True)
        rows = [line.split("\t") for line in table.splitlines()[3:]]
        ids = [row[0] for row in rows if row[2].split("|")[-1] == "LICENSE.txt"]
        if len(ids) != 1:
            raise ValueError(f"{archive.name}: expected one installed LICENSE.txt")
        return subprocess.check_output(["7zz", "x", "-so", msi, ids[0]])


def appimage_offset(path: Path) -> int:
    # Both supported architectures use a little-endian ELF64 type-2 runtime.
    # Read its section table boundary instead of executing --appimage-offset.
    with path.open("rb") as stream:
        header = stream.read(64)
        if len(header) != 64 or header[:6] != b"\x7fELF\x02\x01" or header[8:11] != b"AI\x02":
            raise ValueError(f"{path.name}: unsupported AppImage runtime")
        (table,) = struct.unpack_from("<Q", header, 40)
        size, count = struct.unpack_from("<HH", header, 58)
        offset = table + size * count
        stream.seek(offset)
        if stream.read(4) != b"hsqs":
            raise ValueError(f"{path.name}: missing SquashFS at runtime boundary")
        return offset


def packaged_notice(path: Path) -> bytes:
    if path.name.endswith(".msi.zip"):
        return msi_notice(path)
    if path.suffix == ".zip":
        with zipfile.ZipFile(path) as stream:
            member = "LICENSE.txt" if path.name.endswith("-Portable.zip") else MAC_NOTICE
            if stream.namelist().count(member) != 1:
                raise ValueError(f"{path.name}: expected one {member}")
            return stream.read(member)
    if path.name.endswith(".tar.gz"):
        with tarfile.open(path, "r:gz") as stream:
            for item in stream:
                if item.isfile() and item.name.removeprefix("./") == MAC_NOTICE:
                    return stream.extractfile(item).read()
        raise ValueError(f"{path.name}: missing {MAC_NOTICE}")
    if path.suffix == ".dmg":
        return subprocess.check_output(["7zz", "x", "-so", path, f"*/{MAC_NOTICE}"])
    if path.suffix == ".AppImage":
        return subprocess.check_output([
            "unsquashfs", "-cat", "-o", str(appimage_offset(path)), path, LINUX_NOTICE,
        ])
    if path.suffix == ".deb":
        data = subprocess.check_output(["bsdtar", "-xOf", path, "data.tar.*"])
        return subprocess.check_output(["bsdtar", "-xOf", "-", LINUX_NOTICE], input=data)
    if path.suffix == ".rpm":
        return subprocess.check_output(["bsdtar", "-xOf", path, LINUX_NOTICE])
    raise ValueError(f"No license check for {path.name}")


def verify_packages(directory: Path, names: set[str], expected: bytes) -> None:
    packages = {p.name for p in directory.glob("CC-Switch-*") if p.suffix != ".sig"}
    if not names or not expected:
        raise ValueError("Missing clean packages or upstream license")
    if packages != names:
        raise ValueError(f"Unexpected or missing clean packages: {sorted(packages ^ names)}")
    for name in sorted(names):
        if packaged_notice(directory / name) != expected:
            raise ValueError(f"{name}: missing or modified upstream MIT notice")
        print(f"Verified LICENSE.txt in {name}")


if __name__ == "__main__":
    from release import STATE, read_state
    from _protocol import expected_assets

    clean = Path(__file__).resolve().parents[1]
    data = read_state()
    names = expected_assets(data["version"], data["revision"])
    packages = {
        name for name in names
        if name.startswith("CC-Switch-") and not name.endswith((".sig", "-Clean-Source.tar.gz"))
    }
    if not data["signed_updates"]:
        packages.discard(f"CC-Switch-v{data['version']}-macOS.tar.gz")
    with tarfile.open(STATE / "source.tar.gz", "r:gz") as source:
        notice = source.extractfile("./LICENSE").read()
    if notice != (clean / "site/LICENSE.txt").read_bytes():
        raise ValueError("Source archive license differs from reviewed upstream MIT notice")
    verify_packages(Path(sys.argv[1]), packages, notice)
