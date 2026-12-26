// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick
import QtQuick.Controls.Basic

// A day from today on, from a calendar.
AbstractButton {
    id: picker

    property string value // as 2026-12-31, or nothing
    property string none: "Not set"
    property date month: new Date()
    readonly property string today: Store.isoDay(new Date())
    readonly property var days: { // six weeks, from a Sunday
        const before = new Date(month.getFullYear(), month.getMonth(), 1).getDay();
        return Array.from({ length: 42 }, (_, n) => new Date(month.getFullYear(), month.getMonth(), 1 - before + n));
    }
    signal chosen(string day)

    implicitHeight: 34
    implicitWidth: 200
    hoverEnabled: true
    text: value ? Writer.date(value) : none
    onClicked: {
        const [year, at] = (value || today).split("-").map(Number);
        month = new Date(year, at - 1, 1);
        menu.opened ? menu.close() : menu.open();
    }
    background: Rectangle {
        radius: 17
        color: picker.hovered || menu.opened ? Theme.soft : "transparent"
        border.color: picker.visualFocus ? Theme.series[0] : Theme.strong
    }
    contentItem: Item {
        Text {
            anchors.verticalCenter: parent.verticalCenter
            x: 15
            text: picker.text
            color: Theme.text
        }
        Icon {
            anchors { verticalCenter: parent.verticalCenter; right: parent.right; rightMargin: 12 }
            name: "calendar"
            size: 15
            color: Theme.dim
        }
    }
    HoverHandler { cursorShape: Qt.PointingHandCursor }

    Popup {
        id: menu
        y: picker.height + 4
        width: 276
        padding: 12
        margins: 8
        background: Rectangle {
            radius: 14
            color: Theme.raised
            border.color: Theme.line
        }
        contentItem: Column {
            spacing: 6
            Item {
                width: parent.width
                height: 32
                Text {
                    anchors.centerIn: parent
                    text: Writer.date(Store.isoDay(picker.month).slice(0, 7))
                    color: Theme.text
                    font.bold: true
                }
                IconButton {
                    glyph: "left"
                    enabled: Store.isoDay(picker.month).slice(0, 7) > picker.today.slice(0, 7)
                    onClicked: picker.month = new Date(picker.month.getFullYear(), picker.month.getMonth() - 1, 1)
                }
                IconButton {
                    anchors.right: parent.right
                    glyph: "right"
                    onClicked: picker.month = new Date(picker.month.getFullYear(), picker.month.getMonth() + 1, 1)
                }
            }
            Row {
                Repeater {
                    model: ["S", "M", "T", "W", "T", "F", "S"]
                    Text {
                        required property string modelData
                        width: 36
                        horizontalAlignment: Text.AlignHCenter
                        text: modelData
                        color: Theme.dim
                        font.pixelSize: 12
                    }
                }
            }
            Flow {
                width: 252
                Repeater {
                    model: picker.days
                    AbstractButton {
                        id: day
                        required property var modelData
                        readonly property string iso: Store.isoDay(modelData)
                        readonly property bool on: iso === picker.value
                        width: 36
                        height: 32
                        hoverEnabled: true
                        enabled: iso >= picker.today
                        opacity: !enabled ? 0.3 : modelData.getMonth() === picker.month.getMonth() ? 1 : 0.55
                        text: String(modelData.getDate())
                        onClicked: {
                            menu.close();
                            picker.chosen(iso);
                        }
                        background: Rectangle {
                            radius: 9
                            color: day.on ? Theme.action : day.hovered ? Theme.hover : "transparent"
                            border.color: Theme.strong
                            border.width: day.iso === picker.today && !day.on ? 1 : 0
                        }
                        contentItem: Text {
                            text: day.text
                            color: day.on ? Theme.onAction : Theme.text
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                        }
                    }
                }
            }
            TextButton {
                visible: picker.value !== ""
                text: "Clear"
                color: Theme.brand
                onClicked: {
                    menu.close();
                    picker.chosen("");
                }
            }
        }
    }
}
