// Desk Clock: a borderless clock for the desktop that can speak the time.
#include <QGuiApplication>
#include <QIcon>
#include <QQmlApplicationEngine>
#include <QQmlContext>
#include <QQuickStyle>
#include <QSettings>

#include "clockcontroller.h"
#include "windowtools.h"

int main(int argc, char *argv[])
{
    QGuiApplication app(argc, argv);
    QGuiApplication::setApplicationName(QStringLiteral("Desk Clock"));
    QGuiApplication::setOrganizationName(QStringLiteral("lcc"));
    // Also the Wayland app id: the KDE window rule (always on top, remembered place) matches it.
    QGuiApplication::setDesktopFileName(QStringLiteral("local.lcc.DeskClock"));
    QGuiApplication::setWindowIcon(QIcon::fromTheme(QStringLiteral("local.lcc.DeskClock")));
    QQuickStyle::setStyle(QStringLiteral("Fusion"));  // always present, unlike the desktop's own style

    QSettings settings(QStringLiteral("lcc"), QStringLiteral("DeskClock"));
    ClockController clock(&settings);
    lcc::WindowTools windowTools;

    QQmlApplicationEngine engine;
    engine.rootContext()->setContextProperty(QStringLiteral("Clock"), &clock);
    engine.rootContext()->setContextProperty(QStringLiteral("WindowTools"), &windowTools);
    QObject::connect(&engine, &QQmlApplicationEngine::objectCreated, &app, [](QObject *object, const QUrl &) {
        if (!object)
            QCoreApplication::exit(1);
    }, Qt::QueuedConnection);
    engine.load(QUrl(QStringLiteral("qrc:/qml/Main.qml")));
    return app.exec();
}
