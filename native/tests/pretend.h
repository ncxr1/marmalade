// SPDX-License-Identifier: AGPL-3.0-or-later
// A pretend engine.
#pragma once

#include <QFile>
#include <QJsonArray>
#include <QJsonDocument>
#include <QMutex>
#include <QStringList>
#include <QThread>
#include <atomic>

#include "engine.h"

using namespace Qt::StringLiterals;

/// JSON written with ' for ", which is easier to read here.
inline QByteArray json(const char *text) { return QByteArray(text).replace('\'', '"'); }

class PretendEngine {
public:
    QByteArray stream; // of an answer: lines with an event and its data
    std::atomic<bool> hold = false; // leaves the answer unfinished

    void read(const QString &path)
    {
        QFile file(path);
        const QJsonObject all = file.open(QIODevice::ReadOnly) ? QJsonDocument::fromJson(file.readAll()).object() : QJsonObject();
        for (auto one = all.begin(); one != all.end(); ++one)
            say(one.key(), one->isArray() ? QJsonDocument(one->toArray()).toJson() : QJsonDocument(one->toObject()).toJson());
    }
    /// Has it answer "GET /path" with this.
    void say(const QString &what, const QByteArray &answer)
    {
        const QMutexLocker lock(&m_guard);
        m_answers[what] = answer;
    }
    QByteArray says(const QString &what) const
    {
        const QMutexLocker lock(&m_guard);
        return m_answers.value(what);
    }
    /// Whether it was asked this, body and all.
    bool saw(const QString &what) const
    {
        const QMutexLocker lock(&m_guard);
        return m_asked.contains(what);
    }

    PretendEngine()
    {
        Engine::pretend = {[this](const Ask &ask) { return answer(ask); }, [this](const Stop &stop, const auto &tell) { write(stop, tell); }};
    }
    ~PretendEngine() { Engine::pretend = {}; }

private:
    Reply answer(const Ask &ask)
    {
        const QMutexLocker lock(&m_guard);
        const QString what = ask.method + u' ' + ask.path;
        m_asked << what + (ask.query.isEmpty() ? QString() : u'?' + ask.query.toString()) + (ask.body.isEmpty() ? QString() : u' ' + QString::fromUtf8(ask.body));
        if (!Engine::chatToAnswer(ask.method, ask.path).isEmpty())
            return {};
        return m_answers.contains(what) ? Reply{200, m_answers[what]} : Reply{404, json("{'detail':'That is not here.'}")};
    }
    void write(const Stop &stop, const std::function<void(const QString &, const QJsonObject &)> &tell)
    {
        for (qsizetype at = 0, end; (end = stream.indexOf("\n\n", at)) >= 0; at = end + 2) {
            const QList<QByteArray> lines = stream.mid(at, end - at).split('\n');
            tell(QString::fromUtf8(lines[0].sliced(7)), QJsonDocument::fromJson(lines[1].sliced(6)).object());
        }
        while (hold && !stop.asked())
            QThread::msleep(5);
    }

    mutable QMutex m_guard;
    QHash<QString, QByteArray> m_answers;
    QStringList m_asked;
};
