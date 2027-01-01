// The clock's state for the window: the time shown, the look (saved between runs), and the voice.
#pragma once

#include <QColor>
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
    CLOCK_SETTING(int, announceMinutes, AnnounceMinutes)
    CLOCK_SETTING(bool, chime, Chime)
    CLOCK_SETTING(int, voiceSpeed, VoiceSpeed)
    CLOCK_SETTING(double, volume, Volume)
    CLOCK_SETTING(int, windowWidth, WindowWidth)
    CLOCK_SETTING(int, windowHeight, WindowHeight)

    Q_PROPERTY(QString timeText READ timeText NOTIFY tick)
    Q_PROPERTY(QString dateText READ dateText NOTIFY tick)
    Q_PROPERTY(QString nextAnnouncementText READ nextAnnouncementText NOTIFY scheduleChanged)
    Q_PROPERTY(bool speechAvailable READ speechAvailable CONSTANT)
    Q_PROPERTY(QVariantList announceChoices READ announceChoices CONSTANT)
    Q_PROPERTY(QStringList presets READ presets CONSTANT)

public:
    using Clock = std::function<QDateTime()>;
    explicit ClockController(QSettings *settings, Clock clock = {}, QObject *parent = nullptr);

    QString timeText() const;
    QString dateText() const;
    QString nextAnnouncementText() const;
    bool speechAvailable() const;
    QVariantList announceChoices() const;
    QStringList presets() const;
    QDateTime nextAnnouncement() const { return m_next; }

    Q_INVOKABLE void sayTimeNow();
    Q_INVOKABLE void testVoice();
    Q_INVOKABLE void applyPreset(const QString &name);
    Q_INVOKABLE void resetLook();
    // Checks the time: updates the display and speaks when an announcement is due. Called by the timer.
    Q_INVOKABLE void update();

signals:
    void tick();
    void scheduleChanged();
    void spoke(const QString &text);

private:
    QVariant value(const char *key) const;
    bool store(const char *key, const QVariant &value);
    void reschedule();
    void speak(const QString &text);

    QSettings *m_settings;
    Clock m_clock;
    QTimer m_timer;
    QDateTime m_now;
    QDateTime m_next;
    lcc::SoundPlayer m_player;
};

#undef CLOCK_SETTING
