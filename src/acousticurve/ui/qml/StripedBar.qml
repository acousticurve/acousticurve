import QtQuick
import QtQuick.Shapes

Shape {
    id: bar

    // The width of one stripe and its gap, across and down.
    property real period: 5.66
    property real corner: 3
    property color hum: Theme.hum
    property color stripe: Theme.stripe

    ShapePath {
        strokeWidth: -1

        fillGradient: LinearGradient {
            spread: ShapeGradient.RepeatSpread
            x1: 0
            x2: bar.period
            y1: 0
            y2: bar.period

            GradientStop {
                color: bar.hum
                position: 0
            }
            GradientStop {
                color: bar.hum
                position: 0.62
            }
            GradientStop {
                color: bar.stripe
                position: 0.63
            }
            GradientStop {
                color: bar.stripe
                position: 1
            }
        }

        PathRectangle {
            height: bar.height
            topLeftRadius: bar.corner
            topRightRadius: bar.corner
            width: bar.width
        }
    }
}
