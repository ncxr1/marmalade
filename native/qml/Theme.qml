// SPDX-License-Identifier: AGPL-3.0-or-later
pragma Singleton
import QtQuick

QtObject {
    property string choice: "system" // set from the settings
    readonly property bool dark: choice === "dark" || (choice !== "light" && Application.styleHints.colorScheme === Qt.Dark)

    property bool phone: false // a narrow screen, used with a thumb
    readonly property int margin: phone ? 16 : 32 // beside a page
    readonly property int row: phone ? 48 : 36
    readonly property int tap: phone ? 44 : 34
    readonly property int small: phone ? 14 : 13
    readonly property int tiny: phone ? 13 : 12

    readonly property color bg: dark ? "#212121" : "#ffffff"
    readonly property color side: dark ? "#181818" : "#f9f9f9"
    readonly property color raised: dark ? "#2c2c2c" : "#ffffff"
    readonly property color soft: dark ? "#2f2f2f" : "#f4f4f4"
    readonly property color hover: dark ? "#333333" : "#ececec"
    readonly property color text: dark ? "#ececec" : "#171717"
    readonly property color dim: dark ? "#a6a6a6" : "#666666"
    readonly property color line: dark ? "#363636" : "#e7e7e7"
    readonly property color strong: dark ? "#4a4a4a" : "#d4d4d4"
    readonly property color action: dark ? "#f2f2f2" : "#171717"
    readonly property color actionInk: dark ? "#171717" : "#ffffff"
    readonly property color accent: "#e5610b" // what is on, chosen or filled
    readonly property color brand: dark ? "#ff9d5c" : "#c2470a"
    readonly property color brandSoft: dark ? "#3a2a20" : "#fdf0e7"
    readonly property color good: dark ? "#4cc861" : "#006c10"
    readonly property color bad: dark ? "#ff7b7c" : "#c42b2c"
    readonly property color warn: dark ? "#f4bf4f" : "#8a5a00"
    readonly property color warnSoft: dark ? "#352d1c" : "#fff6e0"
    readonly property color selection: dark ? "#2d4a6b" : "#b9d6f7"
    readonly property var series: dark
        ? ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"]
        : ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
    readonly property var colors: ({ bg, soft, text, dim, line, strong, brand, series })
}
