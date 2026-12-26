// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick
import QtQuick.Controls.Basic

// A box for longer text, which saves when the user leaves it.
Rectangle {
    id: box

    property string value
    property string placeholder
    property int lines: 4
    signal saved(string text)

    implicitHeight: lines * 20 + 24
    radius: 10
    color: Theme.bg
    border.color: area.activeFocus ? Theme.dim : Theme.strong
    onValueChanged: area.text = value

    Flickable {
        id: flick
        anchors { fill: parent; margins: 10 }
        contentHeight: area.implicitHeight
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: Bar {}
        TextArea.flickable: TextArea {
            id: area
            text: box.value
            textFormat: TextEdit.PlainText
            color: Theme.text
            selectionColor: Theme.selection
            selectedTextColor: Theme.text
            wrapMode: TextEdit.Wrap
            padding: 2
            background: null
            Text { // its own hint is cut off after one line
                x: 2
                y: 2
                width: parent.width - 4
                visible: !area.text && !area.preeditText
                text: box.placeholder
                color: Theme.dim
                wrapMode: Text.Wrap
            }
            onActiveFocusChanged: if (!activeFocus && text !== box.value) box.saved(text)
        }
    }
}
