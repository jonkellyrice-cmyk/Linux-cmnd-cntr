// Text to speech with espeak-ng, packed inside the app: works offline, needs no system service.
#pragma once

#include <QByteArray>
#include <QString>

namespace lcc {

struct Pcm {
    QByteArray samples;  // signed 16-bit, mono
    int sampleRate = 0;
    bool isEmpty() const { return samples.isEmpty() || sampleRate <= 0; }
};

class Speech {
public:
    // Starts espeak-ng once; false if its voice data cannot be found.
    static bool available();
    // Turns text into sound. Empty if speech is unavailable. wordsPerMinute: 80..450.
    static Pcm synthesize(const QString &text, int wordsPerMinute = 165);
};

}  // namespace lcc
