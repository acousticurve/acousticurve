pragma ComponentBehavior: Bound

import QtQuick

PageFrame {
    id: page

    required property var shown
    required property var actions
    readonly property var fan: shown.fan
    property bool tableOpen: false

    goBack: () => actions.back()
    opening: title

    LinkButton {
        sign: "back"
        text: "All fans"

        onClicked: page.actions.back()
    }

    Gap {
        size: 12
    }

    Title {
        id: title

        text: page.fan.title
    }

    Gap {
        size: 8
    }

    Lead {
        Accessible.name: page.fan.text
        text: Theme.whole(page.fan.text)
    }

    Gap {
        size: 8
        visible: page.fan.loudness !== ""
    }

    Lead {
        Accessible.name: page.fan.loudness
        color: Theme.ink
        text: Theme.whole(page.fan.loudness)
        visible: text !== ""
    }

    Gap {}

    Panel {
        height: todo.height + 2 * Theme.px(16)
        visible: page.fan.actions.length > 0
        width: parent.width

        Column {
            id: todo

            spacing: Theme.px(4)
            width: parent.width - 2 * Theme.px(16)
            x: Theme.px(16)
            y: Theme.px(16)

            Heading {
                bottomPadding: Theme.px(8)
                text: "What to do"
            }

            Repeater {
                model: page.fan.actions.length

                Row {
                    id: action

                    required property int index
                    readonly property bool numbered: page.fan.actions.length > 1

                    width: todo.width

                    Words {
                        id: number

                        text: `${action.index + 1}.`
                        visible: action.numbered
                        width: Theme.type(20)
                    }

                    Words {
                        Accessible.name: page.fan.actions[action.index] ?? ""
                        text: Theme.whole(page.fan.actions[action.index] ?? "")
                        width: parent.width - (action.numbered ? number.width : 0)
                    }
                }
            }
        }
    }

    Gap {
        size: 16
        visible: page.fan.actions.length > 0
    }

    LoudnessChart {
        objectName: "fan.loudness"
        fan: page.fan
        visible: page.fan.points.length > 0
        width: parent.width
    }

    Gap {
        visible: page.fan.notes.length > 0
    }

    Column {
        spacing: Theme.px(8)
        width: parent.width

        Repeater {
            model: page.fan.notes.length

            Statement {
                required property int index

                ink: Theme.ink2
                message: page.fan.notes[index]
                width: page.columnWidth
            }
        }
    }

    Gap {
        visible: page.fan.table.length > 0
    }

    LinkButton {
        Accessible.expandable: true
        Accessible.expanded: page.tableOpen
        sign: page.tableOpen ? "down" : "right"
        text: "Show all values"
        visible: page.fan.table.length > 0

        onClicked: page.tableOpen = !page.tableOpen
    }

    Gap {
        size: 12
        visible: page.tableOpen
    }

    Column {
        id: table

        Accessible.name: "All values"
        Accessible.role: Accessible.Table
        visible: page.tableOpen
        width: parent.width

        Repeater {
            model: page.fan.table.length + 1

            TableRow {
                required property int index

                cells: (heading ? page.fan.header : page.fan.table[index - 1]) ?? []
                header: page.fan.header
                heading: index === 0
                width: table.width
            }
        }
    }
}
