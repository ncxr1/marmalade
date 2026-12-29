// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick
import QtQuick.Controls.Basic

Rectangle {
    id: sidebar

    signal hidden
    property alias mark: here
    property bool searching: false
    property var found: []
    readonly property string wanted: searching ? search.text.trim() : ""
    // A chat in a space is listed with it. A search looks through all of them.
    readonly property var shown: wanted ? found : Store.chats.filter(c => !c.project_id)
    property string space: Store.chat?.project_id ?? "" // the one that is unfolded

    color: Theme.side

    function when(chat) {
        const day = 24 * 60 * 60 * 1000;
        const midnight = new Date().setHours(0, 0, 0, 0);
        const time = new Date(chat.updated_at).getTime();
        return time >= midnight ? "Today" : time >= midnight - day ? "Yesterday" : time >= midnight - 7 * day ? "Last 7 days"
            : time >= midnight - 30 * day ? "Last 30 days" : "Older";
    }
    function look() {
        const words = wanted;
        if (words)
            Client.call("GET", `/api/conversations?search=${encodeURIComponent(words)}`, null, (problem, chats) => {
                if (!problem && words === wanted)
                    found = chats;
            });
    }
    onWantedChanged: typing.restart()

    Timer {
        id: typing
        interval: 150
        onTriggered: sidebar.look()
    }

    Glide { // one for the pages, the spaces and the chats
        id: here
        within: history
        radius: 9
        color: Theme.hover
    }
    Item {
        id: header
        width: parent.width
        height: 56
        AbstractButton {
            anchors.verticalCenter: parent.verticalCenter
            x: 16
            text: "Marmalade"
            onClicked: Store.go("")
            contentItem: Row {
                spacing: 9
                Image {
                    source: "qrc:/logo.svg"
                    sourceSize: Qt.size(52, 52)
                    width: 26
                    height: 26
                }
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: "Marmalade"
                    color: Theme.text
                    font.pixelSize: 16
                    font.bold: true
                }
            }
            HoverHandler { cursorShape: Qt.PointingHandCursor }
        }
        IconButton {
            anchors { verticalCenter: parent.verticalCenter; right: parent.right; rightMargin: 10 }
            glyph: Theme.phone ? "close" : "sidebar"
            text: Theme.phone ? "Close" : "Hide sidebar"
            onClicked: sidebar.hidden()
        }
    }
    Column {
        id: top
        anchors { top: header.bottom; left: parent.left; right: parent.right; margins: 8; topMargin: 0 }
        SideRow {
            text: "New chat"
            glyph: "edit"
            mark: here
            active: Store.page === "chat" && Store.open === ""
            onClicked: {
                Store.go("");
                Store.side = false;
            }
        }
        SideRow {
            visible: !wide.visible
            text: "Search chats"
            glyph: "search"
            onClicked: {
                sidebar.searching = true;
                search.forceActiveFocus();
            }
        }
        Rectangle { // opens out from the icon
            id: wide
            visible: sidebar.searching || width > 36
            width: sidebar.searching ? parent.width : 36
            height: Theme.row
            radius: 9
            color: Theme.hover
            clip: true
            Behavior on width { NumberAnimation { duration: 200; easing.type: Easing.OutCubic } }
            Icon {
                anchors.verticalCenter: parent.verticalCenter
                x: 10
                name: "search"
            }
            TextField {
                id: search
                x: 32
                width: top.width - 66
                height: parent.height
                color: Theme.text
                placeholderText: "Search chats"
                placeholderTextColor: Theme.dim
                selectionColor: Theme.selection
                selectedTextColor: Theme.text
                verticalAlignment: Text.AlignVCenter
                background: null
                Keys.onEscapePressed: close.clicked()
            }
            IconButton {
                id: close
                opacity: Math.max(0, Math.min(1, (wide.width - 120) / 60)) // not over the icon
                anchors { verticalCenter: parent.verticalCenter; right: parent.right; rightMargin: 2 }
                glyph: "close"
                size: 14
                text: "Close search"
                onClicked: {
                    search.clear();
                    sidebar.searching = false;
                }
            }
        }
        SideRow {
            text: "Money"
            glyph: "money"
            mark: here
            active: Store.page === "money"
            onClicked: Store.goPage("money")
        }
        SideRow {
            visible: !Theme.phone
            text: "Portfolio"
            glyph: "portfolio"
            mark: here
            active: Store.page === "portfolio"
            onClicked: Store.goPage("portfolio")
        }
    }
    SideRow {
        id: bottom
        anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: 8 }
        width: undefined
        text: "Settings"
        glyph: "settings"
        onClicked: {
            Store.side = false;
            Store.section = Theme.phone ? "menu" : "general";
        }
    }
    Flickable {
        id: history
        anchors { top: top.bottom; bottom: bottom.top; bottomMargin: 4; left: parent.left; right: parent.right }
        contentHeight: list.height + 16
        clip: true
        Reveal { area: history }
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: Bar {}

        Column {
            id: list
            x: 8
            y: 4
            width: history.width - 16

            Text {
                visible: !sidebar.wanted
                text: "Spaces"
                color: Theme.dim
                font.pixelSize: Theme.tiny
                leftPadding: 10
                topPadding: 12
                bottomPadding: 4
            }
            Repeater {
                model: sidebar.wanted ? [] : Store.spaces
                Column {
                    id: folder
                    required property var modelData
                    readonly property bool unfolded: sidebar.space === modelData.id
                    width: list.width
                    SideRow {
                        text: folder.modelData.name
                        key: folder.modelData.id
                        glyph: "folder"
                        mark: here
                        active: Store.page === "space" && Store.spaceId === folder.modelData.id
                        onClicked: {
                            sidebar.space = folder.modelData.id;
                            Store.goSpace(folder.modelData.id);
                        }
                    }
                    Repeater {
                        model: folder.unfolded ? Store.chats.filter(c => c.project_id === folder.modelData.id) : []
                        ChatRow {
                            required property var modelData
                            mark: here
                            chat: modelData
                            x: 18
                            width: list.width - 18
                        }
                    }
                }
            }
            SideRow {
                visible: !sidebar.wanted && !naming.visible
                text: "New space"
                glyph: "plus"
                onClicked: {
                    naming.clear();
                    naming.visible = true;
                    naming.forceActiveFocus();
                }
            }
            Field {
                id: naming
                visible: false
                width: parent.width
                placeholderText: "Name of the space"
                onEditingFinished: {
                    const name = text.trim();
                    if (!visible)
                        return;
                    visible = false;
                    focus = false; // or a phone brings the keyboard back with the menu
                    if (name)
                        Client.call("POST", "/api/projects", { name }, (failed, made) => {
                            Store.problem = failed;
                            if (failed)
                                return;
                            Store.spaces = [...Store.spaces, made];
                            sidebar.space = made.id;
                            Store.goSpace(made.id);
                        });
                }
                Keys.onEscapePressed: visible = false
            }
            Repeater {
                model: sidebar.shown
                Column {
                    id: entry
                    required property var modelData
                    required property int index
                    readonly property string group: sidebar.when(modelData)
                    width: list.width
                    Text {
                        visible: entry.index === 0 || sidebar.when(sidebar.shown[entry.index - 1]) !== entry.group
                        text: entry.group
                        color: Theme.dim
                        font.pixelSize: Theme.tiny
                        leftPadding: 10
                        topPadding: 14
                        bottomPadding: 4
                    }
                    ChatRow {
                        mark: here
                        chat: entry.modelData
                    }
                }
            }
            Text {
                visible: sidebar.wanted !== "" && !sidebar.shown.length
                text: "No chats found."
                color: Theme.dim
                padding: 10
            }
        }
    }
}
