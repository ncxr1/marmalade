// SPDX-License-Identifier: AGPL-3.0-or-later
#include "chart.h"

#include <QFontMetricsF>
#include <QPainter>
#include <QPainterPath>
#include <QRegularExpression>
#include <algorithm>
#include <cmath>

#include "format.h"

using namespace Qt::StringLiterals;

namespace {

constexpr double LEFT = 52, RIGHT = 12, TOP = 10, BOTTOM = 24, PLOT = 190;
constexpr int MOST = 8; // series. Past that the smallest are added together

QFont small(const QFont &font)
{
    QFont out = font;
    out.setPixelSize(std::max(9, font.pixelSize() * 6 / 7));
    return out;
}

/// A bar with a rounded end away from the baseline and a square one on it.
QPainterPath barPath(const QRectF &r, bool down, bool round)
{
    const double c = round ? std::min({4.0, r.width() / 2, r.height()}) : 0;
    QPainterPath path;
    path.setFillRule(Qt::WindingFill);
    path.addRoundedRect(r, c, c);
    if (c > 0)
        path.addRect(QRectF(r.x(), down ? r.y() : r.y() + c, r.width(), r.height() - c));
    return path;
}

} // namespace

Chart Chart::from(const QVariantMap &view)
{
    Chart chart{view[u"chart"_s].toString(), view[u"title"_s].toString(), view[u"unit"_s].toString(),
                view[u"labels"_s].toStringList(), {}};
    for (const QVariant &one : view[u"series"_s].toList()) {
        const QVariantMap map = one.toMap();
        Series series{map[u"name"_s].toString(), {}};
        for (const QVariant &v : map[u"values"_s].toList())
            series.values << v.toDouble();
        chart.series << series;
    }
    chart.currency = view.value(u"currency"_s, chart.currency).toString();
    chart.hidden = view[u"hidden"_s].toBool() && chart.unit == u"money";
    chart.partial = view[u"partial"_s].toBool();
    if (chart.series.size() > MOST) {
        const auto size = [](const Series &s) {
            double sum = 0;
            for (const double v : s.values)
                sum += std::abs(v);
            return sum;
        };
        std::stable_sort(chart.series.begin(), chart.series.end(),
                         [&](const Series &a, const Series &b) { return size(a) > size(b); });
        Series other{u"Other"_s, QList<double>(chart.labels.size(), 0)};
        while (chart.series.size() >= MOST) {
            const Series last = chart.series.takeLast();
            for (qsizetype i = 0; i < other.values.size(); ++i)
                other.values[i] += last.values.value(i, 0);
        }
        chart.series << other;
    }
    return chart;
}

QString Chart::shortLabel(int i) const
{
    static const QRegularExpression month(u"^[A-Z][a-z]{2} \\d{4}$"_s);
    if (labels[i].size() == 10 && labels[i][4] == u'-')
        return format::shortDate(labels[i]);
    const QString name = format::label(labels[i]);
    if (month.match(name).hasMatch())
        return name.left(3);
    return name.size() > 14 ? name.left(13) + u'…' : name;
}

double Chart::widest(const QFont &font) const
{
    const QFontMetricsF metrics(small(font));
    double most = 0;
    for (int i = 0; i < labels.size(); ++i)
        most = std::max(most, metrics.horizontalAdvance(shortLabel(i)));
    return most + 14;
}

bool Chart::lying(double width, const QFont &font) const
{
    static const QRegularExpression time(u"\\d|^(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)"_s,
                                         QRegularExpression::CaseInsensitiveOption);
    if (kind == u"line" || std::ranges::all_of(labels, [&](const QString &l) { return time.match(l).hasMatch(); }))
        return false;
    return format::spaced(int(labels.size()), width - LEFT - RIGHT, widest(font)).size() < labels.size();
}

std::pair<double, double> Chart::range() const
{
    double low = kind == u"line" ? INFINITY : 0;
    double high = kind == u"line" ? -INFINITY : 0;
    for (int i = 0; i < labels.size(); ++i) {
        double up = 0, down = 0;
        for (const Series &s : series) {
            const double v = value(s, i);
            if (kind == u"stacked") {
                (v > 0 ? up : down) += v;
            } else {
                low = std::min(low, v);
                high = std::max(high, v);
            }
        }
        low = std::min(low, kind == u"stacked" ? down : low);
        high = std::max(high, kind == u"stacked" ? up : high);
    }
    return {low, high};
}

