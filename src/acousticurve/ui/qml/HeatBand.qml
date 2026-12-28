import QtQuick

// What the ticked fans did for a while. The edge on top tells the kinds apart without
// their colours: a full one, a hollow one, and a line, which is thicker while it goes on.
Rectangle {
    id: band

    required property string kind
    property bool present: false

    border.color: Theme.control
    border.width: Theme.contrast && kind !== "fan" ? 1 : 0
    color: kind === "full speed" ? Theme.wash : kind === "off" ? Theme.raised : "transparent"

    Rectangle {
        border.color: band.kind === "off" ? Theme.control : "transparent"
        border.width: band.kind === "off" ? 1 : 0
        color: band.kind === "off" ? Theme.surface : band.kind === "full speed" ? Theme.accent : band.present ? Theme.ink : Theme.control
        height: band.kind !== "fan" ? Theme.px(4) : band.present ? 2 : 1
        width: parent.width
    }
}
