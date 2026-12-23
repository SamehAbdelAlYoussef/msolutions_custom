import re

from odoo.addons.phone_validation.tools import phone_validation
from odoo.exceptions import UserError

ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


def whatsapp_number(phone, country=None):
    """"050 123 4567" with Saudi Arabia -> "+966501234567", or False.

    Odoo checks numbers with the Python package phonenumbers, which is optional:
    without it Odoo returns what was typed. So the form is made here first.
    """
    text = (phone or "").translate(ARABIC_DIGITS).strip()
    if re.search(r"[^\d\s()+./\-]", text):
        return False
    digits = re.sub(r"\D", "", text)
    if text.startswith("+"):
        number = digits
    elif digits.startswith("00"):
        number = digits[2:]
    elif country and country.phone_code:
        code = str(country.phone_code)
        number = digits if digits.startswith(code) and len(digits) >= len(code) + 8 else code + digits.lstrip("0")
    else:
        return False
    if not re.fullmatch(r"[1-9]\d{8,14}", number):
        return False
    try:
        return phone_validation.phone_format("+" + number, None, None, force_format="E164")
    except UserError:
        return False
