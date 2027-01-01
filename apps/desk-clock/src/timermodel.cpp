#include "timermodel.h"

#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QLocale>
#include <cmath>

#include "clocklogic.h"
#include "timerlogic.h"

using namespace timerlogic;

namespace {

const qint64 kStaleSeconds = 120;   // after sleep, do not announce a mark that has long passed
const int kRingRepeatMs = 7000;     // while ringing, the bells sound again this often

const QList<int> &presetList()
{
    static const QList<int> p = {1, 5, 10, 15, 25, 30, 45, 60};
    return p;
}

const QList<int> &ringList()
{
    static const QList<int> r = {0, 1, 5, 10, 30, 60};  // 0: until stopped
    return r;
}

QVariantList toVariantList(const QList<int> &list)
{
    QVariantList out;
    for (int v : list)
        out << v;
    return out;
}

int kindNumber(TimerModel::Kind kind) { return int(kind); }

QString stopwatchFormat(qint64 ms)
{
    return durationText(ms / 1000) + QLatin1Char('.') + QString::number(ms / 100 % 10);
}

}  // namespace

TimerModel::TimerModel(QSettings *settings, Clock clock, QObject *parent)
    : QObject(parent), m_settings(settings), m_clock(clock ? clock : [] { return QDateTime::currentDateTime(); })
{
    m_now = m_clock();
    load();
    connect(&m_timer, &QTimer::timeout, this, &TimerModel::update);
    m_timer.start(250);
}

// ---- Lookup and arming ---------------------------------------------------------------------

TimerModel::Item *TimerModel::find(int id)
{
    for (Item &item : m_items)
        if (item.id == id)
            return &item;
    return nullptr;
}

const TimerModel::Item *TimerModel::find(int id) const
{
    for (const Item &item : m_items)
        if (item.id == id)
            return &item;
    return nullptr;
}

qint64 TimerModel::secondsLeft(const Item &item, const QDateTime &now) const
{
    if (!item.target.isValid())
        return item.pausedLeft;
    return qint64(std::ceil(now.msecsTo(item.target) / 1000.0));
}

void TimerModel::arm(Item &item, const QDateTime &now)
{
    switch (item.kind) {
    case Kind::Alarm:
        item.target = item.on ? nextAlarm(now, item.hour, item.minute, item.days) : QDateTime();
        break;
    case Kind::Countdown:
        item.target = nextAlarm(now, item.hour, item.minute, 0);
        break;
    case Kind::Timer:
        item.target = now.addSecs(item.pausedLeft > 0 ? item.pausedLeft : item.duration);
        item.pausedLeft = 0;
        break;
    }
    item.nextWarn = item.target.isValid() ? nextWarning(secondsLeft(item, now), item.warnMinutes, m_finalWarnings) : -1;
}

int TimerModel::add(Item item)
{
    const QDateTime now = m_clock();
    item.id = m_nextId++;
    item.warnMinutes = clocklogic::intervalChoices().contains(item.warnMinutes) ? item.warnMinutes : 15;
    item.label = item.label.trimmed();
    arm(item, now);
    m_items << item;
    saveAndNotify();
    return item.id;
}

// ---- Words ---------------------------------------------------------------------------------

QString TimerModel::name(const Item &item) const
{
    if (!item.label.isEmpty())
        return item.label;
    const QString at = clocklogic::timeText(QTime(item.hour, item.minute), m_use24, false);
    switch (item.kind) {
    case Kind::Alarm: return QStringLiteral("Alarm at ") + at;
    case Kind::Countdown: return QStringLiteral("Countdown to ") + at;
    case Kind::Timer: return QStringLiteral("Timer");
    }
    return {};
}

QString TimerModel::finishedText(const Item &item) const
{
    const QString label = item.label.isEmpty() ? QString() : QLatin1Char(' ') + item.label + QLatin1Char('.');
    switch (item.kind) {
    case Kind::Alarm:
        return QStringLiteral("Alarm. ") + clocklogic::spokenTime(QTime(item.hour, item.minute), m_use24) + label;
    case Kind::Countdown:
        return clocklogic::spokenTime(QTime(item.hour, item.minute), m_use24) + label;
    case Kind::Timer:
        return QStringLiteral("Time's up.") + label;
    }
    return {};
}

