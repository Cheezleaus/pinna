//! Finding a ring behind Amazon's RGB LED class (kernel patches 0208 and
//! 0239, ADR 0035): one class device per LED, `<chip>:ledmod_<n>`, whose
//! `color` takes `R G B`.
//!
//! The Echo Dot (5th gen) carries one of three ring controllers, by board
//! revision, and U-Boot tells the kernel which. The device tree labels each
//! chip's LEDs by their position on the ring, so the label finds the ring
//! and the chip's name doesn't matter.

use std::fs;
use std::path::{Path, PathBuf};

/// Where LED class devices show up.
pub const SYSFS_LEDS_DIR: &str = "/sys/class/leds";

/// The LEDs of a class ring.
const LEDS: usize = 12;

/// The class device of LED `n` of the ring on `chip`.
pub fn class_led(dir: &Path, chip: &str, n: usize) -> PathBuf {
    dir.join(format!("{chip}:ledmod_{n}"))
}

/// The chip whose 12 LEDs in `dir` ([`SYSFS_LEDS_DIR`]) all have a `color`,
/// as the kernel names it: `is31fl3246`, `lp5036` or `aw21036`. `None`
/// without a ring or while its driver still registers the LEDs.
pub fn find_class_chip(dir: &Path) -> Option<String> {
    let mut chips: Vec<String> = fs::read_dir(dir)
        .ok()?
        .flatten()
        .filter_map(|e| {
            let name = e.file_name().into_string().ok()?;
            name.strip_suffix(":ledmod_0").map(str::to_owned)
        })
        .collect();
    chips.sort();
    chips
        .into_iter()
        .find(|chip| (0..LEDS).all(|n| class_led(dir, chip, n).join("color").is_file()))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn add_ring(dir: &Path, chip: &str, leds: usize) {
        for n in 0..leds {
            let led = class_led(dir, chip, n);
            fs::create_dir_all(&led).unwrap();
            fs::write(led.join("color"), "0 0 0\n").unwrap();
        }
    }

    #[test]
    fn every_ring_revision_is_found_by_its_labels() {
        for chip in ["is31fl3246", "lp5036", "aw21036"] {
            let d = tempfile::tempdir().unwrap();
            // The clock display's LEDs and any other LED aren't the ring.
            fs::create_dir_all(d.path().join("lp5036:frame_0")).unwrap();
            fs::create_dir_all(d.path().join("mmc0::")).unwrap();
            assert_eq!(find_class_chip(d.path()), None);
            add_ring(d.path(), chip, LEDS);
            assert_eq!(find_class_chip(d.path()).as_deref(), Some(chip));
        }
    }

    #[test]
    fn an_incomplete_ring_is_not_found() {
        let d = tempfile::tempdir().unwrap();
        add_ring(d.path(), "lp5036", LEDS - 1);
        assert_eq!(find_class_chip(d.path()), None);
        fs::create_dir_all(class_led(d.path(), "lp5036", LEDS - 1)).unwrap();
        assert_eq!(find_class_chip(d.path()), None);
        add_ring(d.path(), "lp5036", LEDS);
        assert_eq!(find_class_chip(d.path()).as_deref(), Some("lp5036"));
    }

    #[test]
    fn leds_of_two_chips_do_not_make_a_ring() {
        let d = tempfile::tempdir().unwrap();
        add_ring(d.path(), "aw21036", 6);
        for n in 6..LEDS {
            let led = class_led(d.path(), "lp5036", n);
            fs::create_dir_all(&led).unwrap();
            fs::write(led.join("color"), "").unwrap();
        }
        assert_eq!(find_class_chip(d.path()), None);
        add_ring(d.path(), "lp5036", LEDS);
        assert_eq!(find_class_chip(d.path()).as_deref(), Some("lp5036"));
    }

    #[test]
    fn no_leds_directory_is_no_ring() {
        assert_eq!(find_class_chip(Path::new("/nonexistent/leds")), None);
    }
}
