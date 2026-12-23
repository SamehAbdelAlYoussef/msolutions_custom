import base64
import csv
import io
import re

from odoo import _, api, fields, models
from odoo.exceptions import UserError

MAX_ROWS = 25000
YES = {"1", "yes", "y", "true", "نعم"}
NO = {"", "0", "no", "n", "false", "لا"}


class SamehGrowthImport(models.TransientModel):
    _name = "sameh.growth.import"
    _description = "Import Growth Figures"

    kind = fields.Selection([
        ("query", "Search Console: Queries"),
        ("page", "Search Console: Pages"),
        ("visibility", "AI visibility results"),
    ], "File Type", required=True, default="query")
    source = fields.Selection([
        ("gsc_csv", "Google Search Console"), ("bing_csv", "Bing Webmaster Tools"),
    ], default="gsc_csv", required=True)
    date_from = fields.Date("From")
    date_to = fields.Date("To")
    file = fields.Binary(required=True, attachment=False)
    filename = fields.Char()

    @api.model
    def _number(self, text):
        """"1,234" "3.5%" "3,5" and the Arabic digits."""
        text = (text or "").translate(str.maketrans("٠١٢٣٤٥٦٧٨٩٫", "0123456789."))
        text = re.sub(r"[%٪\s\u00a0\u200e\u200f٬]", "", text)
        if re.fullmatch(r"\d{1,3}(,\d{3})+(\.\d+)?", text):
            text = text.replace(",", "")
        text = text.replace(",", ".")
        return float(text) if text not in ("", "-", "~") else 0.0

    def _rows(self):
        data = base64.b64decode(self.file or b"")
        if data[:2] == b"PK":
            raise UserError(_("Search Console downloads a ZIP archive. Open it and choose the CSV file inside."))
        for encoding in ("utf-8-sig", "utf-16"):
            try:
                text = data.decode(encoding)
                break
            except UnicodeError:
                continue
        else:
            raise UserError(_("The file is not a UTF-8 CSV file."))
        delimiter = max(",;\t", key=(text.splitlines() or [""])[0].count)
        rows = [row for row in csv.reader(io.StringIO(text), delimiter=delimiter) if any(cell.strip() for cell in row)]
        if len(rows) < 2:
            raise UserError(_("The file has no lines."))
        if len(rows) > MAX_ROWS:
            raise UserError(_("The file has more than %s lines.", MAX_ROWS))
        return rows

    def action_import(self):
        self.ensure_one()
        if self.kind == "visibility":
            return self._import_visibility()
        return self._import_search()

    def _import_search(self):
        if not self.date_from or not self.date_to:
            raise UserError(_("Enter the period you chose in Search Console. The file does not contain it."))
        Metric = self.env["sameh.search.metric"]
        lines = {}
        for number, row in enumerate(self._rows()[1:], 2):
            # The titles depend on the language of the account, the order does not.
            if len(row) < 5:
                raise UserError(_("Line %s needs five columns: phrase or page, clicks, impressions, CTR, position.", number))
            value = " ".join(row[0].split())
            if (self.kind == "page") != value.startswith(("http://", "https://")) and number == 2:
                raise UserError(_("The content does not match the file type you chose."))
            try:
                clicks, impressions, _ctr, position = (self._number(cell) for cell in row[1:5])
            except ValueError as error:
                raise UserError(_("Line %s has a number that cannot be read.", number)) from error
            lines[value] = {
                "kind": self.kind, "value": value, "source": self.source,
                "date_from": self.date_from, "date_to": self.date_to,
                "clicks": int(clicks), "impressions": int(impressions), "position": position,
                # From the counts, so the percent format of the file does not matter.
                "ctr": 100.0 * clicks / impressions if impressions else 0.0,
            }
        # The same period again replaces the older import.
        Metric.search([("kind", "=", self.kind), ("source", "=", self.source),
                       ("date_from", "=", self.date_from), ("date_to", "=", self.date_to)]).unlink()
        Metric.create(list(lines.values()))
        self.env["sameh.growth.recommendation"]._refresh()
        action = self.env["ir.actions.act_window"]._for_xml_id("sameh_growth.search_metric_action")
        action["context"] = {"search_default_%s" % self.kind: 1}
        return action

    def _import_visibility(self):
        """Columns by title: question, platform, date, and optional
        brand_mentioned, site_cited, cited_url, competitors, accuracy, notes,
        evidence, language, market."""
        rows = self._rows()
        titles = [cell.strip().lower() for cell in rows[0]]
        missing = [title for title in ("question", "platform", "date") if title not in titles]
        if missing:
            raise UserError(_("These columns are missing: %s", ", ".join(missing)))
        Question = self.env["sameh.visibility.question"].with_context(active_test=False)
        Platform = self.env["sameh.visibility.platform"].with_context(active_test=False)
        Competitor = self.env["sameh.visibility.competitor"]
        Check = self.env["sameh.visibility.check"]
        checks = Check
        for number, cells in enumerate(rows[1:], 2):
            row = {title: cell.strip() for title, cell in zip(titles, cells)}
            try:
                date = fields.Date.to_date(row.get("date"))
            except ValueError:
                date = None
            flags = [row.get(name, "").lower() for name in ("brand_mentioned", "site_cited")]
            accuracy = row.get("accuracy", "").lower() or "none"
            language, market = row.get("language", "").lower() or "en", row.get("market", "").lower() or "any"
            if (not date or not row["question"] or any(flag not in YES | NO for flag in flags)
                    or accuracy not in dict(Check._fields["accuracy"].selection)
                    or language not in dict(Question._fields["language"].selection)
                    or market not in dict(Question._fields["market"].selection)):
                raise UserError(_("Line %s cannot be read. Dates are written as 2026-12-31, answers as yes or no.", number))
            platform = Platform.search([("name", "=ilike", row.get("platform", ""))], limit=1)
            if not platform:
                raise UserError(_("Line %(line)s: the platform \"%(name)s\" does not exist.",
                                  line=number, name=row.get("platform", "")))
            question = Question.search([("name", "=", row["question"])], limit=1) or Question.create({
                "name": row["question"], "language": language, "market": market})
            competitors = Competitor
            for name in filter(None, (part.strip() for part in re.split(r"[;|]", row.get("competitors", "")))):
                competitors |= Competitor.search([("name", "=ilike", name)], limit=1) or Competitor.create({"name": name})
            vals = {
                "question_id": question.id, "platform_id": platform.id, "date": date, "method": "csv",
                "brand_mentioned": flags[0] in YES, "site_cited": flags[1] in YES,
                "cited_url": row.get("cited_url"), "competitor_ids": [(6, 0, competitors.ids)],
                "accuracy": accuracy, "notes": row.get("notes"), "evidence": row.get("evidence"),
            }
            same = Check.search([("question_id", "=", question.id), ("platform_id", "=", platform.id),
                                 ("date", "=", date), ("method", "=", "csv")], limit=1)
            if same:
                same.write(vals)
            checks |= same or Check.create(vals)
        self.env["sameh.growth.recommendation"]._refresh()
        action = self.env["ir.actions.act_window"]._for_xml_id("sameh_growth.visibility_check_action")
        action["domain"] = [("id", "in", checks.ids)]
        return action
