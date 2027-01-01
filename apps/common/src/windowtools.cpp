#include "windowtools.h"

#include <QWindow>

namespace lcc {

bool WindowTools::startMove(QWindow *window)
{
    return window && window->startSystemMove();
}

bool WindowTools::startResize(QWindow *window, int edges)
{
    const Qt::Edges valid = Qt::Edges(edges) & (Qt::LeftEdge | Qt::RightEdge | Qt::TopEdge | Qt::BottomEdge);
    return window && valid && window->startSystemResize(valid);
}

}  // namespace lcc
