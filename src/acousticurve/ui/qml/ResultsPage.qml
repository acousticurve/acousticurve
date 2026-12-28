pragma ComponentBehavior: Bound

import QtQuick

PageFrame {
    id: page

    required property var shown
    required property var actions
    required property var desktop
    readonly property var results: shown.results
    readonly property bool unfinished: results.remaining !== ""

    // Beside the note about the remaining fans, a small window has no room for the date.
    note: results.saved !== "" ? results.saved : unfinished && width < 780 ? "" : results.measured
    opening: title

    footer: Row {
        spacing: Theme.px(16)

        Push {
            anchors.verticalCenter: parent.verticalCenter
            text: "Show the file"
            visible: page.results.saved_file ? true : false

            onClicked: page.desktop.show_file(page.results.saved_file)
        }

        Push {
            anchors.verticalCenter: parent.verticalCenter
            text: "Test again"
            visible: !page.unfinished

            onClicked: page.actions.show("test")
        }

        Push {
            anchors.verticalCenter: parent.verticalCenter
            look: page.unfinished ? "" : "primary"
            text: "Save result"
            visible: page.results.can_save

            onClicked: page.actions.save_result()
        }

        Small {
            anchors.verticalCenter: parent.verticalCenter
            horizontalAlignment: Text.AlignRight
            text: page.results.remaining_note
            visible: page.unfinished && text !== ""
            width: Math.min(implicitWidth, Theme.px(200))
        }

        Push {
            anchors.verticalCenter: parent.verticalCenter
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
            id: remark

            required property int index

            topPadding: Theme.px(index === 0 ? 16 : 12)
            width: page.columnWidth

            Notice {
                message: page.results.messages[remark.index]
                width: parent.width
            }
        }
    }

    Gap {}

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
