// Plays short sounds: generated tones (chimes, alarm beeps) and speech.
#pragma once

#include <QObject>
#include <QVector>

#include "speech.h"

class QAudioSink;
class QBuffer;

namespace lcc {

struct Tone {
    double frequency;  // Hz; 0 is a pause
    int milliseconds;
};

// Builds a tone sequence as sound (soft start and end on each tone, so no clicks).
Pcm tones(const QVector<Tone> &sequence, int sampleRate = 22050, double volume = 0.35);
// Joins sounds that share a sample rate (the first one's rate is kept; others are skipped).
Pcm join(const QVector<Pcm> &parts);

class SoundPlayer : public QObject {
    Q_OBJECT
public:
    explicit SoundPlayer(QObject *parent = nullptr);
    ~SoundPlayer() override;
    // Plays now, replacing whatever was playing. Silently does nothing without a sound device.
    void play(const Pcm &pcm, double volume = 1.0);
    void stop();
    bool isPlaying() const;

signals:
    void finished();

private:
    QAudioSink *m_sink = nullptr;
    QBuffer *m_buffer = nullptr;
};

}  // namespace lcc
