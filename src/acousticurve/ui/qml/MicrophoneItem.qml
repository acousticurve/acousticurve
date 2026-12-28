import QtQuick
import QtQuick.Controls.Basic

AbstractButton {
    id: item

    required property var microphone
    property bool isVirtual: false

    Accessible.checkable: true
    Accessible.checked: microphone.chosen
    Accessible.name: isVirtual ? `${microphone.label}, virtual` : microphone.label
    Accessible.role: Accessible.RadioButton
    implicitHeight: Math.max(Theme.px(38), label.height + Theme.px(8))

    background: Rectangle {
        border.color: Theme.accent
        border.pixelAligned: false
        border.width: item.microphone.chosen ? 1.5 : 0
        color: item.microphone.chosen ? Theme.wash : item.hovered ? Theme.raised : "transparent"
        radius: Theme.radius
    }
    contentItem: Item {
        Icon {
            id: mark

            anchors.verticalCenter: parent.verticalCenter
            color: item.microphone.chosen ? Theme.accent : Theme.ink2
            name: item.isVirtual ? "virtual" : item.microphone.kind ?? "desk"
            x: Theme.px(12)
        }

        Words {
            id: label

            anchors.left: mark.right
            anchors.leftMargin: Theme.px(12)
            anchors.right: tag.left
            anchors.rightMargin: Theme.px(8)
            anchors.verticalCenter: parent.verticalCenter
            strong: item.microphone.chosen
            text: item.microphone.label
        }

        Small {
            id: tag

            anchors.right: parent.right
            anchors.rightMargin: Theme.px(12)
            anchors.verticalCenter: parent.verticalCenter
            text: item.isVirtual ? "Virtual" : ""
        }
    }

    Keys.onEnterPressed: click()
    Keys.onReturnPressed: click()

    FocusRing {
        shown: item.visualFocus
    }
}
