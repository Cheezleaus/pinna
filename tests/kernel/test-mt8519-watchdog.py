#!/usr/bin/env python3
"""Check the MT8519's watchdog: its driver match (patch 0222) and its single
stage (patch 0240).

mtk_wdt halves the hardware's timeout when the watchdog node has an interrupt,
and the watchdog core never calls .start for a watchdog the bootloader left
running, so a C2N6L4 ran U-Boot's mode (0x55) with a 10 s length for a 20 s
timeout. This compiles the driver against stubs, probes it on a register file
as U-Boot leaves it, and does what the core does when systemd opens it.

On your computer, after applying the kernel patches:
    python3 tests/kernel/test-mt8519-watchdog.py [path/to/linux]
Requires cc. Does not access hardware.
"""
from pathlib import Path
import os
import re
import subprocess
import sys
import tempfile


def block(text, anchor):
    start = text.index(anchor)
    brace = text.index("{", start)
    depth = 1
    end = brace + 1
    while depth:
        depth += (text[end] == "{") - (text[end] == "}")
        end += 1
    return text[start:end]


HARNESS = r'''
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

#define CHECK(cond, ...) do { if (!(cond)) { \
    fprintf(stderr, __VA_ARGS__); fputc('\n', stderr); exit(1); } } while (0)

typedef uint32_t u32;
typedef int irqreturn_t;
typedef int spinlock_t;
#define __iomem
#define BIT(n) (1u << (n))
#define GFP_KERNEL 0
#define IRQ_HANDLED 1
#define EPROBE_DEFER 517
#define WATCHDOG_NOWAYOUT 0
#define THIS_MODULE NULL
#define IS_ERR(p) ((unsigned long)(p) >= (unsigned long)-4095)
#define PTR_ERR(p) ((long)(p))
#define unlikely(x) (x)
#define container_of(p, type, member) ((type *)((char *)(p) - offsetof(type, member)))

enum { WDOG_ACTIVE, WDOG_NO_WAY_OUT, WDOG_STOP_ON_REBOOT, WDOG_HW_RUNNING };
#define WDIOF_SETTIMEOUT 0x80
#define WDIOF_MAGICCLOSE 0x100
#define WDIOF_PRETIMEOUT 0x200
#define WDIOF_KEEPALIVEPING 0x8000

struct device_node { int unused; };
struct device { struct device_node *of_node; void *drvdata; };
struct platform_device { struct device dev; };
struct reset_controller_dev;
struct reset_control_ops {
    int (*assert)(struct reset_controller_dev *, unsigned long);
    int (*deassert)(struct reset_controller_dev *, unsigned long);
    int (*reset)(struct reset_controller_dev *, unsigned long);
};
struct reset_controller_dev {
    void *owner;
    unsigned int nr_resets;
    const struct reset_control_ops *ops;
    struct device_node *of_node;
};
struct watchdog_device;
struct watchdog_info { const char *identity; unsigned int options; };
struct watchdog_ops {
    void *owner;
    int (*start)(struct watchdog_device *);
    int (*stop)(struct watchdog_device *);
    int (*ping)(struct watchdog_device *);
    int (*set_timeout)(struct watchdog_device *, unsigned int);
    int (*set_pretimeout)(struct watchdog_device *, unsigned int);
    int (*restart)(struct watchdog_device *, unsigned long, void *);
};
struct watchdog_device {
    const struct watchdog_info *info;
    const struct watchdog_ops *ops;
    unsigned int timeout, pretimeout, min_timeout, max_hw_heartbeat_ms;
    struct device *parent;
    unsigned long status;
    void *drvdata;
};

/* The registers. MODE takes a write only with its key, and doesn't keep it. */
static u32 regs[0x100 / 4];
static unsigned int reloads;

static u32 readl(void *addr) { return *(u32 *)addr; }
static void writel(u32 value, void *addr)
{
    size_t offset = (char *)addr - (char *)regs;

    if (offset == 0x00) {
        CHECK(value >> 24 == 0x22, "WDT_MODE was written without its key");
        value &= 0xffffff;
    } else if (offset == 0x04) {
        CHECK((value & 0x1f) == 0x08, "WDT_LENGTH was written without its key");
        value &= ~0x1fu;
    } else if (offset == 0x08) {
        CHECK(value == 0x1971, "the watchdog was reloaded without its key");
        reloads++;
    }
    regs[offset / 4] = value;
}
#define ioread32 readl
#define iowrite32 writel
#define mdelay(ms) ((void)0)

#define spin_lock_init(l) ((void)(l))
#define spin_lock_irqsave(l, f) ((void)(l), (f) = 0)
#define spin_unlock_irqrestore(l, f) ((void)(l), (void)(f))
#define set_bit(n, p) (*(p) |= 1ul << (n))
#define dev_err(dev, ...) ((void)(dev))
#define dev_info(dev, ...) ((void)(dev))

static const void *match;
static struct watchdog_device *registered;
static bool irq_requested;

static void *devm_kzalloc(struct device *dev, size_t size, int flags)
{
    (void)dev; (void)flags;
    return calloc(1, size);
}
static void platform_set_drvdata(struct platform_device *pdev, void *data) { pdev->dev.drvdata = data; }
static void *platform_get_drvdata(struct platform_device *pdev) { return pdev->dev.drvdata; }
static void *devm_platform_ioremap_resource(struct platform_device *pdev, int i)
{
    (void)pdev; (void)i;
    return regs;
}
static int platform_get_irq_optional(struct platform_device *pdev, int i)
{
    (void)pdev; (void)i;
    return NODE_HAS_IRQ ? 65 : -ENXIO;
}
static int devm_request_irq(struct device *dev, int irq, irqreturn_t (*fn)(int, void *),
                            unsigned long flags, const char *name, void *arg)
{
    (void)dev; (void)irq; (void)fn; (void)flags; (void)name; (void)arg;
    irq_requested = true;
    return 0;
}
static const void *of_device_get_match_data(struct device *dev) { (void)dev; return match; }
static bool of_property_read_bool(struct device_node *np, const char *name)
{
    (void)np; (void)name;
    return false;
}
static int devm_reset_controller_register(struct device *dev, struct reset_controller_dev *rcdev)
{
    (void)dev; (void)rcdev;
    return 0;
}
static void watchdog_set_drvdata(struct watchdog_device *wdd, void *data) { wdd->drvdata = data; }
static void *watchdog_get_drvdata(struct watchdog_device *wdd) { return wdd->drvdata; }
static void watchdog_init_timeout(struct watchdog_device *wdd, unsigned int t, struct device *dev)
{
    (void)wdd; (void)t; (void)dev;
}
static void watchdog_set_nowayout(struct watchdog_device *wdd, bool on) { (void)wdd; (void)on; }
static void watchdog_set_restart_priority(struct watchdog_device *wdd, int p) { (void)wdd; (void)p; }
static void watchdog_stop_on_reboot(struct watchdog_device *wdd) { (void)wdd; }
static void watchdog_notify_pretimeout(struct watchdog_device *wdd) { (void)wdd; }
static int devm_watchdog_register_device(struct device *dev, struct watchdog_device *wdd)
{
    (void)dev;
    registered = wdd;
    return 0;
}
'''

