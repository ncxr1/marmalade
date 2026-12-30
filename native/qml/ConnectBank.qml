// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick

Column {
    id: connect

    property bool sample: false
    property bool busy: false
    property string problem: ""
    signal done
    signal byHand
    signal byFile

    width: parent ? Math.min(680, parent.width) : 0
    spacing: 14

    function run(path, body) {
        busy = true;
        problem = "";
        Client.call("POST", path, body, failed => {
            busy = false;
            problem = failed;
            if (failed)
                return;
            token.clear();
            Store.reloadMoney();
            done();
        });
    }

    Text {
        text: "Connect your bank"
        color: Theme.text
        font.pixelSize: 20
        font.bold: true
    }
    Text {
        width: parent.width
        text: "Marmalade reads your accounts through SimpleFIN, a paid service that connects to banks and brokerages in the US and Canada. It can only read. It can't move money, and Marmalade never sees your bank password."
        color: Theme.text
        lineHeight: 1.2
        wrapMode: Text.Wrap
    }
    Text {
        width: parent.width
        text: "1. <a href=\"https://beta-bridge.simplefin.org/simplefin/create\">Open SimpleFIN</a>, sign in and add your banks.<br>2. Make a new app connection there and copy its setup token.<br>3. Paste it here. A token works once."
        textFormat: Text.StyledText
        color: Theme.text
        linkColor: Theme.brand
        lineHeight: 1.35
        wrapMode: Text.Wrap
        onLinkActivated: link => Qt.openUrlExternally(link)
        HoverHandler { cursorShape: parent.hoveredLink ? Qt.PointingHandCursor : Qt.ArrowCursor }
    }
    Row {
        spacing: 8
        Field {
            id: token
            width: connect.width - 110
            secret: true
            placeholderText: "Setup token"
            onAccepted: join.clicked()
        }
        PillButton {
            id: join
            text: "Connect"
            primary: true
            working: connect.busy
            enabled: !connect.busy && token.text.trim() !== ""
            onClicked: if (enabled) connect.run("/api/money/connect", { token: token.text.trim() })
        }
    }
    Text {
        width: parent.width
        visible: connect.busy || connect.problem !== ""
        text: connect.busy ? "The first sync brings in about a year and can take a minute." : connect.problem
        color: connect.busy ? Theme.dim : Theme.bad
        wrapMode: Text.Wrap
    }
    Flow {
        width: parent.width
        visible: !connect.sample
        spacing: 20
        TextButton {
            text: "Fill it with sample data"
            color: Theme.brand
            enabled: !connect.busy
            onClicked: connect.run("/api/money/sample", null)
        }
        TextButton {
            text: "Import a bank file"
            color: Theme.brand
            onClicked: connect.byFile()
        }
        TextButton {
            text: "Add an account by hand"
            color: Theme.brand
            onClicked: connect.byHand()
        }
    }
}
