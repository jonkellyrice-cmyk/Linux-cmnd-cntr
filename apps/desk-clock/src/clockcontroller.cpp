#include "clockcontroller.h"

#include <QHash>

#include "chimes.h"
#include "clocklogic.h"
#include "speech.h"

namespace {

// Every setting with its default; the look presets change only the "look" ones.
const QHash<QString, QVariant> &defaults()
{
    static const QHash<QString, QVariant> d = {
        {"use24Hour", false}, {"showSeconds", false}, {"showDate", true},
        {"fontFamily", QString()}, {"bold", true},
        {"textColor", QColor("#f5f7fa")}, {"backgroundColor", QColor("#12161c")},
        {"backgroundOpacity", 0.55}, {"cornerRadius", 14},
        {"soundOn", true}, {"hourlyChime", false}, {"chimeMelody", true}, {"chime", true}, {"voiceSpeed", 165}, {"volume", 0.8},
        {"windowWidth", 340}, {"windowHeight", 150},
    };
    return d;
}

struct Preset {
    QString name;
    QColor text, background;
    double opacity;
    QString font;
    bool bold;
    int radius;
};

const QList<Preset> &presetList()
{
    static const QList<Preset> p = {
        {"Classic", QColor("#f5f7fa"), QColor("#12161c"), 0.55, QString(), true, 14},
        {"Paper", QColor("#2b2b2b"), QColor("#f4efe3"), 0.95, "Serif", false, 6},
        {"Neon", QColor("#39f3ff"), QColor("#05060a"), 0.80, QString(), true, 18},
        {"Amber", QColor("#ffb000"), QColor("#000000"), 0.85, "Monospace", true, 4},
        {"See-through", QColor("#ffffff"), QColor("#000000"), 0.0, QString(), true, 0},
    };
    return p;
}

const int kLateLimitSeconds = 120;  // after sleep, do not ring an hour that has long passed

}  // namespace

ClockController::ClockController(QSettings *settings, Clock clock, QObject *parent)
    : QObject(parent), m_settings(settings), m_clock(clock ? clock : [] { return QDateTime::currentDateTime(); })
{
    m_now = m_clock();
    reschedule();
    // The shown time changes at once with these settings.
    connect(this, &ClockController::use24HourChanged, this, &ClockController::tick);
    connect(this, &ClockController::showSecondsChanged, this, &ClockController::tick);
    connect(&m_player, &lcc::SoundPlayer::finished, this, [this] {
        if (!m_queue.isEmpty())
            playNow(m_queue.dequeue());
    });
    connect(&m_timer, &QTimer::timeout, this, &ClockController::update);
    m_timer.start(250);
}

QVariant ClockController::value(const char *key) const
{
    return m_settings->value(QLatin1String(key), defaults().value(QLatin1String(key)));
}

bool ClockController::store(const char *key, const QVariant &v)
{
    if (value(key) == v)
        return false;
    m_settings->setValue(QLatin1String(key), v);
    return true;
}

