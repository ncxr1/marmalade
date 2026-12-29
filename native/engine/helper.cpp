// SPDX-License-Identifier: AGPL-3.0-or-later
#include "helper.h"

#include <QDir>
#include <QElapsedTimer>
#include <QJsonDocument>
#include <QJsonObject>
#include <QProcess>
#include <QStandardPaths>
#include <future>
#include <map>
#include <memory>

#include "place.h"
#include "problem.h"
#include "programs.h"

using namespace Qt::StringLiterals;

namespace {

constexpr qint64 IDLE = 5 * 60 * 1000; // milliseconds
constexpr double PATIENCE = 90; // seconds. A program of the model's may take 20, and Yahoo asks many things in a row

struct Wrong {
    QString said;
};

/// Only touched on the thread of the programs.
struct Python {
    std::unique_ptr<QProcess> process;
    std::map<int, std::promise<QJsonValue>> waiting;
    QByteArray rest;
    int count = 0;
    QElapsedTimer used;

    void start();
    void read();
    void lose(const QString &why);
};

Python &python()
{
    static auto *one = new Python;
    return *one;
}

QString home()
{
    return QDir(QStringLiteral(MARMALADE_ROOT)).filePath(u"backend"_s);
}

QString uv()
{
    const QString own = QStandardPaths::findExecutable(u"uv"_s, {QDir::home().filePath(u".local/bin"_s)});
    return own.isEmpty() ? QStandardPaths::findExecutable(u"uv"_s) : own;
}

void Python::lose(const QString &why)
{
    for (auto &[number, promise] : waiting)
        promise.set_exception(std::make_exception_ptr(Wrong{why}));
    waiting.clear();
}

void Python::read()
{
    rest += process->readAllStandardOutput();
    for (qsizetype end; (end = rest.indexOf('\n')) >= 0; rest.remove(0, end + 1)) {
        const QJsonObject said = QJsonDocument::fromJson(rest.left(end)).object();
        const auto found = waiting.find(said[u"id"].toInt());
        if (found == waiting.end())
            continue;
        if (said.contains(u"error"))
            found->second.set_exception(std::make_exception_ptr(Wrong{said[u"error"].toString()}));
        else
            found->second.set_value(said[u"value"]);
        waiting.erase(found);
    }
}

void Python::start()
{
    if (process && process->state() != QProcess::NotRunning)
        return;
    rest.clear();
    process = std::make_unique<QProcess>();
    process->setWorkingDirectory(home());
    process->setProcessChannelMode(QProcess::ForwardedErrorChannel);
    QObject::connect(process.get(), &QProcess::readyReadStandardOutput, process.get(), [this] { read(); });
    QObject::connect(process.get(), &QProcess::finished, process.get(), [this] { lose(u"It stopped."_s); });
    QObject::connect(process.get(), &QProcess::errorOccurred, process.get(), [this](QProcess::ProcessError error) {
        if (error == QProcess::FailedToStart)
            lose(u"It couldn't start."_s);
    });
    process->start(uv(), {u"run"_s, u"--quiet"_s, u"python"_s, u"-m"_s, u"marmalade.helper"_s});
}

} // namespace

bool Helper::available()
{
    static const bool there = !PHONE && !uv().isEmpty() && QDir(home()).exists(u"marmalade/helper.py"_s);
    return there || instead;
}

QJsonValue Helper::ask(const QString &what, const QJsonArray &given, const Stop &stop)
{
    if (instead && what != u"run")
        return instead(what, given);
    if (!available())
        throw Problem{503, u"This needs uv, from docs.astral.sh/uv."_s};
    std::future<QJsonValue> answer = Programs::there([&] {
        if (Programs::closing)
            throw Stopped{};
        Python &one = python();
        one.start();
        one.used.start();
        const int number = ++one.count;
        std::future<QJsonValue> coming = one.waiting[number].get_future();
        const QJsonObject asked{{u"id"_s, number}, {u"what"_s, what}, {u"given"_s, given}};
        one.process->write(QJsonDocument(asked).toJson(QJsonDocument::Compact) + '\n');
        return coming;
    });
    for (double waited = 0; answer.wait_for(std::chrono::milliseconds(50)) != std::future_status::ready; waited += 0.05) {
        stop.check();
        if (waited > PATIENCE)
            throw Problem{504, u"That took too long."_s};
    }
    try {
        return answer.get();
    } catch (const Wrong &wrong) {
        throw Problem{502, wrong.said};
    }
}

void Helper::rest()
{
    const bool idle = Programs::there([] { return python().process && python().waiting.empty() && python().used.elapsed() > IDLE; });
    if (idle)
        end();
}

void Helper::end()
{
    Programs::there([] {
        Python &one = python();
        if (!one.process)
            return;
        one.process->closeWriteChannel(); // which tells it to stop
        if (!one.process->waitForFinished(2000)) {
            one.process->kill();
            one.process->waitForFinished(1000);
        }
        one.process.reset();
    });
}