QVariantMap TimerModel::toMap(const Item &item, const QDateTime &now) const
{
    QVariantMap m;
    m[QStringLiteral("id")] = item.id;
    m[QStringLiteral("kind")] = kindNumber(item.kind);
    m[QStringLiteral("label")] = item.label;
    m[QStringLiteral("name")] = name(item);
    m[QStringLiteral("time")] = clocklogic::timeText(QTime(item.hour, item.minute), m_use24, false);
    m[QStringLiteral("days")] = daysText(item.days);
    m[QStringLiteral("duration")] = durationText(item.duration);
    m[QStringLiteral("on")] = item.on;
    m[QStringLiteral("paused")] = item.kind == Kind::Timer && item.on && !item.target.isValid();
    m[QStringLiteral("done")] = item.kind != Kind::Alarm && !item.on;
    m[QStringLiteral("ringing")] = item.ringing;
    m[QStringLiteral("snoozed")] = item.snoozeUntil.isValid();
    m[QStringLiteral("warnMinutes")] = item.warnMinutes;
    QString next;
    if (item.kind == Kind::Alarm) {
        if (!item.target.isValid())
            next = QStringLiteral("Off");
        else if (item.target.date() == now.date())
            next = QStringLiteral("Next: today");
        else if (item.target.date() == now.date().addDays(1))
            next = QStringLiteral("Next: tomorrow");
        else
            next = QStringLiteral("Next: ") + QLocale(QLocale::English).toString(item.target.date(), QStringLiteral("dddd"));
    }
    m[QStringLiteral("next")] = next;
    return m;
}

QString TimerModel::leftText(int id) const
{
    const Item *item = find(id);
    if (!item)
        return {};
    if (!item->on)
        return item->kind == Kind::Alarm ? QString() : QStringLiteral("Done");
    const QString left = durationText(secondsLeft(*item, m_now));
    return item->target.isValid() ? left : left + QStringLiteral(" (paused)");
}

// ---- Lists for the window ------------------------------------------------------------------

QVariantList TimerModel::alarms() const
{
    QVariantList out;
    for (const Item &item : m_items)
        if (item.kind == Kind::Alarm)
            out << toMap(item, m_now);
    return out;
}

QVariantList TimerModel::timers() const
{
    QVariantList out;
    for (const Item &item : m_items)
        if (item.kind == Kind::Timer)
            out << toMap(item, m_now);
    return out;
}

QVariantList TimerModel::countdowns() const
{
    QVariantList out;
    for (const Item &item : m_items)
        if (item.kind == Kind::Countdown)
            out << toMap(item, m_now);
    return out;
}

QVariantList TimerModel::ringing() const
{
    QVariantList out;
    for (const Item &item : m_items)
        if (item.ringing)
            out << toMap(item, m_now);
    return out;
}

QString TimerModel::faceText() const
{
    QStringList parts;
    const Item *nextAlarmItem = nullptr;
    for (const Item &item : m_items) {
        if (item.kind == Kind::Alarm) {
            if (item.target.isValid() && (!nextAlarmItem || item.target < nextAlarmItem->target))
                nextAlarmItem = &item;
            continue;
        }
        if (!item.on)
            continue;
        const QString who = item.label.isEmpty()
            ? (item.kind == Kind::Timer ? QStringLiteral("Timer") : QStringLiteral("Until ") + clocklogic::timeText(QTime(item.hour, item.minute), m_use24, false))
            : item.label;
        parts << who + QLatin1Char(' ') + leftText(item.id);
    }
    const qint64 sw = stopwatchMs(m_now);
    if (m_swRunning || sw > 0)
        parts << QStringLiteral("Stopwatch ") + durationText(sw / 1000) + (m_swRunning ? QString() : QStringLiteral(" (paused)"));
    if (nextAlarmItem)
        parts << QStringLiteral("Alarm ") + clocklogic::timeText(QTime(nextAlarmItem->hour, nextAlarmItem->minute), m_use24, false);
    return parts.join(QStringLiteral("   "));
}

