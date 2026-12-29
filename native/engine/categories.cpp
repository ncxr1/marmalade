// SPDX-License-Identifier: AGPL-3.0-or-later
#include "categories.h"

#include <QRegularExpression>

using namespace Qt::StringLiterals;

namespace {

QRegularExpression pattern(const QString &what, QRegularExpression::PatternOptions options = QRegularExpression::CaseInsensitiveOption)
{
    return QRegularExpression(what, options | QRegularExpression::UseUnicodePropertiesOption);
}

struct Rule {
    QString category;
    QRegularExpression pattern;
};

/// First match wins, so the narrow patterns come before the broad ones.
const QList<Rule> &rules()
{
    static const std::pair<const char *, const char *> written[] = {
        // In Transfers, autopay is only a way of paying: it is one when a card or loan is being paid.
        {"Transfers",
         R"rx(\b(online|internal|account|acct|funds|mobile|web|ach|wire)? ?transfer\b|\bxfer\b|payment[ -]*(thank you)rx"
         R"rx(|received)|thank you[ -]*payment|\b(card|crd|bank|loan|lending|credit|financ(e|ial))\b.*\bauto ?pay\b)rx"
         R"rx(|\bauto ?pay\b.*\b(card|crd|bank|loan|lending|credit|financ(e|ial))\b|\b(credit card|card|crd|epay)rx"
         R"rx(|e-payment) (pmt|pymt|payment)\b|\b(chase|amex|american express|citi|capital one|discover)rx"
         R"rx(|barclays?)\b.*\b(pmt|pymt|epay|payment|auto ?pay)\b|\bpayment to .*(card|visa|mastercard)\b)rx"},
        {"Taxes",
         R"rx(\birs\b|\btax(es)? (pmt|pymt|payment)\b|usataxpymt|franchise tax|dept of revenue)rx"},
        {"Fees and interest",
         R"rx(\b(overdraft|maintenance|service|late|atm|foreign transaction|annual|wire) (fee|charge)|interest charge)rx"
         R"rx(|\bnsf\b|finance charge)rx"},
        {"Cash",
         R"rx(\batm\b|cash withdrawal|cash advance|withdrawal at)rx"},
        {"Investments",
         R"rx(\b(vanguard|fidelity|schwab|robinhood|e\*?trade|coinbase|betterment|wealthfront|acorns|m1 finance)rx"
         R"rx(|webull)\b)rx"},
        {"Housing",
         R"rx(\brent\b|\bmortgage\b|\bapartments?\b|\bproperty m(gmt|anagement)\b|\bhoa\b|\blease\b|home depot)rx"
         R"rx(|\blowe'?s\b|ace hardware)rx"},
        {"Utilities",
         R"rx(\b(electric|power|energy|water|sewer|utilit(y|ies)|gas co|natural gas|comcast|xfinity|spectrum|verizon)rx"
         R"rx(|t-?mobile|at&?t|internet|broadband|cox comm|pg&?e|con ?ed|duke energy|mint mobile|google fi|visible)rx"
         R"rx(|cricket wireless|boost mobile|us mobile|tracfone|total wireless|simple mobile|straight talk)rx"
         R"rx(|consumer cellular|waste)\b)rx"},
        {"Subscriptions",
         R"rx(\b(netflix|spotify|hulu|disney\+?|hbo|max\.com|paramount|youtube premium|apple\.com/bill|itunes|icloud)rx"
         R"rx(|audible|patreon|substack|adobe|dropbox|openai|chatgpt|anthropic|claude|github|uber[ *]*one|google (one)rx"
         R"rx(|storage)|microsoft\*?|nytimes|new york times|amazon prime|prime video|peacock|crunchyroll|notion)rx"
         R"rx(|1password|nordvpn|gym|planet fitness|membership)\b)rx"},
        {"Groceries",
         R"rx(\b(grocery|groceries|supermarket|market basket|whole ?foods|wholefds|trader joe'?s?|kroger|safeway|publix)rx"
         R"rx(|aldi|lidl|wegmans|h-?e-?b|meijer|albertsons|sprouts|costco|sam'?s club|food lion|giant|stop & shop)rx"
         R"rx(|shoprite|hy-?vee|winco|instacart|piggly)\b)rx"},
        {"Dining",
         R"rx(\b(restaurant|cafe|coffee|starbucks|dunkin|mcdonald'?s?|chipotle|subway|pizza|burger|taco|sushi|grill)rx"
         R"rx(|kitchen|bakery|bar|pub|brewery|diner|deli|doordash|uber[ *]*eats|grubhub|wendy'?s|chick-?fil-?a|panera)rx"
         R"rx(|panda express|kfc|domino'?s|popeyes|five guys|sweetgreen|ramen|bbq|bistro|eatery|tst)\b)rx"},
        {"Travel",
         R"rx(\b(airlines?|airways|delta air|united air|southwest|jetblue|hotel|marriott|hilton|hyatt|airbnb|vrbo)rx"
         R"rx(|expedia|booking\.com|motel|amtrak|hertz|avis|enterprise rent|tsa)\b)rx"},
        {"Transport",
         R"rx(\b(uber|lyft|shell|exxon|mobil|chevron|bp|sunoco|texaco|citgo|gas station|fuel|parking|toll|transit|metro)rx"
         R"rx(|mta|bart|train|wawa|speedway|circle k|7-?eleven|jiffy|autozone|o'?reilly|car wash|dmv|ez ?pass|valero)rx"
         R"rx(|marathon|quiktrip|qt)\b)rx"},
        {"Insurance",
         R"rx(\b(insurance|geico|progressive|state farm|allstate|liberty mutual|usaa|lemonade|metlife)\b)rx"},
        {"Health",
         R"rx(\b(pharmacy|cvs|walgreens|rite aid|doctor|dental|dentist|medical|clinic|hospital|health|optical|vision)rx"
         R"rx(|therapy|labcorp|quest diagnostics)\b)rx"},
        {"Education",
         R"rx(\b(tuition|university|college|school|coursera|udemy|student loan|navient|nelnet|textbook)\b)rx"},
        {"Gifts and donations",
         R"rx(\b(donation|charity|red cross|church|gofundme|unicef|foundation|goodwill)\b)rx"},
        {"Entertainment",
         R"rx(\b(steam|playstation|xbox|nintendo|cinema|theat(er|re)|amc|regal|ticketmaster|stubhub|concert|museum)rx"
         R"rx(|bowling|twitch|epic games|eventbrite)\b)rx"},
        {"Shopping",
         R"rx(\b(amazon|amzn|target|walmart|wal-mart|best buy|ebay|etsy|ikea|macy'?s|nordstrom|kohl'?s|tj ?maxx)rx"
         R"rx(|marshalls|old navy|gap|nike|adidas|apple store|sephora|ulta|petsmart|petco|chewy|wayfair|dollar (tree)rx"
         R"rx(|general)|staples|h&m|uniqlo|zara|temu|shein)\b)rx"},
    };
    static const QList<Rule> all = [] {
        QList<Rule> made;
        for (const auto &[category, what] : written)
            made << Rule{QString::fromLatin1(category), pattern(QString::fromLatin1(what))};
        return made;
    }();
    return all;
}

} // namespace

