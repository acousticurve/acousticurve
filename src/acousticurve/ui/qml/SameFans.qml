import QtQuick

// Asks what only people know: whether the fans are still those of a test.
Question {
    id: same

    readonly property string words: visible ? `${message.fact} ${message.text}` : ""
    // Null while there is nothing to ask.
    required property var asked

    signal said(bool same)

    answer: "ask"
    message: asked ?? ({
            "mark": "none",
            "fact": "",
            "text": ""
        })
    no: "No, I changed them"
    visible: asked ? true : false
    yes: "Yes, the same fans"

    onAnswered: answer => same.said(answer === "yes")
    // It can come up while the page is open.
    onWordsChanged: if (words !== "")
        Accessible.announce(words, Accessible.Polite)
}
