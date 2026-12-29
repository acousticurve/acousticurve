import QtQuick

// What the lines and bands of the charts of curves mean.
Flow {
    id: key

    required property bool now
    required property bool hums

    spacing: Theme.px(20)

    Row {
        spacing: Theme.px(7)

        Rectangle {
            anchors.verticalCenter: made.verticalCenter
            color: Theme.data
            height: 3
            width: Theme.px(18)
        }

        Small {
            id: made

            text: "New curve"
        }
    }

    Row {
        spacing: Theme.px(7)
        visible: key.now

        Rectangle {
            anchors.verticalCenter: old.verticalCenter
            color: Theme.control
            height: 2
            width: Theme.px(18)
        }

        Small {
            id: old

            text: "Your curve now, at the temperature that it follows"
        }
    }

    Row {
        spacing: Theme.px(7)
        visible: key.hums

        Rectangle {
            anchors.verticalCenter: skipped.verticalCenter
            border.color: Theme.hum
            border.width: 1
            color: Theme.humwash
            height: Theme.px(12)
            width: Theme.px(18)
        }

        Small {
            id: skipped

            text: "Skipped speeds"
        }
    }
}
