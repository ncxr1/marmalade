// SPDX-License-Identifier: AGPL-3.0-or-later
#include "client.h"

#include <QDir>
#include <QFile>
#include <QJsonDocument>
#include <QJsonObject>
#include <QNetworkReply>
#include <QQmlEngine>
#include <QStandardPaths>
#include <QTimer>
#include <memory>
#ifdef Q_OS_LINUX
#include <csignal>
#include <sys/prctl.h>
#endif

using namespace Qt::StringLiterals;

namespace {

/// What the server said went wrong, in words meant for the user.
QString problemOf(QNetworkReply *reply, const QByteArray &body)
{
    if (reply->error() == QNetworkReply::NoError)
        return {};
    const QJsonValue detail = QJsonDocument::fromJson(body).object().value(u"detail"_s);
    if (detail.isString())
        return detail.toString();
    const int status = reply->attribute(QNetworkRequest::HttpStatusCodeAttribute).toInt();
    return status ? u"Marmalade had a problem (error %1)."_s.arg(status) : u"Marmalade isn't answering. Close it and open it again."_s;
}

} // namespace

Client::Client(QObject *parent) : QObject(parent)
{
    const QString port = qEnvironmentVariable("MARMALADE_PORT", u"8000"_s);
    m_home = u"http://127.0.0.1:%1"_s.arg(port);
    m_server.setWorkingDirectory(QDir(QStringLiteral(MARMALADE_ROOT)).filePath(u"backend"_s));
    m_server.setProcessChannelMode(QProcess::MergedChannels);
    const QDir logs(QStandardPaths::writableLocation(QStandardPaths::GenericStateLocation));
    logs.mkpath(u"."_s);
    m_server.setStandardOutputFile(logs.filePath(u"marmalade.log"_s));
#ifdef Q_OS_LINUX
    // Even if the window is killed, the server stops with it.
    m_server.setChildProcessModifier([] { prctl(PR_SET_PDEATHSIG, SIGTERM); });
#endif
    connect(&m_server, &QProcess::errorOccurred, this, [this] {
        if (!m_ready)
            fail(u"Marmalade couldn't start. It needs uv, from docs.astral.sh/uv."_s);
    });
    connect(&m_server, &QProcess::finished, this, [this] { fail(u"Marmalade stopped. Close it and open it again."_s); });
    look();
}

Client::~Client()
{
    m_server.disconnect(this);
    if (m_server.state() != QProcess::NotRunning) {
        m_server.terminate();
        if (!m_server.waitForFinished(8000))
            m_server.kill();
        m_server.waitForFinished(1000);
    }
}

void Client::fail(const QString &problem)
{
    m_ready = false;
    m_problem = problem;
    emit stateChanged();
}

void Client::look()
{
    QNetworkReply *reply = send(u"GET"_s, u"/api/health"_s, {});
    connect(reply, &QNetworkReply::finished, this, [this, reply] {
        reply->deleteLater();
        if (reply->error() == QNetworkReply::NoError) {
            m_ready = true;
            m_problem.clear();
            emit stateChanged();
            return;
        }
        if (!m_problem.isEmpty())
            return;
        if (m_looks++ == 0) { // nothing is running yet
            const QString here = QDir::home().filePath(u".local/bin"_s);
            QString uv = QStandardPaths::findExecutable(u"uv"_s, {here});
            if (uv.isEmpty())
                uv = QStandardPaths::findExecutable(u"uv"_s);
            m_server.start(uv.isEmpty() ? u"uv"_s : uv,
                           {u"run"_s, u"uvicorn"_s, u"marmalade.main:app"_s, u"--host"_s, u"127.0.0.1"_s, u"--port"_s,
                            m_home.section(u':', -1)});
        }
        QTimer::singleShot(200, this, &Client::look);
    });
}

