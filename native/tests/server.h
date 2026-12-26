// SPDX-License-Identifier: AGPL-3.0-or-later
// A pretend Marmalade server.
#pragma once

#include <QFile>
#include <QHash>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QStringList>
#include <QTcpServer>
#include <QTcpSocket>
#include <memory>

using namespace Qt::StringLiterals;

/// JSON written with ' for ", which is easier to read here.
inline QByteArray json(const char *text) { return QByteArray(text).replace('\'', '"'); }

class Server : public QTcpServer {
public:
    QHash<QString, QByteArray> answers; // "GET /path" to what it says
    QStringList asked;
    QByteArray stream; // of an answer
    bool hold = false; // leaves the answer unfinished

    void read(const QString &path)
    {
        QFile file(path);
        const QJsonObject all = file.open(QIODevice::ReadOnly) ? QJsonDocument::fromJson(file.readAll()).object() : QJsonObject();
        for (auto one = all.begin(); one != all.end(); ++one)
            answers[one.key()] = one->isArray() ? QJsonDocument(one->toArray()).toJson() : QJsonDocument(one->toObject()).toJson();
    }

    Server()
    {
        connect(this, &QTcpServer::newConnection, this, [this] {
            QTcpSocket *socket = nextPendingConnection();
            const auto seen = std::make_shared<QByteArray>();
            connect(socket, &QTcpSocket::readyRead, this, [this, socket, seen] {
                *seen += socket->readAll();
                const qsizetype end = seen->indexOf("\r\n\r\n");
                if (end < 0)
                    return;
                const QByteArray head = seen->left(end).toLower();
                const qsizetype at = head.indexOf("content-length:");
                const qsizetype size = at < 0 ? 0 : head.mid(at + 15, head.indexOf("\r\n", at) - at - 15).trimmed().toInt();
                if (seen->size() < end + 4 + size)
                    return;
                const QStringList first = QString::fromUtf8(seen->left(seen->indexOf("\r\n"))).split(u' ');
                answer(socket, first[0] + u' ' + first[1], seen->mid(end + 4, size));
                seen->clear();
            });
            connect(socket, &QTcpSocket::disconnected, socket, &QObject::deleteLater);
        });
    }

private:
    void answer(QTcpSocket *socket, const QString &what, const QByteArray &body)
    {
        asked << what + (body.isEmpty() ? QString() : u' ' + QString::fromUtf8(body));
        if (what.endsWith(u"/messages") || what.endsWith(u"/retry")) {
            socket->write("HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nConnection: close\r\n\r\n");
            // In small pieces, cut in the middle of words and lines.
            for (qsizetype at = 0; at < stream.size(); at += 7) {
                socket->write(stream.mid(at, 7));
                socket->flush();
            }
            if (!hold)
                socket->disconnectFromHost();
            return;
        }
        const QString plain = what.section(u'?', 0, 0); // without what comes after the address
        const bool known = answers.contains(plain);
        const QByteArray text = known ? answers.value(plain) : json("{'detail':'That is not here.'}");
        socket->write((known ? "HTTP/1.1 200 OK" : "HTTP/1.1 404 Not Found") + QByteArray("\r\nContent-Type: application/json\r\nContent-Length: ")
                      + QByteArray::number(text.size()) + "\r\nConnection: close\r\n\r\n" + text);
        socket->disconnectFromHost();
    }
};
