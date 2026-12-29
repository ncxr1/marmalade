// SPDX-License-Identifier: AGPL-3.0-or-later
// The local database: SQLite encrypted with SQLCipher. The key is random and kept with the secrets.
#pragma once

#include <QJsonObject>
#include <QList>
#include <QVariant>
#include <memory>
#include <optional>

struct sqlite3;

class Db {
public:
    using Row = QJsonObject;
    /// Marmalade's data, in its newest form. Throws a Problem when it can't be opened.
    static Db open();

    QList<Row> rows(const char *sql, const QVariantList &values = {}) const;
    std::optional<Row> row(const char *sql, const QVariantList &values = {}) const;
    /// How many rows it changed.
    int run(const char *sql, const QVariantList &values = {}) const;
    void script(const QByteArray &sql) const;
    qint64 lastId() const;
    sqlite3 *raw() const { return m_db.get(); }

private:
    struct Close {
        void operator()(sqlite3 *db) const;
    };
    Db(const QString &path, const QString &key);
    static void encrypt(const QString &path, const QString &key);
    QJsonObject counts() const;
    void migrate() const;
    std::unique_ptr<sqlite3, Close> m_db;
};

/// Changes that all happen or none do.
class Together {
public:
    explicit Together(const Db &db) : m_db(db) { m_db.script("BEGIN IMMEDIATE"); }
    ~Together()
    {
        if (!m_done)
            try {
                m_db.script("ROLLBACK");
            } catch (...) { // it already ended by itself
            }
    }
    Together(const Together &) = delete;
    Together &operator=(const Together &) = delete;
    void keep()
    {
        m_db.script("COMMIT");
        m_done = true;
    }

private:
    const Db &m_db;
    bool m_done = false;
};
