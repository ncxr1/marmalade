// SPDX-License-Identifier: AGPL-3.0-or-later
#include "db.h"

#include <QFile>
#include <QFileInfo>
#include <QMutex>
#include <QRandomGenerator>
#include <filesystem>
#include <sqlite3.h>

#include "migrations.h"
#include "place.h"
#include "problem.h"
#include "secrets.h"

using namespace Qt::StringLiterals;

namespace {

QMutex opening;

[[noreturn]] void broken(sqlite3 *db)
{
    throw Problem{500, u"Marmalade's data couldn't be read or written (%1)."_s.arg(QString::fromUtf8(sqlite3_errmsg(db)))};
}

bool isPlain(const QString &path)
{
    QFile file(path);
    return file.open(QIODevice::ReadOnly) && file.read(16) == QByteArray("SQLite format 3\0", 16);
}

void make(const QString &path)
{
    QFile file(path);
    if (!file.open(QIODevice::WriteOnly, QFile::ReadOwner | QFile::WriteOwner))
        throw Problem{500, u"Marmalade can't write to its data folder."_s};
}

/// A new key is only made when there is no encrypted database yet, so losing the key can never lead to an existing
/// database being overwritten.
QString keyFor(const QString &path)
{
    QString key = Secrets::get(u"database-key"_s);
    if (!key.isEmpty())
        return key;
    if (QFileInfo(path).size() > 0 && !isPlain(path))
        throw Problem{503, u"The key to your Marmalade data is missing, so the database at %1 can't be opened."_s.arg(path)};
    quint32 random[8];
    QRandomGenerator::system()->fillRange(random);
    key = QString::fromLatin1(QByteArray(reinterpret_cast<const char *>(random), sizeof random).toHex());
    Secrets::put(u"database-key"_s, key);
    return key;
}

struct Finish {
    void operator()(sqlite3_stmt *one) const { sqlite3_finalize(one); }
};
using Statement = std::unique_ptr<sqlite3_stmt, Finish>;

Statement prepare(sqlite3 *db, const char *sql, const QVariantList &values)
{
    sqlite3_stmt *made = nullptr;
    if (sqlite3_prepare_v2(db, sql, -1, &made, nullptr) != SQLITE_OK)
        broken(db);
    Statement statement(made);
    for (int at = 0; const QVariant &value : values) {
        ++at;
        switch (value.typeId()) {
        case QMetaType::UnknownType:
        case QMetaType::Nullptr:
            sqlite3_bind_null(made, at);
            break;
        case QMetaType::Bool:
        case QMetaType::Int:
        case QMetaType::UInt:
        case QMetaType::LongLong:
        case QMetaType::Long:
            sqlite3_bind_int64(made, at, value.toLongLong());
            break;
        case QMetaType::Double:
            sqlite3_bind_double(made, at, value.toDouble());
            break;
        default: // text without a letter is still text. An empty QVariant is what stands for nothing
            const QByteArray bytes = value.toString().toUtf8();
            sqlite3_bind_text64(made, at, bytes.constData(), sqlite3_uint64(bytes.size()), SQLITE_TRANSIENT, SQLITE_UTF8);
        }
    }
    return statement;
}

QJsonValue cell(sqlite3_stmt *one, int at)
{
    switch (sqlite3_column_type(one, at)) {
    case SQLITE_INTEGER:
        return qint64(sqlite3_column_int64(one, at));
    case SQLITE_FLOAT:
        return sqlite3_column_double(one, at);
    case SQLITE_NULL:
        return QJsonValue::Null;
    default:
        return QString::fromUtf8(reinterpret_cast<const char *>(sqlite3_column_text(one, at)), sqlite3_column_bytes(one, at));
    }
}

} // namespace

void Db::Close::operator()(sqlite3 *db) const
{
    sqlite3_close_v2(db);
}

