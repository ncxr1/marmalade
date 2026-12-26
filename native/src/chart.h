// SPDX-License-Identifier: AGPL-3.0-or-later
// Draws a chart. The same code draws it on screen and in a PDF.
#pragma once

#include <QColor>
#include <QFont>
#include <QList>
#include <QString>
#include <QStringList>
#include <QVariantMap>

class QPainter;

struct ChartColors {
    QColor line, strong, dim, text, back;
    QList<QColor> series;
};

struct Chart {
    struct Series {
        QString name;
        QList<double> values;
    };
    QString kind; // bar, line or stacked
    QString title;
    QString unit;
    QStringList labels;
    QList<Series> series;
    QString currency = QStringLiteral("USD");
    bool hidden = false; // the amounts
    bool partial = false; // the last bar is a period that isn't over

    static Chart from(const QVariantMap &view);
    bool isEmpty() const { return labels.isEmpty() || series.isEmpty(); }
    double heightFor(double width, const QFont &font) const;
    void paint(QPainter &painter, double width, const QFont &font, const ChartColors &colors, int at = -1) const;
    QString amount(double value) const; // in words, or dots when hidden
    int indexAt(double x, double width) const;
    double xOf(int index, double width) const;

private:
    double value(const Series &s, int i) const { return s.values.value(i, 0); }
    bool lying(double width, const QFont &font) const; // names too long to stand side by side
    double legend(double width, const QFont &font, QPainter *painter, const ChartColors *colors) const;
    void paintLying(QPainter &painter, double top, double width, const QFont &font, const ChartColors &colors) const;
    std::pair<double, double> range() const;
    QString shortLabel(int i) const;
    double widest(const QFont &font) const;
};