// ---- Settings ------------------------------------------------------------------------------

void TimerModel::setStopwatchWarnMinutes(int minutes)
{
    if (!clocklogic::intervalChoices().contains(minutes) || minutes == m_swWarn)
        return;
    m_swWarn = minutes;
    m_swNextMark = nextElapsedMark(stopwatchMs(m_clock()) / 1000, m_swWarn);
    saveAndNotify();
}

void TimerModel::setFinalWarnings(bool on)
{
    if (on == m_finalWarnings)
        return;
    m_finalWarnings = on;
    const QDateTime now = m_clock();
    for (Item &item : m_items)
        if (item.target.isValid())
            item.nextWarn = nextWarning(secondsLeft(item, now), item.warnMinutes, m_finalWarnings);
    saveAndNotify();
}

void TimerModel::setSnoozeMinutes(int minutes)
{
    minutes = qBound(1, minutes, 60);
    if (minutes == m_snooze)
        return;
    m_snooze = minutes;
    saveAndNotify();
}

void TimerModel::setRingMinutes(int minutes)
{
    if (!ringList().contains(minutes) || minutes == m_ringMinutes)
        return;
    m_ringMinutes = minutes;
    saveAndNotify();
}

void TimerModel::setUse24Hour(bool on)
{
    if (on == m_use24)
        return;
    m_use24 = on;
    emit changed();
    emit tick();
}

QVariantList TimerModel::warnChoices() const { return toVariantList(clocklogic::intervalChoices()); }
QVariantList TimerModel::presetMinutes() const { return toVariantList(presetList()); }
QVariantList TimerModel::ringChoices() const { return toVariantList(ringList()); }

// ---- Adding and changing items -------------------------------------------------------------

int TimerModel::addAlarm(int hour, int minute, int days, const QString &label, int warnMinutes)
{
    if (hour < 0 || hour > 23 || minute < 0 || minute > 59)
        return -1;
    Item item;
    item.kind = Kind::Alarm;
    item.hour = hour;
    item.minute = minute;
    item.days = days & EveryDay;
    item.label = label;
    item.warnMinutes = warnMinutes;
    return add(item);
}

int TimerModel::startTimer(int seconds, const QString &label, int warnMinutes)
{
    if (seconds <= 0 || seconds > 100 * 3600)
        return -1;
    Item item;
    item.kind = Kind::Timer;
    item.duration = seconds;
    item.label = label;
    item.warnMinutes = warnMinutes;
    return add(item);
}

int TimerModel::startCountdown(int hour, int minute, const QString &label, int warnMinutes)
{
    if (hour < 0 || hour > 23 || minute < 0 || minute > 59)
        return -1;
    Item item;
    item.kind = Kind::Countdown;
    item.hour = hour;
    item.minute = minute;
    item.label = label;
    item.warnMinutes = warnMinutes;
    return add(item);
}

void TimerModel::setAlarmOn(int id, bool on)
{
    Item *item = find(id);
    if (!item || item->kind != Kind::Alarm || item->on == on)
        return;
    item->on = on;
    arm(*item, m_clock());
    saveAndNotify();
}

void TimerModel::setWarnMinutes(int id, int minutes)
{
    Item *item = find(id);
    if (!item || !clocklogic::intervalChoices().contains(minutes) || item->warnMinutes == minutes)
        return;
    item->warnMinutes = minutes;
    item->nextWarn = item->target.isValid() ? nextWarning(secondsLeft(*item, m_clock()), minutes, m_finalWarnings) : -1;
    saveAndNotify();
}

void TimerModel::pause(int id)
{
    Item *item = find(id);
    if (!item || item->kind != Kind::Timer || !item->target.isValid())
        return;
    item->pausedLeft = qMax<qint64>(1, secondsLeft(*item, m_clock()));
    item->target = QDateTime();
    item->nextWarn = -1;
    saveAndNotify();
}

