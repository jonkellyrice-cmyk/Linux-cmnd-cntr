// The clock on the desktop: drag anywhere to move, the corner to resize, right-click for the menu.
import QtQuick
import QtQuick.Controls
import QtQuick.Window

Window {
    id: win
    title: "Desk Clock"
    visible: true
    color: "transparent"
    flags: Qt.Window | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
    minimumWidth: 120
    minimumHeight: 50
    Component.onCompleted: { width = Clock.windowWidth; height = Clock.windowHeight }

    // Remember the size a moment after resizing stops.
    Timer { id: saveSize; interval: 600; onTriggered: { Clock.windowWidth = win.width; Clock.windowHeight = win.height } }
    onWidthChanged: saveSize.restart()
    onHeightChanged: saveSize.restart()

    Rectangle {
        id: face
        anchors.fill: parent
        radius: Clock.cornerRadius
        color: Qt.rgba(Clock.backgroundColor.r, Clock.backgroundColor.g, Clock.backgroundColor.b, Clock.backgroundOpacity)

        MouseArea {
            id: body
            anchors.fill: parent
            hoverEnabled: true
            acceptedButtons: Qt.LeftButton | Qt.RightButton
            onPressed: (mouse) => {
                if (mouse.button === Qt.RightButton)
                    menu.popup()
                else
                    WindowTools.startMove(win)
            }
            onDoubleClicked: settings.show()
        }

        Column {
            anchors.centerIn: parent
            width: parent.width - 24
            spacing: 0

            Text {
                id: timeLabel
                width: parent.width
                height: face.height * (Clock.showDate ? 0.62 : 0.8)
                text: Clock.timeText
                color: Clock.textColor
                font.family: Clock.fontFamily
                font.bold: Clock.bold
                font.pixelSize: 400
                minimumPixelSize: 8
                fontSizeMode: Text.Fit
                horizontalAlignment: Text.AlignHCenter
                verticalAlignment: Text.AlignVCenter
            }
            Text {
                visible: Clock.showDate
                width: parent.width
                height: face.height * 0.2
                text: Clock.dateText
                color: Clock.textColor
                opacity: 0.8
                font.family: Clock.fontFamily
                font.pixelSize: 200
                minimumPixelSize: 6
                fontSizeMode: Text.Fit
                horizontalAlignment: Text.AlignHCenter
                verticalAlignment: Text.AlignVCenter
            }
        }

        // Speaker: sound on or off. Always there, brighter under the mouse.
        SpeakerIcon {
            id: speaker
            anchors { top: parent.top; right: parent.right; margins: 6 }
            width: Math.max(14, Math.min(26, face.height * 0.16)); height: width
            on: Clock.soundOn
            color: Clock.textColor
            opacity: speakerArea.containsMouse ? 1.0 : (body.containsMouse ? 0.75 : 0.4)
            MouseArea {
                id: speakerArea
                anchors.fill: parent
                anchors.margins: -4
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: Clock.soundOn = !Clock.soundOn
            }
            ToolTip.visible: speakerArea.containsMouse
            ToolTip.delay: 600
            ToolTip.text: Clock.soundOn ? "Sound on. " + Clock.nextAnnouncementText : "Sound off"
        }

        // Resize grip in the bottom-right corner.
        Item {
            id: grip
            anchors { right: parent.right; bottom: parent.bottom }
            width: 18; height: 18
            opacity: gripArea.containsMouse ? 0.9 : (body.containsMouse ? 0.5 : 0.0)
            Repeater {
                model: 3
                Rectangle {
                    width: 2; height: 2; radius: 1; color: Clock.textColor
                    x: grip.width - 5 - index * 4; y: grip.height - 5
                }
            }
            Repeater {
                model: 2
                Rectangle {
                    width: 2; height: 2; radius: 1; color: Clock.textColor
                    x: grip.width - 5 - index * 4; y: grip.height - 9
                }
            }
            Rectangle { width: 2; height: 2; radius: 1; color: Clock.textColor; x: grip.width - 5; y: grip.height - 13 }
            MouseArea {
                id: gripArea
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.SizeFDiagCursor
                onPressed: WindowTools.startResize(win, Qt.RightEdge | Qt.BottomEdge)
            }
        }
    }

    Menu {
        id: menu
        MenuItem { text: "Say the time now"; onTriggered: Clock.sayTimeNow() }
        MenuItem {
            text: Clock.soundOn ? "Turn sound off" : "Turn sound on"
            onTriggered: Clock.soundOn = !Clock.soundOn
        }
        MenuSeparator {}
        Menu {
            title: "Look"
            Repeater {
                model: Clock.presets
                MenuItem { text: modelData; onTriggered: Clock.applyPreset(modelData) }
            }
        }
        MenuItem { text: "Settings…"; onTriggered: settings.show() }
        MenuSeparator {}
        MenuItem { text: "Close the clock"; onTriggered: Qt.quit() }
    }

    SettingsWindow { id: settings }
}
