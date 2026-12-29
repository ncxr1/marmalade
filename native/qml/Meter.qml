// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick

// How much of something is in use. `engine` is the part the model engine holds.
SettingRow {
    id: meter

    property real used: 0
    property real total: 1
    property real engine: 0
    readonly property real own: Math.min(engine, used)

    stacked: true

    Column {
        width: meter.width
        spacing: 8
        Rectangle {
            width: parent.width
            height: 8
            radius: 4
            color: Theme.soft
            Rectangle {
                width: parent.width * Math.min(1, meter.used / meter.total)
                height: 8
                radius: 4
                color: Theme.accent
                opacity: meter.own > 0 ? 0.4 : 1
            }
            Rectangle {
                width: parent.width * meter.own / meter.total
                height: 8
                radius: 4
                color: Theme.accent
            }
        }
        Text {
            visible: meter.own > 0
            text: `Model engine ${Store.gigabytes(meter.engine)}, everything else ${Store.gigabytes(meter.used - meter.own)}`
            color: Theme.dim
            font.pixelSize: Theme.tiny
        }
    }
}
