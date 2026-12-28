import QtQuick

PageFrame {
    id: page

    required property var shown
    required property var actions
    required property var desktop
    readonly property var results: shown.results
    readonly property bool unfinished: results.remaining !== ""

    note: results.saved !== "" ? results.saved : results.measured
    title: title

    footer: Row {
        spacing: Theme.px(16)

        Push {
            text: "Show the file"
            visible: page.results.saved_file ? true : false

            onClicked: page.desktop.show_file(page.results.saved_file)
        }

        Push {
            text: "Test again"
            visible: !page.unfinished

            onClicked: page.actions.show("test")
        }

        Push {
            look: page.unfinished ? "" : "primary"
            text: "Save result"
            visible: page.results.can_save

            onClicked: page.actions.save_result()
        }

        Push {
            look: "primary"
            text: page.results.remaining
            visible: page.unfinished

            onClicked: page.actions.resume_test()
        }
    }

    Title {
        id: title

        text: page.results.title
    }

    Gap {
        size: 8
    }

    Lead {
        text: page.results.text
    }

    Repeater {
        model: page.results.messages.length

        Column {
            id: message

            required property int index

            topPadding: Theme.px(index === 0 ? 16 : 12)
            width: page.columnWidth

            Notice {
                message: page.results.messages[message.index]
                width: parent.width
            }
        }
    }

    Gap {
    }

    Panel {
        height: rows.height
        width: parent.width

        Column {
            id: rows

            width: parent.width

            Repeater {
                model: page.results.rows.length

                ResultRow {
                    required property int index

                    first: index === 0
                    result: page.results.rows[index]
                    width: rows.width

                    onOpened: page.actions.show_fan(result.index)
                }
            }
        }
    }

    Gap {
        size: 16
    }

    StripKey {
        width: parent.width
    }
}
