// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick

// The mark behind the chosen one of a few. It glides over when another is chosen.
Rectangle {
    id: glide

    property Item under // the chosen one, which sits in a row or column next to this
    property bool settled: false

    function place() {
        if (!under)
            return;
        x = under.x + under.parent.x;
        y = under.y + under.parent.y;
        width = under.width;
        height = under.height;
    }
    component Moving: Behavior {
        enabled: glide.settled
        NumberAnimation { duration: 200; easing.type: Easing.OutCubic }
    }

    visible: width > 0
    width: 0
    onUnderChanged: place()
    Component.onCompleted: place()
    Moving on x {}
    Moving on y {}
    Moving on width {}

    Connections {
        target: glide.under
        function onXChanged() { glide.place(); }
        function onYChanged() { glide.place(); }
        function onWidthChanged() { glide.place(); }
        function onHeightChanged() { glide.place(); }
    }
    Timer { // it starts out in its place
        interval: 60
        running: glide.visible
        onTriggered: glide.settled = true
    }
}
