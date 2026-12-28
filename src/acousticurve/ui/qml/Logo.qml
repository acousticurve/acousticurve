import QtQuick
import QtQuick.Shapes

// The app's symbol, drawn from the numbers in its SVG: a hum's peak, and the line that cuts it.
Item {
    id: logo

    implicitHeight: Theme.px(24)
    implicitWidth: Theme.px(24)

    Shape {
        height: 256
        preferredRendererType: Shape.CurveRenderer
        scale: logo.width / 256
        transformOrigin: Item.TopLeft
        width: 256

        ShapePath {
            capStyle: ShapePath.FlatCap
            fillColor: "transparent"
            joinStyle: ShapePath.MiterJoin
            strokeColor: Theme.data
            strokeWidth: 36

            PathSvg {
                path: "M16 222h22C92 222 92 34 128 34s36 188 90 188h22"
            }
        }

        ShapePath {
            fillColor: Theme.hum
            strokeWidth: -1

            PathRectangle {
                height: 32
                radius: 6
                width: 168
                x: 44
                y: 136
            }
        }
    }
}
