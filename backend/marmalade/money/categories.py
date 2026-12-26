# SPDX-License-Identifier: AGPL-3.0-or-later
"""Turning a bank's description into a merchant and a category, by rules on this computer."""

import re

INCOME = "Income"
TRANSFER = "Transfers"
OTHER = "Other"

CATEGORIES = [
    INCOME,
    "Housing",
    "Utilities",
    "Groceries",
    "Dining",
    "Transport",
    "Shopping",
    "Health",
    "Insurance",
    "Entertainment",
    "Subscriptions",
    "Travel",
    "Education",
    "Gifts and donations",
    "Cash",
    "Fees and interest",
    "Taxes",
    "Investments",
    TRANSFER,
    OTHER,
]

NOT_SPENDING = {INCOME, TRANSFER, "Investments"}

# First match wins, so the narrow patterns come before the broad ones.
RULES: list[tuple[str, str]] = [
    (
        TRANSFER,
        r"\b(online|internal|account|acct|funds|mobile|web|ach|wire)? ?transfer\b|\bxfer\b|"
        r"payment[ -]*(thank you|received)|thank you[ -]*payment|"
        # Autopay is only a way of paying: it is a transfer when a card or loan is being paid.
        r"\b(card|crd|bank|loan|lending|credit|financ(e|ial))\b.*\bauto ?pay\b|"
        r"\bauto ?pay\b.*\b(card|crd|bank|loan|lending|credit|financ(e|ial))\b|"
        r"\b(credit card|card|crd|epay|e-payment) (pmt|pymt|payment)\b|"
        r"\b(chase|amex|american express|citi|capital one|discover|barclays?)\b.*\b(pmt|pymt|epay|"
        r"payment|auto ?pay)\b|\bpayment to .*(card|visa|mastercard)\b",
    ),
    ("Taxes", r"\birs\b|\btax(es)? (pmt|pymt|payment)\b|usataxpymt|franchise tax|dept of revenue"),
    (
        "Fees and interest",
        r"\b(overdraft|maintenance|service|late|atm|foreign transaction|annual|wire) (fee|charge)|"
        r"interest charge|\bnsf\b|finance charge",
    ),
    ("Cash", r"\batm\b|cash withdrawal|cash advance|withdrawal at"),
    (
        "Investments",
        r"\b(vanguard|fidelity|schwab|robinhood|e\*?trade|coinbase|betterment|wealthfront|acorns|"
        r"m1 finance|webull)\b",
    ),
    (
        "Housing",
        r"\brent\b|\bmortgage\b|\bapartments?\b|\bproperty m(gmt|anagement)\b|\bhoa\b|\blease\b|"
        r"home depot|\blowe'?s\b|ace hardware",
    ),
    (
        "Utilities",
        r"\b(electric|power|energy|water|sewer|utilit(y|ies)|gas co|natural gas|comcast|xfinity|"
        r"spectrum|verizon|t-?mobile|at&?t|internet|broadband|cox comm|pg&?e|con ?ed|duke energy|"
        r"mint mobile|google fi|visible|cricket wireless|boost mobile|us mobile|tracfone|"
        r"total wireless|simple mobile|straight talk|consumer cellular|waste)\b",
    ),
    (
        "Subscriptions",
        r"\b(netflix|spotify|hulu|disney\+?|hbo|max\.com|paramount|youtube premium|apple\.com/bill|"
        r"itunes|icloud|audible|patreon|substack|adobe|dropbox|openai|chatgpt|anthropic|claude|"
        r"github|uber[ *]*one|google (one|storage)|microsoft\*?|nytimes|new york times|"
        r"amazon prime|prime video|peacock|crunchyroll|notion|1password|nordvpn|gym|"
        r"planet fitness|membership)\b",
    ),
    (
        "Groceries",
        r"\b(grocery|groceries|supermarket|market basket|whole ?foods|wholefds|trader joe'?s?|"
        r"kroger|safeway|publix|aldi|lidl|wegmans|h-?e-?b|meijer|albertsons|sprouts|costco|"
        r"sam'?s club|food lion|giant|stop & shop|shoprite|hy-?vee|winco|instacart|piggly)\b",
    ),
    (
        "Dining",
        r"\b(restaurant|cafe|coffee|starbucks|dunkin|mcdonald'?s?|chipotle|subway|pizza|burger|"
        r"taco|sushi|grill|kitchen|bakery|bar|pub|brewery|diner|deli|doordash|uber[ *]*eats|"
        r"grubhub|"
        r"wendy'?s|chick-?fil-?a|panera|panda express|kfc|domino'?s|popeyes|five guys|sweetgreen|"
        r"ramen|bbq|bistro|eatery|tst)\b",
    ),
    (
        "Travel",
        r"\b(airlines?|airways|delta air|united air|southwest|jetblue|hotel|marriott|hilton|hyatt|"
        r"airbnb|vrbo|expedia|booking\.com|motel|amtrak|hertz|avis|enterprise rent|tsa)\b",
    ),
    (
        "Transport",
        r"\b(uber|lyft|shell|exxon|mobil|chevron|bp|sunoco|texaco|citgo|gas station|fuel|parking|"
        r"toll|transit|metro|mta|bart|train|wawa|speedway|circle k|7-?eleven|jiffy|autozone|"
        r"o'?reilly|car wash|dmv|ez ?pass|valero|marathon|quiktrip|qt)\b",
    ),
    (
        "Insurance",
        r"\b(insurance|geico|progressive|state farm|allstate|liberty mutual|usaa|lemonade|"
        r"metlife)\b",
    ),
    (
        "Health",
        r"\b(pharmacy|cvs|walgreens|rite aid|doctor|dental|dentist|medical|clinic|hospital|health|"
        r"optical|vision|therapy|labcorp|quest diagnostics)\b",
    ),
    (
        "Education",
        r"\b(tuition|university|college|school|coursera|udemy|student loan|navient|nelnet|"
        r"textbook)\b",
    ),
    (
        "Gifts and donations",
        r"\b(donation|charity|red cross|church|gofundme|unicef|foundation|goodwill)\b",
    ),
    (
        "Entertainment",
        r"\b(steam|playstation|xbox|nintendo|cinema|theat(er|re)|amc|regal|ticketmaster|stubhub|"
        r"concert|museum|bowling|twitch|epic games|eventbrite)\b",
    ),
    (
        "Shopping",
        r"\b(amazon|amzn|target|walmart|wal-mart|best buy|ebay|etsy|ikea|macy'?s|nordstrom|kohl'?s|"
        r"tj ?maxx|marshalls|old navy|gap|nike|adidas|apple store|sephora|ulta|petsmart|petco|"
        r"chewy|wayfair|dollar (tree|general)|staples|h&m|uniqlo|zara|temu|shein)\b",
    ),
]
COMPILED = [(category, re.compile(pattern, re.IGNORECASE)) for category, pattern in RULES]
AUTOPAY = re.compile(r"\bauto ?pay\b", re.IGNORECASE)

