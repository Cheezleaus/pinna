#!/usr/bin/env python3
"""Check that Amazon's LP5036 driver runs the Echo Dot (5th gen)'s ring node (patch 0239).

Mainline's driver matches the node too but can't read Amazon's binding: on a
C2N6L4 it failed with "led register err: -22". This compiles the whole driver
and the RGB LED class (patch 0208) against stubs, probes the driver on the
LP5036 node of the device tree (patch 0204), and writes each LED's `color` as
Pinna does. Every LED must have the node's label, and its colour must reach
the registers of the node's module in the node's RGB order. It also checks
that mt8519.config builds this driver and not mainline's.

On your computer, after applying the kernel patches:
    python3 tests/kernel/test-mt8519-ring.py [path/to/linux]
Requires cc. Does not access hardware.

What the stubs leave out, because only a unit can show it:
- U-Boot enabling the node. The test probes it as if its status were "okay".
- The chip and the I2C bus: the registers are an array, laid out as the
  LP5036's, and a software reset only restores the defaults.
- Where each output's LED sits on the ring, and how bright it looks.
- The LED core. A stub keeps the names, attributes and triggers it is given.
  Pinna's kernel has no "boot-anim" trigger, so the name is all there is.
- The clock display's LP5036 nodes, which use the frame LED class.
"""
from pathlib import Path
import os
import re
import subprocess
import sys
import tempfile

DRIVER = "drivers/leds/leds-lp50xx-amzn.c"
RGB_CLASS = "drivers/leds/led-class-rgb.c"
# The class headers are Amazon's own, so they are used as they are.
REAL_HEADERS = ("linux/led-class-rgb.h", "linux/led-class-frame.h")

