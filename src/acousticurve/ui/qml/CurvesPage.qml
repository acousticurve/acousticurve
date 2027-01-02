pragma ComponentBehavior: Bound

import QtQuick

// The new curves beside those of now, and saving them.
PageFrame {
    id: page

    required property var shown
    required property var actions
    readonly property var curves: shown.curves
    readonly property bool wide: columnWidth >= Theme.type(700)

    function toTitle() {
        if (!shown.closing)
            title.forceActiveFocus(Qt.OtherFocusReason);
    }

    goBack: () => actions.back()
    note: curves.next?.note ?? ""
    opening: title

    footer: [
        Push {
            text: "Change the limits"
            visible: page.curves.can_change_limits

            onClicked: page.actions.change_cooling_limits()
        },
        Push {
            enabled: page.curves.next?.enabled ?? false
            look: "primary"
            text: page.curves.next?.label ?? ""
            visible: page.curves.next ? true : false

            onClicked: {
                page.actions.show_next();
                page.toTitle();
            }
        }
    ]

    Title {
        id: title

        text: page.curves.title

        // Saving and switching take a moment, and end on this page.
        onTextChanged: Accessible.announce([title.text, ...page.curves.messages.map(m => m.fact)].filter(t => t).join(". "), Accessible.Polite)
    }

    Gap {
        size: 8
        visible: page.curves.text !== ""
    }

    Lead {
        text: page.curves.text
        visible: text !== ""
    }

    Notices {
        messages: page.curves.messages
        width: parent.width
    }

    Gap {
        size: 12
        visible: same.visible
    }

    SameFans {
        id: same

        asked: page.curves.same_fans
        saidSame: page.curves.said_same
        width: parent.width

        onSaid: same => page.actions.answer_same_fans(same)
    }

    HeatPanel {
        objectName: "curves.expected"
        heat: page.curves.heat
        text: "Under full load, parts can get as warm as their limits. Above a limit, the fans that cool this part speed up to 100%. If that is not enough, all fans do. " + page.curves.loudness
        title: "Your limits and what to expect under load"
        visible: page.curves.heat.length > 0
        width: parent.width
    }

    Column {
        objectName: "curves.charts"
        visible: page.curves.fans.length > 0
        width: parent.width

        Gap {}

        CurveKey {
            hums: page.curves.fans.some(fan => fan.skips.length > 0)
            now: page.curves.fans.some(fan => fan.now.length > 0)
            width: parent.width
        }

        Gap {
            size: 12
        }

        Grid {
            id: charts

            columnSpacing: Theme.px(16)
            columns: page.wide ? 2 : 1
            rowSpacing: Theme.px(16)
            width: parent.width

            Repeater {
                model: page.curves.fans.length

                CurveChart {
                    required property int index

                    fan: page.curves.fans[index] ?? null
                    width: (charts.width - (charts.columns - 1) * charts.columnSpacing) / charts.columns
                }
            }
        }
    }

    Column {
        visible: page.curves.notes.length > 0
        width: parent.width

        Gap {}

        Remarks {
            notes: page.curves.notes
            width: parent.width
        }
    }
}
