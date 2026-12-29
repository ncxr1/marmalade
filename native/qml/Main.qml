// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick
import QtQuick.Controls.Basic

ApplicationWindow {
    id: window

    property bool sidebar: true
    property bool phone: Qt.platform.os === "android"

    width: 1360
    height: 900
    minimumWidth: phone ? 0 : 560
    minimumHeight: phone ? 0 : 420
    visible: true
    title: "Marmalade"
    color: Theme.bg

    Binding {
        target: Theme
        property: "phone"
        value: window.phone
    }

    /// Closes what is on top, as a phone's back button does. False when there is nothing left to close.
    function back() {
        if (Store.side)
            Store.side = false;
        else if (Store.assistant && Store.page === "money")
            Store.assistant = false;
        else if (Store.page !== "chat" || Store.open !== "")
            Store.go("");
        else
            return false;
        return true;
    }
    onClosing: close => {
        if (Qt.platform.os === "android" && !back())
            Client.putAway();
        close.accepted = Qt.platform.os !== "android";
    }

    component Place: Kept {
        property string page
        on: Store.page === page
        anchors { fill: parent; leftMargin: window.sidebar || window.phone ? 0 : 40 }
    }

    Shortcut {
        sequence: "Ctrl+Shift+O"
        onActivated: Store.go("")
    }
    Shortcut {
        sequence: "Ctrl+,"
        onActivated: Store.section = "general"
    }
    Settings {}
    Sidebar {
        id: side
        parent: window.phone ? drawer.contentItem : window.contentItem
        width: window.phone ? drawer.width : 260
        height: parent.height
        visible: window.sidebar || window.phone
        onHidden: window.phone ? Store.side = false : window.sidebar = false
    }
    readonly property color shade: Theme.bg
    onShadeChanged: Client.paintBars(shade, Theme.dark)
    Component.onCompleted: Client.paintBars(shade, Theme.dark)

    Drawer {
        id: drawer
        width: Math.min(322, window.width - 50)
        height: window.height
        interactive: window.phone
        padding: 0
        background: Rectangle { color: Theme.side }
        Overlay.modal: Rectangle { color: "#73000000" }
        onOpened: Store.side = true
        onClosed: Store.side = false
        Connections {
            target: Store
            function onSideChanged() { Store.side ? drawer.open() : drawer.close(); }
            function onPageChanged() { Store.side = false; }
            function onOpenChanged() { Store.side = false; }
            function onSpaceIdChanged() { Store.side = false; }
        }
    }
    Item {
        anchors { fill: parent; leftMargin: side.visible && !window.phone ? side.width : 0 }
        IconButton {
            id: showSide
            x: 12
            y: 10
            visible: !window.sidebar && !window.phone
            glyph: "sidebar"
            text: "Show sidebar"
            onClicked: window.sidebar = true
        }
        ModelMenu {
            x: window.phone ? (parent.width - width) / 2 : showSide.visible ? 50 : 14
            y: 8
            z: 1
            width: Math.min(implicitWidth, parent.width - 116)
            visible: Store.page === "chat" && (!window.phone || Store.open === "")
        }
        TopBar {
            visible: window.phone && Store.page === "chat"
            title: Store.chat?.title ?? ""
            IconButton {
                visible: Store.open !== ""
                glyph: "edit"
                text: "New chat"
                color: Theme.text
                onClicked: Store.go("")
            }
        }
        TextButton {
            anchors { right: parent.right; rightMargin: 24; verticalCenter: showSide.verticalCenter }
            visible: !window.phone && Store.page === "chat" && Boolean(Store.chat?.project_id)
            text: Store.spaces.find(s => s.id === Store.chat?.project_id)?.name ?? ""
            color: hovered ? Theme.text : Theme.dim
            onClicked: Store.goSpace(Store.chat.project_id)
        }
        Chat {
            anchors { fill: parent; topMargin: window.phone ? 60 : 52 }
            visible: Store.page === "chat"
            chatId: Store.open
            mode: Store.openMode
            greeting: mode === "finance" ? "What do you want to know about your money?" : "How can I help?"
            ideas: mode === "finance"
                ? ["How is this month going?", "What did I spend on food last month?", window.phone ? "Which subscriptions do I pay for?" : "How are my investments doing?"]
                : ["Explain how index funds work", "Help me write a difficult email", "Give me a simple dinner idea"]
            onCreated: id => Store.go(id)
            onModeChosen: mode => Store.setMode(mode)
        }
        Place {
            page: "money"
            sourceComponent: MoneyPage {}
        }
        Place {
            page: "portfolio"
            sourceComponent: PortfolioPage {}
        }
        Place {
            page: "space"
            sourceComponent: SpacePage {}
        }
    }
}
