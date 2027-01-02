import QtQuick

// The cooling test: before it, while it runs, and what came of it.
PageFrame {
    id: page

    required property var shown
    required property var actions
    required property var desktop
    readonly property var cooling: shown.cooling
    readonly property bool before: cooling.state === "before"
    readonly property bool running: cooling.state === "running"
    readonly property bool after: cooling.state === "after"
    // Normal use is nearly over, and people are at another program.
    readonly property bool soon: cooling.starts_soon
    readonly property real spare: viewHeight - Theme.px(280) - messages.height - fans.height

    function toTitle() {
        if (shown.closing)
            return;
        title.forceActiveFocus(Qt.OtherFocusReason);
        scrollBy(-Infinity);
    }

    goBack: before ? () => actions.back() : null
    note: running ? cooling.stopping ? "" : "You can stop at any time. Finished steps are kept, and your fan settings are restored." : cooling.next.note !== "" ? cooling.next.note : cooling.measured
    noteAtButton: !running && cooling.next.note !== ""
    opening: title

    // The test begins and ends on this page.
    onAfterChanged: toTitle()
    onRunningChanged: toTitle()
    onSoonChanged: {
        const last = cooling.messages[cooling.messages.length - 1];
        if (soon)
            title.Accessible.announce(`${last.fact} ${last.text}`, Accessible.Assertive);
    }

    footer: [
        Push {
            text: page.cooling.again
            visible: page.after && text !== ""

            onClicked: {
                page.actions.begin_cooling_afresh();
                page.toTitle();
            }
        },
        Push {
            text: "Change the limits"
            visible: page.after && page.cooling.can_change_limits

            onClicked: {
                page.actions.change_cooling_limits();
                page.toTitle();
            }
        },
        Push {
            enabled: page.cooling.next.enabled
            look: "primary"
            text: page.cooling.next.label
            visible: !page.running

            onClicked: page.actions.show_next()
        },
        Push {
            enabled: !page.cooling.stopping
            text: "Start the test now"
            visible: page.running && page.cooling.can_skip

            onClicked: {
                page.actions.skip_everyday();
                page.toTitle();
            }
        },
        Push {
            enabled: !page.cooling.stopping
            look: "stop"
            sign: "stop"
            text: "Stop the test"
            visible: page.running

            onClicked: {
                page.actions.stop_test();
                page.toTitle();
            }
        }
    ]

    Item {
        height: Math.max(happening.height, countdown.visible ? countdown.height : 0)
        width: parent.width

        Column {
            id: happening

            anchors.bottom: parent.bottom
            spacing: Theme.px(8)
            width: parent.width - (countdown.visible ? countdown.width + Theme.px(24) : 0)

            Title {
                id: title

                text: page.cooling.title

                onTextChanged: {
                    if (page.running)
                        Accessible.announce(title.text, Accessible.Polite);
                }
            }

            Lead {
                text: page.cooling.text
                visible: text !== ""
            }
        }

        Countdown {
            id: countdown

            anchors.bottom: parent.bottom
            anchors.right: parent.right
            number: page.cooling.time_left
            unit: page.cooling.time_unit
            visible: page.running && number !== ""
        }
    }

    Notices {
        id: messages

        messages: page.cooling.messages
        width: parent.width
    }

    Gap {
        size: 12
        visible: same.visible
    }

    SameFans {
        id: same

        asked: page.cooling.same_fans
        saidSame: page.cooling.said_same
        width: parent.width

        onSaid: same => page.actions.answer_same_fans(same)
    }

    Gap {
        size: page.cooling.messages.length > 0 ? 12 : 16
        visible: page.cooling.question ? true : false
    }

    Question {
        answer: page.cooling.gpu
        message: page.cooling.question ?? ({
                "mark": "none",
                "fact": "",
                "text": ""
            })
        visible: page.cooling.question ? true : false
        width: parent.width

        onAnswered: answer => page.actions.answer_gpu(answer)
    }

    CoolingChoices {
        actions: page.actions
        desktop: page.desktop
        cooling: page.cooling
        visible: page.before
        width: parent.width
    }

    Column {
        visible: page.running
        width: parent.width

        Gap {}

        PartBar {
            name: "Cooling test"
            parts: page.cooling.parts
            width: parent.width
        }

        Gap {
            size: 16
        }

        HeatNow {
            objectName: "cooling.temperatures"
            spare: page.spare
            temperatures: page.running ? page.shown.temperatures ?? null : null
            width: parent.width
        }
    }

    Column {
        id: fans

        objectName: "cooling.fans"
        visible: page.cooling.fans.length > 0
        width: parent.width

        Gap {
            size: page.running ? 16 : 24
        }

        Heading {
            text: page.running ? "What each fan does" : "What each fan cools"
        }

        Gap {
            size: 12
        }

        CoolingFans {
            fans: page.cooling.fans
            width: parent.width
        }
    }

    HeatPanel {
        objectName: "cooling.heat"
        heat: page.cooling.heat
        title: page.cooling.heat_title
        visible: page.after && page.cooling.heat.length > 0
        width: parent.width
    }

    Column {
        visible: page.after && (page.shown.temperatures ? true : false)
        width: parent.width

        Gap {}

        Heading {
            text: "Temperatures during the test"
        }

        Gap {
            size: 12
        }

        HeatNow {
            spare: Theme.px(220)
            temperatures: page.after ? page.shown.temperatures ?? null : null
            title: ""
            width: parent.width
        }
    }

    Column {
        visible: page.cooling.notes.length > 0
        width: parent.width

        Gap {}

        Remarks {
            notes: page.cooling.notes
            width: parent.width
        }
    }
}
