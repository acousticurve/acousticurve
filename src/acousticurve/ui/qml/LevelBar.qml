pragma ComponentBehavior: Bound

import QtQuick

Item {
    id: bar

    property real level: 0
    // Below 0 while there is none.
    property real highest: -1
    readonly property int steps: 48
    readonly property real gap: 3

    Accessible.name: "Microphone level"
    Accessible.role: Accessible.Indicator
    implicitHeight: Theme.px(24)

    Repeater {
        model: bar.steps

        Rectangle {
            required property int index

            color: index === Math.round(bar.highest * bar.steps) ? Theme.accent : index < Math.round(bar.level * bar.steps) ? Theme.data : Theme.line
            height: bar.height
            radius: 2
            width: (bar.width - (bar.steps - 1) * bar.gap) / bar.steps
            x: index * (width + bar.gap)
        }
    }
}
