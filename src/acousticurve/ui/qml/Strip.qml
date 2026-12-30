pragma ComponentBehavior: Bound

import QtQuick

// The picture of a fan: one bar for each speed, and a line for every 10 dB above the room.
Item {
    id: strip

    required property var value
    // Leaves room above the bars for the word "Hums".
    property bool tagged: false
    // Several strips below each other need the speeds only once.
    property bool named: true
    property int highest: Theme.px(72)
    readonly property var bars: value.bars
    readonly property int barsHeight: Math.max(Theme.px(40), Math.min(highest, (Window.height || 760) * 0.064))
    readonly property real gap: 3
    readonly property real cell: (width - gap * (bars.length - 1)) / bars.length
    // First and last bar of each stretch that hums.
    readonly property var stretches: {
        const found = [];
        for (let i = 0; i < bars.length; i++) {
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

    function place(index: int): real {
        return index * (cell + gap);
    }

    Accessible.name: value.spoken
    Accessible.role: Accessible.Graphic
    // The highest bar beside or below a word that is this wide.
    function tallest(middle: real, wide: real): real {
        let most = 0;
        for (let i = 0; i < bars.length; i++) {
            if (place(i) + cell > middle - wide / 2 && place(i) < middle + wide / 2)
                most = Math.max(most, bars[i].height);
        }
        return most;
    }

    implicitHeight: plot.y + barsHeight + (named ? 8 + Theme.px(4) + axis.height : 8)

    Item {
        id: plot

        height: strip.barsHeight
        width: strip.width
        y: strip.tagged ? Theme.px(22) : 0

        Repeater {
            model: strip.value.lines

            Rectangle {
                required property real modelData

                color: Theme.line
                height: 1
                width: strip.width
                y: Math.round(strip.barsHeight * (1 - modelData))
            }
        }

        Repeater {
            model: strip.bars.length

            Item {
                id: bar

                required property int index
                readonly property var speed: strip.bars[index] ?? ({
                        "state": "waiting",
                        "height": 0
                    })
                readonly property string heard: speed.state

                height: plot.height
                width: strip.cell
                x: strip.place(index)

                Rectangle {
                    anchors.fill: parent
                    color: Theme.wash
                    visible: bar.heard === "measuring"
                }

                Item {
                    id: column

                    readonly property real breath: beat.low ? 0.14 : 0.34

                    anchors.bottom: parent.bottom
                    height: bar.heard === "waiting" ? 3 : parent.height * (bar.heard === "measuring" ? breath : Math.max(0.09, bar.speed.height))
                    width: parent.width

                    Behavior on height {
                        enabled: Theme.motion && bar.heard !== "measuring"

                        NumberAnimation {
                            duration: 500
                            easing.type: Easing.OutCubic
                        }
                    }
                    Beat {
                        id: beat

                        running: Theme.motion && bar.heard === "measuring"
                    }

                    Rectangle {
                        anchors.fill: parent
                        color: bar.heard === "measuring" ? Theme.accent : bar.heard === "waiting" ? Theme.line : Theme.data
                        topLeftRadius: 3
                        topRightRadius: 3
                        visible: bar.heard !== "hums" && bar.heard !== "hidden"
                    }

                    Loader {
                        active: bar.heard === "hums"
                        anchors.fill: parent

                        sourceComponent: StripedBar {}
                    }

                    Loader {
                        active: bar.heard === "hidden"
                        anchors.fill: parent

                        sourceComponent: DashedBar {}
                    }
                }
            }
        }

        Rectangle {
            color: Theme.control
            height: 1
            width: parent.width
            y: parent.height
        }

        // Below the bars: whatever stands behind one looks like loudness.
        Repeater {
            model: strip.stretches

            Rectangle {
                required property var modelData

                color: Theme.hum
                height: 4
                radius: 2
                width: strip.place(modelData.last) + strip.cell - x
                x: strip.place(modelData.first)
                y: strip.barsHeight + 4
            }
        }
    }

    Repeater {
        model: strip.stretches

        Small {
            required property var modelData

            color: Theme.humtext
            strong: true
            text: "Hums"
            x: (strip.place(modelData.first) + strip.place(modelData.last) + strip.cell - width) / 2
            visible: strip.tagged
            y: plot.y + plot.height * (1 - Math.max(0.09, strip.tallest(x + width / 2, width + 6))) - height - 1

            // No line runs through the word.
            Rectangle {
                anchors.fill: parent
                anchors.leftMargin: -3
                anchors.rightMargin: -3
                color: Theme.surface
                visible: strip.value.lines.length > 0
                z: -1
            }
        }
    }

    Item {
        id: axis

        height: Theme.type(19)
        visible: strip.named
        width: strip.width
        y: plot.y + plot.height + 8 + Theme.px(4)

        Repeater {
            model: strip.bars.length

            Small {
                required property int index
                readonly property real percent: strip.bars[index]?.percent ?? 1

                color: Theme.ink3
                text: index === 0 ? `${percent}%` : `${percent}`
                visible: percent % 20 === 0
                wrapMode: Text.NoWrap
                x: index === 0 ? 0 : strip.place(index) + (strip.cell - width) / 2
            }
        }
    }
}
