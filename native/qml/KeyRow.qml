// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick

// A place to paste a key, or to remove the one that is saved.
SettingRow {
    id: row

    property bool has: false
    property string path // where it is saved
    property bool busy: false

    stacked: !has

    function act(method, body) {
        busy = true;
        Client.call(method, path, body, (failed, found) => {
            busy = false;
            problem = failed;
            if (!failed) {
                key.clear();
                Store.takeSettings(found);
            }
        });
    }

    Row {
        spacing: 8
        Field {
            id: key
            visible: !row.has
            width: row.width - save.width - 8
            secret: true
            placeholderText: "Paste your key"
            onAccepted: if (text.trim()) row.act("PUT", { key: text })
        }
        PillButton {
            id: save
            // A phone's boxes have no menu to paste from.
            readonly property bool pastes: Theme.phone && key.text === ""
            visible: !row.has
            text: pastes ? "Paste" : "Save"
            primary: true
            working: row.busy
            enabled: !row.busy && (pastes || key.text.trim() !== "")
            onClicked: pastes ? key.paste() : row.act("PUT", { key: key.text })
        }
        PillButton {
            visible: row.has
            text: "Remove key"
            enabled: !row.busy
            onClicked: row.act("DELETE", null)
        }
    }
}
