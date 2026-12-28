#!/usr/bin/env python3
"""Check the TAS2764's node in the built Echo Dot (5th gen) device trees (patch 0241).

U-Boot writes the fitted amplifier's phandle into /sound and the amp_temp
thermal zone, so both amplifiers need one: without it the card never bound
the TAS2764 (C2N6L4, issue 14). The driver needs the SN012776's name first,
or the amplifier plays 30 dB too quiet. pinna-board reads which of the two
U-Boot enabled, so its paths must exist here.

On your computer, after building the MT8519 kernel (just kernel-mt8519):
    python3 tests/kernel/test-mt8519-tas2764.py [path/to/device.dtb]...
Does not access hardware.
"""
from pathlib import Path
import re
import struct
import sys

ROOT = Path(__file__).resolve().parents[2]
BUILT = ROOT / "build/kernel-mt8519/arch/arm/boot/dts/mediatek"


def nodes(blob):
    """The properties of every node of a flattened device tree, by path."""
    magic, _, at, strings = struct.unpack_from(">4I", blob)
    if magic != 0xD00DFEED:
        raise SystemExit("not a device tree blob")
    tree, path = {}, []
    while True:
        token, = struct.unpack_from(">I", blob, at)
        at += 4
        if token == 1:  # begin node
            end = blob.index(b"\0", at)
            path.append(blob[at:end].decode())
            tree["/".join(path)] = {}
            at = (end + 4) & ~3
        elif token == 2:  # end node
            path.pop()
        elif token == 3:  # property
            size, name = struct.unpack_from(">2I", blob, at)
            at += 8
            name = blob[strings + name:blob.index(b"\0", strings + name)].decode()
            tree["/".join(path)][name] = blob[at:at + size]
            at = (at + size + 3) & ~3
        elif token == 9:  # end
            return tree


def check(dtb, max98396, tas2764):
    def need(ok, why):
        if not ok:
            raise SystemExit(f"{dtb.name}: {why}")

    tree = nodes(dtb.read_bytes())
    for amp in (max98396, tas2764):
        node = tree.get("/" + amp)
        need(node is not None, f"pinna-board reads {amp}, which isn't there")
        need(node["status"] == b"disabled\0", f"{amp} is enabled before U-Boot looks for it")
        handle = node.get("phandle", bytes(4))
        need(handle not in (bytes(4), b"\xff" * 4), f"{amp} has no phandle for U-Boot to write")
        need(sum(n.get("phandle") == handle for n in tree.values()) == 1,
             f"{amp} shares its phandle")
    need(tree["/" + tas2764]["compatible"] == b"ti,sn012776\0ti,tas2764\0",
         "the TAS2764 would leave its brown-out prevention on a rail the board lacks")
    # The fault interrupt has one owner, the sound card (patch 0238).
    need("woofer_irq-gpios" in tree["/sound"] and "interrupts" not in tree["/" + tas2764],
         "the amplifier's interrupt isn't the sound card's alone")


def main():
    detect = (ROOT / "crates/pinna-board/src/detect.rs").read_text()
    paths = [re.search(rf'const {name}: &str = "([^"]+)"', detect).group(1)
             for name in ("MT8519_MAX98396", "MT8519_TAS2764")]
    dtbs = [Path(a) for a in sys.argv[1:]] or [
        BUILT / "cannoli-dvt-plastic.dtb", BUILT / "cannoli-hvt.dtb"]
    for dtb in dtbs:
        check(dtb, *paths)
    print(f"ok: the TAS2764 can be bound and detected in {len(dtbs)} device trees")


if __name__ == "__main__":
    main()
