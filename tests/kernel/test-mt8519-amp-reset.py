#!/usr/bin/env python3
"""Check that "Reset MAX98396" only resets a MAX98396 (patch 0241).

alsactl writes the control when it restores the sound card's state at boot. On
a unit with the TAS2764 the machine driver then took that driver's private
data for a max98396_priv, with ALSA's control lock held (issue 14). This
compiles the reset against stubs, once for each amplifier.

On your computer, after applying the kernel patches:
    python3 tests/kernel/test-mt8519-amp-reset.py [path/to/linux]
Requires cc. Does not access hardware.
"""
from pathlib import Path
import os
import subprocess
import sys
import tempfile

HARNESS = r'''
#include <errno.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>
#define dev_info(...) ((void)0)
#define dev_err(...) ((void)0)
struct snd_soc_component { int unused; };
struct snd_soc_dai { const char *name; struct snd_soc_component *component; };
struct snd_soc_pcm_runtime { struct snd_soc_dai codec; };
struct snd_soc_card { void *dev; struct snd_soc_pcm_runtime *rtd; };
struct mtk_base_afe { int unused; };
static char calls[64];
static struct mtk_base_afe *mt8519_afe_pcm_get_info(void) { return NULL; }
static int mt8519_afe_force_etdm2_out_enable(struct mtk_base_afe *afe, int on)
{ (void)afe; strcat(calls, on ? "I" : "i"); return 0; }
static int max98396_reset_platform(struct snd_soc_component *c, int on)
{ (void)c; strcat(calls, on ? "A" : "a"); return 0; }
static struct snd_soc_pcm_runtime *mendocino_get_rtd(struct snd_soc_card *card, const char *name)
{ (void)name; return card->rtd; }
#define snd_soc_rtd_to_codec(rtd, i) (&(rtd)->codec)
'''

MAIN = r'''
static int check(const char *dai, const char *want)
{
    struct snd_soc_component component;
    struct snd_soc_pcm_runtime rtd = { { dai, &component } };
    struct snd_soc_card card = { NULL, dai ? &rtd : NULL };
    calls[0] = 0;
    max98396_reset(&card);
    if (!strcmp(calls, want))
        return 0;
    fprintf(stderr, "%s: did \"%s\", not \"%s\"\n", dai ? dai : "no amplifier", calls, want);
    return 1;
}
int main(void)
{
    /* I2S off, amplifier off and on, I2S on; or nothing at all. */
    return check("max98396-aif1", "iaAI") | check("tas2764 ASI1", "") | check(NULL, "");
}
'''


def main():
    linux = Path(sys.argv[1] if len(sys.argv) > 1 else "build/linux").resolve()
    machine = (linux / "sound/soc/mediatek/mt8519/mendocino.c").read_text()
    start = machine.index("static int max98396_reset(struct snd_soc_card *card)")
    reset = machine[start:machine.index("\n}\n", start) + 3]
    with tempfile.TemporaryDirectory(prefix="pinna-mt8519-amp-reset-") as tmp:
        source, executable = Path(tmp) / "reset.c", Path(tmp) / "reset"
        source.write_text(HARNESS + reset + MAIN)
        subprocess.run([os.environ.get("CC", "cc"), "-std=gnu11", "-Wall", "-Wextra",
                        str(source), "-o", str(executable)], check=True)
        if subprocess.run([str(executable)]).returncode != 0:
            raise SystemExit("The MAX98396 reset touches another amplifier")
    print("ok: only a MAX98396 is reset as one")


if __name__ == "__main__":
    main()
