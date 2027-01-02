pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Shapes

// The sound of this moment by pitch, and the highest it has been.
Panel {
    id: chart

    required property var live
    property string name: "Live frequency spectrum."
    property string first: "Now"
    property string second: "Highest so far"
    property bool canClear: true
    // Of a third line, if there is one.
    property string third: ""
    property real highest: Math.max(Theme.px(300), Math.min(Theme.px(440), windowHeight - Theme.px(420)))
    readonly property real windowHeight: Window.height
    readonly property var labels: placed()
    // For names of tones, above the curves.
    property int rows: 3
    readonly property real rowHeight: Theme.type(19)

    signal cleared

    function across(hz: real): real {
        return Math.log(hz / 20) / Math.log(1000) * plot.width;
    }

    // The names stand above the curves, each over its peak, or a row higher where
    // another name already is. The loudest get the lowest rows. One without room is left
    // out of the picture, but not for a screen reader.
    function placed(): var {
        const found = [];
        for (const tone of live.tones) {
            const width = measure.advanceWidth(tone.text) + Theme.px(10);
            const peak = tone.across * plot.width;
            const x = Math.max(0, Math.min(peak - width / 2, plot.width - width));
            let row = 0;
            while (found.some(other => other.row === row && other.x < x + width && x < other.x + other.width))
                row++;
            if (row < rows)
                found.push({
                    "x": x,
                    "width": width,
                    "row": row,
                    "peak": peak,
                    "down": tone.down * plot.height,
                    "text": tone.text
                });
        }
        return found;
    }

    FontMetrics {
        id: measure

        font.family: Theme.strongFont
        font.pixelSize: Theme.type(13)
        font.weight: Font.DemiBold
    }

    Accessible.name: [name, live.tones.length ? `Steady tones: ${live.tones.map(t => t.text).join(", ")}.` : canClear ? "No steady tone." : ""].join(" ").trim()
    Accessible.role: Accessible.Chart
    implicitHeight: head.height + area.height + 2 * Theme.px(16) + Theme.px(12)

    Item {
        id: head

        height: Math.max(legend.height, chart.canClear ? clear.height : 0)
        width: parent.width - 2 * Theme.px(16)
        x: Theme.px(16)
        y: Theme.px(16)

        // With large text, in several rows.
        Flow {
            id: legend

            anchors.verticalCenter: parent.verticalCenter
            spacing: Theme.px(20)
            width: parent.width - (chart.canClear ? clear.width + Theme.px(16) : 0)

            Row {
                spacing: Theme.px(7)

                Rectangle {
                    anchors.verticalCenter: parent.verticalCenter
                    color: Theme.data
                    height: 2
                    width: Theme.px(18)
                }

                Small {
                    text: chart.first
                    wrapMode: Text.NoWrap
                }
            }

            Row {
                spacing: Theme.px(7)
                visible: chart.second !== ""

                Rectangle {
                    anchors.verticalCenter: parent.verticalCenter
                    color: Theme.ink3
                    height: 2
                    width: Theme.px(18)
                }

                Small {
                    text: chart.second
                    wrapMode: Text.NoWrap
                }
            }

            Row {
                spacing: Theme.px(7)
                visible: chart.third !== ""

                Row {
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: Theme.px(3)

                    Repeater {
                        model: 3

                        Rectangle {
                            color: Theme.ink2
                            height: 2
                            width: Theme.px(4)
                        }
                    }
                }

                Small {
                    text: chart.third
                    wrapMode: Text.NoWrap
                }
            }
        }

        Push {
            id: clear

            anchors.right: parent.right
            text: "Clear highest"
            visible: chart.canClear

            onClicked: chart.cleared()
        }
    }

    Item {
        id: area

        // Large names of tones take nothing from the curves.
        height: chart.highest + chart.rows * (chart.rowHeight - Theme.px(19))
        width: head.width
        x: head.x
        y: head.y + head.height + Theme.px(12)

        Item {
            id: plot

            // Curves come as parts of the chart, and Qt makes them this large.
            readonly property size whole: Qt.size(width, height)

            height: parent.height - y - Theme.px(42)
            width: parent.width - 2 * Theme.px(8)
            x: Theme.px(8)
            y: Math.max(Theme.px(26), chart.rows * chart.rowHeight)

            Repeater {
                model: [50, 100, 200, 500, 1000, 2000, 5000, 10000]

                Rectangle {
                    id: pitch

                    required property int modelData

                    color: Theme.line
                    height: plot.height
                    width: 1
                    x: chart.across(modelData)

                    Small {
                        anchors.horizontalCenter: parent.horizontalCenter
                        text: pitch.modelData >= 1000 ? `${pitch.modelData / 1000} kHz` : `${pitch.modelData} Hz`
                        wrapMode: Text.NoWrap
                        y: parent.height + Theme.px(4)
                    }
                }
            }

            Shape {
                anchors.fill: parent
                opacity: 0.1

                ShapePath {
                    fillColor: Theme.data
                    scale: plot.whole
                    strokeWidth: -1

                    PathPolyline {
                        path: chart.live.now.area
                    }
                }
            }

            Shape {
                anchors.fill: parent

                ShapePath {
                    fillColor: "transparent"
                    scale: plot.whole
                    strokeColor: Theme.ink3
                    strokeWidth: 1

                    PathPolyline {
                        path: chart.live.peaks.line
                    }
                }

                ShapePath {
                    dashPattern: [4, 3]
                    fillColor: "transparent"
                    scale: plot.whole
                    strokeColor: Theme.ink2
                    strokeStyle: ShapePath.DashLine
                    strokeWidth: 1

                    PathPolyline {
                        path: chart.live.room?.line ?? []
                    }
                }

                ShapePath {
                    fillColor: "transparent"
                    joinStyle: ShapePath.RoundJoin
                    scale: plot.whole
                    strokeColor: Theme.data
                    strokeWidth: 1.5

                    PathPolyline {
                        path: chart.live.now.line
                    }
                }
            }

            Rectangle {
                color: Theme.control
                height: 1
                width: parent.width
                y: parent.height
            }

            Repeater {
                model: chart.labels.length

                Item {
                    id: label

                    required property int index
                    readonly property var tone: chart.labels[index] ?? ({
                            "x": 0,
                            "row": 0,
                            "peak": 0,
                            "width": 0,
                            "down": 0,
                            "text": ""
                        })
                    readonly property real rowTop: -(tone.row + 1) * chart.rowHeight

                    // The loudest first, so that no line crosses a name.
                    z: -tone.row

                    // Down to its peak.
                    Rectangle {
                        color: Theme.ink3
                        height: Math.max(0, label.tone.down - y - Theme.px(3))
                        width: 1
                        x: label.tone.peak
                        y: label.rowTop + chart.rowHeight
                    }

                    Rectangle {
                        color: chart.color
                        height: chart.rowHeight
                        width: label.tone.width
                        x: label.tone.x
                        y: label.rowTop

                        Small {
                            color: Theme.ink
                            strong: true
                            text: label.tone.text
                            wrapMode: Text.NoWrap
                            x: Theme.px(5)
                        }
                    }
                }
            }

            Small {
                text: "Low, like a hum"
                y: parent.height + Theme.px(24)
            }

            Small {
                anchors.right: parent.right
                text: "High, like a hiss"
                y: parent.height + Theme.px(24)
            }
        }
    }
}
