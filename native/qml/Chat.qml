// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick
import QtQuick.Controls.Basic

Item {
    id: chat

    property string chatId // or nothing for a new one
    property string mode: "chat"
    property bool modes: true // whether Finance can be switched off
    property string place
    property string space
    property string greeting
    property var ideas: []
    signal created(string id)
    signal modeChosen(string mode)

    readonly property var thread: Store.threads[chatId] ?? Store.blank
    readonly property bool compact: width < 560
    readonly property bool empty: !chatId || (thread.loaded && !thread.messages.length && !thread.reply && !thread.problem)
    readonly property real column: Math.min(1720, width) - (Theme.phone ? 24 : compact ? 32 : 64)
    property bool wanted: false // Research, for a chat that isn't there yet
    readonly property bool research: chatId ? Boolean(Store.chats.find(c => c.id === chatId)?.research) : wanted
    property bool pinned: true // follow the answer while it is written

    function follow() {
        if (pinned)
            scroller.contentY = Math.max(0, scroller.contentHeight - scroller.height);
    }
    function send(text) {
        pinned = true;
        Store.send(chatId, text, { mode: mode, place: place, project_id: space || null, research: wanted }, id => created(id));
    }
    onChatIdChanged: {
        pinned = true;
        wanted = false;
        Qt.callLater(follow);
        if (visible && !Theme.phone) // where it brings up the keyboard
            composer.focusField();
    }

    Column {
        id: welcome
        anchors.horizontalCenter: parent.horizontalCenter
        y: Theme.phone ? Math.max(8, (ideas.y - height) / 2) : composer.y - height - 24
        width: Math.min(900, chat.column)
        visible: chat.empty
        Text {
            width: parent.width
            horizontalAlignment: Text.AlignHCenter
            text: chat.greeting
            color: Theme.text
            font.pixelSize: Theme.phone ? 28 : chat.compact ? 20 : 26
            wrapMode: Text.Wrap
        }
    }
    Flickable {
        id: scroller
        anchors { top: parent.top; left: parent.left; right: parent.right; bottom: composer.top; bottomMargin: 8 }
        visible: !chat.empty
        contentHeight: messages.height + 40
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        onContentHeightChanged: Qt.callLater(chat.follow)
        onHeightChanged: Qt.callLater(chat.follow)
        // Only scrolling up lets go of the end, not an answer that grew.
        onMovementEnded: chat.pinned = contentY + height > contentHeight - 60
        ScrollBar.vertical: Bar {
            id: bar
            onPressedChanged: if (!pressed) chat.pinned = scroller.contentY + scroller.height > scroller.contentHeight - 60
        }
        WheelHandler {
            acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
            onWheel: event => {
                const end = Math.max(0, scroller.contentHeight - scroller.height);
                const step = event.pixelDelta.y || event.angleDelta.y * 0.9;
                scroller.contentY = Math.max(0, Math.min(end, scroller.contentY - step));
                chat.pinned = scroller.contentY > end - 60;
            }
        }

        Column {
            id: messages
            anchors.horizontalCenter: parent.horizontalCenter
            y: 12
            width: chat.column

            Repeater {
                model: chat.thread.messages.length
                Loader {
                    id: slot
                    required property int index
                    readonly property var message: chat.thread.messages[index] ?? null
                    readonly property bool last: index === chat.thread.messages.length - 1
                    width: messages.width
                    sourceComponent: !message ? null : message.role === "user" ? mine : its
                    Component {
                        id: mine
                        UserMessage {
                            chatId: chat.chatId
                            message: slot.message
                            canEdit: !chat.thread.reply && slot.message.id > 0
                        }
                    }
                    Component {
                        id: its
                        AssistantMessage {
                            chatId: chat.chatId
                            message: slot.message
                            title: Store.chats.find(c => c.id === chat.chatId)?.title ?? ""
                            last: slot.last && !chat.thread.reply
                        }
                    }
                }
            }
            Loader {
                width: messages.width
                active: Boolean(chat.thread.reply)
                visible: active
                sourceComponent: AssistantMessage {
                    chatId: chat.chatId
                    message: chat.thread.reply ?? ({ content: "", reasoning: "", steps: [], figures: null })
                    live: true
                }
            }
            Text {
                width: parent.width
                visible: text !== ""
                text: chat.thread.note
                color: Theme.dim
                font.pixelSize: Theme.small
                wrapMode: Text.Wrap
            }
            Row {
                visible: chat.thread.problem !== ""
                spacing: 10
                topPadding: 8
                Text {
                    width: Math.min(implicitWidth, messages.width - 90)
                    text: chat.thread.problem
                    color: Theme.bad
                    wrapMode: Text.Wrap
                }
                TextButton {
                    text: "Try again"
                    onClicked: Store.run(chat.chatId, null)
                }
            }
        }
    }
    IconButton {
        anchors { horizontalCenter: parent.horizontalCenter; bottom: composer.top; bottomMargin: 18 }
        visible: !chat.pinned && !chat.empty
        width: 34
        height: 34
        glyph: "down"
        text: "Go to the end"
        background: Rectangle {
            radius: 17
            color: Theme.raised
            border.color: Theme.strong
        }
        onClicked: {
            chat.pinned = true;
            chat.follow();
        }
    }
    Composer {
        id: composer
        anchors.horizontalCenter: parent.horizontalCenter
        width: chat.empty ? Math.min(900, chat.column) : chat.column
        y: chat.empty && !Theme.phone ? (chat.height - height) * 0.46 : chat.height - height - (Theme.phone ? 10 : 16)
        chatId: chat.chatId
        mode: chat.mode
        modes: chat.modes
        research: chat.research
        onSent: text => chat.send(text)
        onModeChosen: mode => chat.modeChosen(mode)
        onResearchChosen: on => {
            if (chat.chatId)
                Store.setResearch(chat.chatId, on);
            else
                chat.wanted = on;
        }
    }
    Flow {
        id: ideas
        anchors.horizontalCenter: Theme.phone ? undefined : parent.horizontalCenter
        x: composer.x
        y: Theme.phone ? composer.y - height - 12 : composer.y + composer.height + 16
        width: {
            let wide = -spacing;
            for (const child of children)
                wide += child.implicitWidth > 0 ? child.implicitWidth + spacing : 0;
            return Math.min(composer.width, wide);
        }
        visible: chat.empty && (!Theme.phone || chat.height > 420) // there is no room above a keyboard
        spacing: 8
        Repeater {
            model: chat.ideas
            PillButton {
                required property string modelData
                width: Math.min(implicitWidth, composer.width)
                text: modelData
                onClicked: chat.send(modelData)
            }
        }
    }
}
