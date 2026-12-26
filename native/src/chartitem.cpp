// SPDX-License-Identifier: AGPL-3.0-or-later
#include "chartitem.h"

#include <QGuiApplication>
#include <QPainter>

#include "format.h"

using namespace Qt::StringLiterals;

ChartItem::ChartItem(QQuickItem *parent) : QQuickPaintedItem(parent) { setAntialiasing(true); }

ChartColors ChartItem::colorsFrom(const QVariantMap &map)
{
    const auto color = [&](const QString &name) { return map[name].value<QColor>(); };
    ChartColors out{color(u"line"_s), color(u"strong"_s), color(u"dim"_s), color(u"text"_s), color(u"bg"_s), {}};
    for (const QVariant &one : map[u"series"_s].toList())
        out.series << QColor(one.toString());
    return out;
}

void ChartItem::paint(QPainter *painter) { m_chart.paint(*painter, width(), QGuiApplication::font(), m_ink, m_at); }

void ChartItem::resize()
{
    if (width() > 0)
        setImplicitHeight(m_chart.heightFor(width(), QGuiApplication::font()));
    update();
}

void ChartItem::setView(const QVariantMap &view)
{
    m_view = view;
    m_chart = Chart::from(view);
    resize();
    emit changed();
}

void ChartItem::setColors(const QVariantMap &colors)
{
    m_colors = colors;
    m_ink = colorsFrom(colors);
    update();
    emit changed();
}

void ChartItem::setAt(int at)
{
    if (at == m_at)
        return;
    m_at = at;
    update();
    emit changed();
}

void ChartItem::geometryChange(const QRectF &now, const QRectF &before)
{
    QQuickPaintedItem::geometryChange(now, before);
    if (now.width() != before.width())
        resize();
}

int ChartItem::indexAt(double x) const { return m_chart.isEmpty() ? -1 : m_chart.indexAt(x, width()); }
double ChartItem::xOf(int index) const { return m_chart.xOf(index, width()); }

QVariantMap ChartItem::tip(int index) const
{
    if (index < 0 || index >= m_chart.labels.size())
        return {};
    QVariantList rows;
    for (qsizetype n = 0; n < m_chart.series.size(); ++n) {
        const auto &series = m_chart.series[n];
        rows << QVariantMap{{u"name"_s, m_chart.series.size() > 1 ? series.name : QString()},
                            {u"value"_s, m_chart.amount(series.values.value(index, 0))},
                            {u"color"_s, m_ink.series.value(n % 8)}};
    }
    return {{u"label"_s, format::label(m_chart.labels[index]) + (m_chart.partial && index == m_chart.labels.size() - 1 ? u" so far"_s : QString())}, {u"rows"_s, rows}};
}
