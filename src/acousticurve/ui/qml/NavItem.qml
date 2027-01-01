import QtQuick
import QtQuick.Controls.Basic

AbstractButton {
    id: item

    // What is wrong there. It takes the place of the name.
    property string alert: ""
    property bool current: false
    property bool done: false
    property bool low: false
    // A test goes on there.
    property bool running: false
    property string sign: ""

    Accessible.name: [text, running ? "running" : "", alert, current ? "open now" : done ? "done" : ""].filter(t => t).join(", ")
    Accessible.role: Accessible.Button
    implicitHeight: Math.max(Theme.px(low ? 30 : 36), label.implicitHeight + Theme.px(low ? 4 : 8))

    background: Rectangle {
        color: item.current ? Theme.wash : item.hovered && item.enabled ? Theme.raised : "transparent"
        radius: Theme.radius
    }
    contentItem: Item {
        Item {
            id: mark

            height: width
            width: Theme.px(20)
            x: Theme.px(8)
            y: (parent.height - height) / 2

            Icon {
                anchors.centerIn: parent
                color: item.sign !== "" ? label.color : Theme.accent
                name: item.sign !== "" ? item.sign : "tick"
                size: 18
                visible: item.sign !== "" || (item.done && !item.current)
            }

            Rectangle {
                anchors.centerIn: parent
                border.color: item.current || item.running ? Theme.accent : Theme.ink3
                border.pixelAligned: false
                border.width: 1.5
                color: item.current || item.running ? Theme.accent : "transparent"
                height: width
                opacity: beat.low ? 0.35 : 1
                radius: width / 2
                visible: item.sign === "" && (item.current || !item.done)
                width: Theme.px(item.current || item.running ? 10 : 8)

                Beat {
                    id: beat

                    running: item.running && Theme.motion
                }
            }
        }

        Words {
            id: label

            anchors.left: mark.right
            anchors.leftMargin: Theme.px(10)
            anchors.right: badge.visible ? badge.left : parent.right
            anchors.verticalCenter: parent.verticalCenter
            color: item.alert !== "" ? Theme.humtext : !item.enabled && !item.current ? Theme.ink3 : item.current || item.hovered ? Theme.ink : Theme.ink2
            strong: item.current || item.running || item.alert !== ""
            text: item.alert || item.text
        }

        Small {
            id: badge

            Accessible.ignored: true
            anchors.right: parent.right
            anchors.rightMargin: Theme.px(8)
            anchors.verticalCenter: parent.verticalCenter
            color: Theme.accent
            strong: true
            text: "Running"
            // Else the dot says it, rather than that the name breaks within a word.
            visible: item.running && mark.x + mark.width + label.implicitWidth + implicitWidth + 3 * Theme.px(10) <= item.width
            width: implicitWidth
        }
    }

    Keys.onEnterPressed: click()
    Keys.onReturnPressed: click()

    FocusRing {
        shown: item.visualFocus
    }
}
