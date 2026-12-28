import QtQuick

Text {
    property real size: 15
    property real line: 22
    property bool strong: false

    Accessible.name: text
    Accessible.role: Accessible.StaticText
    color: Theme.ink
    // Without this, the last line of large letters is higher than the others.
    height: lineCount * lineHeight + topPadding + bottomPadding
    font.family: Theme.textFont
    font.pixelSize: Theme.type(size)
    font.weight: strong ? Font.DemiBold : Font.Normal
    lineHeight: Theme.type(line)
    lineHeightMode: Text.FixedHeight
    textFormat: Text.PlainText
    wrapMode: Text.Wrap
}
