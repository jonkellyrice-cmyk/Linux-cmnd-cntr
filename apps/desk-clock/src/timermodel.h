// Alarms, timers, countdowns to a time of day, and the stopwatch: their state, saved between runs.
// It decides what is due and says so through signals; the clock does the talking and ringing.
#pragma once

#include <QDateTime>
#include <QList>
#include <QObject>
#include <QSettings>
#include <QTimer>
#include <QVariantList>
#include <functional>

class TimerModel : public QObject {
    Q_OBJECT
    Q_PROPERTY(QVariantList alarms READ alarms NOTIFY changed)
    Q_PROPERTY(QVariantList timers READ timers NOTIFY changed)
    Q_PROPERTY(QVariantList countdowns READ countdowns NOTIFY changed)
    Q_PROPERTY(int tickCount READ tickCount NOTIFY tick)  // bind to it to refresh leftText() each second
    Q_PROPERTY(QVariantList ringing READ ringing NOTIFY changed)
    Q_PROPERTY(QString faceText READ faceText NOTIFY tick)
    Q_PROPERTY(QString stopwatchText READ stopwatchText NOTIFY tick)
    Q_PROPERTY(bool stopwatchRunning READ stopwatchRunning NOTIFY changed)
    Q_PROPERTY(QStringList laps READ laps NOTIFY changed)
    Q_PROPERTY(int stopwatchWarnMinutes READ stopwatchWarnMinutes WRITE setStopwatchWarnMinutes NOTIFY changed)
    Q_PROPERTY(bool finalWarnings READ finalWarnings WRITE setFinalWarnings NOTIFY changed)
    Q_PROPERTY(int snoozeMinutes READ snoozeMinutes WRITE setSnoozeMinutes NOTIFY changed)
    Q_PROPERTY(int ringMinutes READ ringMinutes WRITE setRingMinutes NOTIFY changed)
    Q_PROPERTY(bool use24Hour READ use24Hour WRITE setUse24Hour NOTIFY changed)
    Q_PROPERTY(QVariantList warnChoices READ warnChoices CONSTANT)
    Q_PROPERTY(QVariantList presetMinutes READ presetMinutes CONSTANT)
    Q_PROPERTY(QVariantList ringChoices READ ringChoices CONSTANT)

public:
    enum class Kind { Alarm, Timer, Countdown };
    using Clock = std::function<QDateTime()>;
    explicit TimerModel(QSettings *settings, Clock clock = {}, QObject *parent = nullptr);

    QVariantList alarms() const;
    QVariantList timers() const;
    QVariantList countdowns() const;
    QVariantList ringing() const;
    QString faceText() const;
    int tickCount() const { return m_tickCount; }
    // "12:04", "12:04 (paused)" or "Done": a timer's or countdown's time left, for the list.
    Q_INVOKABLE QString leftText(int id) const;
    QString stopwatchText() const;
    bool stopwatchRunning() const { return m_swRunning; }
    QStringList laps() const;
    int stopwatchWarnMinutes() const { return m_swWarn; }
    void setStopwatchWarnMinutes(int minutes);
    bool finalWarnings() const { return m_finalWarnings; }
    void setFinalWarnings(bool on);
    int snoozeMinutes() const { return m_snooze; }
    void setSnoozeMinutes(int minutes);
    int ringMinutes() const { return m_ringMinutes; }
    void setRingMinutes(int minutes);
    bool use24Hour() const { return m_use24; }
    void setUse24Hour(bool on);
    QVariantList warnChoices() const;
    QVariantList presetMinutes() const;
    QVariantList ringChoices() const;

    // Each returns the new item's id.
    Q_INVOKABLE int addAlarm(int hour, int minute, int days, const QString &label, int warnMinutes);
    Q_INVOKABLE int startTimer(int seconds, const QString &label, int warnMinutes);
    Q_INVOKABLE int startCountdown(int hour, int minute, const QString &label, int warnMinutes);
    Q_INVOKABLE void setAlarmOn(int id, bool on);
    Q_INVOKABLE void setWarnMinutes(int id, int minutes);
    Q_INVOKABLE void pause(int id);
    Q_INVOKABLE void resume(int id);
    Q_INVOKABLE void restart(int id);
    Q_INVOKABLE void remove(int id);
    Q_INVOKABLE void stopRinging(int id);
    Q_INVOKABLE void snooze(int id);
    Q_INVOKABLE void stopAllRinging();
    Q_INVOKABLE void stopwatchStartPause();
    Q_INVOKABLE void stopwatchLap();
    Q_INVOKABLE void stopwatchReset();
    // Checks the time: warnings, finishing, ringing. Called by the timer.
    Q_INVOKABLE void update();

signals:
    void tick();
    void changed();
    void warning(const QString &text);   // speak it
    void finished(const QString &text);  // ring, then speak it
    void ringAgain();                    // still ringing: ring once more

private:
    struct Item {
        int id = 0;
        Kind kind = Kind::Timer;
        QString label;
        int hour = 0, minute = 0, days = 0;  // alarms and countdowns
        qint64 duration = 0;                 // timers, seconds
        bool on = true;                      // alarms: switched on; others: not paused or finished
        QDateTime target;                    // when it goes off; invalid while paused or off
        qint64 pausedLeft = 0;               // seconds left while paused
        int warnMinutes = 15;
        qint64 nextWarn = -1;                // seconds left at the next warning
        bool ringing = false;
        QDateTime ringingSince;
        QDateTime snoozeUntil;
    };

    Item *find(int id);
    const Item *find(int id) const;
    int add(Item item);
    qint64 secondsLeft(const Item &item, const QDateTime &now) const;
    void arm(Item &item, const QDateTime &now);
    QString name(const Item &item) const;
    QString finishedText(const Item &item) const;
    QVariantMap toMap(const Item &item, const QDateTime &now) const;
    qint64 stopwatchMs(const QDateTime &now) const;
    void load();
    void save();
    void saveAndNotify();

    QSettings *m_settings;
    Clock m_clock;
    QTimer m_timer;
    QDateTime m_now;
    int m_tickCount = 0;
    QList<Item> m_items;
    int m_nextId = 1;
    bool m_finalWarnings = true;
    int m_snooze = 10;
    int m_ringMinutes = 0;  // 0: rings until stopped
    bool m_use24 = false;
    QDateTime m_nextRing;
    bool m_swRunning = false;
    QDateTime m_swStarted;
    qint64 m_swAccumulatedMs = 0;
    QList<qint64> m_laps;
    int m_swWarn = 15;
    qint64 m_swNextMark = -1;
};
