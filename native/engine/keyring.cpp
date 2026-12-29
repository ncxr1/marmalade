// SPDX-License-Identifier: AGPL-3.0-or-later
#include "keyring.h"

#include "problem.h"

using namespace Qt::StringLiterals;

namespace {

const QString SERVICE = u"Marmalade"_s;

[[noreturn, maybe_unused]] void fail(const QString &why)
{
    throw Problem{503, u"Marmalade can't reach your system's keyring, where it keeps the key to your data. Unlock it and try again. (%1)"_s.arg(why)};
}

} // namespace

#if defined(Q_OS_WIN)
#include <windows.h>
#include <wincred.h>

namespace {

struct Entry {
    QString user, secret;
};

const wchar_t *wide(const QString &text)
{
    return reinterpret_cast<const wchar_t *>(text.utf16());
}

std::optional<Entry> read(const QString &target)
{
    PCREDENTIALW found = nullptr;
    if (!CredReadW(wide(target), CRED_TYPE_GENERIC, 0, &found)) {
        if (GetLastError() == ERROR_NOT_FOUND)
            return std::nullopt;
        fail(u"error %1"_s.arg(GetLastError()));
    }
    const Entry entry{QString::fromWCharArray(found->UserName),
                      QString::fromUtf16(reinterpret_cast<const char16_t *>(found->CredentialBlob), found->CredentialBlobSize / 2)};
    CredFree(found);
    return entry;
}

void write(const QString &target, const Entry &entry)
{
    CREDENTIALW made{};
    made.Type = CRED_TYPE_GENERIC;
    made.TargetName = const_cast<wchar_t *>(wide(target));
    made.UserName = const_cast<wchar_t *>(wide(entry.user));
    made.CredentialBlobSize = DWORD(entry.secret.size() * 2);
    made.CredentialBlob = reinterpret_cast<BYTE *>(const_cast<char16_t *>(reinterpret_cast<const char16_t *>(entry.secret.utf16())));
    made.Persist = CRED_PERSIST_ENTERPRISE;
    if (!CredWriteW(&made, 0))
        fail(u"error %1"_s.arg(GetLastError()));
}

/// Where an entry is when another one has the plain name.
QString other(const QString &user)
{
    return user + u'@' + SERVICE;
}

} // namespace

QString Keyring::get(const QString &name)
{
    for (const QString &target : {SERVICE, other(name)})
        if (const auto found = read(target); found && found->user == name)
            return found->secret;
    return {};
}

void Keyring::put(const QString &name, const QString &value)
{
    if (const auto there = read(SERVICE); there && there->user != name)
        write(other(there->user), *there);
    write(SERVICE, {name, value});
}

void Keyring::remove(const QString &name)
{
    for (const QString &target : {SERVICE, other(name)})
        if (const auto found = read(target); found && found->user == name && !CredDeleteW(wide(target), CRED_TYPE_GENERIC, 0))
            fail(u"error %1"_s.arg(GetLastError()));
}

#else
#include <QDBusArgument>
#include <QDBusConnection>
#include <QDBusInterface>
#include <QDBusMetaType>
#include <QDBusReply>
#include <QEventLoop>
#include <QTimer>

using Path = QDBusObjectPath;
using Paths = QList<Path>;
using Words = QMap<QString, QString>;

struct Secret {
    Path session;
    QByteArray parameters, value;
    QString type;
};
Q_DECLARE_METATYPE(Secret)

static QDBusArgument &operator<<(QDBusArgument &out, const Secret &one)
{
    out.beginStructure();
    out << one.session << one.parameters << one.value << one.type;
    out.endStructure();
    return out;
}

static const QDBusArgument &operator>>(const QDBusArgument &in, Secret &one)
{
    in.beginStructure();
    in >> one.session >> one.parameters >> one.value >> one.type;
    in.endStructure();
    return in;
}

/// Waits while the system asks the user something, such as the password of the keyring.
class Asking : public QObject {
    Q_OBJECT

public:
    bool dismissed = true;
    QEventLoop loop;

public slots:
    void done(bool no, const QDBusVariant &)
    {
        dismissed = no;
        loop.quit();
    }
};

