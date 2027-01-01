// Tests for the Desk Clock: its rules, its saved settings, when it speaks, the voice, and the QML.
#include <QQmlApplicationEngine>
#include <QQmlContext>
#include <QQuickWindow>
#include <QQuickStyle>
#include <QSignalSpy>
#include <QTemporaryDir>
#include <QtTest>

#include "clockcontroller.h"
#include "clocklogic.h"
#include "sound.h"
#include "speech.h"
#include "windowtools.h"

using namespace clocklogic;

class DeskClockTest : public QObject {
    Q_OBJECT

    static QDateTime at(int h, int m, int s = 0) { return QDateTime(QDate(2027, 1, 1), QTime(h, m, s)); }

private slots:
    void timeText_data()
    {
        QTest::addColumn<QTime>("time");
        QTest::addColumn<bool>("use24");
        QTest::addColumn<bool>("seconds");
        QTest::addColumn<QString>("expected");
        QTest::newRow("afternoon") << QTime(15, 7, 9) << false << false << "3:07 PM";
        QTest::newRow("seconds") << QTime(15, 7, 9) << false << true << "3:07:09 PM";
        QTest::newRow("midnight") << QTime(0, 0) << false << false << "12:00 AM";
        QTest::newRow("noon") << QTime(12, 30) << false << false << "12:30 PM";
        QTest::newRow("24h") << QTime(15, 7, 9) << true << false << "15:07";
        QTest::newRow("24h seconds") << QTime(9, 7, 9) << true << true << "09:07:09";
    }
    void timeText()
    {
        QFETCH(QTime, time);
        QFETCH(bool, use24);
        QFETCH(bool, seconds);
        QFETCH(QString, expected);
        QCOMPARE(clocklogic::timeText(time, use24, seconds), expected);
    }

    void spoken_data()
    {
        QTest::addColumn<QTime>("time");
        QTest::addColumn<bool>("use24");
        QTest::addColumn<QString>("expected");
        QTest::newRow("o'clock") << QTime(15, 0) << false << "It's three o'clock PM.";
        QTest::newRow("oh") << QTime(15, 7) << false << "It's three oh seven PM.";
        QTest::newRow("quarter") << QTime(9, 45) << false << "It's nine forty-five AM.";
        QTest::newRow("midnight") << QTime(0, 15) << false << "It's twelve fifteen AM.";
        QTest::newRow("24 hundred") << QTime(15, 0) << true << "It's fifteen hundred.";
        QTest::newRow("24 morning") << QTime(9, 5) << true << "It's oh nine oh five.";
        QTest::newRow("24 midnight") << QTime(0, 30) << true << "It's zero thirty.";
    }
    void spoken()
    {
        QFETCH(QTime, time);
        QFETCH(bool, use24);
        QFETCH(QString, expected);
        QCOMPARE(spokenTime(time, use24), expected);
        QVERIFY(!spokenTime(time, use24).contains(QRegularExpression("[0-9]")));  // words only
    }

    void numberWordsCoverEveryMinute()
    {
        QCOMPARE(numberWords(0), QString("zero"));
        QCOMPARE(numberWords(13), QString("thirteen"));
        QCOMPARE(numberWords(40), QString("forty"));
        QCOMPARE(numberWords(59), QString("fifty-nine"));
        for (int n = 0; n < 60; ++n)
            QVERIFY2(!numberWords(n).contains(QRegularExpression("[0-9]")), qPrintable(QString::number(n)));
    }

    void nextAnnouncementFallsOnTheMarks()
    {
        QCOMPARE(nextAnnouncement(at(10, 7), 15), at(10, 15));
        QCOMPARE(nextAnnouncement(at(10, 15), 15), at(10, 30));     // strictly after now
        QCOMPARE(nextAnnouncement(at(10, 59, 59), 15), at(11, 0));
        QCOMPARE(nextAnnouncement(at(10, 20), 60), at(11, 0));
        QCOMPARE(nextAnnouncement(at(23, 50), 15), QDateTime(QDate(2027, 1, 2), QTime(0, 0)));
        QCOMPARE(nextAnnouncement(at(13, 0), 120), at(14, 0));
        QVERIFY(!nextAnnouncement(at(10, 0), 0).isValid());
    }

