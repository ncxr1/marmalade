// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick
import QtQuick.Controls.Basic

// One of a few choices, side by side.
Rectangle {
    id: segments

    property var options: [] // [value, name]
    property var value
    property bool tight: false
    signal chosen(var value)

    implicitWidth: row.width + 6
    implicitHeight: 34
    radius: 17
    color: Theme.soft

    Glide {
        id: mark
        radius: 14
        color: Theme.dark ? "#454545" : "#ffffff"
        border.color: Theme.line
    }
    Row {
        id: row
        x: 3
        y: 3
        Repeater {
            model: segments.options
            AbstractButton {
                id: one
                required property var modelData
                readonly property bool on: modelData[0] === segments.value
                onOnChanged: if (on) mark.under = one
                Component.onCompleted: if (on) mark.under = one
                height: 28
                leftPadding: segments.tight ? 8 : 13
                rightPadding: leftPadding
                hoverEnabled: true
                text: modelData[1]
                onClicked: if (!on) segments.chosen(modelData[0])
                background: Rectangle {
                    radius: 14
                    color: "transparent"
                    border.color: one.visualFocus ? Theme.series[0] : "transparent"
                }
                contentItem: Text {
                    text: one.text
                    color: one.on || one.hovered ? Theme.text : Theme.dim
                    verticalAlignment: Text.AlignVCenter
                }
                HoverHandler { cursorShape: Qt.PointingHandCursor }
            }
        }
    }
}
