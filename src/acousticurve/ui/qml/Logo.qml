import QtQuick

Item {
    id: logo

    implicitHeight: Theme.px(20)
    implicitWidth: Theme.px(24)

    Repeater {
        model: [7, 11, 20, 13, 16]

        Rectangle {
            required property int index
            required property int modelData

            color: index === 2 ? Theme.hum : Theme.data
            height: modelData / 20 * logo.height
            radius: 1
            width: 0.15 * logo.width
            x: index * 0.2125 * logo.width
            y: logo.height - height
        }
    }
}
