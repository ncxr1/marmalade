// SPDX-License-Identifier: AGPL-3.0-or-later
// What the screens need from the text and PDF code.
#pragma once

#include <QObject>
#include <QQuickTextDocument>
#include <QVariant>
#include <qqmlregistration.h>

class Writer : public QObject {
    Q_OBJECT
    QML_ELEMENT
    QML_SINGLETON

public:
    /// An answer as parts to show: text as HTML, tables, and lines of facts.
    Q_INVOKABLE QVariantMap read(const QString &text, bool live, const QVariantMap &colors) const;
    Q_INVOKABLE bool hasTable(const QString &text) const;
    /// The titles of the charts that the text has a place for, in small letters.
    Q_INVOKABLE QStringList charts(const QString &text) const;
    /// How wide each column of a table should be to fill the width without cutting anything.
    Q_INVOKABLE QVariantList columns(const QStringList &head, const QVariantList &rows, const QVariantList &right, double width,
                                     int size) const;
    /// Which rows of a table to show, in order: those with every word of the search, sorted by a column (-1 for as they came).
    /// The values are what the cells were made from. Without them their words are read.
    Q_INVOKABLE QVariantList arrange(const QVariantList &rows, const QVariantList &values, int column, bool down, const QString &search) const;
    /// The words of a cell, without its looks.
    Q_INVOKABLE QString plain(const QString &html) const;
    Q_INVOKABLE QString cell(const QVariant &value, const QString &unit) const;
    Q_INVOKABLE QString money(double value, const QString &currency, int digits) const;
    Q_INVOKABLE QString percent(double rate, int digits, bool sign) const;
    Q_INVOKABLE QString number(double value, int digits) const;
    Q_INVOKABLE QString fact(const QVariant &value, const QString &unit, const QString &currency) const;
    /// A day as "Dec 31, 2026", or a month as "Dec 2026".
    Q_INVOKABLE QString date(const QString &iso) const;
    /// Saves a table in Downloads. Gives the file's path, or the problem.
    Q_INVOKABLE QVariantMap saveCsv(const QString &name, const QVariantList &rows) const;
    Q_INVOKABLE void tidy(QQuickTextDocument *document) const;
    Q_INVOKABLE void copy(const QString &text) const;
    /// Saves it in Downloads. Gives the file's path, or the problem.
    Q_INVOKABLE QVariantMap savePdf(const QString &title, const QString &content, const QString &created, const QVariantList &charts,
                                    const QStringList &figures) const;
    Q_INVOKABLE bool openPdf(const QString &path) const;
};
