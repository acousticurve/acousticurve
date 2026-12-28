import QtQuick

// A fact in bold and what follows from it, beside a mark that says how good it is.
Row {
    id: statement

    required property var message
    property color ink: Theme.ink
    property bool small: false
    readonly property var icons: ({
            "good": "check",
            "problem": "warn",
            "unknown": "info"
        })
    readonly property string spoken: [message.fact, message.text].filter(t => t).join(" ")

    function plain(text: string): string {
        return text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
    }

    spacing: Theme.px(small ? 7 : 12)

    Icon {
        id: mark

        color: statement.message.mark === "good" ? Theme.ok : statement.message.mark === "problem" ? Theme.humtext : Theme.ink2
        name: statement.icons[statement.message.mark] ?? ""
        size: statement.small ? 18 : 20
        visible: name !== ""
        y: Theme.px(1)
    }

    Words {
        Accessible.name: statement.spoken
        color: statement.ink
        line: statement.small ? 19 : 22
        size: statement.small ? 13 : 15
        text: [statement.message.fact ? `<font color="${Theme.ink}"><b>${statement.plain(statement.message.fact)}</b></font>` : "", statement.plain(statement.message.text)].filter(t => t).join(" ")
        textFormat: Text.StyledText
        width: Math.min(implicitWidth, statement.width - (mark.visible ? mark.width + statement.spacing : 0))
    }
}