STUBS = r'''
#pragma once
#include <errno.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>

#define CHECK(cond, ...) do { if (!(cond)) { fprintf(stderr, __VA_ARGS__); fputc('\n', stderr); exit(1); } } while (0)

typedef uint8_t u8;
typedef uint32_t u32;
typedef uint64_t u64;

#define BIT(n) (1UL << (n))
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define container_of(p, type, member) ((type *)((char *)(p) - offsetof(type, member)))
#define min_t(type, a, b) ((type)(a) < (type)(b) ? (type)(a) : (type)(b))
#define IS_ERR(p) ((unsigned long)(p) >= (unsigned long)-4095)
#define PTR_ERR(p) ((long)(p))
#define GFP_KERNEL 0
#define S_IRUGO 0444
#define div_u64(a, b) ((u64)(a) / (b))
#define usleep_range(a, b) ((void)0)
#define EXPORT_SYMBOL_GPL(s)
#define MODULE_AUTHOR(s)
#define MODULE_DESCRIPTION(s)
#define MODULE_LICENSE(s)
#define MODULE_PARM_DESC(name, s)
#define MODULE_DEVICE_TABLE(type, table)
#define module_param_array(name, type, count, mode) static int *name##_count = (count)

/* The device tree, as the generated tables give it. */
enum kind { FLAG, STRING, U8S, CELLS, PHANDLE };
struct property { const char *name; enum kind kind; const char *string; const u32 *values; int count; };
struct fwnode_handle { const char *name; const struct property *props; const struct fwnode_handle *children; int n_children; };
#define device_node fwnode_handle
#define to_of_node(fwnode) (fwnode)

/* Devices and their attributes. */
struct attribute { const char *name; };
struct attribute_group { struct attribute **attrs; };
struct device { struct fwnode_handle *of_node; void *drvdata; };
struct device_attribute {
    struct attribute attr;
    ssize_t (*show)(struct device *, struct device_attribute *, char *);
    ssize_t (*store)(struct device *, struct device_attribute *, const char *, size_t);
};
#define DEVICE_ATTR_RW(n) struct device_attribute dev_attr_##n = { { #n }, n##_show, n##_store }
#define dev_get_drvdata(dev) ((dev)->drvdata)
#define dev_info(dev, ...) ((void)(dev))
#define dev_dbg dev_info
#define dev_warn dev_info
#define dev_err(dev, ...) ((void)(dev), fprintf(stderr, __VA_ARGS__))
#define pr_err(...) fprintf(stderr, __VA_ARGS__)

struct mutex { bool ready, locked; };
static inline void mutex_init(struct mutex *m) { m->ready = true; m->locked = false; }
static inline void mutex_destroy(struct mutex *m) { m->ready = false; }
static inline void mutex_lock(struct mutex *m) { CHECK(m->ready && !m->locked, "a mutex was locked twice, or before its init"); m->locked = true; }
static inline void mutex_unlock(struct mutex *m) { CHECK(m->locked, "a free mutex was unlocked"); m->locked = false; }

struct work_struct { void (*func)(struct work_struct *); };
#define INIT_WORK(work, fn) ((work)->func = (fn))
#define schedule_work(work) ((work)->func(work))
#define cancel_work_sync(work) CHECK((work)->func, "work that was never set up was cancelled")

/* The LED core. */
#define LED_MAX_NAME_SIZE 64
enum led_brightness { LED_OFF = 0, LED_FULL = 255 };
struct led_classdev {
    const char *name;
    unsigned int brightness, max_brightness;
    int (*brightness_set_blocking)(struct led_classdev *, enum led_brightness);
    enum led_brightness (*brightness_get)(struct led_classdev *);
    const char *default_trigger;
    const struct attribute_group **groups;
    struct mutex led_access;
    struct device *parent;
};
#define led_sysfs_is_disabled(cdev) ((void)(cdev), false)
int led_classdev_register(struct device *parent, struct led_classdev *cdev);
void led_classdev_unregister(struct led_classdev *cdev);

/* I2C. */
struct i2c_device_id { char name[20]; unsigned long driver_data; };
struct of_device_id { char compatible[128]; };
struct i2c_client { char name[20]; struct device dev; };
struct i2c_driver {
    struct { const char *name; const struct of_device_id *of_match_table; } driver;
    int (*probe)(struct i2c_client *);
    void (*remove)(struct i2c_client *);
    void (*shutdown)(struct i2c_client *);
    const struct i2c_device_id *id_table;
};
#define to_i2c_client(d) container_of(d, struct i2c_client, dev)
#define i2c_set_clientdata(client, data) ((client)->dev.drvdata = (data))
#define i2c_get_clientdata(client) ((client)->dev.drvdata)
#define module_i2c_driver(d) static struct i2c_driver *ring_driver = &(d)

/* The chip. */
struct reg_default { unsigned int reg, def; };
enum regcache_type { REGCACHE_NONE, REGCACHE_RBTREE };
struct regmap_config {
    int reg_bits, val_bits;
    unsigned int max_register;
    const struct reg_default *reg_defaults;
    unsigned int num_reg_defaults;
    enum regcache_type cache_type;
};
struct regmap { int unused; };

/* GPIOs, regulators and interrupts. */
struct gpio_desc { int unused; };
struct regulator { int enabled; };
#define GPIOD_IN 0
#define GPIOD_OUT_LOW 1
#define IRQF_TRIGGER_LOW 8
typedef int irqreturn_t;
#define IRQ_NONE 0
#define IRQ_HANDLED 1
'''

