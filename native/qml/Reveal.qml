// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick

// Keeps what is being typed in above a phone's keyboard.
Item {
    id: reveal

    required property Flickable area
    readonly property Item typing: Window.activeFocusItem

    function show() {
        if (!Theme.phone || !typing || !Qt.inputMethod.visible)
            return;
        for (let one = typing; one; one = one.parent) {
            if (one !== area.contentItem)
                continue;
            const top = typing.mapToItem(area.contentItem, 0, 0).y - 16;
            const bottom = top + Math.min(typing.height, area.height - 32) + 32;
            if (bottom > area.contentY + area.height)
                area.contentY = bottom - area.height;
            else if (top < area.contentY)
                area.contentY = Math.max(0, top);
        }
    }
    onTypingChanged: Qt.callLater(show)
    Connections {
        target: reveal.area
        function onHeightChanged() { Qt.callLater(reveal.show); }
    }
}
