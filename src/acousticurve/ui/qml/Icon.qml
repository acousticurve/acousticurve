import QtQuick
import QtQuick.Shapes

Item {
    id: icon

    property string name: ""
    property color color: Theme.ink
    property real size: 20

    readonly property var paths: ({
            "check": "M2.5 10a7.5 7.5 0 1 0 15 0a7.5 7.5 0 1 0-15 0M6.8 10.2l2.2 2.2 4.3-4.6",
            "tick": "M4.5 10.5l3.6 3.6 7.4-8",
            "warn": "M10 3 2.5 16.5h15zM10 8.2v3.6M10 14v.1",
            "info": "M2.5 10a7.5 7.5 0 1 0 15 0a7.5 7.5 0 1 0-15 0M10 9.2v4.3M10 6.5v.1",
            "down": "M5.5 8l4.5 4.5L14.5 8",
            "right": "M8 5l5 5-5 5",
            "back": "M12 5l-5 5 5 5",
            "wave": "M2.5 10h1.7l2-5.5 3.3 11 2.8-8 1.6 2.5h3.6",
            "folder": "M3 15.5V5h5l1.8 2.2H17v8.3zM3 9.8h14",
            "clock": "M2.5 10a7.5 7.5 0 1 0 15 0a7.5 7.5 0 1 0-15 0M10 5.8V10l3 2",
            "gear": "M3 6h7m4 0h3M3 14h3m4 0h7M10 6a2 2 0 1 0 4 0a2 2 0 1 0-4 0M6 14a2 2 0 1 0 4 0a2 2 0 1 0-4 0",
            "pulse": "M2.5 10c1.5-6 3-6 4.5 0s3 6 4.5 0 3-6 4.5 0",
            "own": "M10 2.8 3.8 5v4.6c0 3.7 2.6 6.3 6.2 7.6 3.6-1.3 6.2-3.9 6.2-7.6V5zM7.3 9.9l2 2 3.5-3.8",
            "stop": "M6.5 5h7a1.5 1.5 0 0 1 1.5 1.5v7a1.5 1.5 0 0 1-1.5 1.5h-7a1.5 1.5 0 0 1-1.5-1.5v-7a1.5 1.5 0 0 1 1.5-1.5z",
            "heat": "M8 11.5V4.5a2 2 0 0 1 4 0v7a3.5 3.5 0 1 1-4 0zM10 9v5",
            "virtual": "M5 3v5m0 4v5M10 3v2m0 4v8M15 3v7m0 4v3M3 10a2 2 0 1 0 4 0a2 2 0 1 0-4 0M8 7a2 2 0 1 0 4 0a2 2 0 1 0-4 0M13 12a2 2 0 1 0 4 0a2 2 0 1 0-4 0",
            "webcam": "M4.5 8.5a5.5 5.5 0 1 0 11 0a5.5 5.5 0 1 0-11 0M8 8.5a2 2 0 1 0 4 0a2 2 0 1 0-4 0M6 17h8",
            "headset": "M4 12V9.5a6 6 0 0 1 12 0V12M4.2 11h.6a1.2 1.2 0 0 1 1.2 1.2v2.6a1.2 1.2 0 0 1-1.2 1.2h-.6a1.2 1.2 0 0 1-1.2-1.2v-2.6a1.2 1.2 0 0 1 1.2-1.2zM15.2 11h.6a1.2 1.2 0 0 1 1.2 1.2v2.6a1.2 1.2 0 0 1-1.2 1.2h-.6a1.2 1.2 0 0 1-1.2-1.2v-2.6a1.2 1.2 0 0 1 1.2-1.2zM15.5 16c0 1.5-2 2-4 2",
            "bluetooth": "M6 6.5l8 7-4 3.5V3l4 3.5-8 7",
            "built-in": "M5 4h10a1 1 0 0 1 1 1v6.5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1zM2.5 16h15",
            "desk": "M10 2.5a2.5 2.5 0 0 1 2.5 2.5v4a2.5 2.5 0 0 1-5 0V5A2.5 2.5 0 0 1 10 2.5zM5 9.5a5 5 0 0 0 10 0M10 14.5V17M7 17.5h6",
            "measurement": "M10 2.5v7M8.6 9.5h2.8v3.5H8.6zM10 13v1.5M10 14.5 6 18M10 14.5l4 3.5",
            "unknown": "M7.3 7.5a2.7 2.7 0 1 1 3.8 2.5c-.8.4-1.1.9-1.1 1.9M10 14.8v.1"
        })

    implicitWidth: Theme.px(size)
    implicitHeight: Theme.px(size)

    Shape {
        height: 20
        preferredRendererType: Shape.CurveRenderer
        scale: icon.width / 20
        transformOrigin: Item.TopLeft
        width: 20

        ShapePath {
            capStyle: ShapePath.RoundCap
            fillColor: "transparent"
            joinStyle: ShapePath.RoundJoin
            strokeColor: icon.color
            strokeWidth: 1.6

            PathSvg {
                path: icon.paths[icon.name] ?? ""
            }
        }
    }
}
