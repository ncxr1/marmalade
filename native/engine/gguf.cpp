// SPDX-License-Identifier: AGPL-3.0-or-later
#include "gguf.h"

#include <QDateTime>
#include <QFile>
#include <QFileInfo>
#include <QHash>
#include <QMutex>
#include <QVariant>
#include <QtEndian>

using namespace Qt::StringLiterals;

namespace {

struct Unreadable {};

constexpr quint64 KEPT_ARRAY = 1024; // longer arrays are vocabularies, which nothing here needs
constexpr quint64 LONGEST_TEXT = 1 << 24;

class Reader {
public:
    explicit Reader(QFile &file) : m_file(file) {}

    template<typename T> T number()
    {
        char raw[sizeof(T)];
        if (m_file.read(raw, sizeof(T)) != sizeof(T))
            throw Unreadable{};
        return qFromLittleEndian<T>(raw);
    }
    QByteArray text()
    {
        const auto size = number<quint64>();
        if (size > LONGEST_TEXT)
            throw Unreadable{};
        const QByteArray found = m_file.read(qint64(size));
        if (quint64(found.size()) != size)
            throw Unreadable{};
        return found;
    }
    void skip(quint64 size)
    {
        if (size > quint64(m_file.size()) || !m_file.seek(m_file.pos() + qint64(size)))
            throw Unreadable{};
    }
    /// Text, a number, or for an array its largest number.
    QVariant value(quint32 kind)
    {
        switch (kind) {
        case 0: return double(number<quint8>());
        case 1: return double(number<qint8>());
        case 2: return double(number<quint16>());
        case 3: return double(number<qint16>());
        case 4: return double(number<quint32>());
        case 5: return double(number<qint32>());
        case 6: return double(number<float>());
        case 7: return bool(number<quint8>());
        case 8: return QString::fromUtf8(text());
        case 9: return array();
        case 10: return double(number<quint64>());
        case 11: return double(number<qint64>());
        case 12: return number<double>();
        default: throw Unreadable{};
        }
    }

private:
    QVariant array()
    {
        static const QHash<quint32, int> widths{{0, 1}, {1, 1}, {2, 2}, {3, 2}, {4, 4}, {5, 4}, {6, 4}, {7, 1}, {10, 8}, {11, 8}, {12, 8}};
        const auto inner = number<quint32>();
        const auto count = number<quint64>();
        if (inner == 8) {
            for (quint64 at = 0; at < count; ++at)
                skip(number<quint64>());
            return {};
        }
        if (widths.contains(inner) && count > KEPT_ARRAY) {
            skip(quint64(widths[inner]) * qMin(count, quint64(1) << 40));
            return {};
        }
        QVariant most;
        for (quint64 at = 0; at < count; ++at)
            if (const QVariant one = value(inner); !most.isValid() || one.toDouble() > most.toDouble())
                most = one;
        return most;
    }

    QFile &m_file;
};

ModelFacts read(const QString &path)
{
    QFile file(path);
    if (!file.open(QIODevice::ReadOnly) || file.read(4) != "GGUF")
        throw Unreadable{};
    Reader reader(file);
    if (reader.number<quint32>() < 2)
        throw Unreadable{};
    reader.number<quint64>(); // how many tensors
    QHash<QString, QVariant> all;
    for (auto left = reader.number<quint64>(); left > 0; --left) {
        const QString name = QString::fromUtf8(reader.text());
        all[name] = reader.value(reader.number<quint32>());
    }

    const QString kind = all.value(u"general.architecture"_s).toString();
    const auto field = [&](const QString &name) -> std::optional<qint64> {
        const QVariant value = all.value(kind + u'.' + name);
        if (value.typeId() != QMetaType::Double || value.toDouble() <= 0)
            return std::nullopt;
        return qint64(value.toDouble());
    };
    ModelFacts facts{.context = field(u"context_length"_s), .layers = field(u"block_count"_s)};
    const auto width = field(u"embedding_length"_s), heads = field(u"attention.head_count"_s);
    auto kept = field(u"attention.head_count_kv"_s), head = field(u"attention.key_length"_s);
    if (!kept)
        kept = heads;
    if (!head && width && heads)
        head = *width / *heads;
    if (facts.layers && kept && head)
        facts.bytesPerToken = 2 * 2 * *facts.layers * *kept * *head; // keys and values, two bytes each
    // Whether its chat template has a place for tools, and one for thinking first.
    const QString form = all.value(u"tokenizer.chat_template"_s).toString();
    facts.tools = form.contains(u"tools");
    facts.thinking = form.contains(u"enable_thinking") || form.contains(u"reasoning_effort") || form.contains(u"thinking");
    return facts;
}

} // namespace

std::optional<ModelFacts> modelFacts(const QString &path)
{
    static QMutex guard;
    static QHash<QString, std::optional<ModelFacts>> known;
    const QFileInfo about(path);
    if (!about.exists())
        return std::nullopt;
    const QString key = u"%1 %2 %3"_s.arg(path).arg(about.size()).arg(about.lastModified().toMSecsSinceEpoch());
    const QMutexLocker lock(&guard);
    if (!known.contains(key))
        try {
            known[key] = read(path);
        } catch (const Unreadable &) {
            known[key] = std::nullopt;
        }
    return known[key];
}