void TimerModel::resume(int id)
{
    Item *item = find(id);
    if (!item || item->kind != Kind::Timer || !item->on || item->target.isValid())
        return;
    arm(*item, m_clock());
    saveAndNotify();
}

void TimerModel::restart(int id)
{
    Item *item = find(id);
    if (!item || item->kind == Kind::Alarm)
        return;
    item->on = true;
    item->pausedLeft = 0;
    item->ringing = false;
    item->snoozeUntil = QDateTime();
    arm(*item, m_clock());
    saveAndNotify();
}

void TimerModel::remove(int id)
{
    for (int i = 0; i < m_items.size(); ++i) {
        if (m_items.at(i).id == id) {
            m_items.removeAt(i);
            saveAndNotify();
            return;
        }
    }
}

void TimerModel::stopRinging(int id)
{
    Item *item = find(id);
    if (!item || (!item->ringing && !item->snoozeUntil.isValid()))
        return;
    item->ringing = false;
    item->snoozeUntil = QDateTime();
    saveAndNotify();
}

void TimerModel::snooze(int id)
{
    Item *item = find(id);
    if (!item || !item->ringing)
        return;
    item->ringing = false;
    item->snoozeUntil = m_clock().addSecs(qint64(m_snooze) * 60);
    saveAndNotify();
}

void TimerModel::stopAllRinging()
{
    bool any = false;
    for (Item &item : m_items) {
        any = any || item.ringing;
        item.ringing = false;
    }
    if (any)
        saveAndNotify();
}

// ---- Stopwatch -----------------------------------------------------------------------------

qint64 TimerModel::stopwatchMs(const QDateTime &now) const
{
    return m_swAccumulatedMs + (m_swRunning && m_swStarted.isValid() ? qMax<qint64>(0, m_swStarted.msecsTo(now)) : 0);
}

QString TimerModel::stopwatchText() const { return stopwatchFormat(stopwatchMs(m_now)); }

QStringList TimerModel::laps() const
{
    QStringList out;
    for (int i = m_laps.size() - 1; i >= 0; --i) {
        const qint64 split = m_laps.at(i) - (i > 0 ? m_laps.at(i - 1) : 0);
        out << QStringLiteral("Lap %1    %2    (+%3)").arg(i + 1).arg(stopwatchFormat(m_laps.at(i)), stopwatchFormat(split));
    }
    return out;
}

void TimerModel::stopwatchStartPause()
{
    const QDateTime now = m_clock();
    if (m_swRunning) {
        m_swAccumulatedMs = stopwatchMs(now);
        m_swRunning = false;
        m_swStarted = QDateTime();
    } else {
        m_swStarted = now;
        m_swRunning = true;
        m_swNextMark = nextElapsedMark(m_swAccumulatedMs / 1000, m_swWarn);
    }
    saveAndNotify();
}

void TimerModel::stopwatchLap()
{
    const qint64 ms = stopwatchMs(m_clock());
    if (ms <= 0)
        return;
    m_laps << ms;
    saveAndNotify();
}

void TimerModel::stopwatchReset()
{
    m_swRunning = false;
    m_swStarted = QDateTime();
    m_swAccumulatedMs = 0;
    m_laps.clear();
    m_swNextMark = nextElapsedMark(0, m_swWarn);
    saveAndNotify();
    emit tick();
}

// ---- The heartbeat -------------------------------------------------------------------------

