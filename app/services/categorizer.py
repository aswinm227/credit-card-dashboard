from . import settings

DEFAULT_RULES = {
    "Groceries": ["bigbasket", "blinkit", "zepto", "dmart", "grocer", "supermarket", "instamart", "reliance fresh"],
    "Food and Dining": ["swiggy", "zomato", "restaurant", "cafe", "dominos", "mcdonald", "starbucks", "pizza", "kfc"],
    "Fuel": ["petrol", "fuel", "hpcl", "bpcl", "iocl", "indian oil", "shell"],
    "Travel": ["irctc", "makemytrip", "uber", "ola", "indigo", "air india", "airlines", "goibibo", "redbus", "cleartrip"],
    "Utilities": ["electricity", "bescom", "airtel", "jio", "vodafone", "broadband", "gas", "water bill", "tata power"],
    "Entertainment": ["netflix", "spotify", "bookmyshow", "hotstar", "prime video", "youtube", "pvr", "inox"],
    "Healthcare": ["pharmacy", "apollo", "hospital", "clinic", "medplus", "1mg", "pharmeasy", "diagnostic"],
    "Insurance": ["insurance", "lic ", "policybazaar", "premium"],
    "EMI": ["emi", "loan"],
    "Fees and Charges": ["annual fee", "late payment", "finance charge", "igst", "gst", "interest", "membership fee", "fee"],
    "Shopping": ["amazon", "flipkart", "myntra", "ajio", "nykaa", "croma", "reliance digital", "meesho"],
}
DEFAULT_CATEGORY = "Other"


def rules() -> dict:
    return settings.get_json("categories", None) or DEFAULT_RULES


def category_names() -> list[str]:
    return list(rules().keys()) + [DEFAULT_CATEGORY]


def categorize(description: str, emi_info: str = "") -> str:
    low = f"{description} {emi_info}".lower()
    # EMI and fees take precedence over merchant keywords.
    ordered = sorted(rules().items(), key=lambda kv: kv[0] not in ("EMI", "Fees and Charges"))
    for cat, words in ordered:
        if any(w in low for w in words):
            return cat
    return DEFAULT_CATEGORY


def merchant_of(description: str) -> str:
    import re

    d = re.sub(r"\b\d{6,}\b|\*+\w*", " ", description)
    d = re.sub(r"\s+", " ", d).strip(" -/")
    return d.title()[:60]
