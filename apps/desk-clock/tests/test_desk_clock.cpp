// Tests for the Desk Clock: its rules, saved settings, the hourly bell, alarms and timers, the voice, the QML.
#include <QQmlApplicationEngine>
#include <QQmlContext>
#include <QQuickWindow>
#include <QQuickStyle>
#include <QSignalSpy>
#include <QTemporaryDir>
#include <QtTest>

#include "chimes.h"
#include "clockcontroller.h"
#include "clocklogic.h"
#include "sound.h"
#include "speech.h"
#include "timerlogic.h"
#include "timermodel.h"
#include "wiring.h"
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
            QVERIFY(c.soundOn());
            QVERIFY(!c.hourlyChime());  // off until you turn it on
            QSignalSpy changed(&c, &ClockController::use24HourChanged);
            c.setUse24Hour(true);
            c.setUse24Hour(true);
            QCOMPARE(changed.count(), 1);  // only real changes are announced
            c.setHourlyChime(true);
            c.setBackgroundOpacity(5.0);   // clamped
            c.applyPreset("Amber");
        }
        ClockController again(&s);
        QVERIFY(again.use24Hour());
        QVERIFY(again.hourlyChime());
        QCOMPARE(again.backgroundOpacity(), 0.85);  // from the Amber preset
        QCOMPARE(again.textColor(), QColor("#ffb000"));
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

    // ---- The clock never speaks on its own; the hourly bell is its own setting ----

    void theClockDoesNotSpeakOnItsOwn()
    {
        QTemporaryDir dir;
        QSettings s(dir.filePath("clock.ini"), QSettings::IniFormat);
        QDateTime now = at(9, 58);
        ClockController c(&s, [&now] { return now; });
        c.setVolume(0.0);
        QSignalSpy spoke(&c, &ClockController::spoke);
        QSignalSpy chimed(&c, &ClockController::chimed);
        for (int m = 0; m < 75; ++m) {  // across 10:00 and every quarter hour
            now = at(9, 58).addSecs(m * 60);
            c.update();
        }
        QCOMPARE(spoke.count(), 0);
        QCOMPARE(chimed.count(), 0);  // the hourly bell is off by default
    }

    void theHourlyBellRingsTheHourWhenOn()
    {
        QTemporaryDir dir;
        QSettings s(dir.filePath("clock.ini"), QSettings::IniFormat);
        QDateTime now = at(10, 59, 58);
        ClockController c(&s, [&now] { return now; });
        c.setVolume(0.0);
        c.setHourlyChime(true);
        QSignalSpy chimed(&c, &ClockController::chimed);
        QCOMPARE(c.nextHourChime(), at(11, 0));
        c.update();
        QCOMPARE(chimed.count(), 0);
        now = at(11, 0, 0);
        c.update();
        QCOMPARE(chimed.count(), 1);
        QCOMPARE(chimed.at(0).at(0).toInt(), 11);
        c.update();
        QCOMPARE(chimed.count(), 1);  // once per hour
        now = at(13, 0, 1);           // 1 PM: one strike
        c.update();
        QCOMPARE(chimed.count(), 1);  // 12:00 was long missed (asleep): not rung late
        QCOMPARE(c.nextHourChime(), at(14, 0));
        now = at(14, 0, 0);
        c.update();
        QCOMPARE(chimed.at(1).at(0).toInt(), 2);
        c.setSoundOn(false);  // the speaker silences it
        now = at(15, 0, 0);
        c.update();
        QCOMPARE(chimed.count(), 2);
    }

    void theWestminsterChime()
    {
        QCOMPARE(chimes::strikeCount(0), 12);
        QCOMPARE(chimes::strikeCount(12), 12);
        QCOMPARE(chimes::strikeCount(13), 1);
        QCOMPARE(chimes::strikeCount(23), 11);
        const auto full = chimes::hourChime(15, true);
        QCOMPARE(full.size(), 16 + 3);  // four four-note phrases, then three strikes
        const auto strikes = chimes::hourChime(15, false);
        QCOMPARE(strikes.size(), 3);
        for (int i = 1; i < full.size(); ++i)
            QVERIFY(full.at(i).startMs > full.at(i - 1).startMs);
        QVERIFY(full.last().frequency < full.first().frequency);  // the hour bell is the low one
    }

    void bellsRingOverEachOtherAndStayInRange()
    {
        const lcc::Pcm pcm = lcc::bells({{0, 440, 500}, {250, 330, 500}}, 8000, 0.5);
        QCOMPARE(pcm.sampleRate, 8000);
        QCOMPARE(pcm.samples.size(), (750 * 8 + 1) * 2);
        const auto *s = reinterpret_cast<const qint16 *>(pcm.samples.constData());
        int peak = 0;
        for (int i = 0; i < pcm.samples.size() / 2; ++i)
            peak = qMax(peak, qAbs(int(s[i])));
        QVERIFY(peak <= 16384 + 1);  // scaled to half volume
        QVERIFY(peak > 10000);
        QVERIFY(lcc::bells({}).isEmpty());
    }

    // ---- Timer rules ----

    void alarmsGoOffOnTheRightDay()
    {
        using namespace timerlogic;
        // 2027-01-01 is a Friday.
        QCOMPARE(nextAlarm(at(6, 0), 7, 0, 0), at(7, 0));                                // once, later today
        QCOMPARE(nextAlarm(at(8, 0), 7, 0, 0), QDateTime(QDate(2027, 1, 2), QTime(7, 0)));  // once, tomorrow
        QCOMPARE(nextAlarm(at(8, 0), 7, 0, Weekdays), QDateTime(QDate(2027, 1, 4), QTime(7, 0)));  // Monday
        QCOMPARE(nextAlarm(at(6, 0), 7, 0, Weekdays), at(7, 0));
        QCOMPARE(nextAlarm(at(7, 0), 7, 0, EveryDay), QDateTime(QDate(2027, 1, 2), QTime(7, 0)));  // strictly after
        QCOMPARE(daysText(0), QString("Once"));
        QCOMPARE(daysText(Weekdays), QString("Weekdays"));
        QCOMPARE(daysText(1 | 4 | 16), QString("Mon, Wed, Fri"));
    }

    void warningMarks()
    {
        using namespace timerlogic;
        QCOMPARE(nextWarning(3600, 15, false), qint64(2700));
        QCOMPARE(nextWarning(2700, 15, false), qint64(1800));
        QCOMPARE(nextWarning(900, 15, false), qint64(-1));
        QCOMPARE(nextWarning(900, 15, true), qint64(300));
        QCOMPARE(nextWarning(300, 15, true), qint64(60));
        QCOMPARE(nextWarning(60, 15, true), qint64(-1));
        QCOMPARE(nextWarning(86400, 60, false), qint64(82800));  // every hour, the whole time
        QCOMPARE(nextWarning(3600, 0, true), qint64(-1));        // warnings off means off
        QCOMPARE(nextElapsedMark(0, 30), qint64(1800));
        QCOMPARE(nextElapsedMark(1800, 30), qint64(3600));
        QCOMPARE(nextElapsedMark(10, 0), qint64(-1));
        QCOMPARE(durationText(0), QString("0:00"));
        QCOMPARE(durationText(724), QString("12:04"));
        QCOMPARE(durationText(3909), QString("1:05:09"));
        QCOMPARE(durationWords(45), QString("45 seconds"));
        QCOMPARE(durationWords(60), QString("1 minute"));
        QCOMPARE(durationWords(900), QString("15 minutes"));
        QCOMPARE(durationWords(3900), QString("1 hour 5 minutes"));
        QCOMPARE(durationWords(7200), QString("2 hours"));
    }

    // ---- The timer store ----

    void aTimerWarnsAtEveryIntervalThenRings()
    {
        QTemporaryDir dir;
        QSettings s(dir.filePath("clock.ini"), QSettings::IniFormat);
        QDateTime now = at(10, 0);
        TimerModel t(&s, [&now] { return now; });
        QSignalSpy warned(&t, &TimerModel::warning);
        QSignalSpy finished(&t, &TimerModel::finished);
        QSignalSpy again(&t, &TimerModel::ringAgain);
        t.startTimer(40 * 60, "Tea", 15);
        for (int sec = 1; sec <= 40 * 60; ++sec) {
            now = at(10, 0).addSecs(sec);
            t.update();
        }
        QStringList said;
        for (const auto &w : warned)
            said << w.at(0).toString();
        QCOMPARE(said, QStringList({"Tea: 30 minutes left.", "Tea: 15 minutes left.", "Tea: 5 minutes left.",
                                    "Tea: 1 minute left."}));
        QCOMPARE(finished.count(), 1);
        QCOMPARE(finished.at(0).at(0).toString(), QString("Time's up. Tea."));
        QCOMPARE(t.ringing().size(), 1);
        now = now.addSecs(8);
        t.update();
        QCOMPARE(again.count(), 1);  // keeps ringing
        t.stopRinging(t.ringing().first().toMap().value("id").toInt());
        QVERIFY(t.ringing().isEmpty());
        now = now.addSecs(60);
        t.update();
        QCOMPARE(again.count(), 1);
    }

    void warningsOffMeansSilentUntilItGoesOff()
    {
        QTemporaryDir dir;
        QSettings s(dir.filePath("clock.ini"), QSettings::IniFormat);
        QDateTime now = at(10, 0);
        TimerModel t(&s, [&now] { return now; });
        QSignalSpy warned(&t, &TimerModel::warning);
        QSignalSpy finished(&t, &TimerModel::finished);
        t.startTimer(20 * 60, QString(), 0);
        for (int sec = 1; sec <= 20 * 60; sec += 5) {
            now = at(10, 0).addSecs(sec);
            t.update();
        }
        now = at(10, 20);
        t.update();
        QCOMPARE(warned.count(), 0);  // not even the 5- and 1-minute ones
        QCOMPARE(finished.count(), 1);
    }

    void anAlarmWarnsTheWholeTime()
    {
        QTemporaryDir dir;
        QSettings s(dir.filePath("clock.ini"), QSettings::IniFormat);
        QDateTime now = at(4, 0);
        TimerModel t(&s, [&now] { return now; });
        t.setFinalWarnings(false);
        QSignalSpy warned(&t, &TimerModel::warning);
        QSignalSpy finished(&t, &TimerModel::finished);
        t.addAlarm(7, 0, 0, "Take meds", 60);
        for (int m = 1; m <= 180; ++m) {
            now = at(4, 0).addSecs(m * 60);
            t.update();
        }
        QStringList said;
        for (const auto &w : warned)
            said << w.at(0).toString();
        QCOMPARE(said, QStringList({"Take meds: 2 hours to go.", "Take meds: 1 hour to go."}));
        QCOMPARE(finished.count(), 1);
        QCOMPARE(finished.at(0).at(0).toString(), QString("Alarm. It's seven o'clock AM. Take meds."));
        QVERIFY(!t.alarms().first().toMap().value("on").toBool());  // a once-only alarm turns itself off
    }

    void aRepeatingAlarmMovesToItsNextDay()
    {
        QTemporaryDir dir;
        QSettings s(dir.filePath("clock.ini"), QSettings::IniFormat);
        QDateTime now = at(6, 59, 59);  // Friday
        TimerModel t(&s, [&now] { return now; });
        t.addAlarm(7, 0, timerlogic::Weekdays, QString(), 0);
        QSignalSpy finished(&t, &TimerModel::finished);
        now = at(7, 0, 0);
        t.update();
        QCOMPARE(finished.count(), 1);
        const QVariantMap alarm = t.alarms().first().toMap();
        QVERIFY(alarm.value("on").toBool());
        QCOMPARE(alarm.value("next").toString(), QString("Next: Monday"));
    }

    void pauseResumeAndSnooze()
    {
        QTemporaryDir dir;
        QSettings s(dir.filePath("clock.ini"), QSettings::IniFormat);
        QDateTime now = at(10, 0);
        TimerModel t(&s, [&now] { return now; });
        QSignalSpy finished(&t, &TimerModel::finished);
        const int id = t.startTimer(60, QString(), 0);
        now = at(10, 0, 30);
        t.update();
        t.pause(id);
        QCOMPARE(t.leftText(id), QString("0:30 (paused)"));
        now = at(11, 0);
        t.update();
        QCOMPARE(finished.count(), 0);  // paused timers wait
        t.resume(id);
        now = at(11, 0, 30);
        t.update();
        QCOMPARE(finished.count(), 1);
        QCOMPARE(t.leftText(id), QString("Done"));
        t.setSnoozeMinutes(5);
        t.snooze(id);
        QVERIFY(t.ringing().isEmpty());
        now = at(11, 5, 30);
        t.update();
        QCOMPARE(finished.count(), 2);  // rings again after the snooze
        QCOMPARE(t.ringing().size(), 1);
    }

    void ringingStopsAfterTheChosenTime()
    {
        QTemporaryDir dir;
        QSettings s(dir.filePath("clock.ini"), QSettings::IniFormat);
        QDateTime now = at(10, 0);
        TimerModel t(&s, [&now] { return now; });
        QCOMPARE(t.ringMinutes(), 0);  // the default: until you stop it
        t.startTimer(10, QString(), 0);
        now = at(10, 0, 10);
        t.update();
        now = at(12, 0);
        t.update();
        QCOMPARE(t.ringing().size(), 1);  // still ringing two hours later
        t.stopAllRinging();
        t.setRingMinutes(1);
        t.startTimer(10, QString(), 0);
        now = at(12, 0, 10);
        t.update();
        QCOMPARE(t.ringing().size(), 1);
        now = at(12, 1, 11);
        t.update();
        QVERIFY(t.ringing().isEmpty());
    }

    void timersAndTheStopwatchSurviveARestart()
    {
        QTemporaryDir dir;
        QSettings s(dir.filePath("clock.ini"), QSettings::IniFormat);
        QDateTime now = at(10, 0);
        {
            TimerModel t(&s, [&now] { return now; });
            t.startTimer(600, "Pasta", 5);
            t.addAlarm(7, 30, timerlogic::Weekends, "Run", 15);
            t.stopwatchStartPause();
            now = at(10, 1);
            t.stopwatchLap();
        }
        now = at(10, 2);
        TimerModel again(&s, [&now] { return now; });
        again.update();
        QCOMPARE(again.timers().size(), 1);
        QCOMPARE(again.leftText(again.timers().first().toMap().value("id").toInt()), QString("8:00"));
        QCOMPARE(again.alarms().first().toMap().value("days").toString(), QString("Weekends"));
        QVERIFY(again.stopwatchRunning());
        QCOMPARE(again.stopwatchText(), QString("2:00.0"));
        QCOMPARE(again.laps().size(), 1);
        QVERIFY(again.faceText().contains("Pasta 8:00"));
        QVERIFY(again.faceText().contains("Alarm 7:30 AM"));
    }

    void theStopwatchSaysTheTimeSoFar()
    {
        QTemporaryDir dir;
        QSettings s(dir.filePath("clock.ini"), QSettings::IniFormat);
        QDateTime now = at(10, 0);
        TimerModel t(&s, [&now] { return now; });
        QSignalSpy warned(&t, &TimerModel::warning);
        t.setStopwatchWarnMinutes(30);
        t.stopwatchStartPause();
        for (int m = 1; m <= 61; ++m) {
            now = at(10, 0).addSecs(m * 60);
            t.update();
        }
        QCOMPARE(warned.count(), 2);
        QCOMPARE(warned.at(0).at(0).toString(), QString("Stopwatch: 30 minutes."));
        QCOMPARE(warned.at(1).at(0).toString(), QString("Stopwatch: 1 hour."));
        t.stopwatchStartPause();
        t.stopwatchReset();
        QCOMPARE(t.stopwatchText(), QString("0:00.0"));
    }

    void warningsAreSilentWhileTheSpeakerIsOff()
    {
        QTemporaryDir dir;
        QSettings s(dir.filePath("clock.ini"), QSettings::IniFormat);
        ClockController clock(&s);
        TimerModel timers(&s);
        clock.setVolume(0.0);
        connectTimersToClock(clock, timers);
        QSignalSpy spoke(&clock, &ClockController::spoke);
        QSignalSpy rang(&clock, &ClockController::rang);
        emit timers.warning("Tea: 5 minutes left.");
        QCOMPARE(spoke.count(), 1);
        clock.setSoundOn(false);
        emit timers.warning("Tea: 1 minute left.");
        QCOMPARE(spoke.count(), 1);
        emit timers.finished("Time's up.");
        QCOMPARE(rang.count(), 1);  // still shown on the clock
        clock.setUse24Hour(true);
        QVERIFY(timers.use24Hour());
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
        TimerModel timers(&s);
        connectTimersToClock(clock, timers);
        lcc::WindowTools tools;
        QQmlApplicationEngine engine;
        QStringList warnings;
        connect(&engine, &QQmlEngine::warnings, this, [&warnings](const QList<QQmlError> &errors) {
            for (const QQmlError &e : errors)
                warnings << e.toString();
        });
        engine.rootContext()->setContextProperty("Clock", &clock);
        engine.rootContext()->setContextProperty("WindowTools", &tools);
        engine.rootContext()->setContextProperty("Timers", &timers);
        engine.load(QUrl("qrc:/qml/Main.qml"));
        QCOMPARE(engine.rootObjects().size(), 1);
        auto *clockWindow = qobject_cast<QQuickWindow *>(engine.rootObjects().first());
        QVERIFY(clockWindow);
        QCOMPARE(clockWindow->flags() & Qt::FramelessWindowHint, Qt::FramelessWindowHint);
        const auto children = clockWindow->findChildren<QQuickWindow *>();
        QCOMPARE(children.size(), 2);  // settings, and alarms and timers
        QQuickWindow *settingsWindow = nullptr, *timersWindow = nullptr;
        for (QQuickWindow *w : children)
            (w->title().contains("settings") ? settingsWindow : timersWindow) = w;
        QVERIFY(settingsWindow && timersWindow);
        // Something in every list, so every delegate is created and bound too.
        clock.setVolume(0.0);
        timers.addAlarm(7, 0, timerlogic::Weekdays, "Take meds", 15);
        timers.startTimer(25 * 60, "Tea", 5);
        timers.startCountdown(17, 0, "Leave for work", 15);
        timers.stopwatchStartPause();
        timers.stopwatchLap();
        settingsWindow->show();
        timersWindow->show();
        for (int tab = 0; tab < 4; ++tab) {
            timersWindow->setProperty("currentTab", tab);
            QTest::qWait(150);
        }
        QTest::qWait(300);
        QVERIFY2(warnings.isEmpty(), qPrintable(warnings.join('\n')));
        // Pictures for people to look at, only when asked: LCC_SCREENSHOTS=<folder>.
        const QString shots = qEnvironmentVariable("LCC_SCREENSHOTS");
        if (!shots.isEmpty()) {
            timersWindow->setProperty("currentTab", 0);
            QTest::qWait(100);
            timersWindow->grabWindow().save(shots + "/timers-alarms.png");
            timersWindow->setProperty("currentTab", 1);
            QTest::qWait(100);
            timersWindow->grabWindow().save(shots + "/timers-timer.png");
            clockWindow->grabWindow().save(shots + "/clock.png");
            clock.applyPreset("Amber");
            clock.setShowSeconds(true);
            QTest::qWait(100);
            clockWindow->grabWindow().save(shots + "/clock-amber.png");
            settingsWindow->grabWindow().save(shots + "/clock-settings.png");
            timers.startTimer(1, "Tea", 0);
            QTest::qWait(1500);
            clockWindow->grabWindow().save(shots + "/clock-ringing.png");
        }
    }
};

QTEST_MAIN(DeskClockTest)
#include "test_desk_clock.moc"
