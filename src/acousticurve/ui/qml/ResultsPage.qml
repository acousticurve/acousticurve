pragma ComponentBehavior: Bound

import QtQuick

PageFrame {
    id: page

    required property var shown
    required property var actions
    required property var desktop
    readonly property var results: shown.results
    readonly property var heat: shown.temperatures
    readonly property bool unfinished: results.next ? true : false
    // At least one speed of a fan.
    readonly property bool measured: results.rows.some(row => row.verdict !== "not-tested")

    // Beside the note about the remaining fans, a small window has no room for the date.
    note: results.saved !== "" ? results.saved : width < 780 && (unfinished || results.onward !== "") ? "" : results.measured
    opening: title

    footer: Row {
        spacing: Theme.px(16)

        Push {
            anchors.verticalCenter: parent.verticalCenter
            readonly property bool measured: page.shown.sharing.cards.length > 0

            // A report helps also when there is no picture to share.
            text: measured ? "Share" : "Save a report"
            visible: measured || page.unfinished

            onClicked: measured ? page.actions.open_share() : page.actions.open_report()
        }

        Push {
            anchors.verticalCenter: parent.verticalCenter
            text: "Test again"
            visible: !page.unfinished

            onClicked: page.actions.show("test")
        }

        Push {
            anchors.verticalCenter: parent.verticalCenter
            look: page.unfinished || page.results.onward !== "" ? "" : "primary"
            text: "Save result"
            visible: page.results.can_save

            onClicked: page.actions.save_result()
        }

        Small {
            anchors.verticalCenter: parent.verticalCenter
            horizontalAlignment: Text.AlignRight
            text: page.results.next?.note ?? ""
            visible: page.unfinished && text !== ""
            width: Math.min(implicitWidth, Theme.px(200))
        }

        Push {
            anchors.verticalCenter: parent.verticalCenter
            text: page.results.again
            visible: text !== ""

            onClicked: page.actions.resume_test()
        }

        Push {
            anchors.verticalCenter: parent.verticalCenter
            enabled: page.results.next?.enabled ?? false
            look: "primary"
            text: page.results.next?.label ?? ""
            visible: page.unfinished

            onClicked: page.actions.show_next()
        }

        Push {
            anchors.verticalCenter: parent.verticalCenter
            look: "primary"
            text: page.results.onward
            visible: text !== ""

            onClicked: page.actions.show_next()
        }
    }

    Title {
        id: title

        text: page.results.title
    }

    Gap {
        size: 8
        visible: page.results.text !== ""
    }

    Lead {
        text: page.results.text
        visible: text !== ""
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

    Column {
        id: together

        readonly property var offer: page.results.together

        spacing: Theme.px(8)
        topPadding: Theme.px(16)
        visible: offer ? true : false
        width: page.columnWidth

        Words {
            text: Theme.whole(together.offer?.note ?? "")
            width: parent.width
        }

        Push {
            text: together.offer?.label ?? ""
            visible: text !== ""

            onClicked: page.actions.check_together()
        }
    }

    HeatPanel {
        heat: page.results.heat
        visible: page.results.heat.length > 0
        width: parent.width
    }

    Heard {
        sound: page.results.sound
        visible: !page.measured && page.results.sound ? true : false
        width: parent.width
    }

    Gap {
        visible: page.results.rows.length > 0
    }

    Words {
        Accessible.name: page.results.loudest
        bottomPadding: Theme.px(12)
        text: Theme.whole(page.results.loudest)
        visible: text !== ""
        width: parent.width
    }

    Panel {
        height: rows.height
        visible: page.results.rows.length > 0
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
        visible: page.results.rows.length > 0
        width: parent.width
    }

    Column {
        visible: page.heat ? true : false
        width: parent.width

        Gap {}

        Heading {
            text: "Temperatures during the test"
        }

        Gap {
            size: 12
        }

        Loader {
            active: page.heat ? true : false
            width: parent.width

            sourceComponent: HeatChart {
                heat: page.heat
            }
        }
    }

    Heard {
        sound: page.results.sound
        visible: page.measured && page.results.sound ? true : false
        width: parent.width
    }
}