#define CLOCK_ACCESSORS(Type, name, Name, convert, clamp) \
    Type ClockController::name() const { return value(#name).convert; } \
    void ClockController::set##Name(const Type &v) { if (store(#name, QVariant::fromValue(Type(clamp)))) emit name##Changed(); }

CLOCK_ACCESSORS(bool, use24Hour, Use24Hour, toBool(), v)
CLOCK_ACCESSORS(bool, showSeconds, ShowSeconds, toBool(), v)
CLOCK_ACCESSORS(bool, showDate, ShowDate, toBool(), v)
CLOCK_ACCESSORS(QString, fontFamily, FontFamily, toString(), v)
CLOCK_ACCESSORS(bool, bold, Bold, toBool(), v)
CLOCK_ACCESSORS(QColor, textColor, TextColor, value<QColor>(), v)
CLOCK_ACCESSORS(QColor, backgroundColor, BackgroundColor, value<QColor>(), v)
CLOCK_ACCESSORS(double, backgroundOpacity, BackgroundOpacity, toDouble(), qBound(0.0, v, 1.0))
CLOCK_ACCESSORS(int, cornerRadius, CornerRadius, toInt(), qBound(0, v, 60))
CLOCK_ACCESSORS(bool, soundOn, SoundOn, toBool(), v)
CLOCK_ACCESSORS(bool, hourlyChime, HourlyChime, toBool(), v)
CLOCK_ACCESSORS(bool, chimeMelody, ChimeMelody, toBool(), v)
CLOCK_ACCESSORS(bool, chime, Chime, toBool(), v)
CLOCK_ACCESSORS(int, voiceSpeed, VoiceSpeed, toInt(), qBound(80, v, 450))
CLOCK_ACCESSORS(double, volume, Volume, toDouble(), qBound(0.0, v, 1.0))
CLOCK_ACCESSORS(int, windowWidth, WindowWidth, toInt(), qBound(80, v, 4000))
CLOCK_ACCESSORS(int, windowHeight, WindowHeight, toInt(), qBound(40, v, 4000))
#undef CLOCK_ACCESSORS

QString ClockController::timeText() const { return clocklogic::timeText(m_now.time(), use24Hour(), showSeconds()); }
QString ClockController::dateText() const { return clocklogic::dateText(m_now.date()); }
bool ClockController::speechAvailable() const { return lcc::Speech::available(); }

QStringList ClockController::presets() const
{
    QStringList out;
    for (const Preset &p : presetList())
        out << p.name;
    return out;
}

void ClockController::applyPreset(const QString &name)
{
    for (const Preset &p : presetList()) {
        if (p.name != name)
            continue;
        setTextColor(p.text);
        setBackgroundColor(p.background);
        setBackgroundOpacity(p.opacity);
        setFontFamily(p.font);
        setBold(p.bold);
        setCornerRadius(p.radius);
        return;
    }
}

void ClockController::resetLook() { applyPreset(QStringLiteral("Classic")); }

void ClockController::reschedule()
{
    m_next = clocklogic::nextAnnouncement(m_now, 60);
}

void ClockController::update()
{
    const QDateTime now = m_clock();
    const bool newSecond = now.toSecsSinceEpoch() != m_now.toSecsSinceEpoch();
    m_now = now;
    if (newSecond)
        emit tick();
    if (m_next.isValid() && now >= m_next) {
        const bool late = m_next.secsTo(now) > kLateLimitSeconds;  // e.g. the computer was asleep
        if (hourlyChime() && soundOn() && !late)
            playHourChime(m_next.time().hour());
        reschedule();
    } else if (m_next.isValid() && now.secsTo(m_next) > 3600 + kLateLimitSeconds) {
        reschedule();  // the clock was set back
    }
}

void ClockController::sayTimeNow() { speak(clocklogic::spokenTime(m_clock().time(), use24Hour())); }

void ClockController::testVoice() { speak(QStringLiteral("This is how the clock sounds.")); }

void ClockController::testHourChime() { playHourChime(m_clock().time().hour()); }

// The voice with its short chime in front (or the chime alone when there is no voice).
lcc::Pcm ClockController::voice(const QString &text)
{
    lcc::Pcm words = lcc::Speech::synthesize(text, voiceSpeed());
    const int rate = words.isEmpty() ? 22050 : words.sampleRate;
    QVector<lcc::Pcm> parts;
    if (chime() || words.isEmpty())  // without a voice, the chime still tells you
        parts << lcc::tones({{880, 140}, {0, 40}, {660, 220}, {0, 150}}, rate);
    parts << words;
    return lcc::join(parts);
}

void ClockController::speak(const QString &text)
{
    emit spoke(text);
    playNow(voice(text));
}

void ClockController::playHourChime(int hour)
{
    emit chimed(chimes::strikeCount(hour));
    playNow(lcc::bells(chimes::hourChime(hour, chimeMelody())));
}

void ClockController::announce(const QString &text)
{
    if (!soundOn())
        return;
    emit spoke(text);
    enqueue(voice(text));
}

void ClockController::ring(const QString &text)
{
    emit rang(text);
    if (!soundOn())
        return;
    lcc::Pcm words = lcc::Speech::synthesize(text, voiceSpeed());
    const lcc::Pcm bells = lcc::bells(chimes::alarmBells(), words.isEmpty() ? 22050 : words.sampleRate, 0.6);
    playNow(lcc::join({bells, lcc::tones({{0, 300}}, bells.sampleRate), words}));
}

void ClockController::ringAgain()
{
    if (soundOn() && !m_player.isPlaying())
        playNow(lcc::bells(chimes::alarmBells(), 22050, 0.6));
}

void ClockController::stopSound()
{
    m_queue.clear();
    m_player.stop();
}

void ClockController::enqueue(const lcc::Pcm &pcm)
{
    if (m_player.isPlaying())
        m_queue.enqueue(pcm);
    else
        playNow(pcm);
}

void ClockController::playNow(const lcc::Pcm &pcm)
{
    m_player.play(pcm, volume());
}
