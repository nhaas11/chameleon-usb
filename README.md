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

On **Kalpa** (also Aeon and MicroOS), the system is read-only and changes only through
`transactional-update`. Add the repository and install in the same new snapshot, then restart:

```
sudo transactional-update run zypper addrepo --refresh https://download.opensuse.org/repositories/home:/nhaas1234:/ChameleonTweaks/openSUSE_Tumbleweed/home:nhaas1234:ChameleonTweaks.repo
sudo transactional-update --continue pkg install chameleon-usb
sudo reboot
```

Answer **a** (always trust) to the signing-key question. Updates come with the system's own
automatic updates. (The Chameleon Tweaks app can't install apps on read-only systems yet.)

If a format program is missing, the window says how to install it; on Kalpa that's with
`transactional-update` and a restart.

## Run from source

Needs python3-qt6, python3-gobject, udisks2, kf6-kirigami-imports, kirigami-addons6 and
kf6-qqc2-desktop-style, plus exfatprogs, dosfstools, ntfsprogs and e2fsprogs
for the formats.

```
python3 chameleon_usb.py
python3 -m unittest discover -s tests
```

Not an official openSUSE product. MIT License.
