pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls.Basic

// Real microphones, and below them the inputs that other programs make.
Panel {
    id: list

    required property var microphones
    property bool opened: false
    readonly property var real: microphones.real
    readonly property var made: microphones.virtual
    readonly property bool open: opened || real.length === 0 || made.some(m => m.chosen)
    // A row asks once more before it goes, when its microphone was pulled out.
    readonly property var gone: ({
            chosen: false,
            index: -1,
            kind: null,
            label: ""
        })
    readonly property bool noneChosen: !real.some(m => m.chosen) && !made.some(m => m.chosen)

    signal chosen(int index)

    // Arrows move the choice, as in every list of which only one can be chosen.
    function step(by: int) {
        const all = real.concat(open ? made : []);
        const now = all.findIndex((_, i) => row(i).activeFocus);
        const next = (now + by + all.length) % all.length;
        row(next).forceActiveFocus(Qt.TabFocusReason);
        chosen(all[next].index);
    }

    function row(index: int): Item {
        return index < real.length ? realRows.itemAt(index) : madeRows.itemAt(index - real.length);
    }

    Accessible.name: "Microphone"
    Accessible.role: Accessible.Grouping
    implicitHeight: rows.height + 2 * Theme.px(4)

    Column {
        id: rows

        width: parent.width - 2 * Theme.px(4)
        x: Theme.px(4)
        y: Theme.px(4)

        Column {
            width: parent.width

            Keys.onDownPressed: list.step(1)
            Keys.onUpPressed: list.step(-1)

            Repeater {
                id: realRows

                model: list.real.length

                MicrophoneItem {
                    required property int index

                    focusPolicy: microphone.chosen || (list.noneChosen && index === 0) ? Qt.StrongFocus : Qt.ClickFocus
                    microphone: list.real[index] ?? list.gone
                    width: rows.width

                    onClicked: list.chosen(microphone.index)
                }
            }
        }

        Item {
            height: Theme.px(9)
            visible: list.real.length > 0 && list.made.length > 0
            width: parent.width

            Rectangle {
                color: Theme.line
                height: 1
                width: parent.width - 2 * Theme.px(12)
                x: Theme.px(12)
                y: Theme.px(4)
            }
        }

        AbstractButton {
            id: fold

            Accessible.expandable: true
            Accessible.expanded: list.open
            Accessible.name: heading.text
            Accessible.role: Accessible.Button
            implicitHeight: Math.max(Theme.px(38), heading.height + Theme.px(8))
            visible: list.made.length > 0
            width: parent.width

            background: Rectangle {
                color: fold.hovered ? Theme.raised : "transparent"
                radius: Theme.radius
            }
            contentItem: Item {
                Icon {
                    id: arrow

                    anchors.verticalCenter: parent.verticalCenter
                    color: Theme.ink2
                    name: list.open ? "down" : "right"
                    x: Theme.px(12)
                }

                Words {
                    id: heading

                    anchors.left: arrow.right
                    anchors.leftMargin: Theme.px(12)
                    anchors.right: parent.right
                    anchors.verticalCenter: parent.verticalCenter
                    text: `${list.made.length} virtual microphone${list.made.length === 1 ? "" : "s"}`
                }
            }

            Keys.onEnterPressed: click()
            Keys.onReturnPressed: click()
            onClicked: list.opened = !list.open

            FocusRing {
                shown: fold.visualFocus
            }
        }

        Column {
            visible: list.open
            width: parent.width

            Keys.onDownPressed: list.step(1)
            Keys.onUpPressed: list.step(-1)

            Repeater {
                id: madeRows

                model: list.made.length

                MicrophoneItem {
                    required property int index

                    focusPolicy: microphone.chosen || (list.noneChosen && list.real.length === 0 && index === 0) ? Qt.StrongFocus : Qt.ClickFocus
                    isVirtual: true
                    microphone: list.made[index] ?? list.gone
                    width: rows.width

                    onClicked: list.chosen(microphone.index)
                }
            }
        }
    }
}
