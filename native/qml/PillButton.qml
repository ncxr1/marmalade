// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick
import QtQuick.Controls.Basic

AbstractButton {
    id: button

    property bool primary: false
    property bool danger: false
    property bool working: false // turns into a circle until it is done
    property bool hold: false // has to be held down
    readonly property color ink: danger && !hold ? "#ffffff" : danger ? Theme.bad : primary ? Theme.actionInk : Theme.text
    signal held

    implicitHeight: Theme.tap
    leftPadding: 16
    rightPadding: 16
    hoverEnabled: !Theme.phone
    enabled: !working
    opacity: !enabled && !working ? 0.45 : hovered && (primary || danger) ? 0.85 : 1
    background: Item {
        Rectangle {
            anchors.centerIn: parent
            width: button.working ? height : parent.width
            height: parent.height
            radius: height / 2
            color: button.danger && !button.hold ? "#c42b2c" : button.primary ? Theme.action : button.hovered ? Theme.soft : "transparent"
            border.color: button.visualFocus ? Theme.series[0] : button.hold ? Theme.bad : Theme.strong
            border.width: button.visualFocus ? 2 : button.primary || button.danger && !button.hold ? 0 : 1
            Behavior on width { NumberAnimation { duration: 220; easing.type: Easing.OutCubic } }
        }
        Hold {
            target: button
            on: button.hold
            radius: button.height / 2
            onDone: button.held()
        }
    }
    contentItem: Item {
        implicitWidth: words.implicitWidth
        implicitHeight: words.implicitHeight
        Text {
            id: words
            anchors.centerIn: parent
            width: Math.min(implicitWidth, parent.width)
            elide: Text.ElideRight
            text: button.text
            color: button.ink
            opacity: button.working ? 0 : 1
            Behavior on opacity { NumberAnimation { duration: 120 } }
        }
        Icon {
            anchors.centerIn: parent
            name: "arc"
            color: button.ink
            opacity: button.working ? 1 : 0
            visible: opacity > 0
            Behavior on opacity { NumberAnimation { duration: 120 } }
            RotationAnimation on rotation {
                running: button.working
                loops: Animation.Infinite
                from: 0
                to: 360
                duration: 800
            }
        }
    }
    HoverHandler { cursorShape: Qt.PointingHandCursor }
}
