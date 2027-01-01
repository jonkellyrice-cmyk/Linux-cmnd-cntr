// A small speaker drawing: sound waves when on, a cross when off.
import QtQuick

Canvas {
    id: icon
    property bool on: true
    property color color: "white"
    onOnChanged: requestPaint()
    onColorChanged: requestPaint()
    onWidthChanged: requestPaint()

    onPaint: {
        const ctx = getContext("2d")
        const s = width / 24
        ctx.reset()
        ctx.fillStyle = icon.color
        ctx.strokeStyle = icon.color
        ctx.lineWidth = 2 * s
        ctx.lineCap = "round"
        // Speaker body
        ctx.beginPath()
        ctx.moveTo(3 * s, 9 * s); ctx.lineTo(7 * s, 9 * s); ctx.lineTo(12 * s, 4 * s)
        ctx.lineTo(12 * s, 20 * s); ctx.lineTo(7 * s, 15 * s); ctx.lineTo(3 * s, 15 * s)
        ctx.closePath()
        ctx.fill()
        if (icon.on) {
            ctx.beginPath(); ctx.arc(12 * s, 12 * s, 4.5 * s, -0.9, 0.9); ctx.stroke()
            ctx.beginPath(); ctx.arc(12 * s, 12 * s, 8.5 * s, -0.9, 0.9); ctx.stroke()
        } else {
            ctx.beginPath(); ctx.moveTo(15 * s, 9 * s); ctx.lineTo(21 * s, 15 * s); ctx.stroke()
            ctx.beginPath(); ctx.moveTo(21 * s, 9 * s); ctx.lineTo(15 * s, 15 * s); ctx.stroke()
        }
    }
}
