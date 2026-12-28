import QtQuick
import QtQuick.Controls.Basic

// A row that can be ticked anywhere. What it shows besides the box is its content.
CheckBox {
    id: row

    required property bool ticked
    property bool boxAtEnd: false
    // The height that its content needs.
    property real inner: 0
    default property alias content: inside.data

    signal toggledTo(bool on)

    Accessible.name: text
    checked: ticked
    implicitHeight: Math.max(Theme.px(44), inner)
    padding: 0

    background: Rectangle {
        color: row.hovered ? Theme.raised : "transparent"
    }
    contentItem: Item {
        id: inside
    }
    indicator: TickBox {
        on: row.checked
        x: row.boxAtEnd ? row.width - width - Theme.px(16) : Theme.px(16)
        y: (row.height - height) / 2
    }

    Keys.onEnterPressed: click()
    Keys.onReturnPressed: click()
    onClicked: {
        toggledTo(checked);
        checked = Qt.binding(() => ticked);
    }

    FocusRing {
        anchors.margins: 2
        shown: row.visualFocus
    }
}