HARNESS = r'''
#include "stubs.h"
#include <linux/led-class-rgb.h>
#include <linux/led-class-frame.h>

/* --- device tree --- */
static const struct property *find(const struct fwnode_handle *node, const char *name)
{
    for (const struct property *p = node->props; p->name; p++)
        if (!strcmp(p->name, name))
            return p;
    return NULL;
}
static bool fwnode_property_present(const struct fwnode_handle *node, const char *name) { return find(node, name); }
static int fwnode_property_read_string(const struct fwnode_handle *node, const char *name, const char **value)
{
    const struct property *p = find(node, name);
    if (!p)
        return -EINVAL;
    CHECK(p->kind == STRING, "%s isn't a string", name);
    *value = p->string;
    return 0;
}
static int read_array(const struct fwnode_handle *node, const char *name, enum kind kind, void *out, size_t n)
{
    const struct property *p = find(node, name);
    if (!p)
        return -EINVAL;
    CHECK(p->kind == kind, "%s is read as another type than the node has", name);
    if (!out)
        return p->count;
    if (n > (size_t)p->count)
        return -EOVERFLOW;
    for (size_t i = 0; i < n; i++) {
        if (kind == U8S)
            ((u8 *)out)[i] = p->values[i];
        else
            ((u32 *)out)[i] = p->values[i];
    }
    return 0;
}
static int fwnode_property_read_u32_array(const struct fwnode_handle *n, const char *name, u32 *out, size_t c) { return read_array(n, name, CELLS, out, c); }
static int fwnode_property_read_u8_array(const struct fwnode_handle *n, const char *name, u8 *out, size_t c) { return read_array(n, name, U8S, out, c); }
#define fwnode_property_read_u32(node, name, out) fwnode_property_read_u32_array(node, name, (u32 *)(out), 1)
#define fwnode_handle_put(node) ((void)(node))
#define device_property_read_u32(dev, name, out) fwnode_property_read_u32((dev)->of_node, name, out)
#define device_property_read_string(dev, name, out) fwnode_property_read_string((dev)->of_node, name, out)
#define device_property_read_bool(dev, name) fwnode_property_present((dev)->of_node, name)
#define of_property_read_string fwnode_property_read_string
#define of_property_read_u8_array fwnode_property_read_u8_array
#define of_property_count_elems_of_size(node, name, size) fwnode_property_read_u8_array(node, name, NULL, 0)
#define of_find_property(node, name, len) find(node, name)
#define device_get_child_node_count(dev) ((dev)->of_node->n_children)
#define device_for_each_child_node(dev, child) \
    for (child = (struct fwnode_handle *)(dev)->of_node->children; child < (dev)->of_node->children + (dev)->of_node->n_children; child++)

/* --- helpers --- */
#define devm_kzalloc(dev, size, flags) calloc(1, size)
static ssize_t strscpy(char *dst, const char *src, size_t size)
{
    snprintf(dst, size, "%s", src);
    return strlen(dst);
}
static int kstrtoul(const char *s, int base, unsigned long *out)
{
    char *end;
    *out = strtoul(s, &end, base);
    return end == s || (*end && *end != '\n') ? -EINVAL : 0;
}
static int kstrtoint(const char *s, int base, int *out)
{
    unsigned long v;
    int ret = kstrtoul(s, base, &v);
    *out = v;
    return ret;
}

/* --- the supply, and what the ring's node doesn't have --- */
static struct regulator led_power;
static struct regulator *devm_regulator_get(struct device *dev, const char *name)
{
    CHECK(!strcmp(name, "vled") && find(dev->of_node, "vled-supply"), "the ring has no %s supply", name);
    return &led_power;
}
static struct regulator *devm_regulator_get_optional(struct device *dev, const char *name)
{
    CHECK(!strcmp(name, "hven") && !find(dev->of_node, "hven-supply"), "unexpected supply %s", name);
    return (struct regulator *)-ENODEV;
}
static int regulator_enable(struct regulator *r) { r->enabled++; return 0; }
static int regulator_disable(struct regulator *r) { CHECK(r->enabled > 0, "a supply that is off was disabled"); r->enabled--; return 0; }
static int regulator_is_enabled(struct regulator *r) { return r->enabled; }
static struct gpio_desc *devm_gpiod_get_optional(struct device *dev, const char *name, int flags)
{
    (void)flags;
    CHECK((!strcmp(name, "enable") && !find(dev->of_node, "enable-gpio") && !find(dev->of_node, "enable-gpios")) ||
          (!strcmp(name, "disp-fault") && !find(dev->of_node, "disp-fault-gpios")), "unexpected GPIO %s", name);
    return NULL;
}
#define gpiod_direction_output(gpio, value) CHECK(0, "a GPIO the node doesn't have was driven")
#define gpiod_to_irq(gpio) ((void)(gpio), -EINVAL)
#define devm_request_irq(dev, irq, fn, flags, name, data) ((void)(fn), -EINVAL)

/* --- the chip: LP5036 registers --- */
#define CHIP_CONFIG0 0x00
#define CHIP_CONFIG1 0x01
#define CHIP_LED0_BRIGHTNESS 0x08
#define CHIP_OUT0_COLOR 0x14
#define CHIP_RESET 0x38
static u8 chip[CHIP_RESET];
static struct regmap ring_map;
static enum regcache_type cache;

static struct regmap *devm_regmap_init_i2c(struct i2c_client *client, const struct regmap_config *config)
{
    (void)client;
    CHECK(config->max_register == CHIP_RESET && config->reg_bits == 8 && config->val_bits == 8, "the register map isn't the LP5036's");
    cache = config->cache_type;
    return &ring_map;
}
static int regmap_write(struct regmap *map, unsigned int reg, unsigned int value)
{
    CHECK(map == &ring_map && reg <= CHIP_RESET && value <= 0xff, "register 0x%x was written with 0x%x", reg, value);
    CHECK(led_power.enabled, "the chip was written without power");
    if (reg == CHIP_RESET) {
        CHECK(value == 0xff, "the reset register takes 0xff");
        memset(chip, 0, sizeof(chip));
        chip[CHIP_CONFIG1] = 0x3c;
        memset(chip + CHIP_LED0_BRIGHTNESS, 0xff, 12);
    } else {
        chip[reg] = value;
    }
    return 0;
}
static int regmap_read(struct regmap *map, unsigned int reg, unsigned int *value)
{
    CHECK(map == &ring_map && reg < CHIP_RESET && led_power.enabled, "bad read of register 0x%x", reg);
    *value = chip[reg];
    return 0;
}
static int regmap_bulk_write(struct regmap *map, unsigned int reg, const void *values, size_t n)
{
    for (size_t i = 0; i < n; i++)
        regmap_write(map, reg + i, ((const u8 *)values)[i]);
    return 0;
}
static int regmap_update_bits(struct regmap *map, unsigned int reg, unsigned int mask, unsigned int value)
{
    unsigned int old;
    regmap_read(map, reg, &old);
    return regmap_write(map, reg, (old & ~mask) | (value & mask));
}

/* --- sysfs files and the LED core --- */
static int files;
static int device_create_file(struct device *dev, const struct device_attribute *a) { (void)dev; (void)a; files++; return 0; }
static void device_remove_file(struct device *dev, const struct device_attribute *a) { (void)dev; (void)a; files--; }

static struct led_classdev *leds[64];
static int n_leds, n_live;
int led_classdev_register(struct device *parent, struct led_classdev *cdev)
{
    CHECK(cdev->name && *cdev->name && cdev->brightness_set_blocking, "an LED without a name or a setter");
    for (int i = 0; i < n_leds; i++)
        CHECK(strcmp(leds[i]->name, cdev->name), "%s was registered twice", cdev->name);
    cdev->parent = parent;
    mutex_init(&cdev->led_access);
    if (!cdev->max_brightness)
        cdev->max_brightness = LED_FULL;
    if (cdev->brightness_get)
        cdev->brightness = cdev->brightness_get(cdev);
    leds[n_leds++] = cdev;
    n_live++;
    return 0;
}
void led_classdev_unregister(struct led_classdev *cdev)
{
    CHECK(cdev->parent, "an LED that wasn't registered was unregistered");
    cdev->parent = NULL;
    n_live--;
}
int led_classdev_frame_register(struct device *parent, struct led_classdev_frame *cdev) { (void)parent; (void)cdev; CHECK(0, "a ring LED was taken for a frame"); }
void led_classdev_frame_unregister(struct led_classdev_frame *cdev) { (void)cdev; CHECK(0, "a ring LED was unregistered as a frame"); }

static const struct i2c_device_id *i2c_client_get_device_id(const struct i2c_client *client);

#include "led-class-rgb.c"
#include "leds-lp50xx-amzn.c"
#include "node.h"

static const struct i2c_device_id *i2c_client_get_device_id(const struct i2c_client *client)
{
    for (const struct i2c_device_id *id = ring_driver->id_table; id->name[0]; id++)
        if (!strcmp(id->name, client->name))
            return id;
    return NULL;
}

static struct device_attribute *attribute(struct led_classdev *cdev, const char *name)
{
    for (const struct attribute_group **g = cdev->groups; *g; g++)
        for (struct attribute **a = (*g)->attrs; *a; a++)
            if (!strcmp((*a)->name, name))
                return container_of(*a, struct device_attribute, attr);
    CHECK(0, "%s has no %s", cdev->name, name);
}

/* Print the registers that differ from `before`. */
static void changes(const u8 *before)
{
    const char *sep = "";
    for (unsigned int r = 0; r < sizeof(chip); r++)
        if (chip[r] != before[r]) {
            printf("%s%d=%d", sep, r, chip[r]);
            sep = ",";
        }
}

int main(void)
{
    struct i2c_client client = { .dev.of_node = &ring_node };
    const char *compatible;
    const struct of_device_id *match = ring_driver->driver.of_match_table;
    u8 before[sizeof(chip)];
    char buf[64];
    int ret;

    CHECK(!fwnode_property_read_string(&ring_node, "compatible", &compatible), "the node has no compatible");
    while (match->compatible[0] && strcmp(match->compatible, compatible))
        match++;
    CHECK(match->compatible[0], "the driver doesn't match %s", compatible);
    /* The I2C core names the client after the compatible, without the vendor. */
    snprintf(client.name, sizeof(client.name), "%s", strchr(compatible, ',') + 1);
    CHECK(i2c_client_get_device_id(&client), "the driver has no id for %s", client.name);

    ret = ring_driver->probe(&client);
    CHECK(ret == 0, "the probe failed: %d", ret);
    CHECK(chip[CHIP_CONFIG0] == 0x40, "the chip isn't enabled");
    CHECK(cache == REGCACHE_NONE, "regmap-read-cache-disable had no effect");

    for (int i = 0; i < n_leds; i++) {
        struct device dev = { .drvdata = leds[i] };
        struct device_attribute *color = attribute(leds[i], "color");

        printf("%s|%s|%d|", leds[i]->name, leds[i]->default_trigger ? leds[i]->default_trigger : "", leds[i]->max_brightness);
        memcpy(before, chip, sizeof(chip));
        CHECK(color->store(&dev, color, "10 20 30\n", 9) == 9, "%s refused a colour", leds[i]->name);
        changes(before);
        color->show(&dev, color, buf);
        CHECK(!strcmp(buf, "10 20 30\n"), "%s reads back %s", leds[i]->name, buf);
        printf("|");
        memcpy(before, chip, sizeof(chip));
        leds[i]->brightness_set_blocking(leds[i], 200);
        changes(before);
        printf("\n");
    }

    ring_driver->remove(&client);
    CHECK(n_live == 0 && files == 0, "unbinding left LEDs or files behind");
    CHECK(chip[CHIP_CONFIG0] == 0 && led_power.enabled == 0, "unbinding left the chip on");
    return 0;
}
'''


