// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick
import QtQuick.Controls.Basic

AbstractButton {
    id: button

    readonly property var offers: Store.all ? Store.outside ? Store.all.engine_offers : Store.all.models : []

    implicitHeight: 36
    leftPadding: 10
    rightPadding: 10
    hoverEnabled: true
    text: Store.modelName
    onClicked: menu.opened ? menu.close() : menu.open()
    background: Rectangle {
        radius: 9
        color: button.hovered || menu.opened ? Theme.soft : "transparent"
        border.color: Theme.series[0]
        border.width: button.visualFocus ? 2 : 0
    }
    contentItem: Row {
        spacing: 6
        Text {
            anchors.verticalCenter: parent.verticalCenter
            text: Store.modelName
            color: Theme.text
            font.pixelSize: 16
        }
        Text {
            anchors.verticalCenter: parent.verticalCenter
            visible: text !== ""
            text: Store.modelHint
            color: Theme.dim
            font.pixelSize: 13
        }
        Icon {
            anchors.verticalCenter: parent.verticalCenter
            name: "down"
            size: 16
            color: Theme.dim
        }
    }
    HoverHandler { cursorShape: Qt.PointingHandCursor }

    Popup {
        id: menu
        y: button.height + 4
        width: 300
        padding: 6
        background: Rectangle {
            radius: 14
            color: Theme.raised
            border.color: Theme.line
        }
        contentItem: Column {
            ListView {
                width: parent.width
                height: Math.min(contentHeight, 300)
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                model: button.offers
                ScrollBar.vertical: Bar {}
                delegate: MenuRow {
                    required property var modelData
                    width: ListView.view.width
                    text: Store.pretty(modelData.name)
                    note: modelData.fits === false ? "Doesn't fit in memory right now"
                        : modelData.tools === false ? "Not made for Finance, so less reliable there" : ""
                    chosen: Store.outside ? modelData.id === Store.all.engine_model : modelData.file === Store.all.model_file
                    onClicked: {
                        menu.close();
                        Store.set(Store.outside ? { engine_model: modelData.id } : { model_file: modelData.file });
                    }
                }
            }
            Rectangle {
                width: parent.width
                height: 1
                color: Theme.line
                visible: button.offers.length > 0
            }
            MenuRow {
                text: "Think first"
                note: Store.canThink ? "Slower, better on hard questions" : "This model can't"
                enabled: Store.canThink
                chosen: Store.canThink && Boolean(Store.settings?.thinking)
                onClicked: Store.set({ thinking: !Store.settings.thinking })
            }
            MenuRow {
                visible: !Store.outside && Store.engine?.state === "running"
                text: "Free up memory"
                note: "The next message starts it again"
                onClicked: {
                    menu.close();
                    Client.call("POST", "/api/engine/stop", null, () => Store.refreshSettings());
                }
            }
            MenuRow {
                text: "Model settings"
                onClicked: {
                    menu.close();
                    Store.section = "model";
                }
            }
        }
    }
}
