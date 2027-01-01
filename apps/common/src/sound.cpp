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

Pcm bells(const QVector<Bell> &strikes, int sampleRate, double volume)
{
    // Partials of a church bell relative to its strike note: hum, prime, tierce, quint, nominal...
    static const double ratio[] = {0.5, 1.0, 1.2, 1.5, 2.0, 2.5, 3.0, 4.2};
    static const double level[] = {0.45, 1.0, 0.55, 0.35, 0.6, 0.25, 0.18, 0.1};
    Pcm out;
    out.sampleRate = sampleRate;
    if (strikes.isEmpty() || sampleRate <= 0)
        return out;
    int endMs = 0;
    for (const Bell &b : strikes)
        endMs = qMax(endMs, b.startMs + b.ringMs);
    QVector<double> mix(qint64(endMs) * sampleRate / 1000 + 1, 0.0);
    const int attack = sampleRate / 200;  // 5 ms strike
    for (const Bell &b : strikes) {
        const int start = qMax(0, b.startMs) * sampleRate / 1000;
        const int length = qMax(0, b.ringMs) * sampleRate / 1000;
        for (int p = 0; p < 8; ++p) {
            const double f = b.frequency * ratio[p];
            if (f <= 0 || f >= sampleRate / 2.0)
                continue;
            const double seconds = b.ringMs / 1000.0 / (0.7 + 0.6 * ratio[p]);  // higher partials fade faster
            for (int i = 0; i < length && start + i < mix.size(); ++i) {
                const double t = double(i) / sampleRate;
                double envelope = qExp(-t * 4.6 / seconds);  // about 1% after `seconds`
                if (i < attack)
                    envelope *= double(i) / attack;
                mix[start + i] += level[p] * envelope * qSin(2.0 * M_PI * f * t);
            }
        }
    }
    double peak = 0.0;
    for (double v : mix)
        peak = qMax(peak, qAbs(v));
    const double scale = peak > 0 ? qBound(0.0, volume, 1.0) * 32767.0 / peak : 0.0;
    out.samples.reserve(mix.size() * 2);
    for (double v : mix) {
        const qint16 sample = qint16(qBound(-32767.0, v * scale, 32767.0));
        out.samples.append(reinterpret_cast<const char *>(&sample), sizeof sample);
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
