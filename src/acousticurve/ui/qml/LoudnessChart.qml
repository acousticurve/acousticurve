pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Shapes

// Loudness against speed, for one fan. The table below it has the same numbers.
Panel {
    id: chart

    required property var fan
    readonly property real windowHeight: Window.height
    readonly property var points: fan.points
    readonly property int count: points.length
    // Half a step of room at either end.
    readonly property real margin: count > 1 ? (points[count - 1].percent - points[0].percent) / (count - 1) / 2 : 1
    readonly property real low: count ? points[0].percent - margin : 0
    readonly property real high: count ? points[count - 1].percent + margin : 1
    readonly property int current: {
        if (!over.hovered)
            return -1;
        let best = 0;
        for (let i = 1; i < count; i++) {
            if (Math.abs(across(points[i].percent) - over.point.position.x) < Math.abs(across(points[best].percent) - over.point.position.x))
                best = i;
        }
        return best;
    }

    function across(percent: real): real {
        return (percent - low) / (high - low) * plot.width;
    }

    function up(db: real): real {
        return (1 - Math.max(0, Math.min(db, fan.top_db)) / fan.top_db) * plot.height;
    }

    Accessible.name: `${fan.title}. All values are in the table.`
    Accessible.role: Accessible.Chart
    implicitHeight: words.height + area.height + 2 * Theme.px(16)

    Column {
        id: words

        width: parent.width - 2 * Theme.px(16)
        x: Theme.px(16)
        y: Theme.px(16)

        Words {
            strong: true
            text: "Loudness at each speed"
        }

        Small {
            text: "dB above background noise. Hollow points: masked by background noise."
            width: parent.width
        }
    }

    Item {
        id: area

        height: Math.max(Theme.px(230), Math.min(Theme.px(300), chart.windowHeight - Theme.px(560)))
        width: words.width
        x: words.x
        y: words.y + words.height

        Item {
            id: plot

            height: parent.height - Theme.px(24) - Theme.px(44)
            width: parent.width - x - Theme.px(8)
            x: Theme.px(34)
            y: Theme.px(24)

            Repeater {
                model: chart.fan.hums

                Rectangle {
                    id: band

                    required property var modelData
                    required property int index

                    color: Theme.humwash
                    height: plot.height
                    width: chart.across(modelData[1]) - x
                    x: chart.across(modelData[0])

                    Rectangle {
                        color: Theme.hum
                        height: 1.5
                        width: parent.width
                    }

                    Small {
                        color: Theme.humtext
                        strong: true
                        text: chart.fan.hums_label
                        visible: band.index === 0
                        wrapMode: Text.NoWrap
                        x: Math.max(-band.x, Math.min((band.width - width) / 2, plot.width - band.x - width))
                        y: -Theme.px(22)
                    }
                }
            }

            Repeater {
                model: 5

                Rectangle {
                    id: level

                    required property int index
                    readonly property real db: chart.fan.top_db * index / 4

                    color: index === 0 ? Theme.control : Theme.line
                    height: 1
                    width: plot.width
                    y: chart.up(db)

                    Small {
                        anchors.right: parent.left
                        anchors.rightMargin: Theme.px(8)
                        text: Number(level.db.toFixed(1))
                        y: -height / 2
                    }
                }
            }

            Repeater {
                model: chart.points

                Small {
                    required property var modelData
                    required property int index

                    text: index === 0 ? `${modelData.percent}%` : modelData.percent
                    visible: modelData.percent % 10 === 0
                    wrapMode: Text.NoWrap
                    x: chart.across(modelData.percent) - width / 2
                    y: plot.height + Theme.px(5)
                }
            }

            Small {
                anchors.horizontalCenter: parent.horizontalCenter
                text: "Fan speed"
                y: plot.height + Theme.px(25)
            }

            Shape {
                anchors.fill: parent
                preferredRendererType: Shape.CurveRenderer

                ShapePath {
                    capStyle: ShapePath.RoundCap
                    fillColor: "transparent"
                    joinStyle: ShapePath.RoundJoin
                    strokeColor: Theme.data
                    strokeWidth: 2

                    PathPolyline {
                        path: chart.points.filter(p => p.state !== "hidden").map(p => Qt.point(chart.across(p.percent), chart.up(p.db)))
                    }
                }
            }

            Rectangle {
                color: Theme.ink2
                height: parent.height
                opacity: 0.5
                visible: chart.current >= 0
                width: 1
                x: chart.current >= 0 ? chart.across(chart.points[chart.current].percent) : 0
            }

            Repeater {
                model: chart.points

                Rectangle {
                    required property var modelData
                    readonly property bool hollow: modelData.state === "hidden"

                    border.color: hollow ? Theme.control : Theme.surface
                    border.pixelAligned: false
                    border.width: hollow ? 1.5 : 2
                    color: hollow ? Theme.surface : modelData.state === "hums" ? Theme.hum : Theme.data
                    height: width
                    radius: width / 2
                    width: Theme.px(hollow ? 10 : 12)
                    x: chart.across(modelData.percent) - width / 2
                    y: chart.up(modelData.db) - height / 2
                }
            }

            HoverHandler {
                id: over
            }

            Panel {
                id: bubble

                readonly property var point: chart.points[Math.max(0, chart.current)] ?? ({})

                border.color: Theme.control
                color: Theme.raised
                height: tip.height + 2 * Theme.px(8)
                radius: Theme.radius
                visible: chart.current >= 0
                width: tip.width + 2 * Theme.px(12)
                x: {
                    const place = chart.across(point.percent ?? 0);
                    return place > plot.width * 0.65 ? place - width - Theme.px(12) : place + Theme.px(12);
                }
                y: Theme.px(8)

                Column {
                    id: tip

                    x: Theme.px(12)
                    y: Theme.px(8)

                    Small {
                        color: Theme.ink
                        strong: true
                        text: [`${bubble.point.percent}%`, bubble.point.rpm ? `${Math.round(bubble.point.rpm)} RPM` : ""].filter(t => t).join(" · ")
                        wrapMode: Text.NoWrap
                    }

                    Small {
                        color: Theme.ink
                        text: `${bubble.point.state === "hidden" ? "at most " : ""}${(bubble.point.db ?? 0).toFixed(1)} dB above background noise`
                        wrapMode: Text.NoWrap
                    }

                    Small {
                        color: Theme.humtext
                        strong: true
                        text: "Hums"
                        visible: bubble.point.state === "hums"
                    }
                }
            }
        }
    }
}
