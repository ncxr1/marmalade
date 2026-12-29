// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick

Column {
    id: chart

    required property var view

    spacing: 10

    Text {
        visible: text !== ""
        text: chart.view.title
        textFormat: Text.PlainText
        color: Theme.text
        font.bold: true
    }
    ChartItem {
        id: plot
        width: parent.width
        view: chart.view
        colors: Theme.colors
        at: over.hovered ? indexAt(over.point.position.x) : -1

        HoverHandler { id: over }
        Rectangle {
            readonly property var tip: plot.tip(plot.at)
            readonly property real middle: plot.at < 0 ? 0 : plot.xOf(plot.at)
            visible: plot.at >= 0
            x: middle > plot.width / 2 ? middle - width - 12 : middle + 12
            y: 14
            width: words.width + 24
            height: words.height + 16
            radius: 10
            color: Theme.raised
            border.color: Theme.line
            Column {
                id: words
                x: 12
                y: 8
                spacing: 3
                Text {
                    text: parent.parent.tip.label ?? ""
                    color: Theme.dim
                    font.pixelSize: Theme.tiny
                }
                Repeater {
                    model: parent.parent.tip.rows ?? []
                    Row {
                        id: one
                        required property var modelData
                        spacing: 7
                        Rectangle {
                            anchors.verticalCenter: parent.verticalCenter
                            width: 8
                            height: 8
                            radius: 2
                            color: one.modelData.color
                        }
                        Text {
                            visible: text !== ""
                            text: one.modelData.name
                            color: Theme.dim
                            font.pixelSize: Theme.small
                        }
                        Text {
                            text: one.modelData.value
                            color: Theme.text
                            font.pixelSize: Theme.small
                            font.bold: true
                        }
                    }
                }
            }
        }
    }
}