def block(text, anchor):
    """The node or table that starts at anchor, up to its closing brace."""
    start = text.index(anchor)
    end = text.index("{", start) + 1
    depth = 1
    while depth:
        depth += (text[end] == "{") - (text[end] == "}")
        end += 1
    return text[start:end]


def properties(body):
    """A node's own properties as (name, kind, value)."""
    found = []
    for statement in filter(None, (s.strip() for s in body.split(";"))):
        name, _, value = (part.strip() for part in statement.partition("="))
        if not value:
            found.append((name, "FLAG", None))
        elif m := re.fullmatch(r'"([^"]*)"', value):
            found.append((name, "STRING", m.group(1)))
        elif m := re.fullmatch(r"/bits/ 8 <([^>]*)>", value):
            found.append((name, "U8S", [int(v, 0) for v in m.group(1).split()]))
        elif re.fullmatch(r"<&\w+>", value):
            found.append((name, "PHANDLE", None))
        elif m := re.fullmatch(r"<([^>&]*)>", value):
            found.append((name, "CELLS", [int(v, 0) for v in m.group(1).split()]))
        else:
            raise SystemExit(f"The test can't read this property of the ring's node: {statement}")
    return found


def ring_node(dts_dir):
    """The LP5036 node of the ring: its properties, and each child's."""
    source = (dts_dir / "cannoli-cheesecake.dtsi").read_text()
    if not re.search(r"ringled0\s*=\s*&lp5036_i2c0_31;", source):
        raise SystemExit("ringled0 no longer names lp5036_i2c0_31, so U-Boot would enable another node")
    for dts in dts_dir.glob("cannoli-*"):
        if re.search(r"&lp5036_i2c0_31\s*{", dts.read_text()):
            raise SystemExit(f"{dts.name} changes the ring's node, which this test doesn't follow")
    node = re.sub(r"/\*.*?\*/|//[^\n]*", "", block(source, "lp5036_i2c0_31: lp5036@31"), flags=re.S)
    body = node[node.index("{") + 1:-1]
    children = re.findall(r"(led@\w+)\s*{([^{}]*)}\s*;", body)
    own = properties(re.sub(r"led@\w+\s*{[^{}]*}\s*;", "", body))
    return own, [(name, properties(child)) for name, child in children]


