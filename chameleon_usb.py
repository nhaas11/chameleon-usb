#!/usr/bin/env python3
"""Chameleon USB Formatter: format USB drives and memory cards on openSUSE.

It lists only USB drives and memory cards, and formats them through UDisks, the drive service the desktop
already uses: the desktop password dialog asks before anything changes, and UDisks refuses a disk the
system is using. The drive gets one partition with the chosen filesystem.
"""
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

from PyQt6.QtCore import QObject, QThread, QTimer, QUrl, pyqtProperty, pyqtSignal, pyqtSlot  # noqa: E402
from PyQt6.QtGui import QIcon  # noqa: E402
from PyQt6.QtQml import QQmlApplicationEngine  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

APP_NAME = "Chameleon USB Formatter"
VERSION = "0.2.1"

UDISKS = "org.freedesktop.UDisks2"
IFACE = "org.freedesktop.UDisks2."
MIB = 1024 * 1024
TIB = 1024 ** 4
# Connection buses of drives this app may format: USB drives, and memory cards in built-in readers
BUSES = ("usb", "sdio")
# Mount points that mean the system runs from this drive
SYSTEM_MOUNTS = ("/", "/boot", "/boot/efi", "/efi", "/usr", "/var", "/home", "/opt", "/srv", "/root")

# key: (menu text, explanation, label limit, MBR partition type)
FILESYSTEMS = {
    "exfat": ("exFAT (recommended)", "Works with Windows, macOS, Linux, and most TVs and cameras. "
                                     "No 4 GB file size limit.", 15, "0x07"),
    "vfat": ("FAT32", "For older devices: car stereos, game consoles, some TVs. "
                      "Files can be at most 4 GB.", 11, "0x0c"),
    "ntfs": ("NTFS", "For Windows. macOS can read it but not write to it.", 32, "0x07"),
    "ext4": ("ext4", "Linux only. Keeps Linux file permissions; you will own the drive.", 16, "0x83"),
}
# Format program -> the openSUSE package with it
PACKAGES = {"mkfs.exfat": "exfatprogs", "mkfs.vfat": "dosfstools", "mkfs.ntfs": "ntfsprogs", "mkfs.ext4": "e2fsprogs"}
GPT_BASIC_DATA = "ebd0a0a2-b9e5-4433-87c0-68b6b72699c7"
GPT_LINUX = "0fc63daf-8483-4772-8e79-3d69d8477de4"
# Characters FAT labels can't hold
FAT_BAD = set('*?.,;:/\\|+=<>[]"')


@dataclass
class Volume:
    path: str
    device: str
    label: str
    fstype: str
    mounts: list[str] = field(default_factory=list)


@dataclass
class Drive:
    path: str           # UDisks Drive object
    block: str          # UDisks Block object of the whole disk
    device: str         # /dev/sdX
    name: str
    size: int
    can_power_off: bool
    volumes: list[Volume] = field(default_factory=list)
    bus: str = "usb"    # "usb", or "sdio" for a memory card in a built-in reader

    @property
    def mounted(self) -> list[Volume]:
        return [v for v in self.volumes if v.mounts]


def text(value) -> str:
    """UDisks sends device names and mount points as NUL-terminated byte arrays."""
    if isinstance(value, str):
        return value
    return bytes(value).rstrip(b"\0").decode(errors="replace")


def human_size(size: int) -> str:
    """Decimal units, as drives are sold: 32 GB, not 29.8 GiB."""
    for unit, scale in (("TB", 10 ** 12), ("GB", 10 ** 9), ("MB", 10 ** 6)):
        if size >= scale:
            value = size / scale
            return f"{value:.0f} {unit}" if value >= 10 else f"{value:.1f} {unit}"
    return f"{size} bytes"


