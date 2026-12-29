// SPDX-License-Identifier: AGPL-3.0-or-later
// What was sent along with a question, checked. A Problem is thrown when it isn't what it should be.
#pragma once

#include <QJsonDocument>
#include <QJsonObject>

#include "problem.h"

class Given {
public:
    explicit Given(const QByteArray &body)
    {
        if (body.isEmpty())
            return;
        const QJsonDocument read = QJsonDocument::fromJson(body);
        if (!read.isObject())
            wrong(QStringLiteral("body"));
        m_all = read.object();
    }

    const QJsonObject &all() const { return m_all; }
    bool has(QStringView name) const { return !m_all[name].isUndefined() && !m_all[name].isNull(); }

    /// Text that has to be there.
    QString text(QStringView name, qsizetype least = 0, qsizetype most = 1'000'000) const
    {
        const QJsonValue value = m_all[name];
        if (!value.isString() || value.toString().size() < least || value.toString().size() > most)
            wrong(name.toString());
        return value.toString();
    }
    /// One of these words, or the first when nothing was sent.
    QString word(QStringView name, const QStringList &of) const
    {
        if (!has(name))
            return of.first();
        if (const QString value = m_all[name].toString(); of.contains(value))
            return value;
        wrong(name.toString());
    }
    bool on(QStringView name, bool otherwise = false) const
    {
        if (!has(name))
            return otherwise;
        if (!m_all[name].isBool())
            wrong(name.toString());
        return m_all[name].toBool();
    }
    [[noreturn]] static void wrong(const QString &name) { throw Problem{422, QStringLiteral("%1 isn't right.").arg(name)}; }

private:
    QJsonObject m_all;
};
