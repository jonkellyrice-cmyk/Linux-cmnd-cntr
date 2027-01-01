// A time of day picker that follows the clock's 12- or 24-hour style. hour is always 0..23.
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

RowLayout {
    id: field
    property int hour: 7
    property int minute: 0
    readonly property bool use24: Clock.use24Hour
    spacing: 4

    SpinBox {
        from: field.use24 ? 0 : 1
        to: field.use24 ? 23 : 12
        editable: true
        wrap: true
        value: field.use24 ? field.hour : (field.hour % 12 === 0 ? 12 : field.hour % 12)
        textFromValue: (v, locale) => field.use24 && v < 10 ? "0" + v : String(v)
        valueFromText: (text, locale) => parseInt(text, 10)
        onValueModified: field.hour = field.use24 ? value : (value % 12) + (field.hour >= 12 ? 12 : 0)
    }
    Label { text: ":" }
    SpinBox {
        from: 0; to: 59
        editable: true
        wrap: true
        value: field.minute
        textFromValue: (v, locale) => (v < 10 ? "0" : "") + v
        valueFromText: (text, locale) => parseInt(text, 10)
        onValueModified: field.minute = value
    }
    ComboBox {
        visible: !field.use24
        model: ["AM", "PM"]
        currentIndex: field.hour >= 12 ? 1 : 0
        onActivated: (i) => field.hour = (field.hour % 12) + (i === 1 ? 12 : 0)
        Layout.preferredWidth: 80
    }
}
