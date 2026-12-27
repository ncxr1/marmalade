// SPDX-License-Identifier: AGPL-3.0-or-later
// Talks to Marmalade's own server on this computer, and runs it while the window is open.
#pragma once

#include <QHash>
#include <QJSValue>
#include <QNetworkAccessManager>
#include <QObject>
#include <QProcess>
#include <QVariant>
#include <qqmlregistration.h>

class QNetworkReply;

class Client : public QObject {
    Q_OBJECT
    QML_ELEMENT
    QML_SINGLETON
    Q_PROPERTY(bool ready READ ready NOTIFY stateChanged)
    Q_PROPERTY(QString problem READ problem NOTIFY stateChanged)

public:
    explicit Client(QObject *parent = nullptr);
    ~Client() override;
    bool ready() const { return m_ready; }
    QString problem() const { return m_problem; }

    /// Calls `done(problem, answer)`, with an empty problem when it went well.
    Q_INVOKABLE void call(const QString &method, const QString &path, const QVariant &body, const QJSValue &done);
    /// Sends a file from this computer to a space.
    Q_INVOKABLE void upload(const QString &path, const QUrl &file, const QJSValue &done);
    /// Has an answer written. Without a body, the last one is written again.
    Q_INVOKABLE void ask(const QString &chat, const QVariant &body);
    Q_INVOKABLE void stop(const QString &chat);

signals:
    void stateChanged();
    void event(const QString &chat, const QString &name, const QVariantMap &data);
    void ended(const QString &chat, const QString &problem, bool stopped);

private:
    void answer(QNetworkReply *reply, const QJSValue &done);
    QNetworkReply *send(const QString &method, const QString &path, const QVariant &body);
    void begin(); // starts the server
    void look(); // whether it answers yet
    void fail(const QString &problem);
    QNetworkAccessManager m_network;
    QProcess m_server;
    QHash<QString, QNetworkReply *> m_asking;
    QString m_home;
    QString m_problem;
    bool m_ready = false;
    bool m_begun = false;
};
