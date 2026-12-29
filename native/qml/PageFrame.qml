// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick
import QtQuick.Controls.Basic

// What the Money and Portfolio pages share: a title with actions, and the assistant beside them.
Item {
    id: frame

    property string title
    property string place
    property string greeting
    property var ideas: []
    property bool waiting: false // for what it shows
    property alias actions: extra.data
    default property alias parts: body.data
    // undefined: the page's latest chat, "": a new one
    property var chosen: undefined
    readonly property string latest: Store.chats.find(c => c.place === place)?.id ?? ""
    readonly property string chatId: chosen === undefined || (chosen && !Store.chats.some(c => c.id === chosen)) ? latest : chosen

    TopBar {
        id: top
        visible: Theme.phone
        title: frame.title
        IconButton {
            glyph: Store.hidden ? "eyeOff" : "eye"
            text: Store.hidden ? "Show amounts" : "Hide amounts"
            color: Theme.text
            onClicked: Store.set({ hide_amounts: !Store.hidden })
        }
    }
    Flickable {
        id: scroller
        anchors { fill: parent; topMargin: top.visible ? top.height : 0; bottomMargin: ask.visible ? ask.height + 20 : 0
            rightMargin: side.visible && !Theme.phone ? side.width : 0 }
        contentHeight: body.y + body.height + 60
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: Bar {}
        Reveal { area: scroller }

        Text {
            visible: !Theme.phone
            x: 32
            y: 20
            text: frame.title
            color: Theme.text
            font.pixelSize: 24
            font.bold: true
        }
        Row {
            anchors { right: parent.right; rightMargin: Theme.margin }
            y: Theme.phone ? 6 : 18
            spacing: 6
            Row {
                id: extra
                spacing: 6
            }
            IconButton {
                visible: !Theme.phone
                anchors.verticalCenter: parent.verticalCenter
                glyph: Store.hidden ? "eyeOff" : "eye"
                text: Store.hidden ? "Show amounts" : "Hide amounts"
                onClicked: Store.set({ hide_amounts: !Store.hidden })
            }
            PillButton {
                visible: !Theme.phone
                text: "Assistant"
                primary: Store.assistant
                onClicked: Store.assistant = !Store.assistant
            }
        }
        Ghost {
            x: Theme.margin
            y: body.y
            width: body.width
            waiting: frame.waiting
        }
        Column {
            id: body
            x: Theme.margin
            y: !Theme.phone ? 72 : extra.width > 0 ? 62 : 10
            width: scroller.width - 2 * Theme.margin
            spacing: 28
            opacity: frame.waiting ? 0 : 1
            Behavior on opacity { NumberAnimation { duration: 250 } }
        }
    }
    PillButton { // opens the assistant, which has the whole screen on a phone
        id: ask
        visible: Theme.phone && !Store.assistant && !Qt.inputMethod.visible
        anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: 12; bottomMargin: 10 }
        height: 52
        text: frame.greeting
        onClicked: Store.assistant = true
    }
    Rectangle {
        id: side
        visible: Store.assistant
        anchors.right: parent.right
        width: Theme.phone ? frame.width : Math.min(460, frame.width * 0.45)
        height: parent.height
        color: Theme.bg
        Rectangle {
            visible: !Theme.phone
            width: 1
            height: parent.height
            color: Theme.line
        }
        MouseArea { anchors.fill: parent } // what is under it isn't touched
        ModelMenu {
            x: 8
            y: 8
            width: Math.min(implicitWidth, parent.width - 120)
        }
        Row {
            anchors { right: parent.right; rightMargin: 8 }
            y: 10
            IconButton {
                visible: frame.chatId !== ""
                glyph: "edit"
                text: "New chat"
                onClicked: frame.chosen = ""
            }
            IconButton {
                visible: frame.chatId !== ""
                glyph: "chat"
                text: "Open as a full chat"
                onClicked: Store.go(frame.chatId)
            }
            IconButton {
                glyph: "close"
                text: "Hide assistant"
                onClicked: Store.assistant = false
            }
        }
        Chat {
            anchors { fill: parent; topMargin: 52; leftMargin: 1 }
            chatId: frame.chatId
            onChatIdChanged: if (chatId && !(Store.threads[chatId] ?? Store.blank).loaded) Store.load(chatId)
            mode: "finance"
            modes: false
            place: frame.place
            greeting: frame.greeting
            ideas: frame.ideas
            onCreated: id => {
                frame.chosen = id;
                Store.refreshChats();
            }
        }
    }
}
