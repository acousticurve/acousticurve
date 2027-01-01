import QtQuick

// That there is a newer version, and the way to what is new in it.
Flow {
    id: notice

    required property var updates
    required property var desktop
    property bool small: false

    spacing: Theme.px(8)
    visible: updates.found !== ""

    Words {
        color: Theme.ink2
        line: notice.small ? 19 : 22
        size: notice.small ? 13 : 15
        text: notice.updates.found
        width: Math.min(implicitWidth, notice.width)
    }

    LinkButton {
        Accessible.description: notice.updates.found
        small: notice.small
        text: "See what's new"

        onClicked: notice.desktop.show_release(notice.updates.url)
    }
}
