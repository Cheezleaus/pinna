#!/usr/bin/env python3
"""Exercise the MT8519 NANDX feature setup and MTD resume failures on the host.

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
#include <assert.h>
#include <string.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>

typedef uint8_t u8;
typedef uint64_t u64;
#define BIT(n) (1U << (n))
#define GENMASK(h, l) (BIT((h) + 1) - BIT(l))
struct nand_device {
    u64 id;
    int id_len, page_size, spare_size;
    struct { int ecc_req; } *endurance;
    struct { int set_feature; } *cmds;
    struct { int tFEAT; } *array_timing;
};
struct nfi_format { int page_size, spare_size, ecc_req; };
struct nfi {
    int (*resume)(struct nfi *);
    int (*set_format)(struct nfi *, struct nfi_format *);
    void (*reset)(struct nfi *);
    void (*send_cmd)(struct nfi *, int);
    void (*send_addr)(struct nfi *, u8, int, int, int);
    int (*write_bytes)(struct nfi *, u8 *, int);
    int (*wait_ready)(struct nfi *, int, int);
};
struct device_spi {
    struct nand_device dev;
    struct {
        struct { u8 addr, bp_start_bit, bp_end_bit; } protect;
        struct { u8 addr, ecc_en_bit; } config;
    } feature;
};
struct nand_base {
    struct nfi *nfi;
    int (*reset)(struct nand_base *);
    void (*write_enable)(struct nand_base *);
    struct nand_device *dev;
    int (*get_feature)(struct nand_base *, u8, u8 *, int);
    int (*set_feature)(struct nand_base *, u8, u8 *, int);
};
struct nand_chip { struct nand_base *nand; };
struct nand_spi { bool ondie_ecc; struct nand_base *parent; };
static struct nand_spi spi_state;
#define base_to_spi(n) (&spi_state)
#define NAND_WAIT_BUSY 1
#define nand_spi_set_op_mode(n, mode) ((void)0)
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
static int waits, formats, format_error, wait_error;
static u8 address;
static int restore(struct nfi *n) { return 0; }
static int reset(struct nand_base *n) { return 0; }
static void enable(struct nand_base *n) {}
static void reset_nfi(struct nfi *n) {}
static void command(struct nfi *n, int cmd) {}
static void send_addr(struct nfi *n, u8 addr, int a, int b, int c) { address = addr; }
static int write_bytes(struct nfi *n, u8 *val, int count)
{
    if (++writes == fail_write)
        return -ETIMEDOUT;
    reg[address] = *val;
    return 0;
}
static int wait_ready(struct nfi *n, int type, int timeout)
{
    waits++;
    return wait_error;
}
static int set_format(struct nfi *n, struct nfi_format *fmt)
{
    formats++;
    return format_error;
}
"""

MTD = r"""
typedef unsigned int u32;
typedef long long loff_t;
struct device { struct device *parent; void *data; };
struct mtd_info {
    struct device dev;
    void *priv;
    int bitflip_threshold, erasesize;
    struct { int badblocks; } ecc_stats;
};
struct mtd_oob_ops { u8 *datbuf, *oobbuf; size_t len, retlen, ooblen; };
struct erase_info { u64 addr, len, fail_addr; };
struct nandx_nfc { int lock, clk; struct { u32 block_size; } info; };
#define ENANDERASE 1001
#define ENANDWP 1002
#define pr_err(...) ((void)0)
#define pr_info(...) ((void)0)
#define dev_get_drvdata(dev) ((dev)->data)
static int refs, clocks, locks, io, busy, active, clock_error;
static struct nand_chip chip;
static int nandx_resume(void) { return nand_chip_spi_resume(&chip); }
static int nandx_enable_clk(int *clk)
{
    if (clock_error)
        return clock_error;
    assert(!clocks);
    clocks++;
    return 0;
}
static void nandx_disable_clk(int *clk) { assert(clocks == 1); clocks--; }
static int nandx_runtime_resume(struct device *dev);
/* Model the PM reference contracts, including an already active controller. */
static int pm_runtime_get_sync(struct device *dev)
{
    refs++;
    return active ? 1 : nandx_runtime_resume(dev);
}
int pm_runtime_resume_and_get(struct device *dev)
{
    int ret = pm_runtime_get_sync(dev);
    if (ret < 0) {
        refs--;
        return ret;
    }
    return 0;
}
static void mutex_lock(int *lock) { assert(!locks); locks++; }
static void mutex_unlock(int *lock) { assert(locks == 1); locks--; }
#define pm_runtime_mark_last_busy(dev) (busy++)
#define pm_runtime_put_autosuspend(dev) (refs--)
static int nand_operation(struct mtd_info *mtd, loff_t offset, size_t size,
                          size_t *retlen, u8 *data, u8 *oob, bool read)
{
    io++;
    return 0;
}
static int bbt_is_bad(void *info, u64 offset) { io++; return 0; }
static int bbt_mark_bad(void *info, u64 offset) { io++; return 0; }
static int nand_unmarkbad_bbt(void *info, u64 offset) { io++; return 0; }
static int nandx_erase(u64 offset, u32 size) { io++; return 0; }
#define nandx_sync() (io++)
"""