QNetworkReply *Client::send(const QString &method, const QString &path, const QVariant &body)
{
    QNetworkRequest request{QUrl(m_home + path)};
    request.setTransferTimeout(0);
    QByteArray data;
    if (body.isValid() && !body.isNull()) {
        request.setHeader(QNetworkRequest::ContentTypeHeader, "application/json");
        data = QJsonDocument::fromVariant(body).toJson(QJsonDocument::Compact);
    }
    return m_network.sendCustomRequest(request, method.toLatin1(), data);
}

void Client::call(const QString &method, const QString &path, const QVariant &body, const QJSValue &done)
{
    const QVariant plain = body.metaType() == QMetaType::fromType<QJSValue>() ? body.value<QJSValue>().toVariant() : body;
    answer(send(method, path, plain), done);
}

void Client::upload(const QString &path, const QUrl &file, const QJSValue &done)
{
    auto *source = new QFile(file.toLocalFile());
    QNetworkRequest request{QUrl(m_home + path)};
    request.setRawHeader("X-File-Name", QUrl::toPercentEncoding(file.fileName()));
    request.setHeader(QNetworkRequest::ContentTypeHeader, "application/octet-stream");
    source->open(QIODevice::ReadOnly); // an unreadable one arrives empty, which the server explains
    QNetworkReply *reply = m_network.post(request, source);
    source->setParent(reply);
    answer(reply, done);
}

void Client::answer(QNetworkReply *reply, const QJSValue &done)
{
    connect(reply, &QNetworkReply::finished, this, [this, reply, done] {
        reply->deleteLater();
        const QByteArray body = reply->readAll();
        QQmlEngine *engine = qmlEngine(this);
        if (!engine || !done.isCallable())
            return;
        const QJSValue answer = engine->toScriptValue(QJsonDocument::fromJson(body).toVariant());
        const QJSValue result = done.call({problemOf(reply, body), answer});
        if (result.isError())
            qWarning("%s:%d: %s", qPrintable(result.property(u"fileName"_s).toString()), result.property(u"lineNumber"_s).toInt(),
                     qPrintable(result.toString()));
    });
}

void Client::ask(const QString &chat, const QVariant &body)
{
    if (m_asking.contains(chat))
        return;
    const QVariant plain = body.metaType() == QMetaType::fromType<QJSValue>() ? body.value<QJSValue>().toVariant() : body;
    const bool again = !plain.isValid() || plain.isNull();
    QNetworkReply *reply = send(u"POST"_s, u"/api/conversations/%1/%2"_s.arg(chat, again ? u"retry"_s : u"messages"_s), plain);
    m_asking.insert(chat, reply);
    const auto rest = std::make_shared<QByteArray>();
    connect(reply, &QNetworkReply::readyRead, this, [this, reply, chat, rest] {
        if (reply->attribute(QNetworkRequest::HttpStatusCodeAttribute).toInt() != 200)
            return; // the problem is read at the end
        *rest += reply->readAll();
        for (qsizetype end; (end = rest->indexOf("\n\n")) >= 0; rest->remove(0, end + 2)) {
            QString name;
            QByteArray data;
            for (const QByteArray &line : rest->left(end).split('\n')) {
                if (line.startsWith("event:"))
                    name = QString::fromUtf8(line.mid(6).trimmed());
                else if (line.startsWith("data:"))
                    data += line.mid(5).trimmed();
            }
            emit event(chat, name, QJsonDocument::fromJson(data).object().toVariantMap());
        }
    });
    connect(reply, &QNetworkReply::finished, this, [this, reply, chat] {
        reply->deleteLater();
        m_asking.remove(chat);
        const bool stopped = reply->error() == QNetworkReply::OperationCanceledError;
        emit ended(chat, stopped ? QString() : problemOf(reply, reply->readAll()), stopped);
    });
}

void Client::stop(const QString &chat)
{
    if (QNetworkReply *reply = m_asking.value(chat))
        reply->abort();
}
