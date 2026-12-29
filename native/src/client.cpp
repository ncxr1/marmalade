// SPDX-License-Identifier: AGPL-3.0-or-later
#include "client.h"

#include <QFile>
#include <QFileInfo>
#include <QGuiApplication>
#include <QJsonDocument>
#include <QJsonObject>
#include <QQmlEngine>

#ifdef Q_OS_ANDROID
#include "phone.h"
#endif

using namespace Qt::StringLiterals;

namespace {

QVariant plain(const QVariant &body)
{
    return body.metaType() == QMetaType::fromType<QJSValue>() ? body.value<QJSValue>().toVariant() : body;
}

bool isNothing(const QVariant &body)
{
    return !body.isValid() || body.isNull();
}

QByteArray packed(const QVariant &body)
{
    return isNothing(body) ? QByteArray() : QJsonDocument::fromVariant(body).toJson(QJsonDocument::Compact);
}

QString pathTo(const QString &chat, bool again)
{
    return u"/api/conversations/%1/%2"_s.arg(chat, again ? u"retry"_s : u"messages"_s);
}

/// What the engine said went wrong, in words meant for the user.
QString problemOf(int status, const QByteArray &body)
{
    if (status >= 200 && status < 300)
        return {};
    const QJsonValue detail = QJsonDocument::fromJson(body).object().value(u"detail"_s);
    if (detail.isString())
        return detail.toString();
    return u"Marmalade had a problem (error %1)."_s.arg(status);
}

} // namespace

void Client::give(const QJSValue &done, const QString &problem, const QByteArray &body)
{
    QQmlEngine *engine = qmlEngine(this);
    if (!engine || !done.isCallable())
        return;
    const QJSValue answer = engine->toScriptValue(QJsonDocument::fromJson(body).toVariant());
    const QJSValue result = done.call({problem, answer});
    if (result.isError())
        qWarning("%s:%d: %s", qPrintable(result.property(u"fileName"_s).toString()), result.property(u"lineNumber"_s).toInt(),
                 qPrintable(result.toString()));
}

Client::Client(QObject *parent) : QObject(parent)
{
    m_threads.setMaxThreadCount(12); // most of the time they wait for the internet
    Engine::begin();
#ifdef Q_OS_ANDROID
    m_threads.start(Phone::tidy);
    Phone::keepAlerts();
    // The user may have answered the phone's question, or been to its settings.
    connect(qGuiApp, &QGuiApplication::applicationStateChanged, this, &Client::alertsChanged);
#endif
}

Client::~Client()
{
    close();
}

void Client::close()
{
    for (const Stop &stop : std::as_const(m_asking))
        stop.now();
    Engine::end();
    m_threads.waitForDone(2000);
}

void Client::answer(const std::function<Reply()> &ask, const QJSValue &done)
{
    const int number = ++m_count;
    m_waiting.insert(number, done);
    m_threads.start([this, ask, number] {
        const Reply reply = ask();
        QMetaObject::invokeMethod(this, [this, reply, number] { give(m_waiting.take(number), problemOf(reply.status, reply.body), reply.body); });
    });
}

void Client::call(const QString &method, const QString &path, const QVariant &body, const QJSValue &done)
{
    const QUrl url(path);
    answer([ask = Ask{method, url.path(), QUrlQuery(url), packed(plain(body))}] { return Engine::answer(ask); }, done);
}

void Client::upload(const QString &path, const QUrl &file, const QJSValue &done)
{
    const QString place = file.isLocalFile() ? file.toLocalFile() : file.toString(); // a phone gives an address instead
    answer(
        [path, place] {
            QFile source(place);
            const QByteArray name = QUrl::toPercentEncoding(QFileInfo(source).fileName());
            if (!source.open(QIODevice::ReadOnly))
                qWarning("A file couldn't be opened: %s", qPrintable(source.errorString())); // it arrives empty, which is explained
            return Engine::answer({u"POST"_s, path, {}, source.read(Engine::LARGEST_FILE + 1), {{"x-file-name", name}}});
        },
        done);
}

void Client::ask(const QString &chat, const QVariant &body)
{
    if (m_asking.contains(chat))
        return;
    const QVariant given = plain(body);
    const Ask ask{u"POST"_s, pathTo(chat, isNothing(given)), {}, packed(given)};
    const Stop stop;
    m_asking.insert(chat, stop);
    m_threads.start([this, chat, ask, stop] {
        const Reply reply = Engine::answer(ask);
        const QString problem = problemOf(reply.status, reply.body);
        if (problem.isEmpty())
            Engine::write(chat, stop, [this, chat](const QString &name, const QJsonObject &data) {
                QMetaObject::invokeMethod(this, [this, chat, name, data] { emit event(chat, name, data.toVariantMap()); });
            });
        QMetaObject::invokeMethod(this, [this, chat, problem, stopped = stop.asked()] {
            m_asking.remove(chat);
            emit ended(chat, problem, stopped);
        });
    });
}

void Client::stop(const QString &chat)
{
    if (const auto found = m_asking.constFind(chat); found != m_asking.constEnd())
        found->now();
}

void Client::paintBars([[maybe_unused]] const QColor &color, [[maybe_unused]] bool dark) const
{
#ifdef Q_OS_ANDROID
    Phone::paintBars(color, dark);
#endif
}

void Client::putAway() const
{
#ifdef Q_OS_ANDROID
    Phone::putAway();
#endif
}

bool Client::canAlert() const
{
#ifdef Q_OS_ANDROID
    return true;
#else
    return false;
#endif
}

bool Client::alerts() const
{
#ifdef Q_OS_ANDROID
    return Phone::alerts();
#else
    return false;
#endif
}

void Client::setAlerts([[maybe_unused]] bool on)
{
#ifdef Q_OS_ANDROID
    Phone::setAlerts(on);
#endif
    emit alertsChanged();
}
