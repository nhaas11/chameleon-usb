#!/usr/bin/env python3
"""Chameleon USB Formatter: format USB drives and memory cards on openSUSE.

It lists only USB drives and memory cards, and formats them through UDisks, the drive service the desktop
already uses: the desktop password dialog asks before anything changes, and UDisks refuses a disk the
system is using. The drive gets one partition with the chosen filesystem.
"""
import sys
from dataclasses import dataclass, field

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

from PyQt6.QtCore import QThread, QTimer, pyqtSignal  # noqa: E402
from PyQt6.QtGui import QIcon  # noqa: E402
from PyQt6.QtWidgets import (  # noqa: E402
    QApplication, QCheckBox, QComboBox, QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMainWindow, QMessageBox, QProgressBar, QPushButton, QVBoxLayout, QWidget,
)

APP_NAME = "Chameleon USB Formatter"
VERSION = "0.1.1"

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
                            info.get("Size", 0), bool(info.get("CanPowerOff")), volumes))
    return drives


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


class UsbWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(640, 600)
        self.bus = system_bus()
        self.drives: list[Drive] = []
        self.job: FormatJob | None = None
        self.job_error: str | None = None

        central = QWidget()
        self.setCentralWidget(central)
        outer = QVBoxLayout(central)
        outer.setContentsMargins(20, 18, 20, 18)
        outer.setSpacing(12)

        title = QLabel(APP_NAME)
        font = title.font()
        font.setPointSizeF(font.pointSizeF() * 1.8)
        font.setBold(True)
        title.setFont(font)
        outer.addWidget(title)
        tagline = QLabel("Format USB drives and memory cards")
        tagline.setStyleSheet("color: palette(placeholder-text);")
        outer.addWidget(tagline)

        heading = QLabel("Drive")
        heading.setStyleSheet("font-weight: bold;")
        outer.addWidget(heading)
        self.drive_list = QListWidget()
        self.drive_list.setMinimumHeight(110)
        self.drive_list.currentRowChanged.connect(self.update_form)
        outer.addWidget(self.drive_list)
        self.empty = QLabel("Plug in a USB drive or memory card. Drives the system runs from aren't shown.")
        self.empty.setWordWrap(True)
        self.empty.setStyleSheet("color: palette(placeholder-text);")
        outer.addWidget(self.empty)

        card = QFrame()
        card.setFrameShape(QFrame.Shape.StyledPanel)
        form = QFormLayout(card)
        self.fs_box = QComboBox()
        for key, (name, *_rest) in FILESYSTEMS.items():
            self.fs_box.addItem(name, key)
        self.fs_box.currentIndexChanged.connect(self.update_form)
        form.addRow("Format as", self.fs_box)
        self.fs_hint = QLabel()
        self.fs_hint.setWordWrap(True)
        self.fs_hint.setStyleSheet("color: palette(placeholder-text);")
        form.addRow("", self.fs_hint)
        self.label_edit = QLineEdit("USB")
        self.label_edit.textChanged.connect(self.update_form)
        form.addRow("Name", self.label_edit)
        self.label_hint = QLabel()
        self.label_hint.setWordWrap(True)
        form.addRow("", self.label_hint)
        self.erase_box = QCheckBox("Erase everything first (slow; for a drive you're giving away)")
        form.addRow("", self.erase_box)
        outer.addWidget(card)

        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.hide()
        outer.addWidget(self.progress)
        self.status = QLabel()
        self.status.setWordWrap(True)
        outer.addWidget(self.status)
        outer.addStretch(1)

        row = QHBoxLayout()
        self.eject_button = QPushButton("Eject")
        self.eject_button.clicked.connect(self.eject)
        row.addWidget(self.eject_button)
        row.addStretch(1)
        self.format_button = QPushButton("Format…")
        self.format_button.setDefault(True)
        self.format_button.clicked.connect(self.confirm_format)
        row.addWidget(self.format_button)
        outer.addLayout(row)

        footer = QLabel(f"{APP_NAME} {VERSION} · part of Chameleon Tweaks")
        footer.setStyleSheet("color: palette(placeholder-text); font-size: small;")
        outer.addWidget(footer)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(2000)
        self.refresh()

    # ----- state -----
    def current(self) -> Drive | None:
        row = self.drive_list.currentRow()
        return self.drives[row] if 0 <= row < len(self.drives) else None

    def busy(self) -> bool:
        return self.job is not None and self.job.isRunning()

    def refresh(self) -> None:
        if self.busy():
            return
        try:
            drives = usb_drives(managed_objects(self.bus))
        except GLib.Error as error:
            self.status.setText(f"Can't read the drive list from UDisks: {error_text(error)}")
            drives = []
        if drives == self.drives:
            return
        selected = self.current().path if self.current() else None
        self.drives = drives
        self.drive_list.blockSignals(True)
        self.drive_list.clear()
        for drive in drives:
            parts = ", ".join(f"{v.label or v.device} ({v.fstype})" for v in drive.volumes) or "empty"
            item = QListWidgetItem(QIcon.fromTheme("drive-removable-media-usb"),
                                   f"{drive.name} · {human_size(drive.size)} · {drive.device}\n    {parts}")
            self.drive_list.addItem(item)
        rows = [i for i, d in enumerate(drives) if d.path == selected]
        self.drive_list.setCurrentRow(rows[0] if rows else (0 if drives else -1))
        self.drive_list.blockSignals(False)
        self.update_form()

    def update_form(self, *_args) -> None:
        fstype = self.fs_box.currentData()
        self.fs_hint.setText(FILESYSTEMS[fstype][1])
        available, missing = can_format(self.bus, fstype)
        problem = label_problem(fstype, self.label_edit.text())
        if not available:
            package = PACKAGES.get(missing, missing or "its format program")
            problem = f"Install {package} first: sudo zypper install {package}"
        self.label_hint.setText(problem or "")
        self.label_hint.setStyleSheet("color: #c0392b;" if problem else "")
        self.label_hint.setVisible(bool(problem))
        drive = self.current()
        self.empty.setVisible(not self.drives)
        self.drive_list.setVisible(bool(self.drives))
        idle = not self.busy()
        self.format_button.setEnabled(idle and drive is not None and not problem)
        self.eject_button.setEnabled(idle and drive is not None)
        for widget in (self.drive_list, self.fs_box, self.label_edit, self.erase_box):
            widget.setEnabled(idle)

    # ----- actions -----
    def confirm_format(self) -> None:
        drive = self.current()
        if drive is None:
            return
        fstype = self.fs_box.currentData()
        contents = ", ".join(v.label or v.device for v in drive.volumes)
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(APP_NAME)
        box.setText(f"Erase {drive.name} ({human_size(drive.size)}, {drive.device})?")
        box.setInformativeText(
            "Everything on this drive will be deleted" + (f", including {contents}" if contents else "")
            + f". It will be formatted as {FILESYSTEMS[fstype][0].split(' (')[0]}.")
        erase = box.addButton("Erase and Format", QMessageBox.ButtonRole.DestructiveRole)
        cancel = box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(cancel)
        box.exec()
        if box.clickedButton() is not erase:
            return
        self.job_error = None
        self.job = FormatJob(drive, fstype, self.label_edit.text().strip(), self.erase_box.isChecked())
        self.job.step.connect(self.status.setText)
        self.job.failed.connect(lambda message: setattr(self, "job_error", message))
        self.job.finished.connect(self.format_finished)
        self.progress.show()
        self.job.start()
        self.update_form()

    def format_finished(self) -> None:
        self.progress.hide()
        job, self.job = self.job, None
        if self.job_error:
            self.status.setText("")
            QMessageBox.critical(self, APP_NAME, f"Formatting failed: {self.job_error}")
        else:
            name = job.label or "the drive"
            self.status.setText(f"Done: {name} is ready. Open it from Dolphin or the Disks & Devices icon, "
                                "or eject it.")
        self.drives = []
        self.refresh()

    def eject(self) -> None:
        drive = self.current()
        if drive is None:
            return
        try:
            for volume in drive.mounted:
                call(self.bus, volume.path, "Filesystem", "Unmount", no_options())
            if drive.can_power_off:
                call(self.bus, drive.path, "Drive", "PowerOff", no_options())
            else:
                call(self.bus, drive.path, "Drive", "Eject", no_options())
        except GLib.Error as error:
            message = error_text(error)
            if "busy" in message.lower():
                message = "A file on the drive is still open. Close it and try again."
            QMessageBox.warning(self, APP_NAME, f"Couldn't eject {drive.name}: {message}")
            return
        self.status.setText(f"{drive.name} can be unplugged now.")
        self.refresh()


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName("Gumshoe.Tech")
    app.setDesktopFileName("chameleon-usb")
    app.setWindowIcon(QIcon.fromTheme("chameleon-usb", QIcon.fromTheme("drive-removable-media-usb")))
    window = UsbWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
