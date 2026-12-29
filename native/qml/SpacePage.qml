// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs

// One space: a new chat in it, its chats, its files and its instructions.
Item {
    id: page

    readonly property var space: Store.space
    readonly property var chats: Store.chats.filter(c => c.project_id === Store.spaceId)
    readonly property bool wide: scroller.width > 860
    property var files: []
    property var reading: [] // { space, url, name } of files on their way in
    readonly property var coming: reading.filter(f => f.space === Store.spaceId)
    property var problems: []
    property bool renaming: false

    function load() {
        const id = Store.spaceId;
        Client.call("GET", `/api/projects/${id}/files`, null, (failed, found) => {
            if (id !== Store.spaceId)
                return;
            if (failed)
                problems = [failed];
            else
                files = found;
        });
    }
    function add(urls) {
        problems = [];
        const waiting = reading.length;
        reading = [...reading, ...[...urls].map(url => ({ space: Store.spaceId, url, name: decodeURIComponent(String(url)).split("/").pop() }))];
        if (!waiting)
            next();
    }
    function next() { // one after another, so that many large files aren't all sent at once
        if (!reading.length)
            return;
        const { space, url } = reading[0];
        Client.upload(`/api/projects/${space}/files`, url, failed => {
            reading = reading.slice(1);
            if (space === Store.spaceId) {
                if (failed)
                    problems = [...problems, failed];
                load();
            }
            next();
        });
    }
    function drop(file) {
        Client.call("DELETE", `/api/projects/${Store.spaceId}/files/${file}`, null, failed => {
            problems = failed ? [failed] : [];
            load();
        });
    }
    function save(change) {
        Client.call("PATCH", `/api/projects/${Store.spaceId}`, change, failed => {
            problems = failed ? [failed] : [];
            Store.refreshSpaces();
        });
    }
    function size(bytes) { return bytes < 1000 ? `${bytes} bytes` : bytes < 1e6 ? `${Math.round(bytes / 1000)} KB` : `${(bytes / 1e6).toFixed(1)} MB`; }

    Connections {
        target: Store
        function onSpaceIdChanged() {
            page.files = [];
            page.problems = [];
            page.renaming = false;
            page.load();
        }
    }
    Component.onCompleted: load()

    DropArea {
        id: drop
        anchors.fill: parent
        onDropped: event => page.add(event.urls)
    }
    FileDialog {
        id: chooser
        fileMode: FileDialog.OpenFiles
        onAccepted: page.add(selectedFiles)
    }
    Confirm {
        id: removing
        title: "Delete this space?"
        text: "Its instructions and files go away. Your own copies of the files stay" + (page.chats.length ? ", and its chats move back to your other chats." : ".")
        action: "Delete"
        onConfirmed: Client.call("DELETE", `/api/projects/${Store.spaceId}`, null, failed => {
            page.problems = failed ? [failed] : [];
            if (failed)
                return;
            Store.go("");
            Store.refresh();
        })
    }

    TopBar {
        id: top
        visible: Theme.phone
    }
    Flickable {
        id: scroller
        anchors { fill: parent; topMargin: top.visible ? 48 : 0 }
        contentHeight: all.height + 60
        Reveal { area: scroller }
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: Bar {}

        Column {
            id: all
            x: Theme.margin
            y: Theme.phone ? 8 : 24
            width: scroller.width - 2 * Theme.margin
            spacing: 22

            Row {
                spacing: 12
                Icon {
                    anchors.verticalCenter: parent.verticalCenter
                    name: "folder"
                    size: 24
                }
                Text {
                    visible: !page.renaming
                    width: Math.min(implicitWidth, all.width - 24 - 2 * 44 - 36)
                    elide: Text.ElideRight
                    anchors.verticalCenter: parent.verticalCenter
                    text: page.space?.name ?? "This space isn't there anymore."
                    textFormat: Text.PlainText
                    color: Theme.text
                    font.pixelSize: 24
                    font.bold: true
                }
                Field {
                    id: name
                    visible: page.renaming
                    width: Math.min(320, all.width - 36)
                    onEditingFinished: {
                        if (page.renaming && text.trim() && text.trim() !== page.space.name)
                            page.save({ name: text.trim() });
                        page.renaming = false;
                    }
                    Keys.onEscapePressed: page.renaming = false
                }
                IconButton {
                    visible: page.space !== null && !page.renaming
                    anchors.verticalCenter: parent.verticalCenter
                    glyph: "edit"
                    size: 16
                    text: "Rename"
                    onClicked: {
                        name.text = page.space.name;
                        page.renaming = true;
                        name.forceActiveFocus();
                        name.selectAll();
                    }
                }
                IconButton {
                    visible: page.space !== null && !page.renaming
                    anchors.verticalCenter: parent.verticalCenter
                    glyph: "trash"
                    size: 16
                    text: "Delete"
                    onClicked: removing.open()
                }
            }
            Composer {
                width: parent.width
                visible: page.space !== null
                mode: Store.openMode
                onModeChosen: mode => Store.setMode(mode)
                onResearchChosen: on => research = on
                onSent: text => {
                    Store.send("", text, { mode: Store.openMode, place: "", project_id: Store.spaceId, research }, id => Store.go(id));
                    research = false;
                }
            }
            Flow {
                width: parent.width
                visible: page.space !== null
                spacing: 40

                Column {
                    width: page.wide ? (parent.width - 40) / 2 : parent.width
                    spacing: 4
                    Text {
                        height: 38
                        text: "Chats"
                        color: Theme.text
                        font.bold: true
                        verticalAlignment: Text.AlignVCenter
                    }
                    Repeater {
                        model: page.chats
                        AbstractButton {
                            id: one
                            required property var modelData
                            width: parent.width
                            height: Theme.phone ? 48 : 40
                            hoverEnabled: !Theme.phone
                            onClicked: Store.go(modelData.id)
                            background: Rectangle {
                                radius: 9
                                color: one.hovered ? Theme.soft : "transparent"
                            }
                            contentItem: Item {
                                Text {
                                    anchors.verticalCenter: parent.verticalCenter
                                    x: 10
                                    width: parent.width - when.width - 34
                                    text: one.modelData.title
                                    textFormat: Text.PlainText
                                    color: Theme.text
                                    elide: Text.ElideRight
                                }
                                Text {
                                    id: when
                                    anchors { verticalCenter: parent.verticalCenter; right: parent.right; rightMargin: 10 }
                                    text: Store.ago(one.modelData.updated_at)
                                    color: Theme.dim
                                    font.pixelSize: Theme.tiny
                                }
                            }
                            HoverHandler { cursorShape: Qt.PointingHandCursor }
                        }
                    }
                    Text {
                        visible: !page.chats.length
                        width: parent.width
                        text: Theme.phone ? "None yet. Ask something above, or hold a chat in the menu to move it here." : "None yet. Ask something above, or move a chat here from its menu in the sidebar."
                        color: Theme.dim
                        wrapMode: Text.Wrap
                    }
                }
                Column {
                    width: page.wide ? (parent.width - 40) / 2 : parent.width
                    spacing: 10
                    Item {
                        width: parent.width
                        height: Theme.tap
                        Text {
                            anchors.verticalCenter: parent.verticalCenter
                            text: "Files"
                            color: Theme.text
                            font.bold: true
                        }
                        PillButton {
                            anchors.right: parent.right
                            text: "Add files"
                            onClicked: chooser.open()
                        }
                    }
                    Rectangle {
                        width: parent.width
                        height: list.height + 20
                        radius: 12
                        color: drop.containsDrag ? Theme.brandSoft : "transparent"
                        border.color: drop.containsDrag ? Theme.brand : Theme.line
                        Column {
                            id: list
                            x: 12
                            y: 10
                            width: parent.width - 24
                            Text {
                                visible: !page.files.length && !page.coming.length
                                width: parent.width
                                text: (Theme.phone ? "Add files for this space's chats to read." : "Drop files here for this space's chats to read.") + " PDF, Word, Excel, PowerPoint, CSV and text files work."
                                color: Theme.dim
                                wrapMode: Text.Wrap
                            }
                            Repeater {
                                model: [...page.files, ...page.coming.map(({ name }) => ({ id: 0, name, size: 0 }))]
                                Item {
                                    id: file
                                    required property var modelData
                                    width: list.width
                                    height: Theme.tap
                                    Icon {
                                        anchors.verticalCenter: parent.verticalCenter
                                        name: "file"
                                        size: 16
                                        color: Theme.dim
                                    }
                                    Text {
                                        anchors.verticalCenter: parent.verticalCenter
                                        x: 26
                                        width: parent.width - 150
                                        text: file.modelData.name
                                        textFormat: Text.PlainText
                                        color: file.modelData.id ? Theme.text : Theme.dim
                                        elide: Text.ElideMiddle
                                    }
                                    Text {
                                        anchors { verticalCenter: parent.verticalCenter; right: parent.right; rightMargin: 40 }
                                        text: file.modelData.id ? page.size(file.modelData.size) : "Reading"
                                        color: Theme.dim
                                        font.pixelSize: Theme.tiny
                                    }
                                    IconButton {
                                        anchors { verticalCenter: parent.verticalCenter; right: parent.right }
                                        visible: file.modelData.id !== 0
                                        glyph: "trash"
                                        size: 16
                                        text: "Remove"
                                        onClicked: page.drop(file.modelData.id)
                                    }
                                }
                            }
                        }
                    }
                    Repeater {
                        model: page.problems
                        Text {
                            required property string modelData
                            width: parent.width
                            text: modelData
                            color: Theme.bad
                            wrapMode: Text.Wrap
                        }
                    }
                    Text {
                        text: "Instructions"
                        color: Theme.text
                        font.bold: true
                        topPadding: 10
                    }
                    Writing {
                        width: parent.width
                        lines: 6
                        value: page.space?.instructions ?? ""
                        placeholder: "What every chat in this space should know or do. For example: We're looking in Montreal, up to 550,000."
                        onSaved: instructions => page.save({ instructions })
                    }
                }
            }
        }
    }
}