void TimerModel::update()
{
    const QDateTime now = m_clock();
    const bool newSecond = now.toSecsSinceEpoch() != m_now.toSecsSinceEpoch();
    m_now = now;
    bool dirty = false;
    bool rang = false;

    for (Item &item : m_items) {
        if (item.snoozeUntil.isValid() && now >= item.snoozeUntil) {
            item.snoozeUntil = QDateTime();
            item.ringing = true;
            item.ringingSince = now;
            emit finished(finishedText(item));
            rang = dirty = true;
        }
        if (!item.target.isValid())
            continue;
        const qint64 left = secondsLeft(item, now);
        if (left <= 0) {
            item.ringing = true;
            item.ringingSince = now;
            emit finished(finishedText(item));
            rang = dirty = true;
            if (item.kind == Kind::Alarm && item.days != 0) {
                arm(item, now.addSecs(1));  // the next chosen day
            } else {
                item.on = false;
                item.target = QDateTime();
                item.pausedLeft = 0;
                item.nextWarn = -1;
            }
            continue;
        }
        if (item.nextWarn > 0 && left <= item.nextWarn) {
            if (item.nextWarn - left <= kStaleSeconds)
                emit warning(name(item) + QStringLiteral(": ") + durationWords(item.nextWarn)
                             + (item.kind == Kind::Alarm ? QStringLiteral(" to go.") : QStringLiteral(" left.")));
            item.nextWarn = nextWarning(left, item.warnMinutes, m_finalWarnings);
        }
    }

    // Ringing: again every few seconds, until stopped (or for the chosen time).
    bool anyRinging = false;
    for (Item &item : m_items) {
        if (item.ringing && m_ringMinutes > 0 && item.ringingSince.secsTo(now) >= qint64(m_ringMinutes) * 60) {
            item.ringing = false;
            dirty = true;
        }
        anyRinging = anyRinging || item.ringing;
    }
    if (!anyRinging) {
        m_nextRing = QDateTime();
    } else if (rang || !m_nextRing.isValid()) {
        m_nextRing = now.addMSecs(kRingRepeatMs);
    } else if (now >= m_nextRing) {
        emit ringAgain();
        m_nextRing = now.addMSecs(kRingRepeatMs);
    }

    // Stopwatch marks.
    if (m_swRunning && m_swNextMark > 0) {
        const qint64 elapsed = stopwatchMs(now) / 1000;
        if (elapsed >= m_swNextMark) {
            if (elapsed - m_swNextMark <= kStaleSeconds)
                emit warning(QStringLiteral("Stopwatch: ") + durationWords(m_swNextMark) + QLatin1Char('.'));
            m_swNextMark = nextElapsedMark(elapsed, m_swWarn);
        }
    }

    if (dirty)
        saveAndNotify();
    if (newSecond) {
        ++m_tickCount;
        emit tick();
    }
}

// ---- Saving --------------------------------------------------------------------------------

void TimerModel::save()
{
    QJsonArray items;
    for (const Item &item : m_items) {
        QJsonObject o;
        o[QStringLiteral("id")] = item.id;
        o[QStringLiteral("kind")] = kindNumber(item.kind);
        o[QStringLiteral("label")] = item.label;
        o[QStringLiteral("hour")] = item.hour;
        o[QStringLiteral("minute")] = item.minute;
        o[QStringLiteral("days")] = item.days;
        o[QStringLiteral("duration")] = double(item.duration);
        o[QStringLiteral("on")] = item.on;
        o[QStringLiteral("target")] = item.target.isValid() ? double(item.target.toMSecsSinceEpoch()) : 0.0;
        o[QStringLiteral("pausedLeft")] = double(item.pausedLeft);
        o[QStringLiteral("warn")] = item.warnMinutes;
        o[QStringLiteral("snoozeUntil")] = item.snoozeUntil.isValid() ? double(item.snoozeUntil.toMSecsSinceEpoch()) : 0.0;
        items.append(o);
    }
    m_settings->setValue(QStringLiteral("timers/items"), QString::fromUtf8(QJsonDocument(items).toJson(QJsonDocument::Compact)));
    m_settings->setValue(QStringLiteral("timers/nextId"), m_nextId);
    m_settings->setValue(QStringLiteral("timers/finalWarnings"), m_finalWarnings);
    m_settings->setValue(QStringLiteral("timers/snoozeMinutes"), m_snooze);
    m_settings->setValue(QStringLiteral("timers/ringMinutes"), m_ringMinutes);
    m_settings->setValue(QStringLiteral("stopwatch/running"), m_swRunning);
    m_settings->setValue(QStringLiteral("stopwatch/started"), m_swStarted.isValid() ? m_swStarted.toMSecsSinceEpoch() : 0);
    m_settings->setValue(QStringLiteral("stopwatch/accumulated"), m_swAccumulatedMs);
    QVariantList laps;
    for (qint64 lap : m_laps)
        laps << lap;
    m_settings->setValue(QStringLiteral("stopwatch/laps"), laps);
    m_settings->setValue(QStringLiteral("stopwatch/warnMinutes"), m_swWarn);
}

