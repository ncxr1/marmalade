// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick
import QtQuick.Controls.Basic

// One of many choices, in a list that opens.
AbstractButton {
    id: picker

    property var options: [] // [value, name]
    property var value
    property string none: "Choose"
    property bool plain: false // without a frame, as in a table
    readonly property var at: options.find(o => o[0] === value)
    signal chosen(var value)

    implicitHeight: plain ? 28 : 34
    implicitWidth: Math.min(300, words.implicitWidth + (plain ? 24 : 48))
    hoverEnabled: true
    text: at ? at[1] : none
    onClicked: {
        menu.active = true;
        menu.item.opened ? menu.item.close() : menu.item.open();
    }
    background: Rectangle {
        radius: picker.plain ? 7 : 17
        color: picker.hovered || (menu.item?.opened ?? false) ? Theme.soft : "transparent"
        border.color: picker.visualFocus ? Theme.series[0] : Theme.strong
        border.width: picker.plain && !picker.visualFocus ? 0 : 1
    }
    contentItem: Item {
        Text {
            id: words
            anchors.verticalCenter: parent.verticalCenter
            x: picker.plain ? 6 : 15
            width: parent.width - x - (picker.plain ? 18 : 32)
            text: picker.text
            textFormat: Text.PlainText
            color: Theme.text
            elide: Text.ElideRight
        }
        Icon {
            anchors { verticalCenter: parent.verticalCenter; right: parent.right; rightMargin: picker.plain ? 2 : 11 }
            visible: !picker.plain || picker.hovered || (menu.item?.opened ?? false)
            name: "down"
            size: 14
            color: Theme.dim
        }
    }
    HoverHandler { cursorShape: Qt.PointingHandCursor }

    Loader {
        id: menu
        active: false
        sourceComponent: Popup {
            id: popup
            parent: picker
            y: picker.height + 4
            x: Math.min(0, picker.width - width)
            width: Math.max(picker.width, 210)
            padding: 6
            margins: 8
            background: Rectangle {
                radius: 14
                color: Theme.raised
                border.color: Theme.line
            }
            onOpened: list.positionViewAtIndex(picker.options.indexOf(picker.at), ListView.Contain)
            contentItem: ListView {
                id: list
                implicitHeight: Math.min(contentHeight, 300)
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                model: popup.visible ? picker.options : []
                ScrollBar.vertical: Bar {}
                delegate: MenuRow {
                    required property var modelData
                    width: ListView.view.width
                    text: modelData[1]
                    chosen: modelData[0] === picker.value
                    onClicked: {
                        popup.close();
                        if (modelData[0] !== picker.value)
                            picker.chosen(modelData[0]);
                    }
                }
            }
        }
    }
}
