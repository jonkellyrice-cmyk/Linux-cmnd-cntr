// Pure clock rules: what the clock shows, what it says, and when it next speaks. No side effects.
#pragma once

#include <QDateTime>
#include <QString>
#include <QTime>

namespace clocklogic {

// "3:07 PM", "3:07:09 PM", "15:07", "15:07:09".
QString timeText(const QTime &time, bool use24Hour, bool showSeconds);
// "Thursday, 1 January".
QString dateText(const QDate &date);
// Number words for 0..59: "zero", "seven", "forty-two".
QString numberWords(int n);
// What the voice says: "It's three o'clock PM.", "It's three oh seven PM.", "It's fifteen hundred.",
// "It's fifteen oh seven." Words, not digits, so every voice reads it the same way.
QString spokenTime(const QTime &time, bool use24Hour);
// The next time to announce, strictly after `now`, on the clock's own marks: every 15 minutes means
// :00, :15, :30 and :45. everyMinutes must divide into an hour or a day (5, 10, 15, 20, 30, 60, 120...);
// 0 or less means never (an invalid QDateTime).
QDateTime nextAnnouncement(const QDateTime &now, int everyMinutes);
// The intervals offered in the settings, in minutes; 0 is "off".
const QList<int> &announceChoices();

}  // namespace clocklogic
