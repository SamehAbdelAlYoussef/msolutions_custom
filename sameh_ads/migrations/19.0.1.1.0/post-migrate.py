import base64
import hashlib
import json
from pathlib import Path

from odoo import SUPERUSER_ID, api

FOLDER = Path(__file__).parents[2]
# SHA-1 of the first shipped pictures: (offer, button target) -> (wide, phone)
OLD = {
    ("support", "service"): ("d9da4c81b10c0654190f7790aab121b883cfed98", "579ab5d01236bde21b250f7bdab1b4f7297a385f"),
    ("support-pages", "form"): ("d9da4c81b10c0654190f7790aab121b883cfed98", "579ab5d01236bde21b250f7bdab1b4f7297a385f"),
    ("upgrade", "service"): ("333abb4d87b0c5f1fc7b68101838350c3028f5c4", "bb5cd8578a3a8d6927b812f2cc03ea4cf1a3b86e"),
    ("e-invoicing", "service"): ("9903e7c27fca0a21e6d8d4aea1c3bfa6c7089c30", "6ec4ed575ec5a3318d9a2f76ac0b7535eeb49441"),
    ("your-case", "whatsapp"): ("9f94a00cd9c0b168e08d20f0f5d972656719886a", "6613a21272a89161c2efad86016ac5b274e02f62"),
}


def migrate(cr, version):
    """New pictures for the shipped offers. A picture or a button
    that the owner changed stays as it is."""
    env = api.Environment(cr, SUPERUSER_ID, {"lang": "en_US"})
    arabic = [code for code, _name in env["res.lang"].get_installed() if code.startswith("ar")]
    items = {item["picture"]: item for item in json.loads((FOLDER / "data" / "offers.json").read_text(encoding="utf-8"))}
    offers = env["sameh.ad"].with_context(active_test=False).search([])
    files = {
        (attachment.res_id, attachment.res_field): attachment.checksum
        for attachment in env["ir.attachment"].search([
            ("res_model", "=", "sameh.ad"), ("res_id", "in", offers.ids), ("res_field", "in", ("image_1920", "image_phone"))])}
    for (picture, link_type), (wide, phone) in OLD.items():
        texts = items[picture]["texts"]
        for offer in offers.filtered(lambda offer: offer.link_type == link_type and files.get((offer.id, "image_1920")) == wide):
            values = {"image_1920": _read(picture)}
            if files.get((offer.id, "image_phone")) == phone:
                values["image_phone"] = _read(picture + "-phone")
            offer.write(values)
            # The description belongs to the picture.
            offer.image_alt = texts["image_alt"]["en"]
            is_same_button = offer.button_label == texts["button_label"]["en"]
            if is_same_button:
                offer.button_short = texts["button_short"]["en"]
            for code in arabic:
                translated = offer.with_context(lang=code)
                translated.image_alt = texts["image_alt"]["ar"]
                if is_same_button:
                    translated.button_short = texts["button_short"]["ar"]


def _read(name):
    return base64.b64encode((FOLDER / "static" / "src" / "img" / ("%s.webp" % name)).read_bytes())
