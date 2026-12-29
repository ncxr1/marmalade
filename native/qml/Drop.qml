// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Window

// A menu that grows out of what was clicked, which is its parent. On a phone it comes up from the bottom.
Popup {
    id: drop

    property bool atRight: false // lines up with its parent's right side
    property real wide: 200
    property point corner // where its parent is in the window
    property real over: 0 // the room above its parent, and under it
    property real under: 0
    property alias mark: mark
    readonly property bool upward: implicitHeight + 12 > under && over > under

    function toggle() { visible ? close() : open(); }

    x: Theme.phone ? -corner.x : atRight ? parent.width - width : 0
    y: Theme.phone ? parent.Window.height - height - corner.y : upward ? -height - 4 : parent.height + 4
    width: Theme.phone ? parent.Window.width : wide
    padding: Theme.phone ? 10 : 6
    bottomPadding: Theme.phone ? 18 : 6
    margins: Theme.phone ? 0 : 8
    modal: Theme.phone
    focus: Theme.phone
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutsideParent
    Overlay.modal: Rectangle { color: "#73000000" }
    transformOrigin: Theme.phone ? Popup.Bottom : upward ? atRight ? Popup.BottomRight : Popup.BottomLeft : atRight ? Popup.TopRight : Popup.TopLeft
    onAboutToShow: {
        corner = parent.mapToItem(null, 0, 0);
        over = corner.y;
        under = parent.Window.height - over - parent.height;
    }
    background: Rectangle {
        radius: Theme.phone ? 24 : 14
        bottomLeftRadius: Theme.phone ? 0 : radius
        bottomRightRadius: Theme.phone ? 0 : radius
        color: Theme.raised
        border.color: Theme.line
        Glide {
            id: mark
            radius: 9
            color: Theme.hover
        }
    }
    enter: Transition {
        NumberAnimation { property: "scale"; from: Theme.phone ? 0.94 : 0.8; to: 1; duration: 150; easing.type: Easing.OutCubic }
        NumberAnimation { property: "opacity"; from: 0; to: 1; duration: 100 }
    }
    exit: Transition {
        NumberAnimation { property: "scale"; to: 0.92; duration: 90 }
        NumberAnimation { property: "opacity"; to: 0; duration: 90 }
    }
}
