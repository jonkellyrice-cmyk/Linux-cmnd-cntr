// Desk Clock: a borderless clock for the desktop, with alarms, timers, countdowns and a stopwatch.
#include <QGuiApplication>
#include <QIcon>
#include <QQmlApplicationEngine>
#include <QQmlContext>
#include <QQuickStyle>
#include <QSettings>

#include "clockcontroller.h"
#include "timermodel.h"
#include "wiring.h"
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
    TimerModel timers(&settings);
    connectTimersToClock(clock, timers);
    lcc::WindowTools windowTools;

    QQmlApplicationEngine engine;
    engine.rootContext()->setContextProperty(QStringLiteral("Clock"), &clock);
    engine.rootContext()->setContextProperty(QStringLiteral("WindowTools"), &windowTools);
    engine.rootContext()->setContextProperty(QStringLiteral("Timers"), &timers);
    QObject::connect(&engine, &QQmlApplicationEngine::objectCreated, &app, [](QObject *object, const QUrl &) {
        if (!object)
            QCoreApplication::exit(1);
    }, Qt::QueuedConnection);
    engine.load(QUrl(QStringLiteral("qrc:/qml/Main.qml")));
    return app.exec();
}