CASES = r"""
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "failed: %s\n", #x); return 1; } } while (0)
#define FAILED(call, error) do { \
    int result = (call); \
    if (result != (error)) { \
        fprintf(stderr, "%s returned %d, expected %d (I/O %d, waits %d, clocks %d)\n", \
                #call, result, error, io, waits, clocks); \
        return 1; \
    } \
    CHECK(!io && !refs && !locks && !clocks && !busy); \
} while (0)
int main(void)
{
    struct device_spi part = {
        .dev = { .id = 0x23baef, .id_len = 3 }, /* W25N04KW */
        .feature = { {0xa0, 2, 6}, {0xb0, 4} }
    };
    struct nfi nfi = { restore, set_format, reset_nfi, command, send_addr, write_bytes, wait_ready };
    struct nand_base parent = { .set_feature = nand_base_set_feature };
    struct nand_base nand = { &nfi, reset, enable, &part.dev, get, nand_spi_set_feature };
    struct nandx_nfc nfc = { .info.block_size = 4096 };
    struct mtd_info mtd = { .priv = &nfc };
    struct device device = { .data = &mtd };
    struct erase_info erase = { .len = 4096 };
    u8 buf[8] = {0};
    struct mtd_oob_ops ops = { .oobbuf = buf, .ooblen = sizeof(buf) };
    size_t len = 0;
    int attempts;

    part.dev.endurance = &(typeof(*part.dev.endurance)){0};
    part.dev.cmds = &(typeof(*part.dev.cmds)){0};
    part.dev.array_timing = &(typeof(*part.dev.array_timing)){0};
    spi_state.parent = &parent;
    chip.nand = &nand;
    mtd.dev.parent = &device;

    /* A failed feature transfer must reach MTD without waiting or formatting. */
    reg[0xa0] = 0x7c;
    fail_write = 1;
    FAILED(nand_write(&mtd, 0, sizeof(buf), &len, buf), -ETIMEDOUT);
    CHECK(writes == 1 && !waits && !formats && reg[0xa0] == 0x7c);
    wait_error = -EBUSY;
    FAILED(nand_write(&mtd, 0, sizeof(buf), &len, buf), -EBUSY);
    CHECK(waits == 1 && !formats);
    wait_error = 0;

    /* A late resume failure must also gate every entry point. */
    format_error = -EIO;
    FAILED(nand_read(&mtd, 0, sizeof(buf), &len, buf), -EIO);
    FAILED(nand_write(&mtd, 0, sizeof(buf), &len, buf), -EIO);
    FAILED(nand_read_oob(&mtd, 0, &ops), -EIO);
    FAILED(nand_write_oob(&mtd, 0, &ops), -EIO);
    ops.datbuf = buf;
    FAILED(nand_read_oob(&mtd, 0, &ops), -EIO);
    FAILED(nand_write_oob(&mtd, 0, &ops), -EIO);
    FAILED(nand_erase(&mtd, &erase), -EIO);
    FAILED(nand_is_bad(&mtd, 0), -EIO);
    FAILED(nand_mark_bad(&mtd, 0), -EIO);
    FAILED(nand_block_unmarkbad(&mtd, 0), -EIO);
    nand_sync(&mtd);
    CHECK(!io && !refs && !locks && !clocks && !busy);
    attempts = formats;
    format_error = 0;
    clock_error = -EAGAIN;
    FAILED(nand_write(&mtd, 0, sizeof(buf), &len, buf), -EAGAIN);
    CHECK(formats == attempts);
    clock_error = 0;
    CHECK(!nand_write(&mtd, 0, sizeof(buf), &len, buf));
    CHECK(io == 1 && formats == attempts + 1 && clocks == 1 && !refs && !locks && busy == 1);
    active = 1;
    CHECK(!nand_read(&mtd, 0, sizeof(buf), &len, buf));
    CHECK(io == 2 && formats == attempts + 1 && clocks == 1 && !refs && !locks && busy == 2);
    nandx_disable_clk(&nfc.clk);

    /* A0 protection comes off, B0 retains unrelated bits including BUF. */
    reg[0xa0] = 0xff;
    reg[0xb0] = 0xff;
    CHECK(nand_chip_spi_resume(&chip) == 0);
    CHECK(reg[0xa0] == 0x83 && reg[0xb0] == 0xef);
    reg[0xb0] = 0;
    CHECK(nand_chip_spi_resume(&chip) == 0 && reg[0xb0] == 0);

    part.dev.id = 0x23b2ef;
    part.dev.id_len = 2;
    CHECK(nand_chip_spi_resume(&chip) == 0 && reg[0xb0] == 0);
    part.dev.id_len = 3;
    CHECK(probe(&nand) == 0 && reg[0xb0] == 0x08);
    reg[0xb0] = 0x91;
    CHECK(nand_chip_spi_resume(&chip) == 0 && reg[0xb0] == 0x89);
    writes = 0;
    CHECK(nand_chip_spi_resume(&chip) == 0 && writes == 0);

    /* Lose BUF after the individual bit checks, before final readback. */
    lose_buf = reads + 5;
    CHECK(nand_chip_spi_resume(&chip) == -EFAULT);
    fail_read = reads + 1;
    CHECK(nand_chip_spi_resume(&chip) == -EIO && writes == 0);
    reg[0xb0] = 0;
    fail_write = writes + 1;
    CHECK(nand_chip_spi_resume(&chip) == -ETIMEDOUT);
    fail_read = reads + 2;
    CHECK(nand_spi_set_config(&nand, 0xb0, BIT(3), true) == -EIO);
    return 0;
}
"""