def usb_drives(objects: dict) -> list[Drive]:
    """USB drives and memory cards with media, from UDisks' GetManagedObjects, minus any the system runs from."""
    blocks = {path: ifaces for path, ifaces in objects.items() if IFACE + "Block" in ifaces}
    drives = []
    for path, ifaces in sorted(objects.items()):
        info = ifaces.get(IFACE + "Drive")
        if not info or info.get("ConnectionBus") not in BUSES or not info.get("Size"):
            continue
        mine = {p: i for p, i in blocks.items() if i[IFACE + "Block"].get("Drive") == path}
        whole = [p for p, i in mine.items() if IFACE + "Partition" not in i]
        if not whole:
            continue
        # Unlocked encrypted volumes belong to the drive too
        members = set(mine)
        mine.update({p: i for p, i in blocks.items() if i[IFACE + "Block"].get("CryptoBackingDevice") in members})
        volumes = []
        system = False
        for p, i in sorted(mine.items()):
            block = i[IFACE + "Block"]
            mounts = [text(m) for m in i.get(IFACE + "Filesystem", {}).get("MountPoints", [])]
            if block.get("HintSystem") and any(m in SYSTEM_MOUNTS for m in mounts):
                system = True
            if any(m in SYSTEM_MOUNTS or m.startswith("/sysroot") for m in mounts):
                system = True
            if i.get(IFACE + "Swapspace", {}).get("Active"):
                system = True
            if p in whole and not block.get("IdType"):
                continue
            volumes.append(Volume(p, text(block.get("PreferredDevice") or block.get("Device", b"")),
                                  block.get("IdLabel", ""), block.get("IdType", ""), mounts))
        if system:
            continue
        name = " ".join(s for s in (info.get("Vendor", "").strip(), info.get("Model", "").strip()) if s)
        block = blocks[whole[0]][IFACE + "Block"]
        drives.append(Drive(path, whole[0], text(block.get("Device", b"")), name or "USB drive",
                            info.get("Size", 0), bool(info.get("CanPowerOff")), volumes,
                            info.get("ConnectionBus", "usb")))
    return drives


def read_only_root() -> bool:
    """Kalpa, Aeon and MicroOS keep / read-only and change it only with transactional-update."""
    try:
        return bool(os.statvfs("/").f_flag & os.ST_RDONLY)
    except OSError:
        return False


def install_hint(package: str, read_only: bool | None = None) -> str:
    """How to install a missing format program, on this kind of system."""
    if read_only is None:
        read_only = read_only_root()
    if read_only:
        return (f"Install {package} first: sudo transactional-update pkg install {package}, "
                "then restart the computer")
    return f"Install {package} first: sudo zypper install {package}"


def label_problem(fstype: str, label: str) -> str | None:
    """Why this name doesn't fit the filesystem, or None."""
    limit = FILESYSTEMS[fstype][2]
    if fstype == "vfat":
        if any(c in FAT_BAD for c in label) or any(ord(c) > 127 for c in label):
            return "FAT32 names can't contain accented letters or these characters: " + "".join(sorted(FAT_BAD))
    length = len(label.encode()) if fstype == "ext4" else len(label)
    if length > limit:
        return f"{FILESYSTEMS[fstype][0].split(' (')[0]} names can be at most {limit} characters."
    return None


def format_plan(fstype: str, size: int, label: str) -> tuple[str, str, str]:
    """(partition table, partition type, label): MBR works with the most devices; GPT above 2 TiB."""
    label = label.upper() if fstype == "vfat" else label
    if size > 2 * TIB:
        return "gpt", GPT_LINUX if fstype == "ext4" else GPT_BASIC_DATA, label
    return "dos", FILESYSTEMS[fstype][3], label


def error_text(error: GLib.Error) -> str:
    message = error.message
    if "NotAuthorizedDismissed" in message or "NotAuthorizedCanObtain" in message:
        return "Cancelled: the password wasn't entered."
    if message.startswith("GDBus.Error:"):
        message = message.split(": ", 1)[-1]
    return message


# ----- UDisks -----
def system_bus() -> Gio.DBusConnection:
    return Gio.bus_get_sync(Gio.BusType.SYSTEM, None)


def call(bus, path: str, iface: str, method: str, args: GLib.Variant | None, reply: str | None = None,
         timeout: int = 30000):
    result = bus.call_sync(UDISKS, path, IFACE + iface if not iface.startswith("org.") else iface, method, args,
                           GLib.VariantType(reply) if reply else None,
                           Gio.DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION, timeout, None)
    return result.unpack() if result is not None else None


def managed_objects(bus) -> dict:
    return call(bus, "/org/freedesktop/UDisks2", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects",
                None, "(a{oa{sa{sv}}})", 10000)[0]


def can_format(bus, fstype: str) -> tuple[bool, str]:
    """(available, missing program) from UDisks."""
    try:
        return call(bus, "/org/freedesktop/UDisks2/Manager", "Manager", "CanFormat",
                    GLib.Variant("(s)", (fstype,)), "((bs))", 10000)[0]
    except GLib.Error:
        return True, ""


def no_options() -> GLib.Variant:
    return GLib.Variant("(a{sv})", ({},))


