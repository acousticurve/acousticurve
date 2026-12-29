import QtQuick

Text {
    id: words

    property real size: 15
    property real line: 22
    property bool strong: false

    Accessible.name: text
    Accessible.role: Accessible.StaticText
    color: Theme.ink
    // Else a name that is read from right to left would leave its place in the row.
    horizontalAlignment: Text.AlignLeft
    // Without this, the last line of large letters is higher than the others. And
    // never 0, in which a text that may be shortened would find no room for a line.
    height: Math.max(1, lineCount) * lineHeight + topPadding + bottomPadding
    font.family: strong ? Theme.strongFont : Theme.textFont
    font.pixelSize: Theme.type(size)
    font.weight: strong ? Font.DemiBold : Font.Normal
    lineHeight: Theme.type(line)
    lineHeightMode: Text.FixedHeight
    textFormat: Text.PlainText
    wrapMode: Text.Wrap

    // Letters stand in the middle of their line, as in the design, not at its top.
    transform: Translate {
        y: Math.round((words.lineHeight - 1.33 * words.font.pixelSize) / 2)
    }
}
