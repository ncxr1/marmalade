// SPDX-License-Identifier: AGPL-3.0-or-later
// Between the screens and the engine (native/engine), which answers on threads of its own.
#pragma once

#include <QColor>
#include <QHash>
#include <QJSValue>
#include <QObject>
#include <QThreadPool>
#include <QVariant>
#include <qqmlregistration.h>

#include "engine.h"

class Client : public QObject {
    Q_OBJECT
    QML_ELEMENT
    QML_SINGLETON
    Q_PROPERTY(bool canAlert READ canAlert CONSTANT)
    Q_PROPERTY(bool alerts READ alerts WRITE setAlerts NOTIFY alertsChanged)

public:
    explicit Client(QObject *parent = nullptr);
    ~Client() override;
    /// Stops everything it is doing. What takes too long is left.
    void close();
    /// Whether this device can tell the user about a budget with the app closed, and whether it does.
    bool canAlert() const;
    bool alerts() const;
    void setAlerts(bool on);

    /// Calls `done(problem, answer)`, with an empty problem when it went well.
    Q_INVOKABLE void call(const QString &method, const QString &path, const QVariant &body, const QJSValue &done);
    /// Sends a file from this computer to a space.
    Q_INVOKABLE void upload(const QString &path, const QUrl &file, const QJSValue &done);
    /// Has an answer written. Without a body, the last one is written again.
    Q_INVOKABLE void ask(const QString &chat, const QVariant &body);
    Q_INVOKABLE void stop(const QString &chat);
    /// Colors the strips above and below the app on a phone.
    Q_INVOKABLE void paintBars(const QColor &color, bool dark) const;
    /// Goes back to the phone's home screen and stays ready.
    Q_INVOKABLE void putAway() const;

signals:
    void alertsChanged();
    void event(const QString &chat, const QString &name, const QVariantMap &data);
    void ended(const QString &chat, const QString &problem, bool stopped);

private:
    void give(const QJSValue &done, const QString &problem, const QByteArray &body);
    /// Has the engine answer, on a thread of its own.
    void answer(const std::function<Reply()> &ask, const QJSValue &done);
    QThreadPool m_threads;
    QHash<QString, Stop> m_asking;
    QHash<int, QJSValue> m_waiting; // what to call with an answer. These may never leave this thread
    int m_count = 0;
};
