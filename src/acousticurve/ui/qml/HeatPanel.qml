pragma ComponentBehavior: Bound

import QtQuick

// How warm the parts of the PC are, and the limit of each.
Column {
    id: panel

    required property var heat
    property string title: "How hot your PC was"
    // What the limits mean, under the title.
    property string text: ""
    readonly property var groups: [...new Set(heat.map(part => part.group))]

    Gap {}

    Heading {
        text: panel.title
    }

    Gap {
        size: 4
        visible: about.visible
    }

    Words {
        id: about

        color: Theme.ink2
        text: panel.text
        visible: text !== ""
        width: parent.width
    }

    Gap {
        size: 12
    }

    Panel {
        height: parts.height + 2 * Theme.px(16)
        width: parent.width

        Column {
            id: parts

            spacing: Theme.px(16)
            width: parent.width - 2 * Theme.px(16)
            x: Theme.px(16)
            y: Theme.px(16)

            Repeater {
                model: panel.groups.length

                Column {
                    id: group

                    required property int index
                    readonly property string kind: panel.groups[index] ?? ""
                    readonly property var members: panel.heat.filter(part => part.group === kind)

                    spacing: Theme.px(12)
                    width: parts.width

                    Words {
                        strong: true
                        text: group.kind
                        visible: text !== ""
                        width: parent.width
                    }

                    Grid {
                        id: grid

                        columnSpacing: Theme.px(32)
                        columns: 3
                        rowSpacing: Theme.px(16)
                        width: parent.width

                        Repeater {
                            model: group.members.length

                            HeatPart {
                                required property int index

                                value: group.members[index] ?? ({})
                                width: (grid.width - 2 * grid.columnSpacing) / 3
                            }
                        }
                    }
                }
            }
        }
    }
}
