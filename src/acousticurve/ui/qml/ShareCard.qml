pragma ComponentBehavior: Bound

import QtQuick

// The picture of a result to share: always 1080 x 1080 pixels, whatever the screen and the
// window look like. The words come from card.py.
Rectangle {
    id: card

    required property var value
    property bool dark: true
    readonly property bool one: value.headline ? true : false
    readonly property int count: value.rows.length
    // What is free between the words at the top and the note at the bottom.
    readonly property real room: foot.y - head.height

    Accessible.name: `Picture: ${value.text}`
    Accessible.role: Accessible.Graphic
    border.color: shades.line
    border.width: 2
    color: shades.canvas
    height: 1080
    width: 1080

    CardColours {
        id: shades

        dark: card.dark
    }

    Item {
        id: inside

        height: 988
        width: 956
        x: 62
        y: 50

        Column {
            id: head

            width: parent.width

            // One fan: its name can be shortened, what it does cannot.
            Row {
                id: beside

                readonly property bool fits: name.implicitWidth + spacing + does.implicitWidth <= inside.width

                spacing: 19
                visible: card.one && fits

                CardWords {
                    id: name

                    color: shades.ink
                    font.family: Theme.titleFont
                    font.letterSpacing: -0.7
                    font.pixelSize: 72
                    line: 82
                    strong: true
                    text: card.value.headline?.name ?? ""
                    wrapMode: Text.NoWrap
                }

                CardWords {
                    id: does

                    color: shades.ink
                    font.family: Theme.titleFont
                    font.letterSpacing: -0.7
                    font.pixelSize: 72
                    line: 82
                    strong: true
                    text: card.value.headline?.does ?? ""
                    wrapMode: Text.NoWrap
                }
            }

            CardWords {
                color: shades.ink
                elide: Text.ElideRight
                font.family: Theme.titleFont
                font.pixelSize: 56
                height: Math.min(2, whole.lineCount) * line
                line: 66
                maximumLineCount: 2
                strong: true
                text: card.value.headline?.name ?? ""
                visible: card.one && !beside.fits
                width: parent.width
            }

            // As long as it is, to count its lines.
            CardWords {
                id: whole

                font.family: Theme.titleFont
                font.pixelSize: 56
                line: 66
                strong: true
                text: card.value.headline?.name ?? ""
                visible: false
                width: parent.width
            }

            CardWords {
                readonly property string said: !card.one ? card.value.title : beside.fits ? card.value.headline.where : `${card.value.headline.does} ${card.value.headline.where}`.trim()

                color: shades.ink
                font.family: Theme.titleFont
                font.letterSpacing: -0.7
                // A title of one line, if that takes only slightly smaller letters.
                font.pixelSize: measure.advanceWidth <= inside.width ? 72 : Math.max(56, Math.floor(72 * inside.width / measure.advanceWidth) - 1)
                line: Math.round(font.pixelSize * 1.14)
                maximumLineCount: 3
                strong: true
                text: said
                width: parent.width

                TextMetrics {
                    id: measure

                    font.family: Theme.titleFont
                    font.letterSpacing: -0.7
                    font.pixelSize: 72
                    font.weight: Font.DemiBold
                    text: card.one && !beside.fits ? `${card.value.headline.does} ${card.value.headline.where}`.trim() : card.one ? card.value.headline.where : card.value.title
                }
            }

            CardWords {
                color: shades.ink2
                font.pixelSize: 40
                line: 52
                maximumLineCount: 2
                text: card.value.lead
                topPadding: 10
                height: lineCount * line + topPadding
                visible: text !== ""
                width: parent.width
            }
        }

        // The strip of that fan, and a line for the others.
        Item {
            id: answer

            readonly property int words: key.height + 10 + (others.visible ? others.height : 0)
            readonly property int parts: others.visible ? 3 : 2
            readonly property int barsHeight: Math.max(78, Math.min(others.visible ? 250 : 330, card.room - words - 96 - parts * 24))
            readonly property real gap: Math.max(8, (card.room - words - 96 - barsHeight) / parts)

            visible: card.one
            width: parent.width
            y: head.height + gap

            CardStrip {
                id: strip

                bars: card.value.strip?.bars ?? []
                lines: card.value.strip?.lines ?? []
                barsHeight: answer.barsHeight
                colours: shades
                wide: true
                width: parent.width
            }
        }

        CardCurves {
            id: heard

            readonly property real spare: card.room - key.height - 10 - others.height - 110 - 3 * 24

            colours: shades
            plotHeight: Math.max(160, Math.min(330, spare))
            sound: card.value.sound ?? ({
                    "now": {
                        "line": []
                    },
                    "peaks": {
                        "line": []
                    }
                })
            visible: card.value.sound ? true : false
            width: parent.width
            y: head.height + Math.max(8, (card.room - height - 10 - key.height - others.height) / 3)
        }

        CardWords {
            id: key

            color: shades.ink2
            line: 44
            text: card.value.key
            visible: card.count === 0
            width: parent.width
            y: 10 + (card.one ? answer.y + strip.height : heard.y + heard.height)
        }

        Column {
            id: others

            spacing: 8
            visible: card.value.lines.length > 0
            width: parent.width
            y: foot.y - height - (card.one ? answer.gap : heard.y - head.height)

            Repeater {
                model: card.value.lines

                Row {
                    id: about

                    required property var modelData
                    readonly property string verdict: modelData.verdict

                    spacing: 18

                    Icon {
                        anchors.verticalCenter: parent.verticalCenter
                        color: about.verdict === "fine" ? shades.ok : about.verdict === "pulses" ? shades.humtext : shades.ink2
                        height: 44
                        name: ({
                                "fine": "check",
                                "pulses": "pulse"
                            })[about.verdict] ?? "info"
                        width: 44
                    }

                    CardWords {
                        color: shades.ink
                        elide: Text.ElideRight
                        font.pixelSize: 38
                        line: 50
                        rightPadding: -8
                        text: about.modelData.names
                        width: Math.min(implicitWidth, inside.width - 44 - 2 * about.spacing - what.implicitWidth)
                        wrapMode: Text.NoWrap
                    }

                    CardWords {
                        id: what

                        color: shades.ink
                        font.pixelSize: 38
                        line: 50
                        text: about.modelData.text
                        wrapMode: Text.NoWrap
                    }
                }
            }
        }

        // A row for each fan.
        Column {
            id: rows

            visible: card.count > 0
            width: parent.width
            y: head.height + Math.max(8, (card.room - height) / 2)

            Repeater {
                model: card.value.rows

                Item {
                    id: row

                    required property var modelData
                    required property int index
                    readonly property bool last: index === card.count - 1

                    height: Math.max(says.height + 28, small.height + (last ? 14 : 28))
                    width: rows.width

                    Rectangle {
                        // Else it can fall between two pixels of the preview.
                        antialiasing: true
                        color: shades.line
                        height: 2
                        width: parent.width
                    }

                    Column {
                        id: says

                        width: 468
                        // Beside the bars, not beside the numbers below them.
                        y: row.last ? Math.max(14, 14 + (small.barsHeight - height) / 2) : (parent.height - height) / 2

                        CardWords {
                            color: shades.ink
                            elide: Text.ElideRight
                            font.pixelSize: 38
                            line: 48
                            maximumLineCount: 1
                            strong: true
                            text: row.modelData.name
                            width: parent.width
                            wrapMode: Text.NoWrap
                        }

                        CardWords {
                            color: shades.ink2
                            font.pixelSize: 34
                            line: 43
                            maximumLineCount: 2
                            text: row.modelData.text
                            width: parent.width
                        }
                    }

                    CardStrip {
                        id: small

                        axis: row.last
                        bars: row.modelData.strip.bars
                        lines: row.modelData.strip.lines
                        // Fewer fans have more room.
                        barsHeight: card.count > 3 ? 78 : card.count > 2 ? 104 : 146
                        colours: shades
                        width: 460
                        x: parent.width - width
                        y: row.last ? 14 : (parent.height - height) / 2
                    }
                }
            }

            CardWords {
                color: shades.ink2
                height: line + topPadding
                line: 44
                text: card.value.key
                topPadding: 6
                width: parent.width
            }

            CardWords {
                color: shades.ink
                font.pixelSize: 34
                line: 43
                maximumLineCount: 2
                text: card.value.more
                topPadding: 12
                height: lineCount * line + topPadding
                visible: text !== ""
                width: parent.width
            }
        }

        Column {
            id: foot

            anchors.bottom: parent.bottom
            width: parent.width

            Rectangle {
                antialiasing: true
                color: shades.line
                height: 2
                width: parent.width
            }

            CardWords {
                color: shades.ink2
                height: lineCount * line + topPadding
                line: 43
                text: card.value.note
                topPadding: 20
                width: parent.width
            }

            Item {
                height: 62
                width: parent.width

                Logo {
                    id: logo

                    height: 50
                    line: shades.hum
                    peak: shades.data
                    width: 50
                    y: 12
                }

                CardWords {
                    color: shades.ink
                    font.pixelSize: 36
                    line: 50
                    strong: true
                    text: "AcoustiCurve"
                    wrapMode: Text.NoWrap
                    x: 64
                    y: 12
                }

                CardWords {
                    anchors.right: parent.right
                    color: shades.ink2
                    line: 50
                    text: card.value.address
                    wrapMode: Text.NoWrap
                    y: 12
                }
            }
        }
    }
}
