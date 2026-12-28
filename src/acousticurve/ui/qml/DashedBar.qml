import QtQuick
import QtQuick.Shapes

Shape {
    id: bar

    property bool closed: false
    property color color: Theme.control
    property real corner: 2
    property real pen: 1.5

    preferredRendererType: Shape.CurveRenderer

    ShapePath {
        capStyle: ShapePath.FlatCap
        dashPattern: [2.5, 2]
        fillColor: "transparent"
        startX: bar.pen / 2
        startY: bar.height
        strokeColor: bar.color
        strokeStyle: ShapePath.DashLine
        strokeWidth: bar.pen

        PathLine {
            relativeX: 0
            y: bar.pen / 2 + bar.corner
        }
        PathArc {
            radiusX: bar.corner
            radiusY: bar.corner
            x: bar.pen / 2 + bar.corner
            y: bar.pen / 2
        }
        PathLine {
            relativeY: 0
            x: bar.width - bar.pen / 2 - bar.corner
        }
        PathArc {
            radiusX: bar.corner
            radiusY: bar.corner
            x: bar.width - bar.pen / 2
            y: bar.pen / 2 + bar.corner
        }
        PathLine {
            relativeX: 0
            y: bar.height
        }
        PathLine {
            relativeY: 0
            x: bar.closed ? bar.pen / 2 : bar.width - bar.pen / 2
        }
    }
}