    void settingsAreSavedAndChecked()
    {
        QTemporaryDir dir;
        QSettings s(dir.filePath("clock.ini"), QSettings::IniFormat);
        {
            ClockController c(&s, [] { return QDateTime(QDate(2027, 1, 1), QTime(10, 7)); });
            QCOMPARE(c.announceMinutes(), 15);  // the default: every 15 minutes
            QVERIFY(c.soundOn());
            QSignalSpy changed(&c, &ClockController::use24HourChanged);
            c.setUse24Hour(true);
            c.setUse24Hour(true);
            QCOMPARE(changed.count(), 1);  // only real changes are announced
            c.setAnnounceMinutes(7);       // not one of the choices: ignored
            QCOMPARE(c.announceMinutes(), 15);
            c.setAnnounceMinutes(30);
            c.setBackgroundOpacity(5.0);   // clamped
            c.applyPreset("Amber");
        }
        ClockController again(&s);
        QVERIFY(again.use24Hour());
        QCOMPARE(again.announceMinutes(), 30);
        QCOMPARE(again.backgroundOpacity(), 0.85);  // from the Amber preset
        QCOMPARE(again.textColor(), QColor("#ffb000"));
    }

    void speaksOnTheMarkAndOnlyWhenSoundIsOn()
    {
        QTemporaryDir dir;
        QSettings s(dir.filePath("clock.ini"), QSettings::IniFormat);
        QDateTime now = at(10, 14, 58);
        ClockController c(&s, [&now] { return now; });
        QSignalSpy spoke(&c, &ClockController::spoke);
        c.setVolume(0.0);  // keep the test quiet
        QCOMPARE(c.nextAnnouncement(), at(10, 15));
        c.update();
        QCOMPARE(spoke.count(), 0);
        now = at(10, 15, 0);
        c.update();
        QCOMPARE(spoke.count(), 1);
        QCOMPARE(spoke.at(0).at(0).toString(), QString("It's ten fifteen AM."));
        QCOMPARE(c.nextAnnouncement(), at(10, 30));
        c.update();
        QCOMPARE(spoke.count(), 1);  // once per mark
        c.setSoundOn(false);
        now = at(10, 30, 1);
        c.update();
        QCOMPARE(spoke.count(), 1);  // silent, but still moves on
        QCOMPARE(c.nextAnnouncement(), at(10, 45));
    }

    void doesNotSpeakAnOldTimeAfterSleep()
    {
        QTemporaryDir dir;
        QSettings s(dir.filePath("clock.ini"), QSettings::IniFormat);
        QDateTime now = at(10, 14);
        ClockController c(&s, [&now] { return now; });
        c.setVolume(0.0);
        QSignalSpy spoke(&c, &ClockController::spoke);
        now = at(12, 3);  // woke up long after 10:15
        c.update();
        QCOMPARE(spoke.count(), 0);
        QCOMPARE(c.nextAnnouncement(), at(12, 15));
    }

    void formatChangesShowAtOnce()
    {
        QTemporaryDir dir;
        QSettings s(dir.filePath("clock.ini"), QSettings::IniFormat);
        ClockController c(&s, [] { return QDateTime(QDate(2027, 1, 1), QTime(15, 7, 9)); });
        QSignalSpy ticks(&c, &ClockController::tick);
        c.setShowSeconds(true);
        QCOMPARE(ticks.count(), 1);
        QCOMPARE(c.timeText(), QString("3:07:09 PM"));
        c.setUse24Hour(true);
        QCOMPARE(ticks.count(), 2);
        QCOMPARE(c.timeText(), QString("15:07:09"));
    }