INCOME_WORDS = re.compile(
    r"payroll|salary|direct dep|\bdir dep\b|paycheck|\bdividend|interest (paid|earned|payment)|"
    r"\bssa\b|social security|tax ref|unemployment",
    re.IGNORECASE,
)

NOISE = re.compile(
    r"^(pos|debit|purchase|checkcard|check card|recurring|ach|visa|dbt|crd|card purchase|"
    r"withdrawal|payment to|web|ppd|authorized on|external|electronic|"
    r"apl ?pay|apple pay|gpay|google pay)\b[ :\-]*",
    re.IGNORECASE,
)
PROCESSORS = re.compile(r"^(sq|tst|sp|py|paypal|pp|zelle|venmo|ic|dd)\s*\*+\s*", re.I)


def merchant_of(description: str) -> str:
    """A stable, readable merchant name: 'SQ *BLUE BOTTLE 0412 OAKLAND CA' is 'Blue Bottle'."""
    text = " ".join(description.split())
    previous = None
    while text and text != previous:
        previous = text
        text = PROCESSORS.sub("", NOISE.sub("", text)).strip()
    text = re.sub(r"\b\d{1,2}/\d{1,2}(/\d{2,4})?\b", " ", text)  # dates
    # Everything from a store number, phone number or reference on is about the branch.
    text = re.split(r"\s+(?:#\s*\d+|\d{3}-\d{3,4}|x{2,}\d+|(?=\S*\d{4,})\S+)", text)[0]
    text = re.split(r"\*(?=\S*\d)", text)[0]
    text = re.sub(r"\s+\d{2,}\b.*$", "", text)
    text = re.sub(r"\.com\b", "", text, flags=re.IGNORECASE)
    text = re.sub(r"[*_]+", " ", text).strip(" -.,#:;")
    text = " ".join(text.split()) or " ".join(description.split())
    if text.isupper() or text.islower():
        text = re.sub(r"[A-Za-z]+('[A-Za-z]+)?", lambda m: m[0].capitalize(), text)
    return text[:60]


def categorize(description: str, amount: float, account_kind: str) -> str:
    """A first guess at the category. Rules the user makes come before this."""
    if amount > 0 and account_kind not in ("credit", "loan") and INCOME_WORDS.search(description):
        return INCOME
    if amount > 0 and account_kind in ("credit", "loan") and AUTOPAY.search(description):
        return TRANSFER  # the card or loan being paid off
    for category, pattern in COMPILED:
        if pattern.search(description):
            return category  # money back from a shop lowers what was spent there
    if amount > 0 and account_kind in ("cash", "savings"):
        return INCOME
    if account_kind == "loan" and amount > 0:
        return TRANSFER
    return OTHER
