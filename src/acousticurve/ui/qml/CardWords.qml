import QtQuick

// Text in a picture to share: its size is in the picture's own pixels, and the same on
// every screen. Names in it are never read as markup.
Text {
    id: words

    property int line: Math.round(font.pixelSize * 1.33)
    property bool strong: false

    Accessible.ignored: true
    color: "white"
    font.family: strong ? Theme.strongFont : Theme.textFont
    font.features: ({
            "tnum": 1
        })
    font.pixelSize: 33
    font.weight: strong ? Font.DemiBold : Font.Normal
    height: Math.max(1, lineCount) * line
    // A name in Arabic would else move the whole line to the right.
    horizontalAlignment: Text.AlignLeft
    lineHeight: line
    lineHeightMode: Text.FixedHeight
    // Outlines, as the picture is also drawn smaller, for the preview.
    renderType: Text.CurveRendering
    textFormat: Text.PlainText
    wrapMode: Text.Wrap

    transform: Translate {
        y: Math.round((words.line - 1.33 * words.font.pixelSize) / 2)
    }
}