    void offMeansNever()
    {
        QTemporaryDir dir;
        QSettings s(dir.filePath("clock.ini"), QSettings::IniFormat);
        ClockController c(&s, [] { return QDateTime(QDate(2027, 1, 1), QTime(10, 7)); });
        c.setAnnounceMinutes(0);
        QVERIFY(!c.nextAnnouncement().isValid());
        QCOMPARE(c.nextAnnouncementText(), QString("Spoken time is off"));
    }

    void theVoiceMakesSound()
    {
        QVERIFY2(lcc::Speech::available(), "espeak-ng voice data not found");
        const lcc::Pcm pcm = lcc::Speech::synthesize("It's three fifteen PM.");
        QVERIFY(pcm.sampleRate > 0);
        QVERIFY2(pcm.samples.size() > pcm.sampleRate / 2, "less than a quarter second of speech");
        QVERIFY(lcc::Speech::synthesize("   ").isEmpty());
    }

    void tonesAreTheRightLengthAndSoftAtTheEdges()
    {
        const lcc::Pcm chime = lcc::tones({{880, 100}, {0, 50}}, 20000);
        QCOMPARE(chime.samples.size(), (2000 + 1000) * 2);
        const auto *s = reinterpret_cast<const qint16 *>(chime.samples.constData());
        QCOMPARE(s[0], qint16(0));
        QVERIFY(qAbs(s[1999]) < 200);
        const lcc::Pcm both = lcc::join({chime, lcc::Pcm{}, lcc::tones({{440, 10}}, 8000)});
        QCOMPARE(both.samples.size(), chime.samples.size());  // other rates are skipped
    }

    void windowToolsRefuseNothingToMove()
    {
        lcc::WindowTools tools;
        QVERIFY(!tools.startMove(nullptr));
        QVERIFY(!tools.startResize(nullptr, Qt::RightEdge));
    }

    void theWindowsLoadWithoutErrors()
    {
        QQuickStyle::setStyle("Fusion");
        QTemporaryDir dir;
        QSettings s(dir.filePath("clock.ini"), QSettings::IniFormat);
        ClockController clock(&s);
        lcc::WindowTools tools;
        QQmlApplicationEngine engine;
        QStringList warnings;
        connect(&engine, &QQmlEngine::warnings, this, [&warnings](const QList<QQmlError> &errors) {
            for (const QQmlError &e : errors)
                warnings << e.toString();
        });
        engine.rootContext()->setContextProperty("Clock", &clock);
        engine.rootContext()->setContextProperty("WindowTools", &tools);
        engine.load(QUrl("qrc:/qml/Main.qml"));
        QCOMPARE(engine.rootObjects().size(), 1);
        auto *clockWindow = qobject_cast<QQuickWindow *>(engine.rootObjects().first());
        QVERIFY(clockWindow);
        QCOMPARE(clockWindow->flags() & Qt::FramelessWindowHint, Qt::FramelessWindowHint);
        auto *settingsWindow = clockWindow->findChild<QQuickWindow *>();
        QVERIFY(settingsWindow);
        settingsWindow->show();  // its controls are created and bound too
        QTest::qWait(300);
        QVERIFY2(warnings.isEmpty(), qPrintable(warnings.join('\n')));
        // Pictures for people to look at, only when asked: LCC_SCREENSHOTS=<folder>.
        const QString shots = qEnvironmentVariable("LCC_SCREENSHOTS");
        if (!shots.isEmpty()) {
            clockWindow->grabWindow().save(shots + "/clock.png");
            clock.applyPreset("Amber");
            clock.setShowSeconds(true);
            QTest::qWait(100);
            clockWindow->grabWindow().save(shots + "/clock-amber.png");
            settingsWindow->grabWindow().save(shots + "/clock-settings.png");
        }
    }
};

QTEST_MAIN(DeskClockTest)
#include "test_desk_clock.moc"
