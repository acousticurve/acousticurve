import QtQuick

// Whether the fans are still those of a test, where only people know it: the question,
// or what they said earlier, which they can take back.
Column {
    id: same

    // Null while there is nothing to ask.
    required property var asked
    required property string saidSame
    readonly property string words: asked ? `${asked.fact} ${asked.text}` : ""

    signal said(bool same)

    visible: words !== "" || saidSame !== ""

    // It can come up while the page is open.
    onWordsChanged: {
        if (words !== "")
            Accessible.announce(words, Accessible.Polite);
    }

    Question {
        answer: "ask"
        message: same.asked ?? ({
                "mark": "none",
                "fact": "",
                "text": ""
            })
        no: "No, I changed them"
        visible: same.words !== ""
        width: parent.width
        yes: "Yes, the same fans"

        onAnswered: answer => same.said(answer === "yes")
    }

    Flow {
        spacing: Theme.px(8)
        visible: same.saidSame !== ""
        width: parent.width

        Words {
            color: Theme.ink2
            text: same.saidSame
            width: Math.min(implicitWidth, parent.width)
        }

        LinkButton {
            text: "I changed it"

            onClicked: same.said(false)
        }
    }
}
