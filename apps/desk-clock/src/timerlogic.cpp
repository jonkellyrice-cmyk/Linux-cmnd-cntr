#include "timerlogic.h"

#include <QStringList>

namespace timerlogic {

QDateTime nextAlarm(const QDateTime &now, int hour, int minute, int days)
{
    if (!now.isValid() || hour < 0 || hour > 23 || minute < 0 || minute > 59)
        return {};
    for (int ahead = 0; ahead <= 7; ++ahead) {
        QDateTime candidate = now;  // same time zone as now
        candidate.setDate(now.date().addDays(ahead));
        candidate.setTime(QTime(hour, minute));
        if (candidate <= now)
            continue;
        const int bit = 1 << (candidate.date().dayOfWeek() - 1);
        if (days == 0 || (days & bit))
            return candidate;
    }
    return {};
}

QString daysText(int days)
{
    days &= EveryDay;
    if (days == 0)
        return QStringLiteral("Once");
    if (days == EveryDay)
        return QStringLiteral("Every day");
    if (days == Weekdays)
        return QStringLiteral("Weekdays");
    if (days == Weekends)
        return QStringLiteral("Weekends");
    static const char *names[] = {"Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"};
    QStringList out;
    for (int i = 0; i < 7; ++i)
        if (days & (1 << i))
            out << QLatin1String(names[i]);
    return out.join(QStringLiteral(", "));
}

qint64 nextWarning(qint64 secondsLeft, int everyMinutes, bool finalWarnings)
{
    if (everyMinutes <= 0 || secondsLeft <= 1)
        return -1;
    const qint64 step = qint64(everyMinutes) * 60;
    qint64 best = ((secondsLeft - 1) / step) * step;  // largest interval mark below secondsLeft
    if (finalWarnings) {
        for (qint64 mark : {qint64(300), qint64(60)})
            if (mark < secondsLeft && mark > best)
                best = mark;
    }
    return best > 0 ? best : -1;
}

qint64 nextElapsedMark(qint64 elapsedSeconds, int everyMinutes)
{
    if (everyMinutes <= 0)
        return -1;
    const qint64 step = qint64(everyMinutes) * 60;
    return (qMax<qint64>(0, elapsedSeconds) / step + 1) * step;
}

QString durationText(qint64 seconds)
{
    seconds = qMax<qint64>(0, seconds);
    const qint64 h = seconds / 3600, m = seconds / 60 % 60, s = seconds % 60;
    const QString ms = QStringLiteral("%1:%2").arg(h > 0 ? QStringLiteral("%1").arg(m, 2, 10, QLatin1Char('0')) : QString::number(m))
                           .arg(s, 2, 10, QLatin1Char('0'));
    return h > 0 ? QString::number(h) + QLatin1Char(':') + ms : ms;
}

QString durationWords(qint64 seconds)
{
    seconds = qMax<qint64>(0, seconds);
    auto unit = [](qint64 n, const char *one) {
        return QString::number(n) + QLatin1Char(' ') + QLatin1String(one) + (n == 1 ? QString() : QStringLiteral("s"));
    };
    if (seconds < 60)
        return unit(seconds, "second");
    const qint64 minutes = (seconds + 30) / 60;
    const qint64 h = minutes / 60, m = minutes % 60;
    if (h == 0)
        return unit(m, "minute");
    return m == 0 ? unit(h, "hour") : unit(h, "hour") + QLatin1Char(' ') + unit(m, "minute");
}

}  // namespace timerlogic