namespace {

const QString HOME = u"org.freedesktop.secrets"_s, KIND = u"org.freedesktop.Secret."_s;

QDBusMessage call(const Path &path, const QString &of, const QString &what, const QVariantList &given)
{
    QDBusMessage message = QDBusMessage::createMethodCall(HOME, path.path(), KIND + of, what);
    message.setArguments(given);
    const QDBusMessage reply = QDBusConnection::sessionBus().call(message);
    if (reply.type() == QDBusMessage::ErrorMessage)
        fail(reply.errorMessage());
    return reply;
}

template<typename T> T from(const QDBusMessage &reply, int at = 0)
{
    return qdbus_cast<T>(reply.arguments().value(at));
}

/// What some calls give back: a question for the user, or "/" when there is none.
void settle(const Path &prompt)
{
    if (prompt.path() == u"/")
        return;
    Asking asking;
    QDBusConnection::sessionBus().connect(HOME, prompt.path(), KIND + u"Prompt"_s, u"Completed"_s, &asking, SLOT(done(bool, QDBusVariant)));
    call(prompt, u"Prompt"_s, u"Prompt"_s, {QString()});
    asking.loop.exec();
    if (asking.dismissed)
        fail(u"it is locked"_s);
}

const Path SERVICES(u"/org/freedesktop/secrets"_s);

void unlock(const Path &path)
{
    settle(from<Path>(call(SERVICES, u"Service"_s, u"Unlock"_s, {QVariant::fromValue(Paths{path})}), 1));
}

/// The entry with this name, unlocked.
std::optional<Path> find(const QString &name)
{
    const Words words{{u"service"_s, SERVICE}, {u"username"_s, name}};
    const QDBusMessage found = call(SERVICES, u"Service"_s, u"SearchItems"_s, {QVariant::fromValue(words)});
    if (const Paths open = from<Paths>(found); !open.isEmpty())
        return open.first();
    const Paths locked = from<Paths>(found, 1);
    if (locked.isEmpty())
        return std::nullopt;
    unlock(locked.first());
    return locked.first();
}

/// The keyring that new entries go in.
Path collection()
{
    Path path = from<Path>(call(SERVICES, u"Service"_s, u"ReadAlias"_s, {u"default"_s}));
    if (path.path() == u"/") {
        const QVariantMap named{{KIND + u"Collection.Label"_s, u"Default"_s}};
        settle(from<Path>(call(SERVICES, u"Service"_s, u"CreateCollection"_s, {named, u"default"_s}), 1));
        path = from<Path>(call(SERVICES, u"Service"_s, u"ReadAlias"_s, {u"default"_s}));
    }
    unlock(path);
    return path;
}

/// A way to hand secrets over. The bus only carries them between this user's own programs.
Path session()
{
    static const bool known = [] {
        qDBusRegisterMetaType<Secret>();
        qDBusRegisterMetaType<Words>();
        return true;
    }();
    Q_UNUSED(known)
    return from<Path>(call(SERVICES, u"Service"_s, u"OpenSession"_s, {u"plain"_s, QVariant::fromValue(QDBusVariant(QString()))}), 1);
}

struct Session {
    Path path = session();
    ~Session()
    {
        QDBusConnection::sessionBus().call(QDBusMessage::createMethodCall(HOME, path.path(), KIND + u"Session"_s, u"Close"_s), QDBus::NoBlock);
    }
};

} // namespace

QString Keyring::get(const QString &name)
{
    const Session one;
    const auto found = find(name);
    if (!found)
        return {};
    return QString::fromUtf8(from<Secret>(call(*found, u"Item"_s, u"GetSecret"_s, {QVariant::fromValue(one.path)})).value);
}

void Keyring::put(const QString &name, const QString &value)
{
    const Session one;
    const Words words{{u"application"_s, u"Python keyring library"_s}, {u"service"_s, SERVICE}, {u"username"_s, name}};
    const QVariantMap about{{KIND + u"Item.Label"_s, u"Password for '%1' on '%2'"_s.arg(name, SERVICE)},
                            {KIND + u"Item.Attributes"_s, QVariant::fromValue(words)}};
    const Secret secret{one.path, {}, value.toUtf8(), u"text/plain"_s};
    settle(from<Path>(call(collection(), u"Collection"_s, u"CreateItem"_s, {about, QVariant::fromValue(secret), true}), 1));
}

void Keyring::remove(const QString &name)
{
    const Session one;
    if (const auto found = find(name))
        settle(from<Path>(call(*found, u"Item"_s, u"Delete"_s, {})));
}

#include "keyring.moc"
#endif
