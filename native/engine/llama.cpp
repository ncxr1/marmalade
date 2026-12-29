// SPDX-License-Identifier: AGPL-3.0-or-later
#include "llama.h"

#include <QDir>
#include <QElapsedTimer>
#include <QFile>
#include <QMutex>
#include <QProcess>
#include <QStandardPaths>
#include <QTcpSocket>
#include <QUrl>
#include <memory>
#ifdef Q_OS_LINUX
#include <csignal>
#include <sys/prctl.h>
#endif

#include "model.h"
#include "place.h"
#include "problem.h"
#include "programs.h"
#include "state.h"
#include "waits.h"

using namespace Qt::StringLiterals;

namespace {

#ifdef Q_OS_WIN
const QString SERVER = u"llama-server.exe"_s, LIBRARIES = u"PATH"_s; // where programs look for their libraries
#else
const QString SERVER = u"llama-server"_s, LIBRARIES = u"LD_LIBRARY_PATH"_s;
#endif
constexpr int STOP_TIME = 20'000, KILL_TIME = 5'000; // milliseconds
constexpr double LOAD_TIME = 300; // seconds

struct Build {
    QString program, kind;
    QStringList libraries;
};

/// What the engine Marmalade started was started with.

QRecursiveMutex guard;
std::unique_ptr<QProcess> process; // only touched on the thread of the programs
std::optional<Llama::Running> live; // guarded, like what follows
QElapsedTimer used;

[[noreturn]] void refuse(const QString &said)
{
    throw Problem{409, said};
}

/// The CUDA build if it is installed, else the Vulkan one.
std::optional<Build> find()
{
    const QDir root(dataDir().filePath(u"engines/llama.cpp"_s)), cuda(root.filePath(u"cuda"_s));
    const auto folders = [](const QDir &in, const QString &named) {
        QStringList all;
        for (const QString &name : in.entryList({named}, QDir::Dirs, QDir::Name | QDir::Reversed))
            all << in.filePath(name);
        return all;
    };
    for (const auto &[in, kind] : {std::pair{cuda, u"CUDA"_s}, std::pair{root, u"Vulkan"_s}})
        for (const QString &folder : folders(in, u"llama-*"_s))
            if (const QString program = QDir(folder).filePath(SERVER); QFile::exists(program))
                return Build{program, kind, (kind == u"CUDA" ? folders(cuda, u"cudart-*"_s) : QStringList()) << folder};
    return std::nullopt;
}

int portOf(const QString &url)
{
    const QUrl address(url);
    return address.port(address.scheme() == u"https" ? 443 : 80);
}

QString logPath()
{
    return dataDir().filePath(u"engine.log"_s);
}

} // namespace

std::optional<Llama::Running> Llama::running()
{
    const QMutexLocker lock(&guard);
    return Llama::managed() ? live : std::nullopt;
}

QString Llama::address()
{
    return Settings().text(u"engine_url");
}

QString Llama::modelsDir()
{
    return dataDir().filePath(u"models"_s);
}

void Llama::openModelsDir()
{
    const QString folder = modelsDir();
    QDir().mkpath(folder);
#ifdef Q_OS_WIN
    const QString program = u"explorer"_s;
#else
    const QString program = u"xdg-open"_s;
#endif
    if (!open(program, {QDir::toNativeSeparators(folder)}))
        refuse(u"Couldn't open it. The folder is %1."_s.arg(folder));
}

QList<LocalModel> Llama::models()
{
    QList<LocalModel> all;
    for (const QFileInfo &file : QDir(modelsDir()).entryInfoList({u"*.gguf"_s}, QDir::Files, QDir::Name))
        all << LocalModel{file.fileName(), file.completeBaseName(), file.size(), modelFacts(file.filePath())};
    return all;
}

std::optional<LocalModel> Llama::chosen(const Settings &settings)
{
    const QList<LocalModel> all = models();
    const auto match = std::ranges::find(all, settings.text(u"model_file"), &LocalModel::file);
    if (match != all.end())
        return *match;
    return all.size() == 1 ? std::optional(all.first()) : std::nullopt;
}

QString Llama::build()
{
    const auto found = find();
    return found ? found->kind : QString();
}

bool Llama::managed()
{
    const QMutexLocker lock(&guard);
    return live && Programs::there([] { return process && process->state() != QProcess::NotRunning; });
}

void Llama::touch()
{
    const QMutexLocker lock(&guard);
    used.start();
}

bool Llama::stopIfIdle(int minutes)
{
    const QMutexLocker lock(&guard);
    if (!minutes || !managed() || used.elapsed() < minutes * Waits::minute * 1000)
        return false;
    stop();
    return true;
}

QString Llama::exitProblem()
{
    const QMutexLocker lock(&guard);
    const bool failed = live && Programs::there([] {
        return process && process->state() == QProcess::NotRunning && (process->exitStatus() == QProcess::CrashExit || process->exitCode() != 0);
    });
    if (!failed)
        return {};
    QFile log(logPath());
    const QString said = log.open(QIODevice::ReadOnly) ? QString::fromUtf8(log.readAll()).trimmed() : QString();
    return u"The engine stopped on its own. "_s + said.split(u'\n').last(qMin(4, said.count(u'\n') + 1)).join(u' ');
}

