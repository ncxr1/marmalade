// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick
import QtQuick.Controls.Basic

TextField {
    id: field

    property string value // what is saved
    property bool secret: false
    signal saved(string text) // when the user is done with it, not on every key

    implicitHeight: Theme.phone ? 44 : 36
    implicitWidth: 220
    leftPadding: 12
    rightPadding: 12
    color: Theme.text
    placeholderTextColor: Theme.dim
    selectionColor: Theme.selection
    selectedTextColor: Theme.text
    verticalAlignment: Text.AlignVCenter
    echoMode: secret ? TextInput.Password : TextInput.Normal
    selectByMouse: true
    text: value
    onValueChanged: text = value
    onEditingFinished: if (text !== value) saved(text)
    // A phone's keyboard can be put away, or the page left, without the box ever being done with.
    onVisibleChanged: if (!visible && Theme.phone && text !== value) saved(text)
    Connections {
        target: Qt.inputMethod
        enabled: Theme.phone && field.activeFocus
        function onVisibleChanged() {
            if (!Qt.inputMethod.visible)
                field.focus = false;
        }
    }
    background: Rectangle {
        radius: 10
        color: Theme.bg
        border.color: field.activeFocus ? Theme.dim : Theme.strong
    }
}
