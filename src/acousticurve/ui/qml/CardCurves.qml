pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Shapes

// What the microphone heard, in a picture to share: the fans at full speed over the room.
Item {
    id: curves

    required property var sound
    required property CardColours colours
    property int plotHeight: 300
    readonly property var loud: line(sound.freqs, sound.now_db)
    readonly property var room: line(sound.peak_freqs, sound.peak_db)

    function across(hz: real): real {
        return Math.log(hz / 20) / Math.log(1000) * width;
    }

    function line(freqs: var, levels: var): var {
        const [low, high] = sound.limits;
        const points = [];
        for (let i = 0; i < freqs.length; i++)
            points.push(Qt.point(across(freqs[i]), (1 - Math.max(0, Math.min(1, (levels[i] - low) / (high - low)))) * plotHeight));
        return points;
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
            text: "The room, with them off"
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
            points: curves.loud
        }

        Line {
            ink: curves.colours.ink2
            pen: 2.5
            points: curves.room
        }

        Rectangle {
            color: curves.colours.control
            height: 2
            width: parent.width
            y: curves.plotHeight
        }
    }
}