QString Llama::restartReason(const Settings &settings)
{
    const auto now = running();
    if (!now || settings.outside())
        return {};
    const QString file = settings.text(u"model_file"), device = settings.text(u"device");
    if (!file.isEmpty() && file != now->model)
        return u"A different model is chosen."_s;
    if (device == u"cpu" && now->plan.device != u"cpu")
        return u"It is still running on the graphics card."_s;
    if (device == u"gpu" && now->plan.device == u"cpu")
        return u"It is still running on the CPU."_s;
    if (qint64 wanted = settings.number(u"context")) {
        if (const auto model = chosen(settings); model && model->facts && model->facts->context)
            wanted = qMin(wanted, *model->facts->context);
        if (wanted != now->plan.context)
            return u"The conversation length changed."_s;
    }
    return {};
}

QSet<qint64> Llama::processes(const Settings &settings)
{
    if (const auto now = running())
        return Hardware::family({now->process});
    if (!State::away(settings).isEmpty())
        return {};
    return Hardware::family(Hardware::listening(portOf(settings.outside() ? settings.text(u"engine_url") : address())));
}

Memory Llama::memory()
{
    Memory free = Hardware::memory();
    const auto now = running();
    if (!now)
        return free;
    const int needed = now->plan.needed, onCard = now->plan.device == u"gpu" ? needed : now->plan.device == u"cpu" ? 0 : needed / 2;
    if (free.gpuFree.value_or(0))
        free.gpuFree = qMin(*free.gpuFree + onCard, free.gpuTotal.value_or(0));
    if (free.ramFree)
        free.ramFree = *free.ramFree + needed - onCard;
    return free;
}

void Llama::stop()
{
    const QMutexLocker lock(&guard);
    live.reset();
    Programs::there([] {
        const std::unique_ptr<QProcess> old = std::exchange(process, nullptr);
        if (!old || old->state() == QProcess::NotRunning)
            return;
        old->terminate();
        if (!old->waitForFinished(STOP_TIME)) {
            old->kill();
            old->waitForFinished(KILL_TIME);
        }
    });
}

Plan Llama::start(const QString &file)
{
    const QMutexLocker lock(&guard);
    Settings settings = Settings::load();
    if (settings.outside() && file.isEmpty())
        refuse(u"Marmalade is set to use an engine you run yourself."_s);
    if (!file.isEmpty())
        settings = settings.with({{u"model_file"_s, file}});
    const auto build = find();
    if (!build)
        refuse(u"llama.cpp is not installed in Marmalade's data folder."_s);
    const auto model = chosen(settings);
    if (!file.isEmpty() && (!model || model->file != file))
        refuse(u"That model file is not in the models folder."_s);
    if (!model)
        refuse(models().isEmpty() ? u"There is no model yet. Put a GGUF file in %1."_s.arg(modelsDir()) : u"Choose a model in Settings, Model."_s);

    stop(); // first, so the memory it held counts as free
    const Plan plan = planFor(*model, settings, Hardware::memory(true));
    if (!plan.fits)
        refuse(plan.problem);
    const int port = portOf(address());
    QTcpSocket probe;
    probe.connectToHost(u"127.0.0.1"_s, quint16(port));
    if (probe.waitForConnected(500))
        refuse(u"Something else is already using port %1, probably an engine you started yourself. Stop it, or tell Marmalade to use it in "
               "Settings, Model."_s.arg(port));

    QProcessEnvironment environment = QProcessEnvironment::systemEnvironment();
    QStringList libraries = build->libraries;
    if (const QString known = environment.value(LIBRARIES); !known.isEmpty())
        libraries << known;
    environment.insert(LIBRARIES, libraries.join(QDir::listSeparator()));
    const QStringList given{u"-m"_s,   QDir(modelsDir()).filePath(model->file),
                            u"--host"_s, u"127.0.0.1"_s,
                            u"--port"_s, QString::number(port),
                            u"-c"_s,   QString::number(plan.context),
                            u"-np"_s,  u"1"_s,
                            u"--jinja"_s,
                            u"-ngl"_s, QString::number(plan.layers),
                            u"-t"_s,   QString::number(Hardware::threads())};
    const auto started = Programs::there([&]() -> std::optional<qint64> {
        if (Programs::closing)
            throw Stopped{};
        process = std::make_unique<QProcess>();
        process->setProcessEnvironment(environment);
        process->setStandardInputFile(QProcess::nullDevice());
        process->setProcessChannelMode(QProcess::MergedChannels);
        process->setStandardOutputFile(logPath());
#ifdef Q_OS_UNIX
        process->setUnixProcessParameters(QProcess::UnixProcessFlag::CreateNewSession);
#endif
#ifdef Q_OS_LINUX // should Marmalade itself be killed, the engine goes too
        process->setChildProcessModifier([] { prctl(PR_SET_PDEATHSIG, SIGTERM); });
#endif
        process->start(build->program, given);
        return process->waitForStarted() ? std::optional(process->processId()) : std::nullopt;
    });
    if (!started)
        refuse(u"llama.cpp couldn't start."_s);
    live = Running{model->file, plan, *started};
    touch();
    Settings::change({{u"model_file"_s, model->file}, {u"engine_source"_s, u"managed"_s}});
    return plan;
}

void Llama::waitUntilReady(const Stop &stop)
{
    for (double waited = 0; waited < LOAD_TIME; waited += 0.5) {
        if (Model::info({address()}).online)
            return;
        if (!managed()) {
            const QString problem = exitProblem();
            throw Problem{502, problem.isEmpty() ? u"The engine stopped before it was ready."_s : problem};
        }
        stop.wait(0.5);
    }
    throw Problem{504, u"The model is taking too long to load."_s};
}

QStringList Llama::others()
{
    const bool strata = !PHONE && (!QStandardPaths::findExecutable(u"strata"_s).isEmpty() || QFile::exists(QDir::home().filePath(u".local/bin/strata"_s)));
    return strata ? QStringList{u"http://127.0.0.1:8089/v1"_s} : QStringList();
}
