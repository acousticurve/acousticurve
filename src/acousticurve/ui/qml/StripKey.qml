import QtQuick

Flow {
    spacing: Theme.px(20)

    Row {
        spacing: Theme.px(7)

        Rectangle {
            anchors.verticalCenter: loud.verticalCenter
            color: Theme.data
            height: Theme.px(12)
            radius: 2
            width: height
        }

        Small {
            id: loud

            text: "Loudness: taller is louder"
        }
    }

    Row {
        spacing: Theme.px(7)

        StripedBar {
            anchors.verticalCenter: hums.verticalCenter
            height: Theme.px(12)
            period: 3.5
            width: height
        }

        Small {
            id: hums

            text: "Hums"
        }
    }

    Row {
        spacing: Theme.px(7)

        DashedBar {
            anchors.verticalCenter: quiet.verticalCenter
            closed: true
            height: Theme.px(12)
            width: height
        }

        Small {
            id: quiet

            text: "Too quiet to hear in your room"
        }
    }
}