double Chart::legend(double width, const QFont &font, QPainter *painter, const ChartColors *colors) const
{
    if (series.size() < 2)
        return 0;
    const QFont f = small(font);
    const QFontMetricsF metrics(f);
    double x = 0, y = 0;
    for (int n = 0; n < series.size(); ++n) {
        const double wide = 14 + metrics.horizontalAdvance(series[n].name) + 18;
        if (x > 0 && x + wide > width) {
            x = 0;
            y += 20;
        }
        if (painter) {
            painter->setPen(Qt::NoPen);
            painter->setBrush(colors->series.value(n % MOST));
            painter->drawRoundedRect(QRectF(x, y + 5, 9, 9), 2, 2);
            painter->setPen(colors->text);
            painter->setFont(f);
            painter->drawText(QPointF(x + 14, y + 14), series[n].name);
        }
        x += wide;
    }
    return y + 26;
}

double Chart::heightFor(double width, const QFont &font) const
{
    const double top = legend(width, font, nullptr, nullptr);
    if (!lying(width, font))
        return top + TOP + PLOT + BOTTOM;
    const qsizetype bars = kind == u"stacked" ? 1 : series.size();
    return top + double(labels.size()) * (double(bars) * 16 + 8);
}

QString Chart::amount(double value) const { return hidden ? u"••••"_s : format::cell(value, unit, currency); }

double Chart::xOf(int index, double width) const
{
    const double inner = width - LEFT - RIGHT;
    const double count = double(labels.size());
    if (kind == u"line")
        return LEFT + (count > 1 ? inner * index / (count - 1) : inner / 2);
    return LEFT + inner / count * (index + 0.5);
}

int Chart::indexAt(double x, double width) const
{
    const double inner = width - LEFT - RIGHT;
    const double count = double(labels.size());
    const double at = kind == u"line" ? std::round((x - LEFT) / inner * (count - 1)) : std::floor((x - LEFT) / (inner / count));
    return int(std::clamp(at, 0.0, count - 1));
}

void Chart::paintLying(QPainter &painter, double top, double width, const QFont &font, const ChartColors &colors) const
{
    const QFont f = small(font);
    const QFontMetricsF metrics(f);
    const auto [low, high] = range();
    const double names = width * 0.32;
    double amounts = 0;
    for (int i = 0; i < labels.size(); ++i) {
        for (const Series &s : series)
            amounts = std::max(amounts, metrics.horizontalAdvance(amount(value(s, i))) + 20);
    }
    const double scale = (width - names - 12 - amounts - 10) / ((high - low) ? high - low : 1);
    const double zero = names + 12 - low * scale;
    double y = top;
    painter.setFont(f);
    for (int i = 0; i < labels.size(); ++i) {
        const bool stacked = kind == u"stacked";
        const double tall = (stacked ? 1 : double(series.size())) * 16;
        painter.setPen(colors.text);
        painter.drawText(QRectF(0, y, names, tall), Qt::AlignLeft | Qt::AlignVCenter,
                         metrics.elidedText(format::label(labels[i]), Qt::ElideRight, names));
        double up = 0, down = 0, total = 0;
        for (int n = 0; n < series.size(); ++n) {
            const double v = value(series[n], i);
            total += v;
            double &from = v < 0 ? down : up;
            const double start = stacked ? from : 0;
            from += v;
            painter.setPen(Qt::NoPen);
            painter.setBrush(colors.series.value(n % MOST));
            const double x = zero + std::min(start, start + v) * scale;
            if (v != 0)
                painter.drawRoundedRect(QRectF(x, y + 2, std::max(1.0, std::abs(v) * scale - (stacked ? 1 : 0)), 12), 2, 2);
            if (!stacked || n == series.size() - 1) {
                const double shown = stacked ? total : v;
                painter.setPen(colors.dim);
                painter.drawText(QRectF(width - amounts, y, amounts, 16), Qt::AlignRight | Qt::AlignVCenter,
                                 amount(shown));
            }
            if (!stacked)
                y += 16;
        }
        y += stacked ? 24 : 8;
    }
}

