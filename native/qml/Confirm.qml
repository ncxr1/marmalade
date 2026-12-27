// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick
import QtQuick.Controls.Basic

Popup {
    id: dialog

    property string title
    property string text
    property string action
    signal confirmed

    parent: Overlay.overlay
    anchors.centerIn: parent
    width: Math.min(400, parent ? parent.width - 40 : 400)
    padding: 22
    modal: true
    focus: true
    Overlay.modal: Rectangle { color: "#73000000" }
    background: Rectangle {
        radius: 16
        color: Theme.raised
        border.color: Theme.line
    }
    contentItem: Column {
        spacing: 10
        Text {
            width: parent.width
            text: dialog.title
            color: Theme.text
            font.pixelSize: 17
            font.bold: true
            wrapMode: Text.Wrap
        }
        Text {
            width: parent.width
            text: dialog.text
            textFormat: Text.PlainText
            color: Theme.dim
            wrapMode: Text.Wrap
        }
        Item { width: 1; height: 4 }
        Row {
            anchors.right: parent.right
            spacing: 8
            PillButton {
                text: "Cancel"
                onClicked: dialog.close()
            }
            PillButton {
                text: `Hold to ${dialog.action.toLowerCase()}`
                danger: true
                hold: true
                focus: true
                onHeld: {
                    dialog.close();
                    dialog.confirmed();
                }
            }
        }
    }
}