MAIN = r'''
/* watchdog_start() and watchdog_set_timeout() in watchdog_dev.c. */
static void systemd_opens(unsigned int seconds)
{
    if (registered->status & (1ul << WDOG_HW_RUNNING))
        registered->ops->ping(registered);
    else
        registered->ops->start(registered);
    registered->ops->set_timeout(registered, seconds);
}

static void run(const char *name, u32 mode)
{
    static struct platform_device pdev;
    unsigned int length;

    regs[0] = mode;
    regs[1] = 0;
    reloads = 0;
    irq_requested = false;
    registered = NULL;
    match = &mt8519_data;
    CHECK(mtk_wdt_probe(&pdev) == 0 && registered, "%s: the probe failed", name);
    systemd_opens(20);

    length = regs[1] >> 11; /* 32 kHz / 512, from bit 5 */
    CHECK(length == 20, "%s: a 20 s timeout resets after %u s (WDT_LENGTH %#x)", name, length, regs[1]);
    CHECK(!(regs[0] & (1u << 6)), "%s: the watchdog runs in two stages (WDT_MODE %#x)", name, regs[0]);
    CHECK(!(regs[0] & (1u << 3)), "%s: the watchdog interrupts instead of resetting (WDT_MODE %#x)", name, regs[0]);
    CHECK((regs[0] & 0x15) == 0x15, "%s: the watchdog doesn't run (WDT_MODE %#x)", name, regs[0]);
    CHECK(registered->pretimeout == 0 && !(registered->info->options & WDIOF_PRETIMEOUT),
          "%s: the driver offers a pretimeout", name);
    CHECK(!irq_requested, "%s: the driver took the interrupt", name);
    CHECK(reloads > 0, "%s: the watchdog wasn't reloaded", name);
}

int main(void)
{
    run("left running by U-Boot", 0x55);
    run("stopped by the bootloader", 0x54);
    return 0;
}
'''


