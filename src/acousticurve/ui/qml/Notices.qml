pragma ComponentBehavior: Bound

import QtQuick

// What the page has to say above its content.
Column {
    id: notices

    required property var messages

    Repeater {
        model: notices.messages.length

        Column {
            id: remark

            required property int index

            topPadding: Theme.px(index === 0 ? 16 : 12)
            width: notices.width

            Notice {
                message: notices.messages[remark.index] ?? ({
                        "mark": "",
                        "fact": "",
                        "text": ""
                    })
                width: parent.width
            }
        }
    }
}
