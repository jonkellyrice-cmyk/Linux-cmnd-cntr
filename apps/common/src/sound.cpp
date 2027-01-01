#include "sound.h"

#include <QAudioFormat>
#include <QAudioSink>
#include <QBuffer>
#include <QMediaDevices>
#include <QtMath>

namespace lcc {

Pcm tones(const QVector<Tone> &sequence, int sampleRate, double volume)
{
    Pcm out;
    out.sampleRate = sampleRate;
    const double amplitude = qBound(0.0, volume, 1.0) * 32767.0;
    for (const Tone &tone : sequence) {
        const int count = qMax(0, tone.milliseconds) * sampleRate / 1000;
        const int fade = qMin(count / 4, sampleRate / 100);  // up to 10 ms in and out
        for (int i = 0; i < count; ++i) {
            double value = 0.0;
            if (tone.frequency > 0) {
                double envelope = 1.0;
                if (fade > 0 && i < fade)
                    envelope = double(i) / fade;
                else if (fade > 0 && i >= count - fade)
                    envelope = double(count - 1 - i) / fade;
                value = amplitude * envelope * qSin(2.0 * M_PI * tone.frequency * i / sampleRate);
            }
            const qint16 sample = qint16(qBound(-32767.0, value, 32767.0));
            out.samples.append(reinterpret_cast<const char *>(&sample), sizeof sample);
        }
    }
    return out;
}

Pcm join(const QVector<Pcm> &parts)
{
    Pcm out;
    for (const Pcm &part : parts) {
        if (part.isEmpty())
            continue;
        if (out.sampleRate == 0)
            out.sampleRate = part.sampleRate;
        if (part.sampleRate == out.sampleRate)
            out.samples.append(part.samples);
    }
    return out;
}

SoundPlayer::SoundPlayer(QObject *parent) : QObject(parent) {}

SoundPlayer::~SoundPlayer() { stop(); }

bool SoundPlayer::isPlaying() const { return m_sink && m_sink->state() == QAudio::ActiveState; }

void SoundPlayer::stop()
{
    if (m_sink) {
        m_sink->disconnect(this);
        m_sink->stop();
        m_sink->deleteLater();
        m_sink = nullptr;
    }
    if (m_buffer) {
        m_buffer->deleteLater();
        m_buffer = nullptr;
    }
}

void SoundPlayer::play(const Pcm &pcm, double volume)
{
    stop();
    if (pcm.isEmpty() || QMediaDevices::defaultAudioOutput().isNull())
        return;
    QAudioFormat format;
    format.setSampleRate(pcm.sampleRate);
    format.setChannelCount(1);
    format.setSampleFormat(QAudioFormat::Int16);
    m_buffer = new QBuffer(this);
    m_buffer->setData(pcm.samples);
    m_buffer->open(QIODevice::ReadOnly);
    m_sink = new QAudioSink(QMediaDevices::defaultAudioOutput(), format, this);
    m_sink->setVolume(qBound(0.0, volume, 1.0));
    connect(m_sink, &QAudioSink::stateChanged, this, [this](QAudio::State state) {
        if (state == QAudio::IdleState || state == QAudio::StoppedState) {
            stop();
            emit finished();
        }
    });
    m_sink->start(m_buffer);
}

}  // namespace lcc
