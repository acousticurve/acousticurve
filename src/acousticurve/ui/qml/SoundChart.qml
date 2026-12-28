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
    readonly property real windowHeight: Window.height
    readonly property var now: curve(live.freqs, live.now_db)
    readonly property var peaks: curve(live.peak_freqs, live.peak_db)
    readonly property var labels: placed()

    signal cleared

    function across(hz: real): real {
        return Math.log(hz / 20) / Math.log(1000) * plot.width;
    }

    function up(db: real): real {
        const [low, high] = live.limits;
        return (1 - Math.max(0, Math.min(1, (db - low) / (high - low)))) * plot.height;
    }

    function curve(freqs: var, levels: var): var {
        const points = [];
        for (let i = 0; i < freqs.length; i++)
            points.push(Qt.point(across(freqs[i]), up(levels[i])));
        return points;
    }

    // Each tone's name beside its peak, or lower where a louder one's name already is.
    function placed(): var {
        const found = [];
        const width = Theme.type(110);
        const height = Theme.type(19);
        for (const [hz, text] of live.tones) {
            const x = across(hz) + Theme.px(8);
            const peak = now.reduce((best, p) => Math.abs(p.x - across(hz)) < Theme.px(3) ? Math.min(best, p.y) : best, plot.height);
            let y = Math.max(0, peak);
            for (let tries = 0; tries < found.length; tries++) {
                for (const other of found) {
                    if (Math.abs(other.x - x) < width && Math.abs(other.y - y) < height)
                        y = other.y + height;
                }
            }
            found.push({
                "x": Math.min(x, plot.width - width),
                "y": Math.min(y, plot.height - height),
                "text": text
            });
        }
        return found;
    }

    Accessible.name: [name, live.tones.length ? `Steady tones: ${live.tones.map(t => t[1]).join(", ")}.` : canClear ? "No steady tone." : ""].join(" ").trim()
    Accessible.role: Accessible.Chart
    implicitHeight: head.height + area.height + 2 * Theme.px(16) + Theme.px(12)

    Item {
        id: head

        height: chart.canClear ? clear.height : legend.height
        width: parent.width - 2 * Theme.px(16)
        x: Theme.px(16)
        y: Theme.px(16)

        Row {
            id: legend

            anchors.verticalCenter: parent.verticalCenter
            spacing: Theme.px(7)

            Rectangle {
                anchors.verticalCenter: parent.verticalCenter
                color: Theme.data
                height: 2
                width: Theme.px(18)
            }

            Small {
                rightPadding: Theme.px(13)
                text: chart.first
            }

            Rectangle {
                anchors.verticalCenter: parent.verticalCenter
                color: Theme.ink3
                height: 2
                width: Theme.px(18)
            }

            Small {
                text: chart.second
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

        height: Math.max(Theme.px(300), Math.min(Theme.px(440), chart.windowHeight - Theme.px(420)))
        width: head.width
        x: head.x
        y: head.y + head.height + Theme.px(12)

        Item {
            id: plot

            height: parent.height - Theme.px(26) - Theme.px(42)
            width: parent.width - 2 * Theme.px(8)
            x: Theme.px(8)
            y: Theme.px(26)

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
                    strokeWidth: -1

                    PathPolyline {
                        path: chart.now.length ? [Qt.point(0, plot.height), ...chart.now, Qt.point(plot.width, plot.height), Qt.point(0, plot.height)] : []
                    }
                }
            }

            Shape {
                anchors.fill: parent

                ShapePath {
                    fillColor: "transparent"
                    strokeColor: Theme.ink3
                    strokeWidth: 1

                    PathPolyline {
                        path: chart.peaks
                    }
                }

                ShapePath {
                    fillColor: "transparent"
                    joinStyle: ShapePath.RoundJoin
                    strokeColor: Theme.data
                    strokeWidth: 1.5

                    PathPolyline {
                        path: chart.now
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

                Small {
                    required property int index

                    color: Theme.ink
                    strong: true
                    text: chart.labels[index]?.text ?? ""
                    wrapMode: Text.NoWrap
                    x: chart.labels[index]?.x ?? 0
                    y: chart.labels[index]?.y ?? 0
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
