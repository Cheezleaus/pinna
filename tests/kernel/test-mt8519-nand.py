#!/usr/bin/env python3
"""Exercise the MT8519 NANDX feature setup against fake SPI registers.

After applying the kernel patches, run on your computer with cc installed:
    python3 tests/kernel/test-mt8519-nand.py [path/to/linux]
"""
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile


STUBS = r"""
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>

typedef uint8_t u8;
typedef uint64_t u64;
#define BIT(n) (1U << (n))
#define GENMASK(h, l) (BIT((h) + 1) - BIT(l))
struct nand_device { u64 id; int id_len; };
struct device_spi {
    struct nand_device dev;
    struct {
        struct { u8 addr, bp_start_bit, bp_end_bit; } protect;
        struct { u8 addr, ecc_en_bit; } config;
    } feature;
};
struct nand_base {
    struct nand_device *dev;
    int (*get_feature)(struct nand_base *, u8, u8 *, int);
    int (*set_feature)(struct nand_base *, u8, u8 *, int);
};
struct nand_spi { bool ondie_ecc; };
#define device_to_spi(d) ((struct device_spi *)(d))

static u8 reg[256];
static int reads, writes, fail_read, fail_write, lose_buf;
static int get(struct nand_base *n, u8 addr, u8 *val, int count)
{
    if (++reads == fail_read)
        return -EIO;
    if (reads == lose_buf)
        reg[0xb0] &= ~BIT(3);
    *val = reg[addr];
    return 0;
}
static int set(struct nand_base *n, u8 addr, u8 *val, int count)
{
    if (++writes == fail_write)
        return -EIO;
    reg[addr] = *val;
    return 0;
}
"""

CASES = r"""
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "failed: %s\n", #x); return 1; } } while (0)
int main(void)
{
    struct device_spi part = {
        .dev = {0x23baef, 3}, /* W25N04KW */
        .feature = { {0xa0, 2, 6}, {0xb0, 4} }
    };
    struct nand_base nand = { &part.dev, get, set };

    /* A0 protection comes off, B0 retains unrelated bits including BUF. */
    reg[0xa0] = 0xff;
    reg[0xb0] = 0xff;
    CHECK(resume(&nand) == 0);
    CHECK(reg[0xa0] == 0x83 && reg[0xb0] == 0xef);
    reg[0xb0] = 0;
    CHECK(resume(&nand) == 0 && reg[0xb0] == 0);

    part.dev.id = 0x23b2ef;
    part.dev.id_len = 2;
    CHECK(resume(&nand) == 0 && reg[0xb0] == 0);
    part.dev.id_len = 3;
    CHECK(probe(&nand) == 0 && reg[0xb0] == 0x08);
    reg[0xb0] = 0x91;
    CHECK(resume(&nand) == 0 && reg[0xb0] == 0x89);
    writes = 0;
    CHECK(resume(&nand) == 0 && writes == 0);

    /* Lose BUF after the individual bit checks, before final readback. */
    lose_buf = reads + 5;
    CHECK(resume(&nand) == -EFAULT);
    fail_read = reads + 1;
    CHECK(resume(&nand) == -EIO && writes == 0);
    reg[0xb0] = 0;
    fail_write = writes + 1;
    CHECK(resume(&nand) == -EIO);
    fail_read = reads + 2;
    CHECK(nand_spi_set_config(&nand, 0xb0, BIT(3), true) == -EIO);
    return 0;
}
"""


def setup(source, name, start, end):
    # Run the driver's register sequence between reset/detection and format/strength.
    section = source.split(start, 1)[1].split(end, 1)[0]
    body = section[section.index("mask = GENMASK(dev->feature.protect"):]
    return f"""
static int {name}(struct nand_base *nand)
{{
    struct device_spi *dev = device_to_spi(nand->dev);
    struct nand_spi state = {{0}}, *spi = &state;
    u8 mask;
    int ret = 0;
    {body.replace("goto err;", "return ret;")}
    return 0;
}}
"""


def main():
    linux = Path(sys.argv[1] if len(sys.argv) > 1 else "build/linux")
    core = linux / "drivers/mtd/nandx/core"
    source = (core / "nand/nand_spi.c").read_text()
    header = (core / "nand_device.h").read_text()
    pack = header[header.index("#define NAND_PACK_ID"):header.index("#define NAND_UNPACK_ID")]
    start = source.index("static int nand_spi_set_config")
    helpers = source[start:source.index("static int nand_spi_get_strength")]
    probe = setup(source, "probe", "struct nand_base *nand_init(", "mask = GENMASK(dev->feature.strength")
    resume = setup(source, "resume", "int nand_chip_spi_resume(", "format.page_size")
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / "nand"
        subprocess.run([os.environ.get("CC", "cc"), "-x", "c", "-", "-o", exe],
                       input=STUBS + pack + helpers + probe + resume + CASES, text=True, check=True)
        subprocess.run([exe], check=True)

    table = (core / "nand/device_spi.c").read_text()
    entry = re.search(
        r'NAND_DEVICE\("W25N04LWZEIG",\s*NAND_PACK_ID\((.*?)\),\s*(.*?),\s*&spi_cmds',
        table, re.S,
    )
    if not entry or [int(x, 0) for x in entry[1].split(",")] != [0xef, 0xb2, 0x23, 0, 0, 0, 0, 0]:
        raise SystemExit("Wrong or missing W25N04LWZEIG ID")
    geometry = [field.strip() for field in entry[2].split(",")]
    if geometry != "3 0 3 3 1 1 1 2048 KB(256) KB(4) 256 1".split():
        raise SystemExit("Wrong W25N04LWZEIG geometry")
    print("ok: NANDX protection, Winbond buffer mode, feature errors and geometry")


if __name__ == "__main__":
    main()
