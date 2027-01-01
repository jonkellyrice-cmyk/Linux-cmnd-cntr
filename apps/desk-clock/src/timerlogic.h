// Pure timer rules: when alarms go off, when a warning is due, and how durations are shown and said.
#pragma once

#include <QDateTime>
#include <QString>

namespace timerlogic {

// Alarm repeat days as bits: Monday is bit 0 ... Sunday is bit 6. 0 means "once".
enum Days { Monday = 1, Weekdays = 0x1f, Weekends = 0x60, EveryDay = 0x7f };

// The next time an alarm set for hour:minute goes off, strictly after `now`. With days == 0 it is the
// next hour:minute (today if still ahead, else tomorrow); otherwise the next one on a chosen day.
QDateTime nextAlarm(const QDateTime &now, int hour, int minute, int days);
// "Once", "Every day", "Weekdays", "Weekends" or "Mon, Wed, Fri".
QString daysText(int days);

// The next warning mark, in seconds left, strictly below `secondsLeft`: every `everyMinutes` minutes
// (15 minutes: at 45, 30 and 15 minutes left), plus 5 minutes and 1 minute left when `finalWarnings`.
// -1 when none is left. everyMinutes <= 0 means warnings are off: always -1.
qint64 nextWarning(qint64 secondsLeft, int everyMinutes, bool finalWarnings);
// For the stopwatch: the next elapsed-time mark strictly above `elapsedSeconds` (every 30 minutes:
// 30, 60, 90...). -1 when everyMinutes <= 0.
qint64 nextElapsedMark(qint64 elapsedSeconds, int everyMinutes);

// "12:04", "1:05:09" (hours only when needed). Negative counts as 0.
QString durationText(qint64 seconds);
// "45 seconds", "1 minute", "1 hour 5 minutes", "2 hours". Whole minutes from one minute up.
QString durationWords(qint64 seconds);

}  // namespace timerlogic
