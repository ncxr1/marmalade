// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick
import QtQuick.Controls.Basic

Item {
    id: row

    required property var chat
    readonly property bool active: Store.page === "chat" && Store.open === chat.id
    property Glide mark: null // what shows it, if the row doesn't itself
    readonly property string key: chat.id

    function show() {
        if (mark && active)
            mark.go(row, key);
        else if (mark?.under === row)
            mark.go(null);
    }
    onActiveChanged: show()
    Component.onCompleted: show()
    readonly property bool busy: Boolean((Store.threads[chat.id] ?? Store.blank).reply)
    property bool renaming: false
    property bool moving: false
    readonly property bool choosing: menu.item?.visible ?? false

    width: parent ? parent.width : 0
    height: Theme.row

    AbstractButton {
        id: button
        anchors.fill: parent
        visible: !row.renaming
        hoverEnabled: !Theme.phone
        text: row.chat.title
        onClicked: Store.go(row.chat.id)
        onPressAndHold: if (Theme.phone) more.clicked()
        background: Rectangle {
            radius: 9
            color: row.active && !row.mark || button.hovered || more.hovered || row.choosing ? Theme.hover : "transparent"
            border.color: Theme.series[0]
            border.width: button.visualFocus ? 2 : 0
        }
        contentItem: Item {
            Text {
                id: title
                anchors.verticalCenter: parent.verticalCenter
                x: 10
                width: parent.width - 20 - (more.visible ? 26 : 0) - (row.busy ? 16 : 0)
                text: row.chat.title
                textFormat: Text.PlainText
                color: Theme.text
                elide: Text.ElideRight
            }
        }
        Tip {
            visible: button.hovered && title.truncated && !row.choosing
            text: row.chat.title.slice(0, 160)
        }
        HoverHandler { cursorShape: Qt.PointingHandCursor }
    }
    Rectangle {
        anchors { verticalCenter: parent.verticalCenter; right: parent.right; rightMargin: more.visible ? 34 : 12 }
        visible: row.busy && !row.renaming
        width: 7
        height: 7
        radius: 4
        color: Theme.series[0]
        SequentialAnimation on opacity {
            running: row.busy
            loops: Animation.Infinite
            NumberAnimation { to: 0.3; duration: 600 }
            NumberAnimation { to: 1; duration: 600 }
        }
    }
    IconButton {
        id: more
        anchors { verticalCenter: parent.verticalCenter; right: parent.right; rightMargin: 2 }
        visible: !row.renaming && (button.hovered || hovered || row.choosing)
        glyph: "more"
        size: 16
        width: 30
        height: 30
        Accessible.name: "More"
        onClicked: {
            menu.active = true;
            menu.item.toggle();
        }
    }
    Loader {
        id: menu
        active: false
        sourceComponent: Drop {
            id: popup
            parent: more
            atRight: true
            wide: 200
            onClosed: row.moving = false
            contentItem: Column {
                MenuRow {
                    visible: !row.moving
                    mark: popup.mark
                    text: "Rename"
                    glyph: "edit"
                    onClicked: {
                        popup.close();
                        name.text = row.chat.title;
                        row.renaming = true;
                        name.forceActiveFocus();
                        name.selectAll();
                    }
                }
                MenuRow {
                    visible: !row.moving && Store.spaces.length > 0
                    mark: popup.mark
                    text: "Move to space"
                    glyph: "folder"
                    onClicked: row.moving = true
                }
                MenuRow {
                    visible: !row.moving
                    mark: popup.mark
                    text: "Hold to delete"
                    glyph: "trash"
                    danger: true
                    hold: true
                    onHeld: {
                        popup.close();
                        Store.remove(row.chat.id);
                    }
                }
                Repeater {
                    model: row.moving ? [{ id: "", name: "Not in a space" }, ...Store.spaces] : []
                    MenuRow {
                        required property var modelData
                        mark: popup.mark
                        text: modelData.name
                        chosen: (row.chat.project_id ?? "") === modelData.id
                        onClicked: {
                            popup.close();
                            Store.move(row.chat.id, modelData.id);
                        }
                    }
                }
            }
        }
    }
    TextField {
        id: name
        anchors.fill: parent
        visible: row.renaming
        color: Theme.text
        selectionColor: Theme.selection
        selectedTextColor: Theme.text
        leftPadding: 10
        verticalAlignment: Text.AlignVCenter
        background: Rectangle {
            radius: 9
            color: Theme.bg
            border.color: Theme.strong
        }
        onEditingFinished: {
            if (!row.renaming)
                return;
            row.renaming = false;
            if (text.trim() && text.trim() !== row.chat.title)
                Store.rename(row.chat.id, text.trim());
        }
        Keys.onEscapePressed: row.renaming = false
    }
}