def single_stage(source, node):
    # Up to the match table: past it are only the driver's registration macros.
    body = source[source.index("#define WDT_MAX_TIMEOUT"):source.index("static int mtk_wdt_suspend(")]
    # The MT8163's early init reads the device tree; it isn't this chip's.
    early = body.index("static int __init mtk8163_wdt_early_init(void)")
    late = "core_initcall(mtk8163_wdt_early_init);\n"
    body = body[:early] + body[body.index(late) + len(late):]
    # The other chips' reset counts come from the dt-bindings headers.
    counts = {n for n in re.findall(r"\b(MT\d+_TOPRGU_\w*RST_NUM)\b", body)
              if not re.search(r"#define\s+" + n + r"\b", body)}
    has_irq = int(bool(re.search(r"^\s*interrupts(-extended)?\s*=", node, re.M)))
    program = "\n".join([
        f"#define NODE_HAS_IRQ {has_irq}",
        HARNESS,
        *(f"#define {n} 1" for n in sorted(counts)),
        body,
        MAIN,
    ])
    with tempfile.TemporaryDirectory() as directory:
        code = Path(directory) / "watchdog.c"
        binary = Path(directory) / "watchdog"
        code.write_text(program)
        subprocess.run([os.environ.get("CC", "cc"), "-std=gnu11", "-Wall", "-Werror",
                        "-Wno-unused-function", "-Wno-unused-variable",
                        "-Wno-unused-const-variable", str(code), "-o", str(binary)], check=True)
        result = subprocess.run([str(binary)], stderr=subprocess.PIPE, text=True)
    if result.returncode:
        raise SystemExit(result.stderr.strip() or f"the harness exited with {result.returncode}")


def main():
    linux = Path(sys.argv[1] if len(sys.argv) > 1 else "build/linux").resolve()
    source = (linux / "drivers/watchdog/mtk_wdt.c").read_text()
    soc = (linux / "arch/arm/boot/dts/mediatek/mt8519.dtsi").read_text()
    node = block(soc, "toprgu: toprgu@10007000")
    compatibles = re.findall(r'"([^"]+)"', re.search(r"compatible\s*=([^;]+);", node).group(1))
    table = block(source, "static const struct of_device_id mtk_wdt_dt_ids[]")
    matched = [
        (c, m.group(1))
        for c in compatibles
        if (m := re.search(r'\.compatible\s*=\s*"' + re.escape(c) + r'"\s*(?:,\s*\.data\s*=\s*&(\w+))?', table))
    ]
    if not matched:
        raise SystemExit(f"No mtk_wdt match for the MT8519's toprgu ({', '.join(compatibles)})")
    compatible, data = matched[0]
    if compatible != "mediatek,mt8519-rgu" or data != "mt8519_data":
        raise SystemExit(f"The toprgu matched {compatible} with {data}, not mediatek,mt8519-rgu with mt8519_data")
    count = re.search(r"#define\s+MT8519_TOPRGU_SW_RST_NUM\s+(\d+)", source)
    if not count or int(count.group(1)) != 18:
        raise SystemExit("MT8519_TOPRGU_SW_RST_NUM must be Amazon's 18 software resets")
    if "MT8519_TOPRGU_SW_RST_NUM" not in block(source, "static const struct mtk_wdt_data mt8519_data"):
        raise SystemExit("mt8519_data must carry the MT8519's reset count")
    single_stage(source, node)
    print("ok: mtk_wdt binds the MT8519's toprgu with its 18 software resets, in one stage of the full timeout")


if __name__ == "__main__":
    main()
