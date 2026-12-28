pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Dialogs

// Covers the window while people save a report for somebody who helps.
Rectangle {
    id: veil

    required property var actions
    required property var desktop
    required property var report
    readonly property bool done: report.state === "saved"
    readonly property string spoken: visible ? dialog.Accessible.name : ""

    color: Qt.alpha(Theme.rail, 0.72)

    onSpokenChanged: {
        if (spoken === "")
            return;
        dialog.Accessible.announce(spoken, Accessible.Polite);
        main.forceActiveFocus(Qt.OtherFocusReason);
    }

    MouseArea {
        anchors.fill: parent
        hoverEnabled: true
    }

    Panel {
        id: dialog

        Accessible.name: [veil.report.title, veil.report.text, ...veil.report.parts, veil.report.note].filter(text => text !== "").join(" ")
        Accessible.role: Accessible.Dialog
        anchors.centerIn: parent
        height: words.height + 2 * Theme.px(24)
        width: Theme.px(480)

        Column {
            id: words

            width: parent.width - 2 * Theme.px(24)
            x: Theme.px(24)
            y: Theme.px(24)

            Heading {
                text: veil.report.title
                width: parent.width
            }

            Gap {
                size: 12
                visible: veil.report.text !== ""
            }

            Words {
                color: Theme.ink2
                text: veil.report.text
                visible: text !== ""
                width: parent.width
            }

            Gap {
                size: 16
                visible: veil.report.parts.length > 0
            }

            Words {
                strong: true
                text: "What it contains"
                visible: veil.report.parts.length > 0
                width: parent.width
            }

            Repeater {
                model: veil.report.parts.length

                Item {
                    id: part

                    required property int index

                    height: about.height + Theme.px(8)
                    width: words.width

                    Rectangle {
                        color: Theme.ink2
                        height: width
                        radius: width / 2
                        width: Theme.px(4)
                        x: Theme.px(4)
                        y: about.y + Theme.px(9)
                    }

                    Words {
                        id: about

                        text: veil.report.parts[part.index] ?? ""
                        width: parent.width - x
                        x: Theme.px(18)
                        y: Theme.px(8)
                    }
                }
            }

            Gap {
                size: 12
                visible: veil.report.note !== ""
            }

            Words {
                text: veil.report.note
                visible: text !== ""
                width: parent.width
            }

            Gap {
                size: 20
            }

            Row {
                anchors.right: parent.right
                spacing: Theme.px(12)

                Push {
                    anchors.verticalCenter: parent.verticalCenter
                    text: veil.done ? "Close" : "Cancel"

                    onClicked: veil.actions.close_report()
                }

                Push {
                    id: main

                    enabled: veil.report.state !== "saving"
                    look: "primary"
                    text: veil.done ? "Open folder" : veil.report.state === "failed" ? "Choose another folder" : "Choose where to save it"

                    // Nothing has the keyboard while it is off.
                    onEnabledChanged: {
                        if (enabled && veil.visible)
                            forceActiveFocus(Qt.OtherFocusReason);
                    }
                    onClicked: {
                        if (veil.done)
                            veil.desktop.show_file(veil.report.file);
                        else
                            files.active = true;
                    }
                }
            }
        }
    }

    Loader {
        id: files

        active: false

        sourceComponent: FileDialog {
            defaultSuffix: "zip"
            fileMode: FileDialog.SaveFile
            nameFilters: ["Zip files (*.zip)"]
            selectedFile: veil.desktop.in_downloads(veil.report.name)
            title: "Save a report"

            Component.onCompleted: open()
            onAccepted: {
                veil.actions.save_report(selectedFile);
                files.active = false;
            }
            onRejected: files.active = false
        }
    }
}