def probe_setup(source):
    # Stop before strength selection. Resume runs in full below.
    section = source.split("struct nand_base *nand_init(", 1)[1]
    section = section.split("mask = GENMASK(dev->feature.strength", 1)[0]
    body = section[section.index("mask = GENMASK(dev->feature.protect"):]
    return f"""
static int probe(struct nand_base *nand)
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
    probe = probe_setup(source)
    base = (core / "nand_base.c").read_text()
    driver = (core.parent / "driver/kernel/driver.c").read_text()

    def function(text, signature):
        pos = text.index(signature)
        return text[pos:text.index("\n}", pos) + 2] + "\n"

    transfer = function(base, "static int nand_base_set_feature(")
    transfer += function(source, "static int nand_spi_set_feature(")
    resume = function(source, "int nand_chip_spi_resume(")
    pm = function(driver, "static int nandx_runtime_resume(")
    start = driver.rindex("static ", 0, driver.index("nandx_get_device("))
    pm += driver[start:driver.index("#ifndef CONFIG_MTK_NAND_FPGA", start)]
    start = driver.index("static int nand_read(")
    callbacks = driver[start:driver.index("static struct mtd_info *mtd_info_create", start)]
    program = STUBS + pack + helpers + probe + transfer + resume + MTD + pm + callbacks + CASES
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / "nand"
        subprocess.run([os.environ.get("CC", "cc"), "-std=gnu11", "-Wall", "-Werror", "-x", "c", "-", "-o", exe],
                       input=program, text=True, check=True)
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
    print("ok: NANDX protection, Winbond buffer mode, geometry and MTD resume failure handling")


if __name__ == "__main__":
    main()
