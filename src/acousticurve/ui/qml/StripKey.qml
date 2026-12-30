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

            text: "Taller bars are louder"
        }
    }

    Row {
        spacing: Theme.px(7)

        Column {
            anchors.verticalCenter: twice.verticalCenter
            spacing: Theme.px(5)

            Repeater {
                model: 2

                Rectangle {
                    color: Theme.control
                    height: 1
                    width: Theme.px(14)
                }
            }
        }

        Small {
            id: twice

            text: "Each line up is 10 dB more, which sounds about twice as loud"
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

            text: "Masked by background noise"
        }
    }
}