def node_header(own, children):
    """The node as the tables that the stubs read."""
    out = []

    def table(ident, props):
        rows = []
        for i, (name, kind, value) in enumerate(props):
            string, values, count = "NULL", "NULL", 0
            if kind == "STRING":
                string = f'"{value}"'
            elif kind in ("U8S", "CELLS"):
                values, count = f"{ident}_{i}", len(value)
                out.append(f"static const u32 {values}[] = {{ {', '.join(map(str, value))} }};")
            rows.append(f'    {{ "{name}", {kind}, {string}, {values}, {count} }},')
        out.append(f"static const struct property {ident}[] = {{\n" + "\n".join(rows) + "\n    { 0 }\n};")

    table("ring_props", own)
    for i, (_, props) in enumerate(children):
        table(f"led{i}_props", props)
    rows = "\n".join(f'    {{ "{name}", led{i}_props, NULL, 0 }},' for i, (name, _) in enumerate(children))
    out.append(f"static const struct fwnode_handle ring_leds[] = {{\n{rows}\n}};")
    out.append(f'static struct fwnode_handle ring_node = {{ "lp5036@31", ring_props, ring_leds, {len(children)} }};')
    return "\n".join(out) + "\n"


def expected(children):
    """What the node asks for, one line for each LED, as the harness prints it."""
    lines = []
    for _, props in children:
        led = {name: value for name, _, value in props}
        module, = led["ti,led-module"]
        # rgb-map gives the output of red, green and blue within the module.
        outputs = sorted((0x14 + 3 * module + led["rgb-map"][i], value) for i, value in enumerate((10, 20, 30)))
        lines.append(f"lp5036:{led['label']}|{led['linux,default-trigger']}|255|"
                     + ",".join(f"{reg}={value}" for reg, value in outputs)
                     + f"|{0x08 + module}=200")
    return lines


