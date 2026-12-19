# Chameleon USB Formatter

Part of [Chameleon Tweaks](https://github.com/nhaas11/chameleon-tweaks): everyday system settings for openSUSE.

KDE Plasma has no simple way to format a USB drive. Chameleon USB Formatter is one small window that does:
pick the drive, pick a format and a name, and click Format.

- Lists only USB drives and memory cards. Internal disks, and any drive the system runs from, never appear.
- Formats as **exFAT** (recommended: Windows, macOS, Linux, most TVs and cameras), **FAT32** (older
  devices, 4 GB file limit), **NTFS** (Windows) or **ext4** (Linux; you own the drive afterwards).
- Asks before erasing, naming the drive, its size and what's on it.
- Optional full erase (writes zeros over the whole drive) for a drive you're giving away.
- Eject button, so the drive can be unplugged safely.
- Shows each drive with its size, what's on it and how full it is, and follows your Plasma colours (built
  with Kirigami and Kirigami Addons, like other KDE apps).

The drive gets one partition: an MBR partition table, which the most devices understand, or GPT for
drives over 2 TiB. Formatting goes through UDisks, the drive service the desktop already uses, so the
desktop password dialog asks first and UDisks refuses disks the system is using.

## Install

With Chameleon Tweaks: open it and click Install next to Chameleon USB Formatter. Or:

```
sudo zypper install chameleon-usb
```

(after adding the Chameleon Tweaks repository; see its README).

## Run from source

Needs python3-qt6, python3-gobject, udisks2, kf6-kirigami-imports, kirigami-addons6 and
kf6-qqc2-desktop-style, plus exfatprogs, dosfstools, ntfsprogs and e2fsprogs
for the formats.

```
python3 chameleon_usb.py
python3 -m unittest discover -s tests
```

Not an official openSUSE product. MIT License.
