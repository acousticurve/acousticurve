pragma ComponentBehavior: Bound

import QtQuick

// What the bands and marks of the chart of temperatures mean.
Flow {
    id: key

    required property var entries

    Repeater {
        model: key.entries.length

        Row {
            id: entry

            required property int index
            readonly property var value: key.entries[index] ?? ({
                    "kind": "fan",
                    "text": ""
                })
            readonly property bool isBand: ["full speed", "off", "fan"].includes(value.kind)

            rightPadding: Theme.px(16)
            spacing: Theme.px(7)

            HeatBand {
                anchors.verticalCenter: words.verticalCenter
                height: Theme.px(12)
                kind: entry.value.kind
                visible: entry.isBand
                width: Theme.px(16)
            }

            Icon {
                anchors.verticalCenter: words.verticalCenter
                color: Theme.humtext
                name: "warn"
                size: 14
                visible: entry.value.kind === "guard"
            }

            Rectangle {
                anchors.verticalCenter: words.verticalCenter
                color: Theme.ink2
                height: Theme.px(14)
                visible: entry.value.kind === "break"
                width: 2
            }

            Small {
                id: words

                text: entry.value.text
            }
        }
    }
}
