// SPDX-License-Identifier: AGPL-3.0-or-later
#include "secrets.h"

#include <QFile>
#include <QJsonDocument>
#include <QJsonObject>
#include <QMutex>
#ifdef Q_OS_ANDROID
#include <QJniEnvironment>
#include <QJniObject>
#endif

#include "keyring.h"
#include "place.h"
#include "problem.h"

using namespace Qt::StringLiterals;

namespace {

QMutex guard;

QString path()
{
    return dataDir().filePath(u"secrets.json"_s);
}

#ifdef Q_OS_ANDROID
/// Locks or unlocks bytes with the key Android keeps (Vault.java).
QByteArray vault(const char *what, const QByteArray &given)
{
    QJniEnvironment env;
    const jbyteArray in = env->NewByteArray(jsize(given.size()));
    env->SetByteArrayRegion(in, 0, jsize(given.size()), reinterpret_cast<const jbyte *>(given.constData()));
    const QJniObject out = QJniObject::callStaticObjectMethod("app/marmalade/Vault", what, "([B)[B", in);
    env->DeleteLocalRef(in);
    if (!out.isValid())
        throw Problem{503, u"Marmalade can't use this phone's key store, where it keeps the key to your data."_s};
    const auto bytes = out.object<jbyteArray>();
    QByteArray result(env->GetArrayLength(bytes), Qt::Uninitialized);
    env->GetByteArrayRegion(bytes, 0, jsize(result.size()), reinterpret_cast<jbyte *>(result.data()));
    return result;
}
#endif

QJsonObject read()
{
    QFile file(path());
    if (!file.open(QIODevice::ReadOnly))
        return {};
    QByteArray saved = file.readAll();
#ifdef Q_OS_ANDROID
    saved = vault("unlock", QByteArray::fromBase64(saved)); // not being able to unlock it isn't the same as it being empty
#endif
    return QJsonDocument::fromJson(saved).object();
}

void write(const QJsonObject &values)
{
    QByteArray data = QJsonDocument(values).toJson(QJsonDocument::Compact);
#ifdef Q_OS_ANDROID
    data = vault("lock", data).toBase64();
#endif
    if (!writePrivate(path(), data))
        throw Problem{503, u"Marmalade can't write to its data folder."_s};
}

/// The system's keyring, or nothing where it isn't used. Each data folder has its own secrets in it.
template<typename Work> bool inKeyring([[maybe_unused]] const QString &name, [[maybe_unused]] Work work)
{
#ifndef Q_OS_ANDROID
    if (!Secrets::usesFile()) {
        work(name + u':' + QDir::toNativeSeparators(dataDir().absolutePath()));
        return true;
    }
#endif
    return false;
}

} // namespace

bool Secrets::usesFile()
{
    return PHONE || qgetenv("MARMALADE_KEYRING").toLower() == "file";
}

QString Secrets::get(const QString &name)
{
    const QMutexLocker lock(&guard);
    QString found;
    if (inKeyring(name, [&](const QString &full) { found = Keyring::get(full); }))
        return found;
    return read().value(name).toString();
}

void Secrets::put(const QString &name, const QString &value)
{
    const QMutexLocker lock(&guard);
    if (inKeyring(name, [&](const QString &full) { Keyring::put(full, value); }))
        return;
    QJsonObject values = read();
    values[name] = value;
    write(values);
}

void Secrets::remove(const QString &name)
{
    const QMutexLocker lock(&guard);
    if (inKeyring(name, [](const QString &full) { Keyring::remove(full); }))
        return;
    QJsonObject values = read();
    values.remove(name);
    write(values);
}
