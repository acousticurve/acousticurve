import QtQuick
import QtQuick.Shapes

// A desk with a monitor and the PC, and where this kind of microphone goes.
Rectangle {
    id: scene

    property string kind: "unknown"
    readonly property bool onMonitor: kind === "webcam" || kind === "built-in"
    readonly property real ratio: Math.max(width / 400, height / 190)
    readonly property var solid: ({
            "webcam": "M130.5 59h13a4.5 4.5 0 0 1 0 9h-13a4.5 4.5 0 0 1 0-9z",
            "built-in": "M133.5 73a3.5 3.5 0 1 0 7 0a3.5 3.5 0 1 0-7 0z",
            "headset": "M213 145h2a3 3 0 0 1 3 3v6a3 3 0 0 1-3 3h-2a3 3 0 0 1-3-3v-6a3 3 0 0 1 3-3zM235 145h2a3 3 0 0 1 3 3v6a3 3 0 0 1-3 3h-2a3 3 0 0 1-3-3v-6a3 3 0 0 1 3-3z",
            "desk": "M225 122a6 6 0 0 1 6 6v10a6 6 0 0 1-12 0v-10a6 6 0 0 1 6-6z",
            "measurement": "M223.5 130h3a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-3a2 2 0 0 1-2-2v-8a2 2 0 0 1 2-2z"
        })
    readonly property var lines: ({
            "headset": "M214 150v-7a11 11 0 0 1 22 0v7",
            "desk": "M225 144v12M217 156h16",
            "measurement": "M225 112v20M225 142v5l-8 10m8-10 8 10",
            "unknown": "M212 142a13 13 0 1 0 26 0a13 13 0 1 0-26 0"
        })
    readonly property string shape: kind === "bluetooth" ? "headset" : kind

    function fan(x: real, y: real): string {
        return `M${x - 15} ${y}a15 15 0 1 0 30 0a15 15 0 1 0-30 0M${x} ${y - 12}a6 6 0 0 1 0 12a6 6 0 0 1 0 12M${x - 12} ${y}a6 6 0 0 1 12 0a6 6 0 0 1 12 0`;
    }

    Accessible.name: "Where the microphone goes: on a desk with a monitor and the PC"
    Accessible.role: Accessible.Graphic
    clip: true
    color: Theme.raised

    Shape {
        height: 190
        preferredRendererType: Shape.CurveRenderer
        scale: scene.ratio
        width: 400
        x: (scene.width - width) / 2
        y: (scene.height - height) / 2

        ShapePath {
            fillColor: Theme.surface
            strokeColor: Theme.control
            strokeWidth: 1.75

            PathRectangle {
                height: 68
                radius: 4
                width: 114
                x: 80
                y: 68
            }

            PathRectangle {
                height: 108
                radius: 5
                width: 76
                x: 268
                y: 48
            }
        }

        ShapePath {
            fillColor: "transparent"
            strokeColor: Theme.control
            strokeWidth: 1.75

            PathSvg {
                path: `M137 136v18M116 156h42M290 143h32${scene.fan(306, 76)}${scene.fan(306, 112)}`
            }
        }

        ShapePath {
            capStyle: ShapePath.RoundCap
            fillColor: "transparent"
            strokeColor: Theme.control
            strokeWidth: 3

            PathSvg {
                path: "M36 157.5h340M60 158v32M352 158v32"
            }
        }

        ShapePath {
            capStyle: ShapePath.RoundCap
            dashPattern: [1.4, 3.3]
            fillColor: "transparent"
            strokeColor: Theme.accent
            strokeStyle: ShapePath.DashLine
            strokeWidth: 1.5

            PathSvg {
                path: scene.kind === "webcam" ? "M152 64L264 88" : scene.kind === "built-in" ? "M146 73L264 88" : "M243 138L264 128"
            }
        }

        ShapePath {
            fillColor: Theme.accent
            strokeWidth: -1

            PathSvg {
                path: scene.solid[scene.shape] ?? ""
            }
        }

        ShapePath {
            dashPattern: [2, 1.6]
            fillColor: "transparent"
            strokeColor: Theme.accent
            strokeStyle: scene.shape === "unknown" ? ShapePath.DashLine : ShapePath.SolidLine
            strokeWidth: scene.shape === "headset" ? 3.5 : 2.5

            PathSvg {
                path: scene.lines[scene.shape] ?? ""
            }
        }

        ShapePath {
            fillColor: Theme.surface
            strokeWidth: -1

            PathSvg {
                path: scene.kind === "webcam" ? "M135 63.5a2 2 0 1 0 4 0a2 2 0 1 0-4 0z" : ""
            }
        }
    }
}
