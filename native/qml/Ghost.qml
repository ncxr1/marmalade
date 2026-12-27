// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick

// Where a page is going to be while it loads: its shapes in gray. It fades as the page comes in.
Item {
    id: ghost

    property bool waiting: false

    opacity: waiting ? 1 : 0
    visible: opacity > 0
    Behavior on opacity {
        SequentialAnimation {
            PauseAnimation { duration: ghost.waiting ? 150 : 0 } // most pages are there before it shows
            NumberAnimation { duration: 200 }
        }
    }
    component Shape: Rectangle {
        radius: 8
        color: Theme.soft
    }
    Item {
        id: shapes
        anchors.fill: parent
        SequentialAnimation on opacity {
            running: ghost.visible
            loops: Animation.Infinite
            NumberAnimation { to: 0.5; duration: 700; easing.type: Easing.InOutQuad }
            NumberAnimation { to: 1; duration: 700; easing.type: Easing.InOutQuad }
        }
        Shape { width: 90; height: 14 }
        Shape { y: 26; width: 230; height: 40 }
        Row {
            y: 88
            spacing: 40
            Repeater {
                model: 4
                Column {
                    spacing: 8
                    Shape { width: 80; height: 12 }
                    Shape { width: 110; height: 20 }
                }
            }
        }
        Shape { y: 160; width: parent.width; height: 240; radius: 12 }
        Column {
            y: 428
            width: parent.width
            spacing: 14
            Repeater {
                model: 6
                Shape { width: shapes.width; height: 30 }
            }
        }
    }
}
