// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick

// A line that explains something, with one thing to do about it.
Rectangle {
    id: banner

    property string text
    property string action
    signal pressed

    width: parent ? parent.width : 0
    height: words.height + 22
    radius: 12
    color: Theme.soft

    Text {
        id: words
        x: 16
        y: 11
        width: parent.width - 32
        text: Store.safe(banner.text) + (banner.action ? ` <a href="do">${banner.action}</a>` : "")
        textFormat: Text.StyledText
        color: Theme.text
        linkColor: Theme.brand
        wrapMode: Text.Wrap
        onLinkActivated: banner.pressed()
        HoverHandler { cursorShape: parent.hoveredLink ? Qt.PointingHandCursor : Qt.ArrowCursor }
    }
}