const QStringList &Categories::all()
{
    static const QStringList names{INCOME, u"Housing"_s, u"Utilities"_s, u"Groceries"_s, u"Dining"_s, u"Transport"_s, u"Shopping"_s,
                                   u"Health"_s, u"Insurance"_s, u"Entertainment"_s, u"Subscriptions"_s, u"Travel"_s, u"Education"_s,
                                   u"Gifts and donations"_s, u"Cash"_s, u"Fees and interest"_s, u"Taxes"_s, u"Investments"_s, TRANSFER, OTHER};
    return names;
}

QString Categories::merchantOf(const QString &description)
{
    static const QRegularExpression
        noise = pattern(u"^(pos|debit|purchase|checkcard|check card|recurring|ach|visa|dbt|crd|card purchase|withdrawal|payment to|web|ppd|"
                        "authorized on|external|electronic|apl ?pay|apple pay|gpay|google pay)\\b[ :\\-]*"_s),
        processors = pattern(uR"(^(sq|tst|sp|py|paypal|pp|zelle|venmo|ic|dd)\s*\*+\s*)"_s), days = pattern(uR"(\b\d{1,2}/\d{1,2}(/\d{2,4})?\b)"_s, {}),
        branch = pattern(uR"(\s+(?:#\s*\d+|\d{3}-\d{3,4}|x{2,}\d+|(?=\S*\d{4,})\S+))"_s, {}), reference = pattern(uR"(\*(?=\S*\d))"_s, {}),
        number = pattern(uR"(\s+\d{2,}\b.*$)"_s, {}), com = pattern(uR"(\.com\b)"_s), marks = pattern(u"[*_]+"_s, {}),
        ends = pattern(uR"(^[ \-.,#:;]+|[ \-.,#:;]+$)"_s, {}), word = pattern(u"[A-Za-z]+('[A-Za-z]+)?"_s, {});
    const QString whole = description.simplified();
    QString text = whole, before;
    while (!text.isEmpty() && text != before) {
        before = text;
        text = text.remove(noise).remove(processors).trimmed();
    }
    text.replace(days, u" "_s);
    // Everything from a store number, phone number or reference on is about the branch.
    if (const auto found = branch.match(text); found.hasMatch())
        text.truncate(found.capturedStart());
    if (const auto found = reference.match(text); found.hasMatch())
        text.truncate(found.capturedStart());
    text = text.remove(number).remove(com).replace(marks, u" "_s).remove(ends).simplified();
    if (text.isEmpty())
        text = whole;
    if (text != text.toLower() ? text == text.toUpper() : text != text.toUpper()) {
        QList<std::pair<qsizetype, qsizetype>> words;
        for (const auto &found : word.globalMatch(text))
            words << std::pair{found.capturedStart(), found.capturedLength()};
        for (const auto &[at, length] : std::as_const(words))
            text.replace(at, length, text.at(at).toUpper() + text.sliced(at + 1, length - 1).toLower());
    }
    return text.left(60);
}

QString Categories::guess(const QString &description, double amount, const QString &accountKind)
{
    static const QRegularExpression autopay = pattern(uR"(\bauto ?pay\b)"_s),
                                    income = pattern(uR"(payroll|salary|direct dep|\bdir dep\b|paycheck|\bdividend|interest (paid|earned|payment)|)"_s
                                                     uR"(\bssa\b|social security|tax ref|unemployment)"_s);
    const bool debt = accountKind == u"credit" || accountKind == u"loan";
    if (amount > 0 && !debt && income.match(description).hasMatch())
        return INCOME;
    if (amount > 0 && debt && autopay.match(description).hasMatch())
        return TRANSFER; // the card or loan being paid off
    for (const Rule &rule : rules())
        if (rule.pattern.match(description).hasMatch())
            return rule.category; // money back from a shop lowers what was spent there
    if (amount > 0 && (accountKind == u"cash" || accountKind == u"savings"))
        return INCOME;
    return accountKind == u"loan" && amount > 0 ? TRANSFER : OTHER;
}
