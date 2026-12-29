pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Shapes

// One fan: its speed at each temperature, now and with the new curve.
Panel {
    id: chart

    required property var fan
    readonly property var ends: fan?.ends ?? [0, 1]
    readonly property var marks: fan?.marks ?? []
    readonly property var skips: fan?.skips ?? []

    function across(degrees: real): real {
        return (degrees - ends[0]) / (ends[1] - ends[0]) * plot.width;
    }

    function up(percent: real): real {
        return (1 - percent / 100) * plot.height;
    }

    function line(points: var): var {
        return (points ?? []).map(([degrees, percent]) => Qt.point(across(degrees), up(percent)));
    }

    Accessible.name: fan?.spoken ?? ""
    Accessible.role: Accessible.Chart
    implicitHeight: area.y + area.height + Theme.px(12)

    Column {
        id: words

        width: parent.width - 2 * Theme.px(16)
        x: Theme.px(16)
        y: Theme.px(14)

        Words {
            Accessible.ignored: true
            strong: true
            text: chart.fan?.name ?? ""
            width: parent.width
        }

        Small {
            Accessible.ignored: true
            text: chart.fan?.text ?? ""
            width: parent.width
        }
    }

    Item {
        id: area

        // At the same height in every chart of a row, whatever is said above.
        height: Theme.px(170) + 2 * Theme.type(19) + Theme.px(28)
        width: words.width
        x: words.x
        y: words.y + words.height + Theme.px(4)

        Item {
            id: plot

            height: Theme.px(170)
            width: parent.width - x - Theme.px(8)
            x: Theme.type(42)
            y: Theme.type(19) + Theme.px(2)

            Repeater {
                model: chart.skips.length

                Rectangle {
                    id: band

                    required property int index
                    readonly property var range: chart.skips[index] ?? [0, 0]

                    color: Theme.humwash
                    height: Math.max(3, chart.up(range[0]) - y)
                    width: plot.width
                    y: chart.up(range[1])

                    Rectangle {
                        color: Theme.hum
                        height: parent.height
                        width: 1.5
                    }
                }
            }

            Repeater {
                model: 5

                Rectangle {
                    id: level

                    required property int index
                    readonly property int percent: index * 25

                    color: index === 0 ? Theme.control : Theme.line
                    height: 1
                    width: plot.width
                    y: chart.up(percent)

                    Small {
                        Accessible.ignored: true
                        text: `${level.percent}%`
                        wrapMode: Text.NoWrap
                        x: -width - Theme.px(6)
                        y: -height / 2
                    }
                }
            }

            Repeater {
                model: chart.marks.length

                Small {
                    required property int index
                    readonly property real degrees: chart.marks[index] ?? 0

                    Accessible.ignored: true
                    text: degrees
                    visible: chart.width >= Theme.type(330) || index % 2 === 0
                    wrapMode: Text.NoWrap
                    x: chart.across(degrees) - width / 2
                    y: plot.height + Theme.px(4)
                }
            }

            Small {
                Accessible.ignored: true
                anchors.horizontalCenter: parent.horizontalCenter
                text: `${chart.fan?.part ?? ""} temperature, ${chart.fan?.unit ?? ""}`
                wrapMode: Text.NoWrap
                y: plot.height + Theme.type(19) + Theme.px(6)
            }

            Shape {
                x: chart.across(chart.fan?.limit ?? 0)

                ShapePath {
                    capStyle: ShapePath.FlatCap
                    dashPattern: [6, 4]
                    startX: 0
                    startY: 0
                    strokeColor: Theme.ink3
                    strokeStyle: ShapePath.DashLine
                    strokeWidth: 1

                    PathLine {
                        x: 0
                        y: plot.height
                    }
                }
            }

            Small {
                Accessible.ignored: true
                text: "Limit"
                wrapMode: Text.NoWrap
                x: Math.min(plot.width - width, chart.across(chart.fan?.limit ?? 0) - width / 2)
                y: -height - Theme.px(2)
            }

            Shape {
                anchors.fill: parent
                preferredRendererType: Shape.CurveRenderer

                ShapePath {
                    fillColor: "transparent"
                    joinStyle: ShapePath.RoundJoin
                    strokeColor: Theme.control
                    strokeWidth: 1.5

                    PathPolyline {
                        path: chart.line(chart.fan?.now)
                    }
                }

                ShapePath {
                    capStyle: ShapePath.RoundCap
                    fillColor: "transparent"
                    joinStyle: ShapePath.RoundJoin
                    strokeColor: Theme.data
                    strokeWidth: 2.5

                    PathPolyline {
                        path: chart.line(chart.fan?.new)
                    }
                }
            }
        }
    }
}
