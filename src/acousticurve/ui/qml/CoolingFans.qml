pragma ComponentBehavior: Bound

import QtQuick

// What each fan does for the temperatures, a row for each.
Panel {
    id: panel

    required property var fans

    implicitHeight: rows.height

    Column {
        id: rows

        width: parent.width

        Repeater {
            model: panel.fans.length

            Item {
                id: row

                required property int index
                readonly property var fan: panel.fans[index] ?? ({
                        "name": "",
                        "message": {
                            "mark": "",
                            "fact": "",
                            "text": ""
                        }
                    })

                height: Math.max(name.height, words.height) + 2 * Theme.px(9)
                width: rows.width

                Rectangle {
                    color: Theme.line
                    height: 1
                    visible: row.index > 0
                    width: parent.width
                }

                Words {
                    id: name

                    strong: true
                    text: row.fan.name
                    width: Theme.px(row.width < 720 ? 176 : 240)
                    x: Theme.px(16)
                    y: Theme.px(9)
                }

                Statement {
                    id: words

                    anchors.left: name.right
                    anchors.leftMargin: Theme.px(16)
                    anchors.right: parent.right
                    anchors.rightMargin: Theme.px(16)
                    ink: Theme.ink2
                    message: row.fan.message
                    y: name.y
                }
            }
        }
    }
}
