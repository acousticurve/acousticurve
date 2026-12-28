import QtQuick

Item {
    id: row

    required property var need
    property bool first: false
    readonly property var labels: ({
            "try-again": "Try again",
            "get-fancontrol": "Get FanControl"
        })
    readonly property var icons: ({
            "good": "check",
            "problem": "warn",
            "unknown": "info"
        })

    signal pressed
    signal retried

    implicitHeight: Math.max(Theme.px(56), finding.height + 2 * Theme.px(12))

    Rectangle {
        color: Theme.line
        height: 1
        visible: !row.first
        width: parent.width
    }

    Icon {
        id: mark

        anchors.verticalCenter: parent.verticalCenter
        color: row.need.message.mark === "good" ? Theme.ok : row.need.message.mark === "problem" ? Theme.humtext : Theme.ink2
        name: row.icons[row.need.message.mark] ?? ""
        x: Theme.px(16)
    }

    Words {
        id: name

        anchors.verticalCenter: parent.verticalCenter
        strong: true
        text: row.need.name
        width: Theme.px(row.width < 720 ? 112 : 144)
        x: Theme.px(52)
    }

    Column {
        id: finding

        anchors.left: name.right
        anchors.leftMargin: Theme.px(12)
        anchors.right: buttons.visible ? buttons.left : parent.right
        anchors.rightMargin: Theme.px(16)
        anchors.verticalCenter: parent.verticalCenter

        Statement {
            ink: row.need.message.mark === "problem" ? Theme.ink : Theme.ink2
            message: ({
                    "mark": "none",
                    "fact": row.need.message.fact,
                    "text": row.need.message.text
                })
            width: parent.width
        }

        Small {
            text: row.need.help
            visible: text !== ""
            width: parent.width
        }
    }

    Row {
        id: buttons

        anchors.right: parent.right
        anchors.rightMargin: Theme.px(16)
        anchors.verticalCenter: parent.verticalCenter
        spacing: Theme.px(8)
        visible: row.need.button !== ""

        Push {
            text: "Try again"
            visible: row.need.can_retry

            onClicked: row.retried()
        }

        Push {
            text: row.labels[row.need.button] ?? ""

            onClicked: row.pressed()
        }
    }
}
