// Alarms, timers, countdowns to a time of day, and the stopwatch. Each can warn out loud at an interval
// of your choosing, the whole time it runs; "Warnings off" means it stays quiet until it goes off.
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Window

Window {
    id: dialog
    title: "Desk Clock: alarms and timers"
    width: 520
    height: 640
    minimumWidth: 420
    minimumHeight: 460
    color: palette.window

    property alias currentTab: tabs.currentIndex

    function warnLabel(m) {
        if (m === 0) return "Warnings off"
        if (m < 60) return "Warn every " + m + " minutes"
        return m === 60 ? "Warn every hour" : "Warn every " + (m / 60) + " hours"
    }
    function ringLabel(m) {
        if (m === 0) return "Ring until I stop it"
        return m === 1 ? "Ring for 1 minute" : "Ring for " + m + " minutes"
    }

    component WarnBox: ComboBox {
        id: box
        property int value: 15
        signal chosen(int minutes)
        model: Timers.warnChoices
        displayText: dialog.warnLabel(value)
        currentIndex: Timers.warnChoices.indexOf(value)
        delegate: Component { ItemDelegate { width: box.width; text: dialog.warnLabel(modelData) } }
        onActivated: (i) => { value = Timers.warnChoices[i]; chosen(value) }
        Layout.preferredWidth: 210
    }

    component ItemCard: Frame {
        Layout.fillWidth: true
        padding: 8
    }

    component EmptyNote: Label {
        opacity: 0.6
        Layout.fillWidth: true
        wrapMode: Text.WordWrap
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 12
        spacing: 8

        TabBar {
            id: tabs
            Layout.fillWidth: true
            TabButton { text: "Alarms" }
            TabButton { text: "Timer" }
            TabButton { text: "Countdown to" }
            TabButton { text: "Stopwatch" }
        }

        StackLayout {
            currentIndex: tabs.currentIndex
            Layout.fillWidth: true
            Layout.fillHeight: true

            // ---- Alarms ----
            ScrollView {
                contentWidth: availableWidth
                ColumnLayout {
                    width: parent.width
                    spacing: 8
                    GroupBox {
                        title: "New alarm"
                        Layout.fillWidth: true
                        ColumnLayout {
                            anchors.fill: parent
                            TimeField { id: alarmTime; hour: 7; minute: 0 }
                            RowLayout {
                                property int mask: 0
                                id: dayRow
                                Repeater {
                                    model: ["M", "T", "W", "T", "F", "S", "S"]
                                    Button {
                                        text: modelData
                                        checkable: true
                                        checked: (dayRow.mask & (1 << index)) !== 0
                                        onToggled: dayRow.mask = checked ? (dayRow.mask | (1 << index)) : (dayRow.mask & ~(1 << index))
                                        implicitWidth: 34
                                    }
                                }
                                Label { text: dayRow.mask === 0 ? "Once" : ""; opacity: 0.7 }
                            }
                            RowLayout {
                                Button { text: "Once"; flat: true; onClicked: dayRow.mask = 0 }
                                Button { text: "Weekdays"; flat: true; onClicked: dayRow.mask = 0x1f }
                                Button { text: "Weekends"; flat: true; onClicked: dayRow.mask = 0x60 }
                                Button { text: "Every day"; flat: true; onClicked: dayRow.mask = 0x7f }
                            }
                            TextField { id: alarmLabel; placeholderText: "Label (optional), e.g. Take meds"; Layout.fillWidth: true }
                            RowLayout {
                                WarnBox { id: alarmWarn }
                                Item { Layout.fillWidth: true }
                                Button {
                                    text: "Add alarm"
                                    highlighted: true
                                    onClicked: {
                                        Timers.addAlarm(alarmTime.hour, alarmTime.minute, dayRow.mask, alarmLabel.text, alarmWarn.value)
                                        alarmLabel.text = ""
                                    }
                                }
                            }
                        }
                    }
                    EmptyNote { visible: Timers.alarms.length === 0; text: "No alarms yet." }
                    Repeater {
                        model: Timers.alarms
                        ItemCard {
                            RowLayout {
                                anchors.fill: parent
                                Switch { checked: modelData.on; onToggled: Timers.setAlarmOn(modelData.id, checked) }
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 0
                                    Label { text: modelData.time + "   " + modelData.days; font.bold: true; font.pixelSize: 16 }
                                    Label { text: (modelData.label !== "" ? modelData.label + " · " : "") + modelData.next; opacity: 0.75 }
                                    WarnBox { value: modelData.warnMinutes; onChosen: (m) => Timers.setWarnMinutes(modelData.id, m) }
                                }
                                Button { text: "Remove"; onClicked: Timers.remove(modelData.id) }
                            }
                        }
                    }
                }
            }

            // ---- Timer (a set length of time) ----
            ScrollView {
                contentWidth: availableWidth
                ColumnLayout {
                    width: parent.width
                    spacing: 8
                    GroupBox {
                        title: "New timer"
                        Layout.fillWidth: true
                        ColumnLayout {
                            anchors.fill: parent
                            TextField { id: timerLabel; placeholderText: "Label (optional), e.g. Tea"; Layout.fillWidth: true }
                            WarnBox { id: timerWarn }
                            Label { text: "Start now:"; opacity: 0.7 }
                            Flow {
                                Layout.fillWidth: true
                                spacing: 4
                                Repeater {
                                    model: Timers.presetMinutes
                                    Button {
                                        text: modelData === 60 ? "1 hour" : modelData + " min"
                                        onClicked: { Timers.startTimer(modelData * 60, timerLabel.text, timerWarn.value); timerLabel.text = "" }
                                    }
                                }
                            }
                            RowLayout {
                                Label { text: "Or:" }
                                SpinBox { id: th; from: 0; to: 99; editable: true; Layout.preferredWidth: 90 }
                                Label { text: "h" }
                                SpinBox { id: tm; from: 0; to: 59; editable: true; value: 20; Layout.preferredWidth: 90 }
                                Label { text: "min" }
                                SpinBox { id: ts; from: 0; to: 59; editable: true; Layout.preferredWidth: 90 }
                                Label { text: "s" }
                            }
                            RowLayout {
                                Item { Layout.fillWidth: true }
                                Button {
                                    text: "Start"
                                    highlighted: true
                                    enabled: th.value * 3600 + tm.value * 60 + ts.value > 0
                                    onClicked: { Timers.startTimer(th.value * 3600 + tm.value * 60 + ts.value, timerLabel.text, timerWarn.value); timerLabel.text = "" }
                                }
                            }
                        }
                    }
                    EmptyNote { visible: Timers.timers.length === 0; text: "No timers running." }
                    Repeater {
                        model: Timers.timers
                        ItemCard {
                            RowLayout {
                                anchors.fill: parent
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 0
                                    Label { text: { Timers.tickCount; return Timers.leftText(modelData.id) } font.bold: true; font.pixelSize: 18 }
                                    Label { text: modelData.name + " · " + modelData.duration; opacity: 0.75 }
                                    WarnBox { value: modelData.warnMinutes; onChosen: (m) => Timers.setWarnMinutes(modelData.id, m) }
                                }
                                Button {
                                    visible: !modelData.done
                                    text: modelData.paused ? "Resume" : "Pause"
                                    onClicked: modelData.paused ? Timers.resume(modelData.id) : Timers.pause(modelData.id)
                                }
                                Button { text: "Restart"; onClicked: Timers.restart(modelData.id) }
                                Button { text: "Remove"; onClicked: Timers.remove(modelData.id) }
                            }
                        }
                    }
                }
            }

            // ---- Countdown to a time of day ----
            ScrollView {
                contentWidth: availableWidth
                ColumnLayout {
                    width: parent.width
                    spacing: 8
                    GroupBox {
                        title: "Count down to"
                        Layout.fillWidth: true
                        ColumnLayout {
                            anchors.fill: parent
                            TimeField { id: untilTime; hour: 17; minute: 0 }
                            TextField { id: untilLabel; placeholderText: "Label (optional), e.g. Leave for work"; Layout.fillWidth: true }
                            RowLayout {
                                WarnBox { id: untilWarn }
                                Item { Layout.fillWidth: true }
                                Button {
                                    text: "Start"
                                    highlighted: true
                                    onClicked: { Timers.startCountdown(untilTime.hour, untilTime.minute, untilLabel.text, untilWarn.value); untilLabel.text = "" }
                                }
                            }
                            Label { text: "If that time has passed today, it counts down to tomorrow."; opacity: 0.6 }
                        }
                    }
                    EmptyNote { visible: Timers.countdowns.length === 0; text: "No countdowns running." }
                    Repeater {
                        model: Timers.countdowns
                        ItemCard {
                            RowLayout {
                                anchors.fill: parent
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 0
                                    Label { text: { Timers.tickCount; return Timers.leftText(modelData.id) } font.bold: true; font.pixelSize: 18 }
                                    Label { text: modelData.name + (modelData.label !== "" ? " · " + modelData.time : ""); opacity: 0.75 }
                                    WarnBox { value: modelData.warnMinutes; onChosen: (m) => Timers.setWarnMinutes(modelData.id, m) }
                                }
                                Button { visible: modelData.done; text: "Again"; onClicked: Timers.restart(modelData.id) }
                                Button { text: "Remove"; onClicked: Timers.remove(modelData.id) }
                            }
                        }
                    }
                }
            }

            // ---- Stopwatch ----
            ColumnLayout {
                spacing: 8
                Label {
                    text: Timers.stopwatchText
                    font.pixelSize: 48
                    font.bold: true
                    Layout.alignment: Qt.AlignHCenter
                }
                RowLayout {
                    Layout.alignment: Qt.AlignHCenter
                    Button { text: Timers.stopwatchRunning ? "Pause" : "Start"; highlighted: true; onClicked: Timers.stopwatchStartPause() }
                    Button { text: "Lap"; enabled: Timers.stopwatchRunning; onClicked: Timers.stopwatchLap() }
                    Button { text: "Reset"; onClicked: Timers.stopwatchReset() }
                }
                RowLayout {
                    Layout.alignment: Qt.AlignHCenter
                    Label { text: "Say the time so far:" }
                    WarnBox {
                        value: Timers.stopwatchWarnMinutes
                        onChosen: (m) => Timers.stopwatchWarnMinutes = m
                    }
                }
                ListView {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    model: Timers.laps
                    delegate: Label { text: modelData; font.family: "Monospace"; padding: 2 }
                }
            }
        }

        // ---- Shared settings ----
        Frame {
            Layout.fillWidth: true
            ColumnLayout {
                anchors.fill: parent
                CheckBox {
                    text: "When warnings are on, also warn at 5 minutes and 1 minute left"
                    checked: Timers.finalWarnings
                    onToggled: Timers.finalWarnings = checked
                }
                RowLayout {
                    Label { text: "Snooze for" }
                    SpinBox { from: 1; to: 60; editable: true; value: Timers.snoozeMinutes; onValueModified: Timers.snoozeMinutes = value }
                    Label { text: "minutes" }
                    Item { Layout.fillWidth: true }
                    ComboBox {
                        id: ringBox
                        model: Timers.ringChoices
                        displayText: dialog.ringLabel(Timers.ringMinutes)
                        currentIndex: Timers.ringChoices.indexOf(Timers.ringMinutes)
                        delegate: ItemDelegate { width: ringBox.width; text: dialog.ringLabel(modelData) }
                        onActivated: (i) => Timers.ringMinutes = Timers.ringChoices[i]
                        Layout.preferredWidth: 200
                    }
                }
                Label {
                    visible: !Clock.soundOn
                    text: "The speaker on the clock is off, so alarms and warnings make no sound (they still show on the clock)."
                    color: "#d9534f"
                    wrapMode: Text.WordWrap
                    Layout.fillWidth: true
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            Item { Layout.fillWidth: true }
            Button { text: "Close"; onClicked: dialog.close() }
        }
    }
}
