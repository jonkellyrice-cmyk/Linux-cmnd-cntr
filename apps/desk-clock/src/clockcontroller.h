// The clock's state for the window: the time shown, the look (saved between runs), the hourly bell,
// and the voice and bells that alarms and timers use.
#pragma once

#include <QColor>
#include <QQueue>
#include <QDateTime>
#include <QObject>
#include <QSettings>
#include <QTimer>
#include <QVariantList>
#include <functional>

#include "sound.h"

#define CLOCK_SETTING(Type, name, Name) \
    Q_PROPERTY(Type name READ name WRITE set##Name NOTIFY name##Changed) \
public: \
    Type name() const; \
    void set##Name(const Type &value); \
    Q_SIGNAL void name##Changed(); \
private:

class ClockController : public QObject {
    Q_OBJECT
    CLOCK_SETTING(bool, use24Hour, Use24Hour)
    CLOCK_SETTING(bool, showSeconds, ShowSeconds)
    CLOCK_SETTING(bool, showDate, ShowDate)
    CLOCK_SETTING(QString, fontFamily, FontFamily)
    CLOCK_SETTING(bool, bold, Bold)
    CLOCK_SETTING(QColor, textColor, TextColor)
    CLOCK_SETTING(QColor, backgroundColor, BackgroundColor)
    CLOCK_SETTING(double, backgroundOpacity, BackgroundOpacity)
    CLOCK_SETTING(int, cornerRadius, CornerRadius)
    CLOCK_SETTING(bool, soundOn, SoundOn)
    CLOCK_SETTING(bool, hourlyChime, HourlyChime)
    CLOCK_SETTING(bool, chimeMelody, ChimeMelody)
    CLOCK_SETTING(bool, chime, Chime)
    CLOCK_SETTING(int, voiceSpeed, VoiceSpeed)
    CLOCK_SETTING(double, volume, Volume)
    CLOCK_SETTING(int, windowWidth, WindowWidth)
    CLOCK_SETTING(int, windowHeight, WindowHeight)

    Q_PROPERTY(QString timeText READ timeText NOTIFY tick)
    Q_PROPERTY(QString dateText READ dateText NOTIFY tick)
    Q_PROPERTY(bool speechAvailable READ speechAvailable CONSTANT)
    Q_PROPERTY(QStringList presets READ presets CONSTANT)

public:
    using Clock = std::function<QDateTime()>;
    explicit ClockController(QSettings *settings, Clock clock = {}, QObject *parent = nullptr);

    QString timeText() const;
    QString dateText() const;
    bool speechAvailable() const;
    QStringList presets() const;
    // When the hourly bell next rings (it is always scheduled; it only sounds when hourlyChime is on).
    QDateTime nextHourChime() const { return m_next; }

    Q_INVOKABLE void sayTimeNow();
    Q_INVOKABLE void testVoice();
    Q_INVOKABLE void testHourChime();
    // For alarms and timers. All are silent while the speaker is off.
    Q_INVOKABLE void announce(const QString &text);  // a warning: spoken after what is playing
    Q_INVOKABLE void ring(const QString &text);      // an alarm going off: bells, then the words, at once
    Q_INVOKABLE void ringAgain();                    // bells once more, unless something is playing
    Q_INVOKABLE void stopSound();
    Q_INVOKABLE void applyPreset(const QString &name);
    Q_INVOKABLE void resetLook();
    // Checks the time: updates the display and rings the hourly bell when due. Called by the timer.
    Q_INVOKABLE void update();

signals:
    void tick();
    void spoke(const QString &text);
    void chimed(int strikes);
    void rang(const QString &text);

private:
    QVariant value(const char *key) const;
    bool store(const char *key, const QVariant &value);
    void reschedule();
    lcc::Pcm voice(const QString &text);
    void speak(const QString &text);
    void playHourChime(int hour);
    void enqueue(const lcc::Pcm &pcm);
    void playNow(const lcc::Pcm &pcm);

    QSettings *m_settings;
    Clock m_clock;
    QTimer m_timer;
    QDateTime m_now;
    QDateTime m_next;
    lcc::SoundPlayer m_player;
    QQueue<lcc::Pcm> m_queue;
};

#undef CLOCK_SETTING
