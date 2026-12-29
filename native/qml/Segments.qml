// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick
import QtQuick.Controls.Basic

// One of a few choices, side by side.
Rectangle {
    id: segments

    property var options: [] // [value, name]
    property var value
    property bool tight: false
    property real room: Infinity // with less of it than it needs, it scrolls
    signal chosen(var value)

    implicitWidth: Math.min(room, row.width + 6)
    implicitHeight: Theme.tap
    radius: height / 2
    color: Theme.soft
    clip: scroll.interactive

    /// Brings the chosen one into view, with a bit of the ones beside it.
    function show(one) {
        scroll.contentX = Math.max(0, Math.min(scroll.contentWidth - scroll.width, one.x - (scroll.width - one.width) / 2));
    }

    Flickable {
        id: scroll
        anchors.fill: parent
        contentWidth: row.width + 6
        interactive: contentWidth > width
        boundsBehavior: Flickable.StopAtBounds
        Behavior on contentX { enabled: !scroll.moving; NumberAnimation { duration: 200; easing.type: Easing.OutCubic } }
        Glide {
            id: mark
            radius: height / 2
            color: Theme.accent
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
                    onOnChanged: {
                        if (!on)
                            return;
                        mark.go(one);
                        if (scroll.interactive)
                            segments.show(one);
                    }
                    Component.onCompleted: if (on) mark.go(one)
                    height: segments.height - 6
                    leftPadding: segments.tight ? 8 : 13
                    rightPadding: leftPadding
                    hoverEnabled: !Theme.phone
                    text: modelData[1]
                    onClicked: if (!on) segments.chosen(modelData[0])
                    background: Rectangle {
                        radius: height / 2
                        color: "transparent"
                        border.color: one.visualFocus ? Theme.series[0] : "transparent"
                    }
                    contentItem: Text {
                        text: one.text
                        color: one.on ? "#ffffff" : one.hovered ? Theme.text : Theme.dim
                        verticalAlignment: Text.AlignVCenter
                    }
                    HoverHandler { cursorShape: Qt.PointingHandCursor }
                }
            }
        }
    }
}
