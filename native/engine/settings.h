// SPDX-License-Identifier: AGPL-3.0-or-later
// What the user has chosen, kept in a small JSON file in the data folder. This only stores choices: what they come to
// with this model is worked out in plan.cpp.
#pragma once

#include <QJsonObject>
#include <QString>

class Settings {
public:
    /// The defaults.
    Settings();
    /// The saved ones. One that is missing or damaged falls back to its default and leaves the others alone.
    static Settings load();
    /// Saves some changes on top of what is there. Throws a Problem if one isn't valid, and then saves nothing.
    static Settings change(const QJsonObject &patch);

    const QJsonObject &all() const { return m_all; }
    QJsonValue operator[](QStringView name) const { return m_all[name]; }
    QString text(QStringView name) const { return m_all[name].toString(); }
    bool on(QStringView name) const { return m_all[name].toBool(); }
    int number(QStringView name) const { return m_all[name].toInt(); }
    bool outside() const { return text(u"engine_source") == u"external"; }
    /// A copy with some choices made differently, checked the same way.
    Settings with(const QJsonObject &patch) const;

private:
    /// What is wrong with a value, or nothing, after which it is kept.
    QString take(const QString &name, QJsonValue value);
    QJsonObject m_all;
};

/// Whether an address is on this device.
bool isLocal(const QString &url);
