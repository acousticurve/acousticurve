pragma ComponentBehavior: Bound

import QtQuick

// The strip of a fan in a picture to share.
Item {
    id: strip

    required property var bars
    required property var lines
    required property CardColours colours
    property bool wide: false
    property bool axis: true
    property int barsHeight: 250
    readonly property int above: wide ? 48 : 0
    readonly property int count: bars.length
    readonly property int gap: wide ? 7 : 4
    // Whole pixels, so that all edges are sharp. What is left over goes to the first bars.
    readonly property var places: {
        const found = [];
        for (let i = 0; i < count; i++) {
            const from = Math.round(i * (width + gap) / count);
            found.push({
                "x": from,
                "width": Math.round((i + 1) * (width + gap) / count) - gap - from
            });
        }
        return found;
    }
    readonly property var stretches: {
        const found = [];
        for (let i = 0; i < count; i++) {
            if (bars[i].state !== "hums")
                continue;
            if (i > 0 && bars[i - 1].state === "hums")
                found[found.length - 1].last = i;
            else
                found.push({
                    "first": i,
                    "last": i
                });
        }
        return found;
    }

    function start(index: int): real {
        return places[index]?.x ?? 0;
    }

    function end(index: int): real {
        return start(index) + (places[index]?.width ?? 0);
    }

    // The highest bar beside or below a word that is this wide.
    function tallest(middle: real, wide: real): real {
        let most = 0;
        for (let i = 0; i < count; i++) {
            if (end(i) > middle - wide / 2 && start(i) < middle + wide / 2)
                most = Math.max(most, bars[i].height);
        }
        return most;
    }

    implicitHeight: above + barsHeight + 16 + (axis ? 46 : 0)

    Item {
        id: plot

        height: strip.barsHeight
        width: strip.width
        y: strip.above

        Repeater {
            model: strip.lines

            Rectangle {
                required property real modelData

                antialiasing: true
                color: strip.colours.line
                height: 2
                width: strip.width
                y: Math.round(strip.barsHeight * (1 - modelData))
            }
        }

        Repeater {
            model: strip.count

            Item {
                id: bar

                required property int index
                readonly property string heard: strip.bars[index]?.state ?? "waiting"
                readonly property real loud: strip.bars[index]?.height ?? 0

                anchors.bottom: plot.bottom
                height: heard === "waiting" ? 5 : Math.round(plot.height * Math.max(strip.wide ? 0.09 : 0.13, loud))
                width: strip.places[index]?.width ?? 0
                x: strip.start(index)

                Rectangle {
                    anchors.fill: parent
                    antialiasing: true
                    color: bar.heard === "waiting" ? strip.colours.line : strip.colours.data
                    topLeftRadius: Math.min(6, height)
                    topRightRadius: Math.min(6, height)
                    visible: bar.heard === "waiting" || bar.heard === "measured"
                }

                Loader {
                    active: bar.heard === "hums"
                    anchors.fill: parent

                    sourceComponent: StripedBar {
                        corner: 6
                        hum: strip.colours.hum
                        period: 9.9
                        preferredRendererType: StripedBar.CurveRenderer
                        stripe: strip.colours.stripe
                    }
                }

                Loader {
                    active: bar.heard === "hidden"
                    anchors.fill: parent

                    sourceComponent: DashedBar {
                        color: strip.colours.control
                        corner: 5
                        pen: strip.wide ? 3 : 2.5
                    }
                }
            }
        }

        Rectangle {
            color: strip.colours.control
            height: 2
            width: parent.width
            y: parent.height
        }

        // Below the bars: whatever stands behind one looks like loudness.
        Repeater {
            model: strip.stretches

            Rectangle {
                required property var modelData

                antialiasing: true
                color: strip.colours.hum
                height: 8
                radius: 4
                width: strip.end(modelData.last) - x
                x: strip.start(modelData.first)
                y: strip.barsHeight + 7
            }
        }
    }

    Repeater {
        model: strip.wide ? strip.stretches : []

        CardWords {
            required property var modelData
            readonly property real middle: (strip.start(modelData.first) + strip.end(modelData.last)) / 2

            color: strip.colours.humtext
            font.pixelSize: 36
            strong: true
            text: "Hums"
            x: Math.round(Math.max(0, Math.min(strip.width - width, middle - width / 2)))
            y: strip.above + Math.round(strip.barsHeight * (1 - strip.tallest(x + width / 2, width + 16))) - height - 2

            // No line runs through the word.
            Rectangle {
                anchors.fill: parent
                anchors.leftMargin: -8
                anchors.rightMargin: -8
                color: strip.colours.canvas
                z: -1
            }
        }
    }

    Repeater {
        model: strip.axis ? strip.count : 0

        CardWords {
            required property int index
            readonly property real percent: strip.bars[index]?.percent ?? 1
            readonly property bool first: index === 0
            readonly property bool last: index === strip.count - 1

            color: strip.colours.ink2
            text: strip.wide && !first && !last ? `${percent}` : `${percent}%`
            visible: strip.wide ? percent % 20 === 0 : percent % 40 === 20
            wrapMode: Text.NoWrap
            x: Math.round(first ? 0 : last ? strip.width - width : (strip.start(index) + strip.end(index) - width) / 2)
            y: strip.above + strip.barsHeight + 18
        }
    }
}
