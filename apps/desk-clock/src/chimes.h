// The hourly bell: the Westminster melody (the tune Big Ben's tower plays) and one strike per hour.
// Pure: returns which bell rings when; lcc::bells turns that into sound.
#pragma once

#include <QVector>

#include "sound.h"

namespace chimes {

// Strikes for an hour of the day: 1..12 (midnight and noon are 12).
int strikeCount(int hour);
// The full hour chime: the four-phrase Westminster melody (when `melody` is true), a pause, then the
// hour strikes on a low bell.
QVector<lcc::Bell> hourChime(int hour, bool melody);
// The alarm's "ding ding ding".
QVector<lcc::Bell> alarmBells();

}  // namespace chimes
