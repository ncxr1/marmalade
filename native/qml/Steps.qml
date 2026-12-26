// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick

// What was looked up for an answer: one line, which opens to every step and its result.
Column {
    id: steps

    property var items: []
    property bool live: false
    property bool open: false

    spacing: 4

    TextButton {
        visible: !steps.live
        text: steps.items.length === 1 ? steps.items[0].label : `Looked at ${steps.items.length} things`
        color: hovered ? Theme.text : Theme.dim
        glyph: steps.open ? "down" : "right"
        onClicked: steps.open = !steps.open
    }
    Repeater {
        model: steps.live || steps.open ? steps.items.length : 0
        Column {
            id: step
            required property int index
            readonly property var modelData: steps.items[index] ?? ({ label: "", result: "" })
            readonly property bool running: modelData.ok === undefined || modelData.ok === null
            property bool unfolded: false
            width: steps.width
            spacing: 6

            Row {
                id: line
                spacing: 8
                Icon {
                    anchors.verticalCenter: parent.verticalCenter
                    name: step.running ? "search" : step.modelData.ok ? "check" : "retry"
                    size: 14
                    color: Theme.dim
                }
                Text {
                    text: step.modelData.label + (step.running || step.modelData.ok ? "" : step.modelData.repeat ? "  (already done)" : "  (tried again)")
                    textFormat: Text.PlainText
                    width: Math.min(implicitWidth, steps.width - 30)
                    color: tap.containsMouse ? Theme.text : Theme.dim
                    elide: Text.ElideRight
                    MouseArea {
                        id: tap
                        anchors.fill: parent
                        hoverEnabled: true
                        enabled: !step.running
                        cursorShape: Qt.PointingHandCursor
                        onClicked: step.unfolded = !step.unfolded
                    }
                }
            }
            Loader {
                active: step.unfolded
                visible: active
                x: 22
                width: steps.width - 22
                sourceComponent: Rectangle {
                    height: result.height + 20
                    radius: 10
                    color: Theme.soft
                    TextEdit {
                        id: result
                        x: 14
                        y: 10
                        width: parent.width - 28
                        text: step.modelData.result ?? ""
                        textFormat: TextEdit.PlainText
                        color: Theme.text
                        font.pixelSize: 13
                        wrapMode: TextEdit.Wrap
                        readOnly: true
                        selectByMouse: true
                        selectionColor: Theme.selection
                        selectedTextColor: Theme.text
                    }
                }
            }
        }
    }
}
