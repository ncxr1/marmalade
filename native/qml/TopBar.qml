// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick

// The top of every page on a phone: the menu, what is open, and what to do with it.
Item {
    id: bar

    property string title
    property bool back: false // goes back instead of to the menu
    default property alias parts: right.data
    signal goBack

    width: parent ? parent.width : 0
    height: 60

    IconButton {
        id: menu
        anchors.verticalCenter: parent.verticalCenter
        x: 6
        glyph: bar.back ? "left" : "menu"
        text: bar.back ? "Back" : "Menu"
        color: Theme.text
        onClicked: bar.back ? bar.goBack() : Store.side = true
    }
    Text {
        readonly property real edge: Math.max(menu.x + menu.width, right.width + 6) + 8
        anchors.verticalCenter: parent.verticalCenter
        x: edge
        width: parent.width - 2 * edge
        horizontalAlignment: Text.AlignHCenter
        text: bar.title
        textFormat: Text.PlainText
        color: Theme.text
        font.bold: true
        elide: Text.ElideRight
    }
    Row {
        id: right
        anchors { verticalCenter: parent.verticalCenter; right: parent.right; rightMargin: 6 }
    }
}
