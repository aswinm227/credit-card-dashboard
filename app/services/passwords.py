"""Builds candidate PDF passwords from a bank profile. Passwords are never logged."""
import json
import re

from ..models import BankProfile
from ..security import crypto

HELP = {
    "name": "Cardholder name as entered (e.g. RAHUL SHARMA)",
    "name4": "First 4 letters of the name",
    "name5": "First 5 letters of the name",
    "dob_ddmm": "Date of birth as DDMM",
    "dob_ddmmyyyy": "Date of birth as DDMMYYYY",
    "dob_ddmmyy": "Date of birth as DDMMYY",
    "pan": "PAN number",
    "mobile": "Registered mobile number",
    "mobile4": "Last 4 digits of the mobile number",
    "card_last4": "Last 4 digits of the card (the matching card, when known)",
}


def get_vars(bank: BankProfile) -> dict:
    if not bank.password_vars_enc:
        return {}
    try:
        return json.loads(crypto.decrypt(bank.password_vars_enc))
    except ValueError:
        return {}


def _expand_vars(vars_: dict, card_last4: str = "") -> dict:
    name = re.sub(r"[^A-Za-z]", "", vars_.get("name", ""))
    dob = re.sub(r"\D", "", vars_.get("dob", ""))  # DDMMYYYY
    mobile = re.sub(r"\D", "", vars_.get("mobile", ""))
    return {
        "name": vars_.get("name", ""), "name4": name[:4], "name5": name[:5],
        "dob_ddmm": dob[:4], "dob_ddmmyyyy": dob[:8],
        "dob_ddmmyy": dob[:4] + dob[6:8] if len(dob) >= 8 else "",
        "pan": vars_.get("pan", ""), "mobile": mobile, "mobile4": mobile[-4:],
        "card_last4": card_last4,
    }


def render_template(template: str, vars_: dict, card_last4: str = "") -> str | None:
    """{name4|upper}{dob_ddmm}. Returns None if a referenced value is empty/unknown."""
    values = _expand_vars(vars_, card_last4)
    missing = False

    def sub(m):
        nonlocal missing
        key, _, mod = m.group(1).partition("|")
        val = values.get(key.strip(), "")
        if not val:
            missing = True
        mod = mod.strip()
        return val.upper() if mod == "upper" else val.lower() if mod == "lower" else val

    out = re.sub(r"\{([^{}]+)\}", sub, template)
    return None if missing or not out else out


def candidates(bank: BankProfile | None, card_last4s: list[str] | None = None) -> list[str]:
    if bank is None:
        return []
    out: list[str] = []
    if bank.password_mode == "fixed" and bank.password_enc:
        try:
            out.append(crypto.decrypt(bank.password_enc))
        except ValueError:
            pass
    elif bank.password_mode == "template" and bank.password_template:
        vars_ = get_vars(bank)
        for l4 in (card_last4s or [""]):
            pw = render_template(bank.password_template, vars_, l4)
            if pw:
                out.append(pw)
    return list(dict.fromkeys(out))
