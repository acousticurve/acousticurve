pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Shapes

// The temperatures during a test: a line for each part of the PC, and behind them
// what the ticked fans did.
Panel {
    id: chart

    required property var heat
    property string title: ""
    property real plotHeight: Theme.px(220)
    readonly property int count: heat.minutes.length
    // For the names at the end of the lines.
    readonly property real beside: Theme.type(136)
    readonly property real textHeight: Theme.type(19)
    readonly property var pens: ({
            "CPU": {
                "ink": Theme.data,
                "width": 2,
                "dashes": []
            },
            "GPU": {
                "ink": Theme.ink2,
                "width": 1.5,
                "dashes": []
            },
            "RAM": {
                "ink": Theme.ink2,
                "width": 1.5,
                "dashes": [4, 2.5]
            },
            "SSD": {
                "ink": Theme.ink2,
                "width": 1.5,
                "dashes": [6, 2, 1, 2]
            },
            "Drive": {
                "ink": Theme.ink2,
                "width": 1.5,
                "dashes": [1, 2]
            },
            "VRM": {
                "ink": Theme.ink2,
                "width": 1,
                "dashes": []
            },
            "Chipset": {
                "ink": Theme.ink2,
                "width": 1,
                "dashes": [4, 2.5]
            }
        })
    readonly property var ends: placed()

    function across(minutes: real): real {
        return minutes / heat.until * plot.width;
    }

    function up(degrees: real): real {
        const [low, high] = heat.limits;
        return (1 - (degrees - low) / (high - low)) * plot.height;
    }

    // A line in pieces, as it has a gap where there was no reading.
    function pieces(values: var): var {
        const found = [[]];
        for (let i = 0; i < values.length; i++) {
            if (values[i] !== null && values[i] !== undefined)
                found[found.length - 1].push(Qt.point(across(heat.minutes[i]), up(values[i])));
            else if (found[found.length - 1].length)
                found.push([]);
        }
        return found.filter(piece => piece.length > 1);
    }

    function lastOf(values: var): int {
        let last = values.length - 1;
        while (last > 0 && (values[last] === null || values[last] === undefined))
            last--;
        return last;
    }

    // Where each line ends, and its name beside that: not on top of another one.
    function placed(): var {
        const found = heat.lines.map(line => {
            const last = lastOf(line.values);
            const y = up(line.values[last]);
            return {
                "x": across(heat.minutes[last]),
                "y": y,
                "text": y - textHeight / 2
            };
        });
        const down = [...found].sort((a, b) => a.y - b.y);
        let edge = -textHeight / 2;
        for (const one of down) {
            one.text = Math.max(one.text, edge);
            edge = one.text + textHeight;
        }
        edge = plot.height;
        for (const one of down.reverse()) {
            one.text = Math.min(one.text, edge - textHeight);
            edge = one.text;
        }
        return found;
    }

    // Where the name of the next fan can begin.
    function nameAfter(index: int): real {
        const next = heat.bands.find((band, i) => i > index && band.kind === "fan" && band.name !== heat.bands[index].name);
        return next ? across(next.start) : plot.width;
    }

    // A fan can have several bands. The widest one has its name in any case.
    function isWidest(index: int): bool {
        const wide = band => band.end - band.start;
        const own = heat.bands[index];
        return heat.bands.every((band, i) => band.name !== own.name || wide(band) < wide(own) || (wide(band) === wide(own) && i >= index));
    }

    Accessible.name: heat.spoken
    Accessible.role: Accessible.Chart
    implicitHeight: area.y + area.height + Theme.px(8)

    Item {
        id: head

        height: Math.max(heading.visible ? heading.height : 0, key.height)
        width: parent.width - 2 * Theme.px(16)
        x: Theme.px(16)
        y: Theme.px(12)

        Words {
            id: heading

            strong: true
            text: chart.title
            visible: text !== ""
        }

        HeatKey {
            id: key

            entries: chart.heat.key
            width: parent.width - x
            x: heading.visible ? heading.width + Theme.px(24) : 0
            y: heading.visible ? Theme.px(2) : 0
        }
    }

    Small {
        anchors.centerIn: area
        text: "No reading yet"
        visible: !chart.count
    }

    Item {
        id: area

        height: plot.y + plot.height + chart.textHeight + Theme.px(4)
        width: head.width
        x: head.x
        y: head.y + head.height + Theme.px(6)

        Item {
            id: plot

            height: chart.plotHeight
            visible: chart.count > 0
            width: parent.width - x - chart.beside
            x: Theme.type(42)
            y: chart.textHeight + Theme.px(3)

            Repeater {
                model: chart.heat.bands.length

                HeatBand {
                    id: band

                    required property int index
                    readonly property var phase: chart.heat.bands[index] ?? ({
                            "kind": "fan",
                            "start": 0,
                            "end": 0,
                            "name": ""
                        })
                    readonly property bool isLast: index === chart.heat.bands.length - 1
                    readonly property bool isWidest: chart.isWidest(index)
                    readonly property real room: Math.min(isWidest ? chart.nameAfter(index) - Theme.px(8) : x + width, now.visible ? now.x - Theme.px(8) : plot.width) - x

                    height: plot.height
                    kind: phase.kind
                    present: isLast && now.visible
                    visible: phase.kind !== "break"
                    width: Math.max(2, chart.across(phase.end) - x)
                    x: chart.across(phase.start)

                    Small {
                        Accessible.ignored: true
                        elide: Text.ElideRight
                        text: band.phase.name
                        visible: band.phase.kind === "fan" && !band.present && (implicitWidth <= band.room || (band.isWidest && band.room >= Theme.px(32)))
                        width: Math.min(implicitWidth, band.room)
                        wrapMode: Text.NoWrap
                        y: -chart.textHeight - Theme.px(2)
                    }
                }
            }

            Small {
                id: now

                readonly property var phase: chart.heat.bands[chart.heat.bands.length - 1] ?? ({
                        "start": 0
                    })

                Accessible.ignored: true
                color: Theme.ink
                strong: true
                text: chart.heat.present
                visible: text !== ""
                wrapMode: Text.NoWrap
                x: Math.max(0, Math.min(chart.across(phase.start), plot.width + chart.beside - implicitWidth))
                y: -chart.textHeight - Theme.px(2)
            }

            Repeater {
                model: chart.heat.levels.length

                Rectangle {
                    id: level

                    required property int index
                    readonly property real degrees: chart.heat.levels[index] ?? 0
                    readonly property real place: chart.up(degrees)
                    readonly property bool inWords: limit.visible && place < limit.y && place > limit.y - words.height

                    // The highest is where the edges of the bands are.
                    color: index === 0 ? Theme.control : index === chart.heat.levels.length - 1 ? "transparent" : Theme.line
                    height: 1
                    width: plot.width - x
                    x: inWords ? words.x + words.width + Theme.px(4) : 0
                    y: place

                    Small {
                        Accessible.ignored: true
                        text: level.index === chart.heat.levels.length - 1 ? `${level.degrees} ${chart.heat.unit}` : level.degrees
                        wrapMode: Text.NoWrap
                        x: -level.x - width - Theme.px(8)
                        y: -height / 2
                    }
                }
            }

            Repeater {
                model: chart.heat.times.length

                Small {
                    required property int index
                    readonly property real minutes: chart.heat.times[index] ?? 0

                    Accessible.ignored: true
                    text: index === 0 ? `${minutes} min` : minutes
                    wrapMode: Text.NoWrap
                    x: index === 0 ? 0 : chart.across(minutes) - width / 2
                    y: plot.height + Theme.px(4)
                }
            }

            Item {
                id: limit

                visible: chart.heat.speeds_up_from !== null
                width: plot.width
                y: visible ? chart.up(chart.heat.speeds_up_from) : 0

                Shape {
                    ShapePath {
                        capStyle: ShapePath.FlatCap
                        dashPattern: [6, 4]
                        startX: 0
                        startY: 0
                        strokeColor: Theme.ink3
                        strokeStyle: ShapePath.DashLine
                        strokeWidth: 1

                        PathLine {
                            x: plot.width
                            y: 0
                        }
                    }
                }

                Small {
                    id: words

                    Accessible.ignored: true
                    text: chart.heat.line_text
                    wrapMode: Text.NoWrap
                    x: Theme.px(6)
                    y: -height
                }
            }

            Repeater {
                model: chart.heat.bands.length

                Rectangle {
                    required property int index
                    readonly property var phase: chart.heat.bands[index] ?? null

                    color: Theme.ink2
                    height: plot.height
                    visible: phase?.kind === "break"
                    width: 2
                    x: chart.across(phase?.start ?? 0) - 1
                }
            }

            Repeater {
                model: chart.heat.guards.length

                Rectangle {
                    required property int index

                    color: Theme.hum
                    height: plot.height - y
                    width: 1.5
                    x: chart.across(chart.heat.guards[index] ?? 0)
                    y: Theme.px(24)

                    Icon {
                        anchors.bottom: parent.top
                        anchors.horizontalCenter: parent.horizontalCenter
                        color: Theme.humtext
                        name: "warn"
                        size: 16
                    }
                }
            }

            Repeater {
                model: chart.heat.lines.length

                Item {
                    id: line

                    required property int index
                    readonly property var part: chart.heat.lines[index] ?? ({
                            "name": "",
                            "reading": "",
                            "values": []
                        })
                    readonly property var end: chart.ends[index] ?? ({
                            "x": 0,
                            "y": 0,
                            "text": 0
                        })
                    readonly property var pen: chart.pens[part.name] ?? chart.pens.CPU

                    anchors.fill: parent

                    Shape {
                        anchors.fill: parent

                        ShapePath {
                            capStyle: ShapePath.FlatCap
                            dashPattern: line.pen.dashes.length ? line.pen.dashes : [1, 0]
                            fillColor: "transparent"
                            joinStyle: ShapePath.RoundJoin
                            strokeColor: line.pen.ink
                            strokeStyle: line.pen.dashes.length ? ShapePath.DashLine : ShapePath.SolidLine
                            strokeWidth: line.pen.width

                            PathMultiline {
                                paths: chart.pieces(line.part.values)
                            }
                        }
                    }

                    Rectangle {
                        color: line.pen.ink
                        height: width
                        radius: width / 2
                        width: Theme.px(7)
                        x: line.end.x - width / 2
                        y: line.end.y - height / 2
                    }

                    Small {
                        id: name

                        Accessible.ignored: true
                        color: Theme.ink
                        strong: true
                        text: line.part.name
                        wrapMode: Text.NoWrap
                        x: line.end.x + Theme.px(10)
                        y: line.end.text
                    }

                    Small {
                        Accessible.ignored: true
                        anchors.left: name.right
                        anchors.leftMargin: Theme.px(6)
                        color: Theme.ink
                        font.features: ({
                                "tnum": 1
                            })
                        text: line.part.reading
                        wrapMode: Text.NoWrap
                        y: line.end.text
                    }
                }
            }
        }
    }
}
