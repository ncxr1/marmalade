// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick

// A page or a tab: made when it is first opened, and kept after that with what the user did on it.
Loader {
    property bool on: false
    visible: on
    active: false
    onOnChanged: if (on) active = true
    Component.onCompleted: if (on) active = true
}
