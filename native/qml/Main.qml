// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick
import QtQuick.Controls.Basic

ApplicationWindow {
    id: window

    property bool sidebar: true

    width: 1360
    height: 900
    minimumWidth: 560
    minimumHeight: 420
    visible: true
    title: "Marmalade"
    color: Theme.bg

    component Place: Kept {
        property string page
        on: Client.ready && Store.page === page
        anchors { fill: parent; leftMargin: window.sidebar ? 0 : 40 }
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
        width: 260
        height: parent.height
        visible: window.sidebar
        onHidden: window.sidebar = false
    }
    Item {
        anchors { fill: parent; leftMargin: side.visible ? side.width : 0 }
        IconButton {
            id: showSide
            x: 12
            y: 10
            visible: !window.sidebar
            glyph: "sidebar"
            text: "Show sidebar"
            onClicked: window.sidebar = true
        }
        ModelMenu {
            x: showSide.visible ? 50 : 14
            y: 8
            visible: Client.ready && Store.page === "chat"
        }
        TextButton {
            anchors { right: parent.right; rightMargin: 24; verticalCenter: showSide.verticalCenter }
            visible: Client.ready && Store.page === "chat" && Boolean(Store.chat?.project_id)
            text: Store.spaces.find(s => s.id === Store.chat?.project_id)?.name ?? ""
            color: hovered ? Theme.text : Theme.dim
            onClicked: Store.goSpace(Store.chat.project_id)
        }
        Chat {
            anchors { fill: parent; topMargin: 52 }
            visible: Client.ready && Store.page === "chat"
            chatId: Store.open
            mode: Store.openMode
            greeting: mode === "finance" ? "What do you want to know about your money?" : "How can I help?"
            ideas: mode === "finance"
                ? ["How is this month going?", "What did I spend on food last month?", "How are my investments doing?"]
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
        Text {
            anchors.centerIn: parent
            width: Math.min(420, parent.width - 40)
            visible: !Client.ready
            text: Client.problem || "Starting Marmalade"
            color: Theme.dim
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.Wrap
        }
    }
}