void Chart::paint(QPainter &painter, double width, const QFont &font, const ChartColors &colors, int at) const
{
    if (isEmpty() || width < 120)
        return;
    painter.setRenderHint(QPainter::Antialiasing);
    const double top = legend(width, font, &painter, &colors);
    if (lying(width, font)) {
        paintLying(painter, top, width, font, colors);
        return;
    }
    const QFont f = small(font);
    const QFontMetricsF metrics(f);
    const int count = int(labels.size());
    const double inner = width - LEFT - RIGHT;
    const auto [least, greatest] = range();
    const QList<double> marks = format::ticks(least, greatest);
    const double low = marks.first(), high = marks.last();
    const auto y = [&](double v) { return top + TOP + PLOT * (1 - (v - low) / ((high - low) ? high - low : 1)); };

    painter.setFont(f);
    for (const double mark : marks) {
        painter.setPen(QPen(mark == 0 ? colors.strong : colors.line, 1));
        painter.drawLine(QPointF(LEFT, y(mark)), QPointF(width - RIGHT, y(mark)));
        painter.setPen(colors.dim);
        painter.drawText(QRectF(0, y(mark) - 8, LEFT - 8, 16), Qt::AlignRight | Qt::AlignVCenter,
                         hidden ? u"••••"_s : format::axis(mark, unit, std::max(std::abs(low), std::abs(high)), currency));
    }
    const double each = widest(font);
    const bool line = kind == u"line";
    for (const int i : format::spaced(count, inner, line ? each * 1.5 : each)) {
        const QString name = shortLabel(i);
        const double wide = metrics.horizontalAdvance(name);
        const double left = std::clamp(xOf(i, width) - wide / 2, line ? LEFT : 0.0, width - (line ? RIGHT : 0) - wide);
        painter.drawText(QPointF(left, top + TOP + PLOT + BOTTOM - 6), name);
    }

    if (line) {
        for (int n = 0; n < series.size(); ++n) {
            QPainterPath path;
            for (int i = 0; i < count; ++i) {
                const QPointF point(xOf(i, width), y(value(series[n], i)));
                i ? path.lineTo(point) : path.moveTo(point);
            }
            const QColor color = colors.series.value(n % MOST);
            if (series.size() == 1) {
                const double base = y(std::clamp(0.0, low, high));
                QPainterPath area = path;
                area.lineTo(xOf(count - 1, width), base);
                area.lineTo(xOf(0, width), base);
                QColor soft = color;
                soft.setAlphaF(0.1F);
                painter.fillPath(area, soft);
            }
            painter.setBrush(Qt::NoBrush);
            painter.setPen(QPen(color, 2, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin));
            painter.drawPath(path);
        }
        if (at >= 0 && at < count) {
            painter.setPen(QPen(colors.dim, 1));
            painter.drawLine(QPointF(xOf(at, width), top + TOP), QPointF(xOf(at, width), top + TOP + PLOT));
            for (int n = 0; n < series.size(); ++n) {
                painter.setPen(QPen(colors.back, 2));
                painter.setBrush(colors.series.value(n % MOST));
                painter.drawEllipse(QPointF(xOf(at, width), y(value(series[n], at))), 4.5, 4.5);
            }
        }
        return;
    }
    const bool stacked = kind == u"stacked";
    const int groups = stacked ? 1 : int(series.size());
    const double bar = std::clamp((inner / count * 0.68 - 2 * (groups - 1)) / groups, 2.0, 24.0);
    painter.setPen(Qt::NoPen);
    for (int i = 0; i < count; ++i) {
        painter.setOpacity((at >= 0 && at != i) || (partial && at != i && i == count - 1) ? 0.45 : 1);
        double up = 0, down = 0;
        int lastUp = -1, lastDown = -1;
        for (int n = 0; n < series.size(); ++n)
            (value(series[n], i) > 0 ? lastUp : lastDown) = value(series[n], i) != 0 ? n : -1;
        for (int n = 0; n < series.size(); ++n) {
            const double v = value(series[n], i);
            if (v == 0)
                continue;
            double &from = v > 0 ? up : down;
            const double start = stacked ? from : 0;
            from += v;
            const double gap = stacked && start != 0 ? 2 : 0;
            const double high2 = std::min(y(start), y(start + v)) + (v < 0 ? gap : 0);
            const double tall = std::max(0.5, std::abs(y(start) - y(start + v)) - gap);
            const double left = xOf(i, width) - (stacked ? bar / 2 : (bar * groups + 2 * (groups - 1)) / 2 - n * (bar + 2));
            const bool end = !stacked || n == (v > 0 ? lastUp : lastDown);
            painter.fillPath(barPath(QRectF(left, high2, bar, tall), v < 0, end), colors.series.value(n % MOST));
        }
    }
    painter.setOpacity(1);
}
