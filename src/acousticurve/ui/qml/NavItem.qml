import QtQuick
import QtQuick.Controls.Basic

AbstractButton {
    id: item

    property bool current: false
    property bool done: false
    property bool low: false
    // A test goes on there.
    property bool running: false
    property string sign: ""

    Accessible.name: [text, running ? "running" : "", current ? "open now" : done ? "done" : ""].filter(t => t).join(", ")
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
                radius: width / 2
                visible: item.sign === "" && (item.current || !item.done)
                width: Theme.px(item.current || item.running ? 10 : 8)

                SequentialAnimation on opacity {
                    alwaysRunToEnd: true
                    loops: Animation.Infinite
                    running: item.running && Theme.motion

                    NumberAnimation {
                        duration: 1200
                        easing.type: Easing.InOutSine
                        to: 0.35
                    }
                    NumberAnimation {
                        duration: 1200
                        easing.type: Easing.InOutSine
                        to: 1
                    }
                }
            }
        }

        Words {
            id: label

            anchors.left: mark.right
            anchors.leftMargin: Theme.px(10)
            anchors.right: badge.visible ? badge.left : parent.right
            anchors.verticalCenter: parent.verticalCenter
            color: !item.enabled && !item.current ? Theme.ink3 : item.current || item.hovered ? Theme.ink : Theme.ink2
            strong: item.current || item.running
            text: item.text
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
            visible: item.running
            width: implicitWidth
        }
    }

    Keys.onEnterPressed: click()
    Keys.onReturnPressed: click()

    FocusRing {
        shown: item.visualFocus
    }
}
