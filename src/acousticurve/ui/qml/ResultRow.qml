import QtQuick

Item {
    id: row

    required property var result
    property bool first: false
    readonly property var icons: ({
            "hums": "wave",
            "pulses": "pulse",
            "fine": "check"
        })
    readonly property bool narrow: width < 720

    signal opened

    implicitHeight: Math.max(words.height, bars.height) + Theme.px(22)

    Rectangle {
        color: Theme.line
        height: 1
        visible: !row.first
        width: parent.width
    }

    Icon {
        id: mark

        color: row.result.verdict === "fine" ? Theme.ok : row.icons[row.result.verdict] ? Theme.humtext : Theme.ink2
        name: row.icons[row.result.verdict] ?? "info"
        x: Theme.px(16)
        y: words.y + Theme.px(2)
    }

    Column {
        id: words

        anchors.left: mark.right
        anchors.leftMargin: Theme.px(10)
        anchors.right: bars.left
        anchors.rightMargin: Theme.px(row.narrow ? 20 : 32)
        y: (parent.height - height) / 2

        Heading {
            text: row.result.title
            width: parent.width
        }

        Gap {
            size: 4
        }

        // The answer about the hum, then the one about loudness.
        Words {
            Accessible.name: [row.result.text, row.result.loudness].filter(t => t).join(" ")
            color: Theme.ink2
            text: `${Theme.plain(Theme.whole(row.result.text))} <font color="${Theme.ink}">${Theme.plain(Theme.whole(row.result.loudness))}</font>`
            textFormat: Text.StyledText
            width: parent.width
        }

        Gap {
            size: 8
        }

        LinkButton {
            Accessible.name: `${text}: ${row.result.title}`
            sign: "right"
            text: row.result.link
            visible: text !== ""

            onClicked: row.opened()
        }
    }

    Strip {
        id: bars

        anchors.right: parent.right
        anchors.rightMargin: Theme.px(row.narrow ? 16 : 24)
        tagged: true
        value: row.result.strip
        visible: row.result.strip.bars.length > 0
        width: row.narrow ? Theme.px(272) : Math.max(Theme.px(384), (parent.width - Theme.px(72)) * 0.474)
        y: (parent.height - height) / 2
    }
}
