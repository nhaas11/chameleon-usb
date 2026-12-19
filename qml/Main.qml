// Chameleon USB Formatter's window: Kirigami and Kirigami Addons (FormCard).
// The drive list and the actions come from the Python side (the "backend" object).
import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.kirigamiaddons.formcard as FormCard

Kirigami.ApplicationWindow {
    id: root

    required property var backend

    title: backend.appName
    width: Kirigami.Units.gridUnit * 34
    height: Kirigami.Units.gridUnit * 38
    minimumWidth: Kirigami.Units.gridUnit * 24
    minimumHeight: Kirigami.Units.gridUnit * 26

    // The chosen drive, kept by its UDisks path while drives come and go
    property string selectedPath: ""
    readonly property var drives: backend.drives
    readonly property int selectedIndex: {
        for (let i = 0; i < drives.length; i++)
            if (drives[i].path === selectedPath)
                return i;
        return drives.length > 0 ? 0 : -1;
    }
    readonly property var drive: selectedIndex >= 0 ? drives[selectedIndex] : null
    readonly property var filesystem: backend.filesystems[fsCombo.currentIndex] || backend.filesystems[0]
    // Re-read when the drive list changes too: a format program may have been installed meanwhile
    readonly property string problem: (drives, backend.problem(filesystem.key, nameField.text.trim()))
    readonly property bool canFormat: drive !== null && !backend.busy && problem === ""
    property string ejectAfterMessage: ""
    // Rounder cards than Kirigami's default (Kirigami.Units.cornerRadius), the user's choice
    readonly property real cardRadius: Kirigami.Units.cornerRadius * 2.5

    pageStack.globalToolBar.style: Kirigami.ApplicationHeaderStyle.ToolBar
    pageStack.initialPage: page

    Connections {
        target: root.backend
        function onMessage(text, kind, ejectPath) {
            banner.text = text;
            banner.type = kind === "positive" ? Kirigami.MessageType.Positive
                        : kind === "error" ? Kirigami.MessageType.Error
                        : kind === "warning" ? Kirigami.MessageType.Warning
                        : Kirigami.MessageType.Information;
            root.ejectAfterMessage = ejectPath;
            banner.visible = true;
        }
    }

    FormCard.FormCardPage {
        id: page

        title: root.backend.appName

        actions: [
            Kirigami.Action {
                text: qsTr("Format…")
                icon.name: "edit-delete-shred"
                tooltip: qsTr("Erase the drive and format it")
                enabled: root.canFormat
                onTriggered: confirmDialog.open()
            },
            Kirigami.Action {
                text: qsTr("Eject")
                icon.name: "media-eject"
                tooltip: qsTr("Unmount the drive so it can be unplugged safely")
                enabled: root.drive !== null && !root.backend.busy
                onTriggered: root.backend.eject(root.drive.path)
            }
        ]

        header: ColumnLayout {
            spacing: 0

            Kirigami.InlineMessage {
                id: banner
                Layout.fillWidth: true
                position: Kirigami.InlineMessage.Position.Header
                showCloseButton: true
                visible: false
                actions: [
                    Kirigami.Action {
                        text: qsTr("Eject")
                        icon.name: "media-eject"
                        visible: root.ejectAfterMessage !== ""
                        onTriggered: {
                            banner.visible = false;
                            root.backend.eject(root.ejectAfterMessage);
                        }
                    }
                ]
            }

            Controls.ProgressBar {
                Layout.fillWidth: true
                indeterminate: true
                visible: root.backend.busy
            }
        }

        // ----- drives -----
        FormCard.FormHeader {
            title: qsTr("Drive")
        }

        FormCard.FormCard {
            _cornerRadius: cardWidthRestricted ? root.cardRadius : 0
            FormCard.FormPlaceholderMessageDelegate {
                visible: root.drives.length === 0
                icon.name: "drive-removable-media-usb"
                text: qsTr("Plug in a USB drive or memory card")
                explanation: qsTr("Only USB drives and memory cards are listed. Drives the system runs from are never shown.")
            }

            Repeater {
                model: root.drives

                delegate: ColumnLayout {
                    id: driveItem
                    required property var modelData
                    required property int index
                    Layout.fillWidth: true
                    spacing: 0
                    // Pass the card's rounding on to the row, as FormCard does for rows placed in it directly
                    readonly property real _cornerRadius: root.cardRadius
                    readonly property Item _firstVisibleItem: index === 0 ? driveRow : null
                    readonly property Item _lastVisibleItem: index === root.drives.length - 1 ? driveRow : null

                    FormCard.FormDelegateSeparator {
                        visible: driveItem.index > 0
                    }

                    FormCard.AbstractFormDelegate {
                        id: driveRow
                        Layout.fillWidth: true
                        checkable: true
                        checked: driveItem.index === root.selectedIndex
                        enabled: !root.backend.busy
                        onClicked: root.selectedPath = driveItem.modelData.path

                        contentItem: RowLayout {
                            spacing: Kirigami.Units.largeSpacing

                            Controls.RadioButton {
                                checked: driveItem.index === root.selectedIndex
                                onToggled: root.selectedPath = driveItem.modelData.path
                                Accessible.name: driveItem.modelData.name
                            }

                            Kirigami.Icon {
                                source: driveItem.modelData.icon
                                Layout.preferredWidth: Kirigami.Units.iconSizes.large
                                Layout.preferredHeight: Kirigami.Units.iconSizes.large
                            }

                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: Kirigami.Units.smallSpacing

                                RowLayout {
                                    Layout.fillWidth: true
                                    Controls.Label {
                                        Layout.fillWidth: true
                                        text: driveItem.modelData.name
                                        font.weight: Font.DemiBold
                                        elide: Text.ElideRight
                                    }
                                    Controls.Label {
                                        text: driveItem.modelData.size
                                        font.weight: Font.DemiBold
                                    }
                                }
                                Controls.Label {
                                    Layout.fillWidth: true
                                    text: driveItem.modelData.kind + " · " + driveItem.modelData.device
                                          + " · " + driveItem.modelData.contents
                                    color: Kirigami.Theme.disabledTextColor
                                    elide: Text.ElideRight
                                }
                                Controls.ProgressBar {
                                    Layout.fillWidth: true
                                    visible: driveItem.modelData.used >= 0
                                    from: 0
                                    to: 1
                                    value: Math.max(0, driveItem.modelData.used)
                                }
                                Controls.Label {
                                    visible: driveItem.modelData.used >= 0
                                    text: driveItem.modelData.usedText
                                    color: Kirigami.Theme.disabledTextColor
                                    font: Kirigami.Theme.smallFont
                                }
                            }
                        }
                    }
                }
            }
        }

        // ----- how to format -----
        FormCard.FormHeader {
            title: qsTr("Format")
        }

        FormCard.FormCard {
            _cornerRadius: cardWidthRestricted ? root.cardRadius : 0
            enabled: !root.backend.busy

            FormCard.FormComboBoxDelegate {
                id: fsCombo
                text: qsTr("Format as")
                model: root.backend.filesystems
                textRole: "name"
                valueRole: "key"
                currentIndex: 0
                description: root.filesystem.hint
                displayMode: FormCard.FormComboBoxDelegate.ComboBox
            }

            FormCard.FormDelegateSeparator {}

            FormCard.FormTextFieldDelegate {
                id: nameField
                label: qsTr("Name")
                text: "USB"
                placeholderText: qsTr("The name the drive shows in file managers")
                status: Kirigami.MessageType.Error
                statusMessage: root.problem
                onAccepted: if (root.canFormat) confirmDialog.open()
            }

            FormCard.FormDelegateSeparator {}

            FormCard.FormSwitchDelegate {
                id: eraseSwitch
                text: qsTr("Erase everything first")
                description: qsTr("Overwrites the whole drive with zeros, so deleted files can't be recovered. Slow: use it for a drive you're giving away.")
            }
        }

        FormCard.FormSectionText {
            visible: root.backend.busy && root.backend.step !== ""
            text: root.backend.step
        }

        FormCard.FormCard {
            _cornerRadius: cardWidthRestricted ? root.cardRadius : 0
            Layout.topMargin: Kirigami.Units.largeSpacing

            FormCard.FormButtonDelegate {
                text: qsTr("Format…")
                description: root.drive !== null
                             ? qsTr("Erases %1 (%2) and formats it as %3").arg(root.drive.name).arg(root.drive.size).arg(root.filesystem.name.split(" (")[0])
                             : qsTr("Choose a drive first")
                icon.name: "edit-delete-shred"
                enabled: root.canFormat
                onClicked: confirmDialog.open()
            }
        }

        FormCard.FormSectionText {
            text: root.backend.appName + " " + root.backend.version + " · " + qsTr("part of Chameleon Tweaks")
        }
    }

    Kirigami.PromptDialog {
        id: confirmDialog
        objectName: "confirmDialog"

        title: root.drive !== null ? qsTr("Erase %1?").arg(root.drive.name) : ""
        subtitle: root.drive === null ? "" :
            qsTr("Everything on %1 (%2, %3) will be deleted%4. It will be formatted as %5%6.")
                .arg(root.drive.name).arg(root.drive.size).arg(root.drive.device)
                .arg(root.drive.names !== "" ? qsTr(", including %1").arg(root.drive.names) : "")
                .arg(root.filesystem.name.split(" (")[0])
                .arg(eraseSwitch.checked ? qsTr(" after overwriting the whole drive (this takes a long time)") : "")
        dialogType: Kirigami.PromptDialog.Warning
        standardButtons: Kirigami.Dialog.Cancel
        customFooterActions: [
            Kirigami.Action {
                text: qsTr("Erase and Format")
                icon.name: "edit-delete-shred"
                onTriggered: {
                    confirmDialog.close();
                    banner.visible = false;
                    root.backend.format(root.drive.path, root.filesystem.key, nameField.text, eraseSwitch.checked);
                }
            }
        ]
    }
}
