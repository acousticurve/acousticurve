import QtQuick
import QtQuick.Shapes

Shape {
    id: bar

    property bool closed: false

    preferredRendererType: Shape.CurveRenderer

    ShapePath {
        capStyle: ShapePath.FlatCap
        dashPattern: [2.5, 2]
        fillColor: "transparent"
        startX: 0.75
        startY: bar.height
        strokeColor: Theme.control
        strokeStyle: ShapePath.DashLine
        strokeWidth: 1.5

        PathLine {
            relativeX: 0
            y: 2.75
        }
        PathArc {
            radiusX: 2
            radiusY: 2
            x: 2.75
            y: 0.75
        }
        PathLine {
            relativeY: 0
            x: bar.width - 2.75
        }
        PathArc {
            radiusX: 2
            radiusY: 2
            x: bar.width - 0.75
            y: 2.75
        }
        PathLine {
            relativeX: 0
            y: bar.height
        }
        PathLine {
            relativeY: 0
            x: bar.closed ? 0.75 : bar.width - 0.75
        }
    }
}
