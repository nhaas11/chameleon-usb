import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import chameleon_usb as usb  # noqa: E402

D = usb.IFACE


def dev(name: str) -> list[int]:
    return list(name.encode()) + [0]


def objects(bus="usb", root_mount=None):
    """A UDisks object tree: an internal disk with the system, and a USB stick with one FAT partition."""
    data = {
        "/drives/internal": {D + "Drive": {"ConnectionBus": "", "Size": 500 * 10 ** 9, "Model": "SSD"}},
        "/block/nvme0n1": {D + "Block": {"Drive": "/drives/internal", "Device": dev("/dev/nvme0n1")},
                           D + "PartitionTable": {}},
        "/block/nvme0n1p2": {D + "Block": {"Drive": "/drives/internal", "Device": dev("/dev/nvme0n1p2"),
                                           "IdType": "btrfs"},
                             D + "Partition": {}, D + "Filesystem": {"MountPoints": [dev("/")]}},
        "/drives/stick": {D + "Drive": {"ConnectionBus": bus, "Size": 32 * 10 ** 9, "Vendor": "SanDisk ",
                                        "Model": "Ultra", "CanPowerOff": True}},
        "/block/sdb": {D + "Block": {"Drive": "/drives/stick", "Device": dev("/dev/sdb")}, D + "PartitionTable": {}},
        "/block/sdb1": {D + "Block": {"Drive": "/drives/stick", "Device": dev("/dev/sdb1"), "IdType": "vfat",
                                      "IdLabel": "PHOTOS"},
                        D + "Partition": {},
                        D + "Filesystem": {"MountPoints": [dev(root_mount or "/run/media/me/PHOTOS")]}},
    }
    return data


class DriveListTests(unittest.TestCase):
    def test_lists_only_usb(self):
        drives = usb.usb_drives(objects())
        self.assertEqual(len(drives), 1)
        drive = drives[0]
        self.assertEqual((drive.name, drive.device, drive.block), ("SanDisk Ultra", "/dev/sdb", "/block/sdb"))
        self.assertEqual([(v.device, v.label, v.fstype) for v in drive.volumes], [("/dev/sdb1", "PHOTOS", "vfat")])
        self.assertEqual(drive.mounted[0].mounts, ["/run/media/me/PHOTOS"])
        self.assertTrue(drive.can_power_off)

    def test_memory_cards_count(self):
        self.assertEqual(len(usb.usb_drives(objects(bus="sdio"))), 1)

    def test_skips_drive_the_system_runs_from(self):
        self.assertEqual(usb.usb_drives(objects(root_mount="/")), [])
        self.assertEqual(usb.usb_drives(objects(root_mount="/boot/efi")), [])

    def test_skips_card_reader_without_card(self):
        data = objects()
        data["/drives/stick"][D + "Drive"]["Size"] = 0
        self.assertEqual(usb.usb_drives(data), [])

    def test_skips_active_swap(self):
        data = objects()
        data["/block/sdb1"][D + "Swapspace"] = {"Active": True}
        self.assertEqual(usb.usb_drives(data), [])


class FormatTests(unittest.TestCase):
    def test_labels(self):
        self.assertIsNone(usb.label_problem("exfat", "MY STICK 2026"))
        self.assertIsNotNone(usb.label_problem("exfat", "A" * 16))
        self.assertIsNone(usb.label_problem("vfat", "photos"))
        self.assertIsNotNone(usb.label_problem("vfat", "A" * 12))
        self.assertIsNotNone(usb.label_problem("vfat", "a.b"))
        self.assertIsNotNone(usb.label_problem("vfat", "café"))
        self.assertIsNotNone(usb.label_problem("ext4", "é" * 9))   # 18 bytes
        self.assertIsNone(usb.label_problem("ntfs", "Backup drive for Windows"))

    def test_plan(self):
        self.assertEqual(usb.format_plan("exfat", 64 * 10 ** 9, "Stick"), ("dos", "0x07", "Stick"))
        self.assertEqual(usb.format_plan("vfat", 8 * 10 ** 9, "music"), ("dos", "0x0c", "MUSIC"))
        self.assertEqual(usb.format_plan("ext4", 8 * 10 ** 9, "linux"), ("dos", "0x83", "linux"))
        self.assertEqual(usb.format_plan("exfat", 4 * 10 ** 12, "Big"), ("gpt", usb.GPT_BASIC_DATA, "Big"))
        self.assertEqual(usb.format_plan("ext4", 4 * 10 ** 12, "Big"), ("gpt", usb.GPT_LINUX, "Big"))

    def test_sizes(self):
        self.assertEqual(usb.human_size(32 * 10 ** 9), "32 GB")
        self.assertEqual(usb.human_size(int(7.8 * 10 ** 9)), "7.8 GB")
        self.assertEqual(usb.human_size(2 * 10 ** 12), "2.0 TB")


class InstallHintTests(unittest.TestCase):
    def test_normal_system(self):
        self.assertEqual(usb.install_hint("exfatprogs", read_only=False),
                         "Install exfatprogs first: sudo zypper install exfatprogs")

    def test_read_only_system(self):
        hint = usb.install_hint("ntfsprogs", read_only=True)
        self.assertIn("sudo transactional-update pkg install ntfsprogs", hint)
        self.assertIn("restart", hint)

    def test_detects_this_system(self):
        self.assertIsInstance(usb.read_only_root(), bool)


class DriveRowTests(unittest.TestCase):
    """What the window shows for a drive."""

    def test_row_of_mounted_stick(self):
        drive = usb.usb_drives(objects())[0]

        class Stat:     # 8 GB drive, 2 GB used
            f_frsize, f_blocks, f_bfree = 1000, 8 * 10 ** 6, 6 * 10 ** 6

        real = usb.os.statvfs
        usb.os.statvfs = lambda _path: Stat
        try:
            row = usb.drive_row(drive)
        finally:
            usb.os.statvfs = real
        self.assertEqual(row["name"], "SanDisk Ultra")
        self.assertEqual(row["size"], "32 GB")
        self.assertEqual(row["contents"], "PHOTOS (FAT32)")
        self.assertEqual(row["names"], "PHOTOS")
        self.assertEqual((row["kind"], row["icon"]), ("USB drive", "drive-removable-media-usb"))
        self.assertAlmostEqual(row["used"], 0.25)
        self.assertEqual(row["usedText"], "2.0 GB used of 8.0 GB")

    def test_row_of_unmounted_card(self):
        data = objects(bus="sdio")
        data["/block/sdb1"][D + "Filesystem"]["MountPoints"] = []
        row = usb.drive_row(usb.usb_drives(data)[0])
        self.assertEqual((row["kind"], row["icon"]), ("Memory card", "media-flash-sd-mmc"))
        self.assertEqual((row["used"], row["usedText"]), (-1.0, ""))

    def test_filesystem_names(self):
        self.assertEqual(usb.fs_name("exfat"), "exFAT")
        self.assertEqual(usb.fs_name("ntfs"), "NTFS")
        self.assertEqual(usb.fs_name("crypto_LUKS"), "encrypted")
        self.assertEqual(usb.fs_name("btrfs"), "btrfs")

    def test_qml_file_is_shipped(self):
        self.assertTrue(usb.qml_file().is_file())


if __name__ == "__main__":
    unittest.main()
