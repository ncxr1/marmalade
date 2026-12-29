// SPDX-License-Identifier: AGPL-3.0-or-later
#include "http.h"

#include <QEventLoop>
#include <QNetworkAccessManager>
#include <QNetworkReply>
#include <QThread>
#include <QTimer>
#include <exception>

#include "problem.h"

namespace {
constexpr int CONNECT = 12'000; // milliseconds to get through at all
constexpr int LOOK = 50; // milliseconds between looks at whether it was stopped
constexpr int TURNS = 10; // how often it may be sent on
}

void Stop::check() const
{
    if (asked())
        throw Stopped{};
}

void Stop::wait(double seconds) const
{
    for (double left = seconds * 1000; left > 0; left -= LOOK) {
        check();
        QThread::msleep(quint32(qMin(left, double(LOOK))));
    }
    check();
}

Http Http::ask(const Ask &ask, const Stop &stop)
{
    QNetworkAccessManager network;
    Http got;
    got.url = ask.url;
    QByteArray method = ask.method, body = ask.body;
    for (int turn = 0; turn <= TURNS; ++turn) {
        stop.check();
        if (ask.allowed && !ask.allowed(got.url))
            return got;
        QNetworkRequest request(elsewhere ? elsewhere(got.url) : got.url);
        request.setAttribute(QNetworkRequest::RedirectPolicyAttribute, QNetworkRequest::ManualRedirectPolicy);
        request.setAttribute(QNetworkRequest::Http2AllowedAttribute, false);
        request.setAttribute(QNetworkRequest::CookieSaveControlAttribute, QNetworkRequest::Manual);
        request.setTransferTimeout(int(ask.patience * 1000));
        request.setRawHeader("User-Agent", "Marmalade");
        for (auto one = ask.headers.begin(); one != ask.headers.end(); ++one)
            request.setRawHeader(one.key(), one.value());

        const std::unique_ptr<QNetworkReply> reply(network.sendCustomRequest(request, method, body));
        QEventLoop loop;
        QTimer look, connecting;
        connecting.setSingleShot(true);
        bool stopped = false;
        std::exception_ptr wrong;
        const auto status = [&] { return reply->attribute(QNetworkRequest::HttpStatusCodeAttribute).toInt(); };
        const auto read = [&] {
            if (wrong || stopped)
                return;
            const QByteArray more = reply->readAll();
            if (more.isEmpty())
                return;
            if (ask.piece && status() == 200) {
                try { // an exception can't pass through Qt's own loop
                    if (ask.piece(more))
                        return;
                } catch (...) {
                    wrong = std::current_exception();
                }
                reply->abort();
            } else if ((got.body += more).size() >= ask.most) {
                got.body.truncate(ask.most);
                reply->abort();
            }
        };
        int answered = 0; // known also after it was broken off
        QObject::connect(reply.get(), &QNetworkReply::metaDataChanged, &loop, [&] { answered = status(); });
        QObject::connect(reply.get(), &QNetworkReply::readyRead, &loop, [&] { answered = status(); read(); });
        QObject::connect(reply.get(), &QNetworkReply::finished, &loop, &QEventLoop::quit);
        QObject::connect(reply.get(), &QNetworkReply::socketStartedConnecting, &loop, [&] { connecting.start(CONNECT); });
        QObject::connect(reply.get(), &QNetworkReply::requestSent, &loop, [&] { connecting.stop(); });
        QObject::connect(&connecting, &QTimer::timeout, reply.get(), &QNetworkReply::abort);
        QObject::connect(&look, &QTimer::timeout, &loop, [&] {
            if (!stopped && stop.asked()) {
                stopped = true;
                reply->abort();
            }
        });
        look.start(LOOK);
        if (!reply->isFinished())
            loop.exec();
        if (stopped)
            throw Stopped{};
        if (wrong)
            std::rethrow_exception(wrong);
        if (reply->isOpen())
            read();
        if (wrong)
            std::rethrow_exception(wrong);
        got.status = status() ? status() : answered;
        // Whole answers that broke off halfway are no answers.
        const bool cut = got.body.size() >= ask.most;
        const bool lost = reply->error() == QNetworkReply::RemoteHostClosedError || reply->error() == QNetworkReply::TimeoutError
            || reply->error() == QNetworkReply::OperationCanceledError;
        if (lost && !cut && !ask.piece)
            got.status = 0;
        got.headers.clear();
        for (const auto &[name, value] : reply->rawHeaderPairs())
            got.headers[name.toLower()] = value;
        const QByteArray next = got.headers.value("location");
        if (!ask.follow || got.status < 300 || got.status >= 400 || next.isEmpty())
            return got;
        got.url = got.url.resolved(QUrl::fromEncoded(next));
        got.body.clear();
        if (got.status == 303 || (method == "POST" && got.status <= 302)) {
            method = "GET";
            body.clear();
        }
    }
    got.status = 0;
    return got;
}
