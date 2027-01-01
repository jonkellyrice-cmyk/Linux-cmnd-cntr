// Joins the timers to the clock: their warnings are spoken, finished ones ring, and they show times in
// the clock's 12- or 24-hour style. Used by the app and by its tests.
#pragma once

#include "clockcontroller.h"
#include "timermodel.h"

inline void connectTimersToClock(ClockController &clock, TimerModel &timers)
{
    timers.setUse24Hour(clock.use24Hour());
    QObject::connect(&clock, &ClockController::use24HourChanged, &timers, [&clock, &timers] { timers.setUse24Hour(clock.use24Hour()); });
    QObject::connect(&timers, &TimerModel::warning, &clock, &ClockController::announce);
    QObject::connect(&timers, &TimerModel::finished, &clock, &ClockController::ring);
    QObject::connect(&timers, &TimerModel::ringAgain, &clock, &ClockController::ringAgain);
}
