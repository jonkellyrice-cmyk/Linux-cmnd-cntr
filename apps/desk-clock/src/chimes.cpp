#include "chimes.h"

namespace chimes {

namespace {
// The four quarter bells, in the key of E: G#4, F#4, E4, B3 (index 0 unused). The hour bell is E3.
const double kQuarter[] = {0.0, 415.30, 369.99, 329.63, 246.94};
const double kHourBell = 164.81;
// The hour's four phrases ("changes" 2, 3, 4 and 5 of the Westminster Quarters).
const int kChanges[4][4] = {{3, 1, 2, 4}, {3, 2, 1, 3}, {1, 3, 2, 4}, {4, 2, 1, 3}};
const int kNoteMs = 650;         // between notes of a phrase
const int kPhraseEndMs = 1300;   // the last note of a phrase is held
const int kBeforeStrikesMs = 1800;
const int kStrikeMs = 2400;      // between hour strikes
}  // namespace

int strikeCount(int hour)
{
    const int h = ((hour % 12) + 12) % 12;
    return h == 0 ? 12 : h;
}

QVector<lcc::Bell> hourChime(int hour, bool melody)
{
    QVector<lcc::Bell> out;
    int t = 0;
    if (melody) {
        for (const auto &phrase : kChanges) {
            for (int i = 0; i < 4; ++i) {
                out << lcc::Bell{t, kQuarter[phrase[i]], 2600};
                t += i == 3 ? kPhraseEndMs : kNoteMs;
            }
        }
        t += kBeforeStrikesMs;
    }
    for (int s = 0; s < strikeCount(hour); ++s) {
        out << lcc::Bell{t, kHourBell, 5000};
        t += kStrikeMs;
    }
    return out;
}

QVector<lcc::Bell> alarmBells()
{
    return {{0, 1318.5, 900}, {280, 1318.5, 900}, {560, 1318.5, 1500}};
}

}  // namespace chimes
