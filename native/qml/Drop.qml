// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Window

// A menu that grows out of what was clicked, which is its parent.
Popup {
    id: drop

    property bool atRight: false // lines up with its parent's right side
    property real over: 0 // the room above its parent, and under it
    property real under: 0
    property alias mark: mark
    readonly property bool upward: implicitHeight + 12 > under && over > under

    function toggle() { visible ? close() : open(); }

    x: atRight ? parent.width - width : 0
    y: upward ? -height - 4 : parent.height + 4
    padding: 6
    margins: 8
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutsideParent
    transformOrigin: upward ? atRight ? Popup.BottomRight : Popup.BottomLeft : atRight ? Popup.TopRight : Popup.TopLeft
    onAboutToShow: {
        over = parent.mapToItem(null, 0, 0).y;
        under = parent.Window.height - over - parent.height;
    }
    background: Rectangle {
        radius: 14
        color: Theme.raised
        border.color: Theme.line
        Glide {
            id: mark
            radius: 9
            color: Theme.hover
        }
    }
    enter: Transition {
        NumberAnimation { property: "scale"; from: 0.8; to: 1; duration: 150; easing.type: Easing.OutCubic }
        NumberAnimation { property: "opacity"; from: 0; to: 1; duration: 100 }
    }
    exit: Transition {
        NumberAnimation { property: "scale"; to: 0.92; duration: 90 }
        NumberAnimation { property: "opacity"; to: 0; duration: 90 }
    }
}
