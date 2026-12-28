pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls.Basic

ComboBox {
    id: choice

    required property var options
    required property string value
    property string placeholder: ""
    readonly property real windowHeight: Window.height
    readonly property int chosenIndex: {
        for (let i = 0; i < options.length; i++) {
            if (options[i].value === value)
                return i;
        }
        return -1;
    }

    signal chosen(string value)

    currentIndex: chosenIndex
    displayText: currentIndex < 0 ? placeholder : currentText
    implicitHeight: Math.max(Theme.px(36), words.implicitHeight + Theme.px(8))
    implicitWidth: Theme.px(272)
    model: options
    textRole: "label"
    valueRole: "value"

    background: Rectangle {
        border.color: Theme.control
        border.width: 1
        color: choice.hovered && choice.enabled ? Theme.raised : Theme.surface
        radius: Theme.radius
    }
    contentItem: Words {
        id: words

        color: choice.enabled ? Theme.ink : Theme.ink3
        elide: Text.ElideRight
        leftPadding: Theme.px(12)
        rightPadding: Theme.px(28)
        text: choice.displayText
        verticalAlignment: Text.AlignVCenter
        wrapMode: Text.NoWrap
    }
    delegate: ItemDelegate {
        id: option

        required property int index

        height: Math.max(Theme.px(36), label.implicitHeight + Theme.px(8))
        highlighted: choice.highlightedIndex === index
        text: choice.textAt(index)
        width: ListView.view.width

        background: Rectangle {
            color: option.highlighted ? Theme.raised : "transparent"
            radius: Theme.radius
        }
        contentItem: Words {
            id: label

            strong: option.index === choice.currentIndex
            text: option.text
            verticalAlignment: Text.AlignVCenter
        }
    }
    indicator: Icon {
        color: choice.enabled ? Theme.ink : Theme.ink3
        name: "down"
        size: 18
        x: choice.width - width - Theme.px(10)
        y: (choice.height - height) / 2
    }
    popup: Popup {
        height: Math.min(contentItem.implicitHeight + 2 * padding, choice.windowHeight - 2 * Theme.px(16))
        margins: Theme.px(16)
        padding: Theme.px(4)
        width: choice.width
        y: choice.height + Theme.px(4)

        background: Panel {
            border.color: Theme.control
        }
        contentItem: ListView {
            boundsBehavior: Flickable.StopAtBounds
            clip: true
            currentIndex: choice.highlightedIndex
            implicitHeight: contentHeight
            model: choice.popup.visible ? choice.delegateModel : null
        }
    }

    Keys.onEnterPressed: popup.open()
    Keys.onReturnPressed: popup.open()

    onActivated: {
        chosen(currentValue);
        currentIndex = Qt.binding(() => chosenIndex);
    }

    FocusRing {
        shown: choice.visualFocus
    }
}
