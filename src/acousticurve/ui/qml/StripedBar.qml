import QtQuick
import QtQuick.Shapes

Shape {
    id: bar

    // The width of one stripe and its gap, across and down.
    property real period: 5.66

    ShapePath {
        strokeWidth: -1

        fillGradient: LinearGradient {
            spread: ShapeGradient.RepeatSpread
            x1: 0
            x2: bar.period
            y1: 0
            y2: bar.period

            GradientStop {
                color: Theme.hum
                position: 0
            }
            GradientStop {
                color: Theme.hum
                position: 0.62
            }
            GradientStop {
                color: Theme.stripe
                position: 0.63
            }
            GradientStop {
                color: Theme.stripe
                position: 1
            }
        }

        PathRectangle {
            height: bar.height
            topLeftRadius: 3
            topRightRadius: 3
            width: bar.width
        }
    }
}
