// SPDX-License-Identifier: AGPL-3.0-or-later
#include "hardware.h"

#include <QDir>
#include <QElapsedTimer>
#include <QFile>
#include <QMutex>
#include <QProcess>
#include <QStandardPaths>
#include <QThread>
#include <QXmlStreamReader>

using namespace Qt::StringLiterals;

namespace {

constexpr int KEEP = 5000; // milliseconds, so opening settings doesn't run nvidia-smi repeatedly
const QString PROC = u"/proc/"_s;

/// What nvidia-smi says, or nothing when there is no such card.
QByteArray nvidia(const QStringList &asked)
{
    static const QString program = QStandardPaths::findExecutable(u"nvidia-smi"_s);
    if (program.isEmpty())
        return {};
    QProcess process;
    process.start(program, asked, QIODevice::ReadOnly);
    if (!process.waitForFinished(5000) || process.exitCode() != 0)
        return {};
    return process.readAllStandardOutput();
}

QList<QByteArray> lines(const QString &path)
{
    QFile file(path);
    return file.open(QIODevice::ReadOnly) ? file.readAll().split('\n') : QList<QByteArray>();
}

QStringList processes()
{
    QStringList all = QDir(PROC).entryList(QDir::Dirs);
    all.removeIf([](const QString &name) { return !name.front().isDigit(); });
    return all;
}

/// The figure in text such as "956 MiB" or "52 %".
std::optional<int> figure(const QString &text)
{
    bool good = false;
    const double value = text.trimmed().section(u' ', 0, 0).toDouble(&good);
    return good ? std::optional(int(value)) : std::nullopt;
}

} // namespace

std::pair<std::optional<int>, std::optional<int>> Hardware::ram()
{
    if (pretend.ram)
        return *pretend.ram;
    std::optional<int> free, total;
    for (const QByteArray &line : lines(PROC + u"meminfo"_s)) {
        const auto mib = [&line] { return int(line.sliced(line.indexOf(':') + 1).trimmed().split(' ').first().toLongLong() / 1024); };
        if (line.startsWith("MemAvailable:"))
            free = mib();
        else if (line.startsWith("MemTotal:"))
            total = mib();
    }
    return {free, total};
}

Memory Hardware::memory(bool fresh)
{
    if (pretend.memory)
        return *pretend.memory;
    static QMutex guard;
    static QElapsedTimer since;
    static Memory last;
    const QMutexLocker lock(&guard);
    if (!fresh && since.isValid() && since.elapsed() < KEEP)
        return last;
    last = {};
    std::tie(last.ramFree, last.ramTotal) = ram();
    const QList<QByteArray> card = nvidia({u"--query-gpu=memory.free,memory.total"_s, u"--format=csv,noheader,nounits"_s}).split('\n').first().split(',');
    if (card.size() == 2) {
        last.gpuFree = figure(QString::fromLatin1(card[0]));
        last.gpuTotal = figure(QString::fromLatin1(card[1]));
    }
    since.start();
    return last;
}

QList<Card> Hardware::cards()
{
    return pretend.cards ? *pretend.cards : readReport(nvidia({u"-q"_s, u"-x"_s}));
}

QList<Card> Hardware::readReport(const QByteArray &report)
{
    QList<Card> all;
    QXmlStreamReader xml(report);
    QStringList at; // the parts it is inside of
    std::optional<int> used, total, free, process;
    Card card;
    while (!xml.atEnd()) {
        switch (xml.readNext()) {
        case QXmlStreamReader::StartElement:
            at << xml.name().toString();
            if (at.last() == u"gpu") {
                card = {.name = u"Graphics card"_s};
                used = total = free = std::nullopt;
            }
            break;
        case QXmlStreamReader::Characters: {
            const QString where = at.mid(2).join(u'/'), text = xml.text().toString();
            if (xml.isWhitespace())
                break;
            if (where == u"product_name")
                card.name = text;
            else if (where == u"utilization/gpu_util")
                card.load = figure(text);
            else if (where == u"fb_memory_usage/used")
                used = figure(text);
            else if (where == u"fb_memory_usage/total")
                total = figure(text);
            else if (where == u"fb_memory_usage/free")
                free = figure(text);
            else if (where == u"processes/process_info/pid")
                process = figure(text);
            else if (where == u"processes/process_info/used_memory" && process && figure(text))
                card.processes[*process] += *figure(text);
            break;
        }
        case QXmlStreamReader::EndElement:
            if (at.last() == u"gpu" && used && total) {
                card.used = *used;
                card.total = *total;
                card.free = free.value_or(*total - *used);
                all << card;
            }
            at.removeLast();
            break;
        default:
            break;
        }
    }
    return xml.hasError() ? QList<Card>() : all;
}

QSet<qint64> Hardware::family(const QSet<qint64> &roots)
{
    QMultiHash<qint64, qint64> children;
    for (const QString &process : processes()) {
        // The name, in brackets, may hold spaces. The parent is the second field after it.
        const QByteArray stat = lines(PROC + process + u"/stat"_s).value(0);
        children.insert(stat.sliced(stat.lastIndexOf(')') + 1).simplified().split(' ').value(1).toLongLong(), process.toLongLong());
    }
    QSet<qint64> found;
    QList<qint64> waiting = roots.values();
    while (!waiting.isEmpty()) {
        const qint64 process = waiting.takeLast();
        if (!found.contains(process)) {
            found << process;
            waiting += children.values(process);
        }
    }
    return found;
}

int Hardware::resident(const QSet<qint64> &all)
{
    qint64 kib = 0;
    for (const qint64 process : all)
        for (const QByteArray &line : lines(PROC + QString::number(process) + u"/status"_s))
            if (line.startsWith("VmRSS:"))
                kib += line.sliced(6).trimmed().split(' ').first().toLongLong();
    return int(kib / 1024);
}

QSet<qint64> Hardware::listening(int port)
{
    QSet<QString> sockets;
    for (const QString &table : {u"net/tcp"_s, u"net/tcp6"_s})
        for (const QByteArray &line : lines(PROC + table).mid(1)) {
            const QList<QByteArray> fields = line.simplified().split(' ');
            // 0A is a socket that is listening.
            if (fields.size() > 9 && fields[3] == "0A" && fields[1].sliced(fields[1].lastIndexOf(':') + 1).toInt(nullptr, 16) == port)
                sockets << u"socket:[%1]"_s.arg(QString::fromLatin1(fields[9]));
        }
    QSet<qint64> found;
    if (sockets.isEmpty())
        return found;
    for (const QString &process : processes()) {
        const QDir handles(PROC + process + u"/fd"_s);
        for (const QString &handle : handles.entryList(QDir::Files | QDir::System))
            if (sockets.contains(QFile(handles.filePath(handle)).symLinkTarget().section(u'/', -1)))
                found << process.toLongLong();
    }
    return found;
}

int Hardware::threads()
{
    return qBound(1, QThread::idealThreadCount() * 2 / 3, 8);
}
