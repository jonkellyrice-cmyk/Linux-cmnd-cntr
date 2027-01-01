#include "clocklogic.h"

#include <QLocale>
#include <QStringList>

namespace clocklogic {

QString timeText(const QTime &time, bool use24Hour, bool showSeconds)
{
    if (use24Hour)
        return time.toString(showSeconds ? QStringLiteral("HH:mm:ss") : QStringLiteral("HH:mm"));
    const int hour = time.hour() % 12 == 0 ? 12 : time.hour() % 12;
    QString text = QString::number(hour) + QLatin1Char(':') + QStringLiteral("%1").arg(time.minute(), 2, 10, QLatin1Char('0'));
    if (showSeconds)
        text += QLatin1Char(':') + QStringLiteral("%1").arg(time.second(), 2, 10, QLatin1Char('0'));
    return text + (time.hour() < 12 ? QStringLiteral(" AM") : QStringLiteral(" PM"));
}

QString dateText(const QDate &date)
{
    return QLocale(QLocale::English).toString(date, QStringLiteral("dddd, d MMMM"));
}

QString numberWords(int n)
{
    static const QStringList ones = {
        "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
        "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"};
    static const QStringList tens = {"", "", "twenty", "thirty", "forty", "fifty"};
    if (n < 0 || n > 59)
        return QString::number(n);
    if (n < 20)
        return ones.at(n);
    return n % 10 == 0 ? tens.at(n / 10) : tens.at(n / 10) + QLatin1Char('-') + ones.at(n % 10);
}

QString spokenTime(const QTime &time, bool use24Hour)
{
    const int minute = time.minute();
    QString hourWords;
    QString minuteWords;
    if (use24Hour) {
        hourWords = time.hour() < 10 ? QStringLiteral("oh ") + numberWords(time.hour()) : numberWords(time.hour());
        if (time.hour() == 0)
            hourWords = QStringLiteral("zero");
        minuteWords = minute == 0 ? QStringLiteral("hundred")
                      : minute < 10 ? QStringLiteral("oh ") + numberWords(minute)
                                    : numberWords(minute);
        return QStringLiteral("It's %1 %2.").arg(hourWords, minuteWords);
    }
    const int hour = time.hour() % 12 == 0 ? 12 : time.hour() % 12;
    hourWords = numberWords(hour);
    minuteWords = minute == 0 ? QStringLiteral("o'clock")
                  : minute < 10 ? QStringLiteral("oh ") + numberWords(minute)
                                : numberWords(minute);
    return QStringLiteral("It's %1 %2 %3.").arg(hourWords, minuteWords,
                                                time.hour() < 12 ? QStringLiteral("AM") : QStringLiteral("PM"));
}

QDateTime nextAnnouncement(const QDateTime &now, int everyMinutes)
{
    if (everyMinutes <= 0 || !now.isValid())
        return {};
    const QTime t = now.time();
    const int minutesToday = t.hour() * 60 + t.minute();
    const int nextMark = (minutesToday / everyMinutes + 1) * everyMinutes;  // strictly after now
    QDateTime next = now;  // same time zone as now
    if (nextMark >= 24 * 60) {
        next.setDate(now.date().addDays(1));
        next.setTime(QTime(0, 0));
    } else {
        next.setTime(QTime(nextMark / 60, nextMark % 60));
    }
    return next;
}

const QList<int> &announceChoices()
{
    static const QList<int> choices = {0, 5, 10, 15, 20, 30, 60, 120};
    return choices;
}

}  // namespace clocklogic
