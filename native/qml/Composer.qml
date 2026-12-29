// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick
import QtQuick.Controls.Basic

Column {
    id: composer

    property string chatId
    property string mode: "chat"
    property bool modes: true
    property bool research: false
    readonly property bool busy: (Store.threads[chatId] ?? Store.blank).reply !== null
    readonly property bool finance: mode === "finance"
    readonly property bool web: Boolean(Store.settings?.web_search)
    // Only the icons when their names don't fit next to the send button.
    readonly property bool tight: (modes ? finances.full : 0) + searches.full + digs.full + 80 > width
    signal sent(string text)
    signal modeChosen(string mode)
    signal researchChosen(bool on)

    spacing: 8

    function send() {
        if (busy || !field.text.trim())
            return;
        const text = field.text;
        field.clear();
        sent(text);
    }
    function focusField() { field.forceActiveFocus(); }

    component Toggle: AbstractButton {
        id: toggle
        property string glyph
        property bool on: false
        property string about
        property bool bare: false
        readonly property real full: name.implicitWidth + 44
        implicitHeight: Theme.tap
        leftPadding: 10
        rightPadding: bare ? 10 : 12
        Accessible.name: text
        hoverEnabled: !Theme.phone
        readonly property color ink: on ? Theme.brand : hovered ? Theme.text : Theme.dim
        background: Rectangle {
            radius: height / 2
            color: toggle.on ? Theme.brandSoft : toggle.hovered ? Theme.soft : "transparent"
            border.color: Theme.series[0]
            border.width: toggle.visualFocus ? 2 : 0
        }
        contentItem: Row {
            spacing: 6
            Icon {
                anchors.verticalCenter: parent.verticalCenter
                name: toggle.glyph
                size: Theme.phone ? 20 : 16
                color: toggle.ink
            }
            Text {
                id: name
                visible: !toggle.bare
                anchors.verticalCenter: parent.verticalCenter
                text: toggle.text
                color: toggle.ink
            }
        }
        HoverHandler { cursorShape: Qt.PointingHandCursor }
        Tip {
            visible: toggle.hovered
            text: toggle.about
        }
    }

    Text {
        width: parent.width
        visible: text !== ""
        text: Store.hurdle || Store.problem
        color: Store.hurdle ? Theme.dim : Theme.bad
        wrapMode: Text.Wrap
    }
    Rectangle {
        width: parent.width
        height: box.height + Theme.tap + 28
        radius: 26
        color: Theme.raised
        border.color: Theme.strong

        TapHandler { onTapped: field.forceActiveFocus() }
        Flickable {
            id: box
            x: 16
            y: 12
            width: parent.width - 32
            height: Math.min(field.implicitHeight, 220)
            contentHeight: field.implicitHeight
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: Bar {}
            TextArea.flickable: TextArea {
                id: field
                focus: !Theme.phone // where it brings up the keyboard
                color: Theme.text
                font.pixelSize: 16
                textFormat: TextEdit.PlainText
                wrapMode: TextEdit.Wrap
                placeholderText: composer.research ? "What should it research?" : composer.finance && composer.modes ? "Ask about your money" : "Ask anything"
                placeholderTextColor: Theme.dim
                selectionColor: Theme.selection
                selectedTextColor: Theme.text
                padding: 2
                background: null
                Keys.onReturnPressed: event => {
                    if (Theme.phone || event.modifiers & Qt.ShiftModifier)
                        event.accepted = false;
                    else
                        composer.send();
                }
                Keys.onEnterPressed: composer.send()
            }
        }
        Row {
            anchors { left: parent.left; bottom: parent.bottom; leftMargin: 10; bottomMargin: 10 }
            spacing: 4
            Toggle {
                id: finances
                bare: composer.tight
                visible: composer.modes
                text: "Finance"
                glyph: "portfolio"
                on: composer.finance
                about: on ? "Finance is on: it can look things up in your accounts" : "Turn on Finance to ask about your own accounts"
                onClicked: composer.modeChosen(on ? "chat" : "finance")
            }
            Toggle {
                id: searches
                bare: composer.tight
                text: "Web"
                glyph: "globe"
                on: composer.web
                about: on ? "Web is on: it can search the internet when it needs to" : "Turn on Web to let it search the internet"
                onClicked: Store.set({ web_search: !on })
            }
            Toggle {
                id: digs
                bare: composer.tight
                text: "Research"
                glyph: "research"
                on: composer.research
                about: on ? "Research is on: it digs deep and writes a report with a PDF" : "Turn on Research for a deep report with a PDF"
                onClicked: {
                    if (!on && !composer.web)
                        Store.set({ web_search: true });
                    composer.researchChosen(!on);
                }
            }
        }
        AbstractButton {
            id: go
            anchors { right: parent.right; bottom: parent.bottom; margins: 10 }
            width: Theme.tap
            height: Theme.tap
            enabled: composer.busy || field.text.trim() !== ""
            opacity: enabled ? 1 : 0.25
            hoverEnabled: !Theme.phone
            text: composer.busy ? "Stop" : "Send"
            onClicked: composer.busy ? Client.stop(composer.chatId) : composer.send()
            background: Rectangle {
                radius: height / 2
                color: Theme.action
            }
            contentItem: Item {
                Icon {
                    anchors.centerIn: parent
                    visible: !composer.busy
                    name: "up"
                    color: Theme.actionInk
                }
                Rectangle {
                    anchors.centerIn: parent
                    visible: composer.busy
                    width: 11
                    height: 11
                    radius: 2
                    color: Theme.actionInk
                }
            }
            HoverHandler { cursorShape: Qt.PointingHandCursor }
            Tip {
                visible: go.hovered
                text: go.text
            }
        }
    }
}