Db::Db(const QString &path, const QString &key)
{
    sqlite3 *made = nullptr;
    const int opened = sqlite3_open_v2(path.toUtf8().constData(), &made, SQLITE_OPEN_READWRITE | SQLITE_OPEN_FULLMUTEX, nullptr);
    m_db.reset(made);
    if (opened != SQLITE_OK)
        broken(made);
    sqlite3_busy_timeout(made, 15000);
    if (!key.isEmpty()) {
        script(u"PRAGMA key = \"x'%1'\""_s.arg(key).toLatin1());
        script("PRAGMA foreign_keys = ON");
    }
}

QList<Db::Row> Db::rows(const char *sql, const QVariantList &values) const
{
    const Statement statement = prepare(m_db.get(), sql, values);
    QList<Row> found;
    int step = 0;
    while ((step = sqlite3_step(statement.get())) == SQLITE_ROW) {
        Row row;
        for (int at = 0; at < sqlite3_column_count(statement.get()); ++at)
            row.insert(QString::fromUtf8(sqlite3_column_name(statement.get(), at)), cell(statement.get(), at));
        found << row;
    }
    if (step != SQLITE_DONE)
        broken(m_db.get());
    return found;
}

std::optional<Db::Row> Db::row(const char *sql, const QVariantList &values) const
{
    const QList<Row> found = rows(sql, values);
    return found.isEmpty() ? std::nullopt : std::optional(found.first());
}

int Db::run(const char *sql, const QVariantList &values) const
{
    rows(sql, values);
    return sqlite3_changes(m_db.get());
}

void Db::script(const QByteArray &sql) const
{
    if (sqlite3_exec(m_db.get(), sql.constData(), nullptr, nullptr, nullptr) != SQLITE_OK)
        broken(m_db.get());
}

qint64 Db::lastId() const
{
    return sqlite3_last_insert_rowid(m_db.get());
}

QJsonObject Db::counts() const
{
    QJsonObject found;
    for (const Row &table : rows("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")) {
        const QString name = table[u"name"].toString();
        found[name] = row(u"SELECT count(*) AS n FROM \"%1\""_s.arg(name).toUtf8().constData())->value(u"n"_s);
    }
    return found;
}

/// Turns a database from before encryption into an encrypted one. The old file is replaced only after the new one opens
/// with the key and holds the same rows.
void Db::encrypt(const QString &path, const QString &key)
{
    const QFileInfo about(path);
    const QString encrypted = about.dir().filePath(about.completeBaseName() + u".encrypting"_s);
    QFile::remove(encrypted);
    make(encrypted);
    QJsonObject before;
    {
        const Db plain(path, {});
        before = plain.counts();
        const qint64 version = plain.row("PRAGMA user_version")->value(u"user_version"_s).toInteger();
        plain.run(u"ATTACH DATABASE ? AS encrypted KEY \"x'%1'\""_s.arg(key).toUtf8().constData(), {encrypted});
        plain.rows("SELECT sqlcipher_export('encrypted')");
        plain.script("PRAGMA encrypted.user_version = " + QByteArray::number(version));
        plain.script("DETACH DATABASE encrypted");
    }
    if (Db(encrypted, key).counts() != before) {
        QFile::remove(encrypted);
        throw Problem{500, u"Encrypting the database did not copy every row, so it was left as is."_s};
    }
    std::error_code failed;
    std::filesystem::rename(encrypted.toStdU16String(), path.toStdU16String(), failed);
    if (failed)
        throw Problem{500, u"Marmalade can't write to its data folder."_s};
}

void Db::migrate() const
{
    const qsizetype version = row("PRAGMA user_version")->value(u"user_version"_s).toInteger();
    for (qsizetype at = version; at < qsizetype(std::size(MIGRATIONS)); ++at) // each on its own, so a failure leaves the last one whole
        script(QByteArray("BEGIN;") + MIGRATIONS[at] + "; PRAGMA user_version = " + QByteArray::number(at + 1) + "; COMMIT;");
}

Db Db::open()
{
    const QString path = dataDir().filePath(u"marmalade.db"_s);
    const QMutexLocker lock(&opening);
    const QString key = keyFor(path);
    if (isPlain(path))
        encrypt(path, key);
    if (!QFile::exists(path))
        make(path);
    Db db(path, key);
    db.migrate();
    return db;
}