def check_binding(own, children):
    """The node must still be what pinnad's ring and this test rely on."""
    if ("compatible", "STRING", "ti,lp5036") not in own:
        raise SystemExit("The ring's node isn't a ti,lp5036")
    want = {"label": "STRING", "ti,led-module": "CELLS", "rgb-map": "U8S", "linux,default-trigger": "STRING"}
    for name, props in children:
        kinds = {prop: kind for prop, kind, _ in props}
        if any(kinds.get(prop) != kind for prop, kind in want.items()):
            raise SystemExit(f"{name} doesn't have Amazon's binding: {kinds}")
    values = [{prop: value for prop, _, value in props} for _, props in children]
    if [v["label"] for v in values] != [f"ledmod_{n}" for n in range(12)]:
        raise SystemExit("The ring's labels aren't ledmod_0 to ledmod_11")
    if sorted(v["ti,led-module"][0] for v in values) != list(range(12)):
        raise SystemExit("The ring's LEDs don't use each of the LP5036's 12 modules once")


def check_config(linux):
    """The mt8519 kernel builds Amazon's driver, and mainline's stays off."""
    kernel = Path(__file__).resolve().parents[2] / "kernel"
    symbols = {}
    for fragment in ("common.config", "mt8519.config"):
        for line in (kernel / fragment).read_text().splitlines():
            if m := re.fullmatch(r"(CONFIG_\w+)=(.*)", line):
                symbols[m.group(1)] = m.group(2)
            elif m := re.fullmatch(r"# (CONFIG_\w+) is not set", line):
                symbols[m.group(1)] = "n"
    if symbols.get("CONFIG_LEDS_LP50XX_AMZN") != "y":
        raise SystemExit("mt8519.config doesn't build Amazon's LP5036 driver (LEDS_LP50XX_AMZN)")
    # Written out, so that kernel/build.sh fails if something else selects it.
    if symbols.get("CONFIG_LEDS_LP50XX") != "n":
        raise SystemExit("mt8519.config must turn LEDS_LP50XX off: it takes the ring's node and fails with -22")
    makefile = (linux / "drivers/leds/Makefile").read_text()
    if not re.search(r"^obj-\$\(CONFIG_LEDS_LP50XX_AMZN\)\s*\+= leds-lp50xx-amzn\.o$", makefile, re.M):
        raise SystemExit("LEDS_LP50XX_AMZN doesn't build leds-lp50xx-amzn.c")