class FormatJob(QThread):
    step = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, drive: Drive, fstype: str, label: str, erase: bool) -> None:
        super().__init__()
        self.drive, self.fstype, self.label, self.erase = drive, fstype, label, erase

    def run(self) -> None:
        bus = system_bus()
        try:
            for volume in self.drive.mounted:
                self.step.emit(f"Unmounting {volume.device}…")
                call(bus, volume.path, "Filesystem", "Unmount", no_options())
            table, ptype, label = format_plan(self.fstype, self.drive.size, self.label)
            self.step.emit("Erasing the drive (this can take a long time)…" if self.erase
                           else "Creating a new partition table…")
            options = {"tear-down": GLib.Variant("b", True)}
            if self.erase:
                options["erase"] = GLib.Variant("s", "zero")
            call(bus, self.drive.block, "Block", "Format", GLib.Variant("(sa{sv})", (table, options)),
                 timeout=GLib.MAXINT32)
            self.step.emit(f"Formatting as {FILESYSTEMS[self.fstype][0].split(' (')[0]}…")
            fs_options = {"label": GLib.Variant("s", label)}
            if self.fstype == "ext4":
                fs_options["take-ownership"] = GLib.Variant("b", True)
            args = GLib.Variant("(ttssa{sv}sa{sv})", (MIB, 0, ptype, "", {}, self.fstype, fs_options))
            for attempt in range(10):
                try:
                    call(bus, self.drive.block, "PartitionTable", "CreatePartitionAndFormat", args,
                         timeout=GLib.MAXINT32)
                    break
                except GLib.Error as error:
                    # The new partition table can take a moment to show up
                    if "UnknownInterface" not in error.message and "No such interface" not in error.message \
                            or attempt == 9:
                        raise
                    self.msleep(500)
        except GLib.Error as error:
            self.failed.emit(error_text(error))


def space_used(drive: Drive) -> tuple[int, int] | None:
    """(used, total) bytes of the drive's mounted volumes, or None when none is mounted."""
    used = total = 0
    for volume in drive.mounted:
        try:
            st = os.statvfs(volume.mounts[0])
        except OSError:
            continue
        total += st.f_blocks * st.f_frsize
        used += (st.f_blocks - st.f_bfree) * st.f_frsize
    return (used, total) if total else None


def fs_name(fstype: str) -> str:
    """exFAT, FAT32, NTFS, ext4 (without "(recommended)"), or what UDisks calls an unknown one."""
    if fstype in FILESYSTEMS:
        return FILESYSTEMS[fstype][0].split(" (")[0]
    return {"crypto_LUKS": "encrypted", "": "unknown"}.get(fstype, fstype)


def drive_row(drive: Drive) -> dict:
    """What the window shows for one drive."""
    contents = ", ".join(f"{v.label or v.device} ({fs_name(v.fstype)})" for v in drive.volumes)
    space = space_used(drive)
    return {
        "path": drive.path, "name": drive.name, "device": drive.device, "size": human_size(drive.size),
        "contents": contents or "Empty or unformatted",
        "names": ", ".join(v.label or v.device for v in drive.volumes),
        "icon": "media-flash-sd-mmc" if drive.bus == "sdio" else "drive-removable-media-usb",
        "kind": "Memory card" if drive.bus == "sdio" else "USB drive",
        "used": space[0] / space[1] if space else -1.0,
        "usedText": f"{human_size(space[0])} used of {human_size(space[1])}" if space else "",
    }


