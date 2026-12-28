pragma ComponentBehavior: Bound

import QtQuick

Item {
    id: row

    required property var cells
    required property var header
    property bool heading: false

    // Every value with what it is, since a screen reader reads one row at a time.
    Accessible.name: cells.map((cell, i) => !cell ? "" : heading ? cell : `${header[i]}: ${cell}`).filter(t => t).join(", ")
    Accessible.role: Accessible.Row
    implicitHeight: Theme.type(22) + 2 * Theme.px(5)

    Rectangle {
        color: Theme.line
        height: 1
        visible: !row.heading
        width: parent.width
    }

    Repeater {
        model: row.cells

        Words {
            required property int index
            required property string modelData

            Accessible.ignored: true
            font.features: ({
                    "tnum": 1
                })
            horizontalAlignment: index === 0 ? Text.AlignLeft : Text.AlignRight
            leftPadding: Theme.px(12)
            rightPadding: Theme.px(12)
            strong: row.heading
            text: modelData
            width: row.width / row.cells.length
            wrapMode: Text.NoWrap
            x: index * width
            y: Theme.px(5)
        }
    }
}
