// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick
import QtQuick.Controls.Basic

Item {
    id: item

    required property var message
    required property string chatId
    property bool canEdit: false
    property bool editing: false
    property bool copied: false
    property bool touched: false // on a phone, a tap shows what can be done with it

    implicitHeight: (editing ? editor.height : bubble.height + 34) + 14

    HoverHandler { id: over }
    Rectangle {
        id: bubble
        anchors.right: parent.right
        y: 14
        visible: !item.editing
        width: Math.min(item.width * 0.8, words.implicitWidth + 36)
        height: words.height + 20
        radius: 20
        color: Theme.soft
        TextEdit {
            id: words
            x: 18
            y: 10
            width: Math.min(implicitWidth, item.width * 0.8 - 36)
            text: item.message.content
            textFormat: TextEdit.PlainText
            color: Theme.text
            font.pixelSize: 16
            wrapMode: TextEdit.Wrap
            readOnly: true
            enabled: !Theme.phone
            selectByMouse: true
            selectionColor: Theme.selection
            selectedTextColor: Theme.text
        }
        TapHandler {
            enabled: Theme.phone
            onTapped: item.touched = !item.touched
        }
    }
    Row {
        anchors { right: parent.right; top: bubble.bottom; topMargin: 2 }
        visible: !item.editing && (Theme.phone ? item.touched : over.hovered)
        IconButton {
            glyph: item.copied ? "check" : "copy"
            text: item.copied ? "Copied" : "Copy"
            size: 16
            onClicked: {
                Writer.copy(item.message.content);
                item.copied = true;
                forget.restart();
            }
        }
        IconButton {
            visible: item.canEdit
            glyph: "edit"
            text: "Edit"
            size: 16
            onClicked: {
                draft.text = item.message.content;
                item.editing = true;
                draft.forceActiveFocus();
            }
        }
    }
    Timer {
        id: forget
        interval: 1500
        onTriggered: item.copied = false
    }
    Rectangle {
        id: editor
        y: 14
        width: parent.width
        height: field.height + 68
        visible: item.editing
        radius: 20
        color: Theme.soft
        Flickable {
            id: field
            x: 14
            y: 12
            width: parent.width - 28
            height: Math.min(draft.implicitHeight, 300)
            contentHeight: draft.implicitHeight
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: Bar {}
            TextArea.flickable: TextArea {
                id: draft
                color: Theme.text
                font.pixelSize: 16
                textFormat: TextEdit.PlainText
                wrapMode: TextEdit.Wrap
                selectionColor: Theme.selection
                selectedTextColor: Theme.text
                padding: 0
                background: null
                Keys.onEscapePressed: item.editing = false
                Keys.onReturnPressed: event => {
                    if (event.modifiers & Qt.ShiftModifier)
                        event.accepted = false;
                    else
                        send.clicked();
                }
            }
        }
        Row {
            anchors { right: parent.right; bottom: parent.bottom; margins: 12 }
            spacing: 8
            PillButton {
                text: "Cancel"
                onClicked: item.editing = false
            }
            PillButton {
                id: send
                text: "Send"
                primary: true
                enabled: draft.text.trim() !== ""
                onClicked: {
                    if (!draft.text.trim())
                        return;
                    item.editing = false;
                    Store.run(item.chatId, { content: draft.text.trim(), replaces: item.message.id });
                }
            }
        }
    }
}
