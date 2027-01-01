// Clock settings: look, time format, spoken time and sound. Changes apply at once and are saved.
import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
import QtQuick.Layouts
import QtQuick.Window

Window {
    id: dialog
    title: "Desk Clock settings"
    width: 460
    height: 620
    minimumWidth: 380
    minimumHeight: 420
    color: palette.window

    property var swatches: ["#f5f7fa", "#2b2b2b", "#000000", "#12161c", "#f4efe3", "#39f3ff",
                            "#ffb000", "#7CFC00", "#ff5c8a", "#8ab4f8"]

    function minutesLabel(m) {
        if (m === 0) return "Off"
        if (m < 60) return "Every " + m + " minutes"
        return m === 60 ? "Every hour" : "Every " + (m / 60) + " hours"
    }

    component ColorRow: RowLayout {
        id: row
        property string label
        property color current
        signal picked(color value)
        Label { text: row.label; Layout.preferredWidth: 110 }
        Flow {
            Layout.fillWidth: true
            spacing: 4
            Repeater {
                model: dialog.swatches
                Rectangle {
                    width: 22; height: 22; radius: 4; color: modelData
                    border.width: Qt.colorEqual(row.current, modelData) ? 3 : 1
                    border.color: Qt.colorEqual(row.current, modelData) ? palette.highlight : palette.mid
                    MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: row.picked(modelData) }
                }
            }
            Button { text: "More…"; height: 22; onClicked: picker.open() }
        }
        ColorDialog { id: picker; selectedColor: row.current; onAccepted: row.picked(selectedColor) }
    }

    ScrollView {
        anchors.fill: parent
        anchors.margins: 12
        contentWidth: availableWidth

        ColumnLayout {
            width: parent.width
            spacing: 10

            GroupBox {
                title: "Look"
                Layout.fillWidth: true
                ColumnLayout {
                    anchors.fill: parent
                    RowLayout {
                        Label { text: "Style"; Layout.preferredWidth: 110 }
                        Flow {
                            Layout.fillWidth: true
                            spacing: 4
                            Repeater {
                                model: Clock.presets
                                Button { text: modelData; onClicked: Clock.applyPreset(modelData) }
                            }
                        }
                    }
                    ColorRow { label: "Text colour"; current: Clock.textColor; onPicked: (c) => Clock.textColor = c }
                    ColorRow { label: "Background"; current: Clock.backgroundColor; onPicked: (c) => Clock.backgroundColor = c }
                    RowLayout {
                        Label { text: "See-through"; Layout.preferredWidth: 110 }
                        Slider {
                            Layout.fillWidth: true
                            from: 1; to: 0; value: Clock.backgroundOpacity
                            onMoved: Clock.backgroundOpacity = value
                        }
                    }
                    RowLayout {
                        Label { text: "Font"; Layout.preferredWidth: 110 }
                        ComboBox {
                            id: fontBox
                            Layout.fillWidth: true
                            model: ["(Default)"].concat(Qt.fontFamilies())
                            currentIndex: Clock.fontFamily === "" ? 0 : Math.max(0, model.indexOf(Clock.fontFamily))
                            onActivated: (i) => Clock.fontFamily = i === 0 ? "" : model[i]
                        }
                        CheckBox { text: "Bold"; checked: Clock.bold; onToggled: Clock.bold = checked }
                    }
                    RowLayout {
                        Label { text: "Rounded corners"; Layout.preferredWidth: 110 }
                        Slider {
                            Layout.fillWidth: true
                            from: 0; to: 40; stepSize: 1; value: Clock.cornerRadius
                            onMoved: Clock.cornerRadius = value
                        }
                    }
                }
            }

            GroupBox {
                title: "Time"
                Layout.fillWidth: true
                ColumnLayout {
                    anchors.fill: parent
                    CheckBox { text: "24-hour clock"; checked: Clock.use24Hour; onToggled: Clock.use24Hour = checked }
                    CheckBox { text: "Show seconds"; checked: Clock.showSeconds; onToggled: Clock.showSeconds = checked }
                    CheckBox { text: "Show the date"; checked: Clock.showDate; onToggled: Clock.showDate = checked }
                }
            }

            GroupBox {
                title: "Spoken time and sound"
                Layout.fillWidth: true
                ColumnLayout {
                    anchors.fill: parent
                    CheckBox { text: "Sound on (the speaker on the clock)"; checked: Clock.soundOn; onToggled: Clock.soundOn = checked }
                    RowLayout {
                        Label { text: "Say the time"; Layout.preferredWidth: 110 }
                        ComboBox {
                            Layout.fillWidth: true
                            model: Clock.announceChoices
                            displayText: dialog.minutesLabel(Clock.announceMinutes)
                            delegate: ItemDelegate { width: parent ? parent.width : 200; text: dialog.minutesLabel(modelData) }
                            currentIndex: Clock.announceChoices.indexOf(Clock.announceMinutes)
                            onActivated: (i) => Clock.announceMinutes = Clock.announceChoices[i]
                        }
                    }
                    Label { text: Clock.nextAnnouncementText; opacity: 0.7 }
                    CheckBox { text: "Chime before speaking"; checked: Clock.chime; onToggled: Clock.chime = checked }
                    RowLayout {
                        Label { text: "Voice speed"; Layout.preferredWidth: 110 }
                        Slider {
                            Layout.fillWidth: true
                            from: 100; to: 260; stepSize: 5; value: Clock.voiceSpeed
                            onMoved: Clock.voiceSpeed = value
                        }
                    }
                    RowLayout {
                        Label { text: "Volume"; Layout.preferredWidth: 110 }
                        Slider {
                            Layout.fillWidth: true
                            from: 0; to: 1; value: Clock.volume
                            onMoved: Clock.volume = value
                        }
                    }
                    RowLayout {
                        Button { text: "Test the voice"; onClicked: Clock.testVoice() }
                        Button { text: "Say the time now"; onClicked: Clock.sayTimeNow() }
                    }
                    Label {
                        visible: !Clock.speechAvailable
                        text: "The voice could not start, so only the chime plays."
                        color: "#d9534f"
                        wrapMode: Text.WordWrap
                        Layout.fillWidth: true
                    }
                }
            }

            Label {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                opacity: 0.7
                text: "Drag the clock to move it; drag its bottom-right corner to resize. Right-click it for this menu. "
                      + "It stays on top of other windows and reopens where you left it (set by a KDE window rule; "
                      + "change it in System Settings → Window Management → Window Rules)."
            }

            RowLayout {
                Layout.fillWidth: true
                Button { text: "Reset the look"; onClicked: Clock.resetLook() }
                Item { Layout.fillWidth: true }
                Button { text: "Close"; onClicked: dialog.close() }
            }
        }
    }
}
