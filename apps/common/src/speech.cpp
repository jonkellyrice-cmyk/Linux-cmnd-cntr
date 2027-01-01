#include "speech.h"

#include <QMutex>
#include <QMutexLocker>
#include <espeak-ng/speak_lib.h>

namespace lcc {
namespace {

QMutex g_lock;           // espeak-ng is not re-entrant
int g_sampleRate = -2;   // -2: not started yet, -1: failed, >0: ready

int collect(short *wav, int count, espeak_EVENT *events)
{
    if (wav && count > 0 && events && events->user_data)
        static_cast<QByteArray *>(events->user_data)->append(reinterpret_cast<const char *>(wav),
                                                             count * int(sizeof(short)));
    return 0;  // keep going
}

int startLocked()
{
    if (g_sampleRate == -2) {
        g_sampleRate = espeak_Initialize(AUDIO_OUTPUT_SYNCHRONOUS, 0, nullptr, 0);
        if (g_sampleRate > 0) {
            espeak_SetSynthCallback(collect);
            if (espeak_SetVoiceByName("en") != EE_OK)
                g_sampleRate = -1;
        }
    }
    return g_sampleRate;
}

}  // namespace

bool Speech::available()
{
    QMutexLocker lock(&g_lock);
    return startLocked() > 0;
}

Pcm Speech::synthesize(const QString &text, int wordsPerMinute)
{
    QMutexLocker lock(&g_lock);
    Pcm out;
    if (startLocked() <= 0 || text.trimmed().isEmpty())
        return out;
    espeak_SetParameter(espeakRATE, qBound(80, wordsPerMinute, 450), 0);
    const QByteArray utf8 = text.toUtf8();
    if (espeak_Synth(utf8.constData(), size_t(utf8.size()) + 1, 0, POS_CHARACTER, 0, espeakCHARS_UTF8, nullptr,
                     &out.samples) != EE_OK) {
        out.samples.clear();
        return out;
    }
    out.sampleRate = g_sampleRate;
    return out;
}

}  // namespace lcc