class Backend(QObject):
    """The window's view of the drives and its actions. The window itself is QML (qml/Main.qml), built
    with Kirigami and Kirigami Addons."""

    drivesChanged = pyqtSignal()
    busyChanged = pyqtSignal()
    stepChanged = pyqtSignal()
    # text, kind (positive, warning, error, information), offer to eject this drive path ("" = no)
    message = pyqtSignal(str, str, str)

    def __init__(self) -> None:
        super().__init__()
        self.bus = system_bus()
        self._drives: list[Drive] = []
        self._rows: list[dict] = []
        self._step = ""
        self._formats: dict[str, tuple[bool, str]] = {}
        self.job: FormatJob | None = None
        self.job_drive: Drive | None = None
        self.job_label = ""
        self.job_error: str | None = None
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(2000)
        self.refresh()

    # ----- properties -----
    @pyqtProperty("QVariantList", notify=drivesChanged)
    def drives(self) -> list:
        return self._rows

    @pyqtProperty("QVariantList", constant=True)
    def filesystems(self) -> list:
        return [{"key": key, "name": name, "hint": hint} for key, (name, hint, *_rest) in FILESYSTEMS.items()]

    @pyqtProperty(bool, notify=busyChanged)
    def busy(self) -> bool:
        return self.job is not None and self.job.isRunning()

    @pyqtProperty(str, notify=stepChanged)
    def step(self) -> str:
        return self._step

    @pyqtProperty(str, constant=True)
    def appName(self) -> str:
        return APP_NAME

    @pyqtProperty(str, constant=True)
    def version(self) -> str:
        return VERSION

    # ----- reading -----
    def _set_step(self, text: str) -> None:
        self._step = text
        self.stepChanged.emit()

    def _find(self, path: str) -> Drive | None:
        return next((d for d in self._drives if d.path == path), None)

    @pyqtSlot()
    def refresh(self) -> None:
        if self.busy:
            return
        self._formats = {}          # a format program may have been installed meanwhile
        try:
            drives = usb_drives(managed_objects(self.bus))
        except GLib.Error as error:
            self._set_step(f"Can't read the drive list from UDisks: {error_text(error)}")
            drives = []
        rows = [drive_row(d) for d in drives]
        if drives == self._drives and rows == self._rows:
            return
        self._drives, self._rows = drives, rows
        self.drivesChanged.emit()

    @pyqtSlot(str, str, result=str)
    def problem(self, fstype: str, label: str) -> str:
        """Why formatting with these choices can't work, or ""."""
        if fstype not in FILESYSTEMS:
            return ""
        if fstype not in self._formats:
            self._formats[fstype] = can_format(self.bus, fstype)
        available, missing = self._formats[fstype]
        if not available:
            package = PACKAGES.get(missing, missing or "its format program")
            return install_hint(package)
        return label_problem(fstype, label) or ""

    # ----- actions -----
    @pyqtSlot(str, str, str, bool)
    def format(self, path: str, fstype: str, label: str, erase: bool) -> None:
        drive = self._find(path)
        if drive is None or self.busy or self.problem(fstype, label.strip()):
            return
        self.job_drive, self.job_label, self.job_error = drive, label.strip(), None
        self.job = FormatJob(drive, fstype, self.job_label, erase)
        self.job.step.connect(self._set_step)
        self.job.failed.connect(lambda text: setattr(self, "job_error", text))
        self.job.finished.connect(self._format_finished)
        self.job.start()
        self.busyChanged.emit()

    def _format_finished(self) -> None:
        drive, self.job = self.job_drive, None
        self._set_step("")
        self.busyChanged.emit()
        if self.job_error:
            self.message.emit(f"Formatting failed: {self.job_error}", "error", "")
        else:
            name = self.job_label or "The drive"
            self.message.emit(f"Done: {name} is ready. Open it from Dolphin or the Disks & Devices icon, "
                              "or eject it.", "positive", drive.path if drive else "")
        self._drives = []
        self.refresh()

    @pyqtSlot(str)
    def eject(self, path: str) -> None:
        drive = self._find(path)
        if drive is None or self.busy:
            return
        try:
            for volume in drive.mounted:
                call(self.bus, volume.path, "Filesystem", "Unmount", no_options())
            if drive.can_power_off:
                call(self.bus, drive.path, "Drive", "PowerOff", no_options())
            else:
                call(self.bus, drive.path, "Drive", "Eject", no_options())
        except GLib.Error as error:
            text = error_text(error)
            if "busy" in text.lower():
                text = "A file on the drive is still open. Close it and try again."
            self.message.emit(f"Couldn't eject {drive.name}: {text}", "error", "")
            return
        self.message.emit(f"{drive.name} can be unplugged now.", "positive", "")
        self.refresh()


def qml_file() -> Path:
    return Path(__file__).resolve().with_name("qml") / "Main.qml"


def main() -> int:
    # Plasma's look for the controls, unless the user chose another style
    os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "org.kde.desktop")
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName("Gumshoe.Tech")
    app.setDesktopFileName("chameleon-usb")
    app.setWindowIcon(QIcon.fromTheme("chameleon-usb", QIcon.fromTheme("drive-removable-media-usb")))
    backend = Backend()
    engine = QQmlApplicationEngine()
    engine.setInitialProperties({"backend": backend})
    engine.load(QUrl.fromLocalFile(str(qml_file())))
    if not engine.rootObjects():
        print("The window couldn't be loaded. Is kf6-kirigami-imports and kirigami-addons6 installed?",
              file=sys.stderr)
        return 1
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
