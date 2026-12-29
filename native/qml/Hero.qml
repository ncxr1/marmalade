// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick

// The page's main amount, with a few more beside each other under it.
Column {
    id: hero

    property string name
    property string value
    property var figures: [] // { name, value, note, color }
    property string note

    width: parent ? parent.width : 0
    spacing: 4

    Text {
        text: hero.name
        color: Theme.dim
    }
    Text {
        text: hero.value
        color: Theme.text
        font.pixelSize: 40
        font.bold: true
        font.features: ({ "tnum": 1 })
    }
    Flow {
        width: parent.width
        topPadding: 14
        spacing: 14
        Repeater {
            model: hero.figures
            Column {
                id: one
                required property var modelData
                spacing: 2
                rightPadding: 30
                Text {
                    text: one.modelData.name
                    color: Theme.dim
                    font.pixelSize: Theme.small
                }
                Row {
                    spacing: 7
                    Text {
                        id: main
                        text: one.modelData.value
                        color: one.modelData.color ?? Theme.text
                        font.pixelSize: 17
                        font.bold: true
                    }
                    Text {
                        anchors.baseline: main.baseline
                        visible: text !== ""
                        text: one.modelData.note ?? ""
                        color: one.modelData.color ?? Theme.dim
                        font.pixelSize: Theme.small
                    }
                }
            }
        }
    }
    Text {
        width: parent.width
        topPadding: 8
        visible: text !== ""
        text: hero.note
        color: Theme.dim
        wrapMode: Text.Wrap
    }
}
