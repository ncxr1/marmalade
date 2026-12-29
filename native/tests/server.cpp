// SPDX-License-Identifier: AGPL-3.0-or-later
// Puts the engine behind an address, for the checks in backend/tests. `engine_server` prints the port it is on.
// With MARMALADE_INTERNET set, everything it asks the internet for goes to that address instead.
#include <QCoreApplication>
#include <QJsonDocument>
#include <QTcpServer>
#include <QTcpSocket>
#include <QThreadPool>
#include <cstdio>

#include "engine.h"
#include "helper.h"
#include "llama.h"
#include "probe.h"
#include "problem.h"
#include "settings.h"

using namespace Qt::StringLiterals;

namespace {

struct Line {
    QByteArray rest;
    Stop stop;
};

void answer(QTcpSocket *socket, const Ask &ask, const Stop &stop)
{
    const auto send = [socket](const QByteArray &data, bool last = false) {
        QMetaObject::invokeMethod(socket, [socket, data, last] {
            socket->write(data);
            if (last)
                socket->disconnectFromHost();
        });
    };
    const Reply reply = ask.path.startsWith(u"/probe/") ? Reply{200, probe(ask.path.sliced(7), ask.body)} : Engine::answer(ask);
    const QString chat = Engine::chatToAnswer(ask.method, ask.path);
    if (chat.isEmpty() || reply.status != 200) {
        send("HTTP/1.1 " + QByteArray::number(reply.status) + " x\r\nContent-Type: application/json\r\n"
             + (reply.status == 204 ? QByteArray() : "Content-Length: " + QByteArray::number(reply.body.size()) + "\r\n") + "\r\n" + reply.body);
        return;
    }
    send("HTTP/1.1 200 x\r\nContent-Type: text/event-stream\r\nConnection: close\r\n\r\n");
    Engine::write(chat, stop, [&send](const QString &name, const QJsonObject &data) {
        send("event: " + name.toUtf8() + "\ndata: " + QJsonDocument(data).toJson(QJsonDocument::Compact) + "\n\n");
    });
    send({}, true);
}

void read(QTcpSocket *socket, Line &line)
{
    line.rest += socket->readAll();
    const qsizetype end = line.rest.indexOf("\r\n\r\n");
    if (end < 0)
        return;
    const QList<QByteArray> lines = line.rest.left(end).split('\n');
    Ask ask;
    for (const QByteArray &one : lines.mid(1))
        if (const qsizetype colon = one.indexOf(':'); colon > 0)
            ask.headers[one.left(colon).toLower()] = one.mid(colon + 1).trimmed();
    const qsizetype size = ask.headers.value("content-length").toLongLong();
    if (line.rest.size() < end + 4 + size)
        return;
    ask.body = line.rest.mid(end + 4, size);
    line.rest.remove(0, end + 4 + size);
    const QList<QByteArray> first = lines.first().trimmed().split(' ');
    const QUrl url = QUrl::fromEncoded(first.value(1));
    ask.method = QString::fromLatin1(first.first());
    ask.path = url.path();
    ask.query = QUrlQuery(url);
    QThreadPool::globalInstance()->start([socket, ask, stop = line.stop] { answer(socket, ask, stop); });
}

} // namespace

int main(int argc, char **argv)
{
    QCoreApplication app(argc, argv);
    QThreadPool::globalInstance()->setMaxThreadCount(16);
    if (const QString internet = qEnvironmentVariable("MARMALADE_INTERNET"); !internet.isEmpty()) {
        Http::elsewhere = [internet](const QUrl &url) {
            return isLocal(url.toString()) ? url : QUrl(internet + u'/' + url.host() + url.toString(QUrl::RemoveScheme | QUrl::RemoveAuthority));
        };
        // Yahoo's side of the Python helper, and the programs of the computer, are pretend too.
        const auto pretend = [internet](const QString &what, const QJsonArray &given) {
            const Http got = Http::ask({.url = QUrl(internet + u"/pretend/"_s + what), .method = "POST", .body = QJsonDocument(given).toJson()});
            if (got.status != 200)
                throw Problem{502, u"Nothing"_s};
            return QJsonDocument::fromJson(got.body)[u"value"];
        };
        Helper::instead = pretend;
        Llama::open = [pretend](const QString &program, const QStringList &given) {
            pretend(u"open"_s, {program, QJsonArray::fromStringList(given)});
            return true;
        };
    }
    QTcpServer server;
    QObject::connect(&server, &QTcpServer::newConnection, &app, [&] {
        QTcpSocket *socket = server.nextPendingConnection(); // kept until the end, as an answer may still be on its way
        const auto line = std::make_shared<Line>();
        QObject::connect(socket, &QTcpSocket::readyRead, socket, [socket, line] { read(socket, *line); });
        QObject::connect(socket, &QTcpSocket::disconnected, socket, [line] { line->stop.now(); });
    });
    if (!server.listen(QHostAddress::LocalHost))
        return 1;
    std::printf("%d\n", server.serverPort());
    std::fflush(stdout);
    const int code = app.exec();
    Llama::stop();
    Helper::end();
    return code;
}
