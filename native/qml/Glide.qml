// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick

// The mark behind one of several rows or choices. It glides over when another is marked, and stays
// with the one it is on when that moves, as in a list that scrolls.
Rectangle {
    id: glide

    property Item within: null // a list that scrolls, which it doesn't stick out of
    property Item under: null // what it is on
    property var key: null // the same row made anew is still the same row
    property var from: null
    property real way: 1
    readonly property var goal: under?.visible ? spot(under) : null
    readonly property var now: goal && from && way < 1 ? between(from, goal, way) : goal
    property var last: null

    function go(item, name) {
        if (!item) {
            under = null;
            Qt.callLater(forget); // unless another takes over
            return;
        }
        const next = name ?? item;
        const moves = last !== null && next !== key;
        from = moves ? last : null;
        key = next;
        under = item;
        if (moves)
            move.restart();
        else
            move.complete();
    }
    function forget() {
        if (!under)
            last = key = null;
    }
    /// Where something is in the window. Every place on the way there is followed.
    function reach(item) {
        let x = 0, y = 0, inside = false;
        for (let one = item; one; one = one.parent) {
            x += one.x;
            y += one.y;
            inside = inside || one === within;
        }
        return { x, y, inside };
    }
    function spot(item) {
        const at = reach(item), home = reach(parent);
        let top = at.y, end = at.y + item.height;
        if (at.inside) {
            const edge = reach(within).y;
            top = Math.max(top, edge);
            end = Math.min(end, edge + within.height);
        }
        return { x: at.x - home.x, y: top - home.y, width: item.width, height: Math.max(0, end - top) };
    }
    function between(a, b, part) {
        const mix = side => a[side] + (b[side] - a[side]) * part;
        return { x: mix("x"), y: mix("y"), width: mix("width"), height: mix("height") };
    }

    visible: Boolean(now) && now.width > 0 && now.height > 0
    x: now?.x ?? 0
    y: now?.y ?? 0
    width: now?.width ?? 0
    height: now?.height ?? 0
    onNowChanged: if (now) last = now

    NumberAnimation {
        id: move
        target: glide
        property: "way"
        from: 0
        to: 1
        duration: 200
        easing.type: Easing.OutCubic
    }
}