void TimerModel::load()
{
    const QDateTime now = m_now;
    m_finalWarnings = m_settings->value(QStringLiteral("timers/finalWarnings"), true).toBool();
    m_snooze = qBound(1, m_settings->value(QStringLiteral("timers/snoozeMinutes"), 10).toInt(), 60);
    const int ring = m_settings->value(QStringLiteral("timers/ringMinutes"), 0).toInt();
    m_ringMinutes = ringList().contains(ring) ? ring : 0;
    m_nextId = qMax(1, m_settings->value(QStringLiteral("timers/nextId"), 1).toInt());
    const QJsonArray items = QJsonDocument::fromJson(m_settings->value(QStringLiteral("timers/items")).toString().toUtf8()).array();
    for (const QJsonValue &v : items) {
        const QJsonObject o = v.toObject();
        Item item;
        item.id = o.value(QStringLiteral("id")).toInt();
        const int kind = o.value(QStringLiteral("kind")).toInt(-1);
        if (item.id <= 0 || kind < 0 || kind > 2)
            continue;
        item.kind = Kind(kind);
        item.label = o.value(QStringLiteral("label")).toString();
        item.hour = qBound(0, o.value(QStringLiteral("hour")).toInt(), 23);
        item.minute = qBound(0, o.value(QStringLiteral("minute")).toInt(), 59);
        item.days = o.value(QStringLiteral("days")).toInt() & EveryDay;
        item.duration = qint64(o.value(QStringLiteral("duration")).toDouble());
        item.on = o.value(QStringLiteral("on")).toBool(true);
        const qint64 target = qint64(o.value(QStringLiteral("target")).toDouble());
        if (target > 0)
            item.target = QDateTime::fromMSecsSinceEpoch(target);
        item.pausedLeft = qint64(o.value(QStringLiteral("pausedLeft")).toDouble());
        const int warn = o.value(QStringLiteral("warn")).toInt(15);
        item.warnMinutes = clocklogic::intervalChoices().contains(warn) ? warn : 15;
        const qint64 snooze = qint64(o.value(QStringLiteral("snoozeUntil")).toDouble());
        if (snooze > 0)
            item.snoozeUntil = QDateTime::fromMSecsSinceEpoch(snooze);
        // A repeating alarm whose time passed while the clock was closed still rings once (next update),
        // then moves on to its next day.
        if (item.target.isValid())
            item.nextWarn = nextWarning(secondsLeft(item, now), item.warnMinutes, m_finalWarnings);
        m_nextId = qMax(m_nextId, item.id + 1);
        m_items << item;
    }
    m_swRunning = m_settings->value(QStringLiteral("stopwatch/running"), false).toBool();
    const qint64 started = m_settings->value(QStringLiteral("stopwatch/started"), 0).toLongLong();
    m_swStarted = started > 0 ? QDateTime::fromMSecsSinceEpoch(started) : QDateTime();
    if (m_swRunning && !m_swStarted.isValid())
        m_swRunning = false;
    m_swAccumulatedMs = qMax<qint64>(0, m_settings->value(QStringLiteral("stopwatch/accumulated"), 0).toLongLong());
    for (const QVariant &lap : m_settings->value(QStringLiteral("stopwatch/laps")).toList())
        m_laps << lap.toLongLong();
    const int swWarn = m_settings->value(QStringLiteral("stopwatch/warnMinutes"), 15).toInt();
    m_swWarn = clocklogic::intervalChoices().contains(swWarn) ? swWarn : 15;
    m_swNextMark = nextElapsedMark(stopwatchMs(now) / 1000, m_swWarn);
}

void TimerModel::saveAndNotify()
{
    save();
    emit changed();
    emit tick();
}
