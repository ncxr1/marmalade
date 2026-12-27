// SPDX-License-Identifier: AGPL-3.0-or-later
// Reads the markdown that models write: headings, lists, tables, quotes, code and links.
#pragma once

#include <QList>
#include <QString>
#include <QStringList>
#include <vector>

namespace md {

struct Block;

struct Item {
    QString text;
    std::vector<Block> inside; // what is indented under it
};

struct Block {
    enum Kind { Heading, Code, Table, Rule, Quote, List, Chart, Paragraph };
    Kind kind = Paragraph;
    QString text; // of a chart, its title
    int level = 0; // of a heading
    QStringList head;
    QList<QStringList> rows;
    QList<bool> right; // the columns with numbers
    bool ordered = false;
    int start = 1;
    std::vector<Item> items;
};
using Blocks = std::vector<Block>;

struct Section {
    QString number;
    QString title;
    Blocks blocks;
};

/// An answer. One with a title and several parts is a report, which gets a layout of its own.
struct Document {
    bool report = false;
    QString title;
    QString subtitle;
    Blocks lead; // before the first section, or everything if it isn't a report
    QList<Section> sections;
};

struct Fact {
    QString label;
    QString value;
    QString note; // what was in brackets after it
};

struct Link {
    QString label;
    QString url;
};

struct Look {
    QString link;
    QString dim;
    QString soft; // behind code
    int size = 16;
};

Blocks parse(const QString &source);
Document read(const QString &source, bool live = false);
/// "Price: $5 | Yield: 2% | Beta: 1.1" as separate facts. Empty if the text isn't a line of facts.
QList<Fact> facts(const QString &text);
QList<Link> links(const QString &source);
QString plain(const QString &text);
QString inlineHtml(const QString &text, const Look &look);
QString html(const Blocks &blocks, const Look &look);
/// Closes bold text that is still being written, so that its stars never show.
QString closeBold(const QString &text);

} // namespace md
