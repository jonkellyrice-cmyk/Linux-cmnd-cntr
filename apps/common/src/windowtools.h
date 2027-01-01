// Lets a borderless window be moved and resized by the desktop (works on Wayland and X11).
#pragma once

#include <QObject>

class QWindow;

namespace lcc {

class WindowTools : public QObject {
    Q_OBJECT
public:
    using QObject::QObject;
    // Hand the window to the desktop to move while the mouse button is held.
    Q_INVOKABLE bool startMove(QWindow *window);
    // edges: Qt.LeftEdge | Qt.RightEdge | Qt.TopEdge | Qt.BottomEdge, as a number.
    Q_INVOKABLE bool startResize(QWindow *window, int edges);
};

}  // namespace lcc
