pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Shapes

// What the microphone heard, in a picture to share: the fans at full speed over the room.
Item {
    id: curves

    required property var sound
    required property CardColours colours
    property int plotHeight: 300

    function across(hz: real): real {
        return Math.log(hz / 20) / Math.log(1000) * width;
    }

    component Line: Shape {
        id: one

        required property var points
        required property color ink
        property real pen: 4

        height: curves.plotHeight
        preferredRendererType: Shape.CurveRenderer
        width: curves.width

        ShapePath {
            capStyle: ShapePath.RoundCap
            fillColor: "transparent"
            joinStyle: ShapePath.RoundJoin
            scale: Qt.size(one.width, one.height)
            strokeColor: one.ink
            strokeWidth: one.pen

            PathPolyline {
                path: one.points
            }
        }
    }

    implicitHeight: legend.height + 14 + plotHeight + 48

    Row {
        id: legend

        spacing: 14

        Rectangle {
            anchors.verticalCenter: parent.verticalCenter
            color: curves.colours.data
            height: 5
            width: 40
        }

        CardWords {
            color: curves.colours.ink
            rightPadding: 30
            text: "Fans at full speed"
            wrapMode: Text.NoWrap
        }

        Rectangle {
            anchors.verticalCenter: parent.verticalCenter
            color: curves.colours.ink2
            height: 3
            width: 40
        }

        CardWords {
            color: curves.colours.ink
            text: "Background noise"
            wrapMode: Text.NoWrap
        }
    }

    Item {
        height: curves.plotHeight
        width: parent.width
        y: legend.height + 14

        Repeater {
            model: [100, 1000, 10000]

            Rectangle {
                id: pitch

                required property int modelData

                color: curves.colours.line
                height: curves.plotHeight
                width: 2
                x: Math.round(curves.across(modelData))

                CardWords {
                    anchors.horizontalCenter: parent.horizontalCenter
                    color: curves.colours.ink2
                    text: pitch.modelData >= 1000 ? `${pitch.modelData / 1000}\u00a0kHz` : `${pitch.modelData}\u00a0Hz`
                    wrapMode: Text.NoWrap
                    y: curves.plotHeight + 6
                }
            }
        }

        Line {
            ink: curves.colours.data
            points: curves.sound.now.line
        }

        Line {
            ink: curves.colours.ink2
            pen: 2.5
            points: curves.sound.peaks.line
        }

        Rectangle {
            color: curves.colours.control
            height: 2
            width: parent.width
            y: curves.plotHeight
        }
    }
}
