// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick
import QtQuick.Controls.Basic

// Fills up while a button is held down. What it does happens only when it is full.
Item {
    id: hold

    required property AbstractButton target
    property bool on: true
    property real radius: 9
    property real full: on && target.pressed ? 1 : 0
    signal done

    clip: true
    width: parent.width * full
    height: parent.height
    onFullChanged: if (full === 1) done()
    Behavior on full {
        SmoothedAnimation {
            velocity: hold.target.pressed ? 1.2 : 6
            maximumEasingTime: 0
        }
    }
    Rectangle {
        width: hold.parent.width
        height: parent.height
        radius: hold.radius
        color: Theme.bad
        opacity: 0.25
    }
}