def main():
    linux = Path(sys.argv[1] if len(sys.argv) > 1 else "build/linux").resolve()
    check_config(linux)
    own, children = ring_node(linux / "arch/arm/boot/dts/mediatek")
    check_binding(own, children)
    with tempfile.TemporaryDirectory(prefix="pinna-mt8519-ring-") as tmp:
        tmp = Path(tmp)
        sources = [linux / DRIVER, linux / RGB_CLASS, *(linux / "include" / h for h in REAL_HEADERS)]
        # Every kernel header the sources include becomes the stubs.
        for header in {h for s in sources for h in re.findall(r'#include [<"]([^>"]+)[>"]', s.read_text())}:
            (tmp / header).parent.mkdir(parents=True, exist_ok=True)
            (tmp / header).write_text('#include "stubs.h"\n')
        for header in REAL_HEADERS:
            (tmp / header).write_text((linux / "include" / header).read_text())
        for source in (DRIVER, RGB_CLASS):
            (tmp / Path(source).name).write_text((linux / source).read_text())
        (tmp / "stubs.h").write_text(STUBS)
        (tmp / "node.h").write_text(node_header(own, children))
        (tmp / "ring.c").write_text(HARNESS)
        subprocess.run([os.environ.get("CC", "cc"), "-std=gnu11", "-Wall", "-Wno-unused-function",
                        "-Wno-unused-variable", "-Wno-unused-but-set-variable", "-O0", f"-I{tmp}", str(tmp / "ring.c"), "-o", str(tmp / "ring")],
                       check=True)
        result = subprocess.run([str(tmp / "ring")], capture_output=True, text=True)
    if result.returncode != 0:
        raise SystemExit(f"The LP5036 driver doesn't run the ring's node: {result.stderr.strip() or result.returncode}")
    got, want = result.stdout.splitlines(), expected(children)
    if got != want:
        raise SystemExit("The LEDs don't match the ring's node (name|trigger|maximum|color|brightness):\n"
                         + "\n".join(f"  got {g}\n  not {w}" for g, w in zip(got, want) if g != w)
                         + f"\n  {len(got)} LEDs, not {len(want)}" * (len(got) != len(want)))
    print("ok: the LP5036 driver registers lp5036:ledmod_0 to 11 with the node's modules and RGB order")


if __name__ == "__main__":
    main()
