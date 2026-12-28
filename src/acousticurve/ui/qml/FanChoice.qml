import QtQuick

TickRow {
    id: row

    required property var fan
    readonly property bool measured: fan.percent !== undefined && fan.percent !== null
    readonly property string percent: measured ? `${Math.round(fan.percent)} %` : ""

    Accessible.description: [percent, fan.speed].filter(t => t).join(", ")
    inner: name.height + 2 * Theme.px(8)
    text: fan.name ?? ""
    ticked: fan.ticked ?? false

    Words {
        id: name

        anchors.left: parent.left
        anchors.leftMargin: Theme.px(52)
        anchors.right: speeds.left
        anchors.rightMargin: Theme.px(16)
        anchors.verticalCenter: parent.verticalCenter
        strong: true
        text: row.text
    }

    Row {
        id: speeds

        anchors.right: parent.right
        anchors.rightMargin: Theme.px(16)
        anchors.verticalCenter: parent.verticalCenter

        Track {
            anchors.verticalCenter: parent.verticalCenter
            filled: row.measured ? row.fan.percent / 100 : 0
            visible: row.measured
            width: Theme.px(114)
        }

        Words {
            color: Theme.ink2
            font.features: ({
                    "tnum": 1
                })
            horizontalAlignment: Text.AlignRight
            text: row.percent
            width: Theme.type(46)
        }

        Words {
            color: Theme.ink2
            font.features: ({
                    "tnum": 1
                })
            horizontalAlignment: Text.AlignRight
            text: row.fan.speed ?? ""
            width: Theme.type(88)
        }
    }
}
