import QtQuick
import QtQuick.Controls.Basic

Button {
    id: push

    // "primary" for a page's one main button, "stop", "plain", or a usual one.
    property string look: ""
    property string sign: ""
    readonly property bool tall: look === "primary" || look === "stop"
    readonly property color ink: !enabled ? Theme.ink3 : look === "primary" ? Theme.onaccent : look === "stop" ? Theme.danger : Theme.ink

    Accessible.name: text
    implicitHeight: Math.max(Theme.px(tall ? 40 : 36), label.implicitHeight + Theme.px(8))
    implicitWidth: Math.ceil(row.implicitWidth) + 2 * Theme.px(tall ? 20 : look === "plain" ? 12 : 16)
    padding: 0

    background: Rectangle {
        border.color: !push.enabled && push.look !== "plain" ? Theme.line : push.look === "primary" ? Theme.accent : push.look === "stop" ? Theme.danger : Theme.control
        border.width: push.look === "plain" ? 0 : 1
        color: {
            if (push.look === "primary")
                return !push.enabled ? Theme.raised : push.hovered ? Qt.lighter(Theme.accent, 1.08) : Theme.accent;
            if (push.hovered && push.enabled)
                return push.look === "stop" ? Theme.dangerwash : Theme.raised;
            return "transparent";
        }
        radius: Theme.radius
    }
    contentItem: Item {
        Row {
            id: row

            anchors.centerIn: parent
            spacing: Theme.px(8)

            Icon {
                anchors.verticalCenter: parent.verticalCenter
                color: push.ink
                name: push.sign
                visible: push.sign !== ""
            }

            Words {
                id: label

                anchors.verticalCenter: parent.verticalCenter
                color: push.ink
                strong: true
                text: push.text
                wrapMode: Text.NoWrap
            }
        }
    }

    Keys.onEnterPressed: click()
    Keys.onReturnPressed: click()

    FocusRing {
        shown: push.visualFocus
    }

    HoverHandler {
        cursorShape: Qt.PointingHandCursor
    }
}
