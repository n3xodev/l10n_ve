# Part of Odoo. See LICENSE file for full copyright and licensing details.

import io
from decimal import ROUND_HALF_UP, Decimal

import xlsxwriter

from odoo import _, fields, models
from odoo.tools.misc import format_date


class PurchaseBookReportCustomHandler(models.AbstractModel):
    _name = "account.purchase.book.report.handler.oca"
    _inherit = ["account.report.custom.handler.oca", "l10n.ve.book.report.mixin"]
    _description = "Purchase Book Report Custom Handler"

    _MANUAL_STRING_COLUMNS = frozenset(
        {
            "provider_type",
            "import_form_c80_c81",
            "import_file_number",
            "import_customs_declaration",
            "import_declaration_date",
        }
    )

    _MANUAL_MONETARY_COLUMNS = frozenset(
        {
            "import_total_iva",
            "import_exempt",
            "import_base_general",
            "import_amount_general",
            "import_base_reduced",
            "import_amount_reduced",
            "import_base_extend",
            "import_amount_extend",
            "purchases_no_tax_credit",
            "purchases_exonerated",
            "purchases_not_subject",
            "iva_advance",
        }
    )

    _SUMMABLE_MONETARY_COLUMNS = frozenset(
        {
            "total_purchases_iva",
            "total_purchases_not_iva",
            "tax_base_general_aliquot",
            "amount_general_aliquot",
            "tax_base_reduced_aliquot",
            "amount_reduced_aliquot",
            "tax_base_extend_aliquot",
            "amount_extend_aliquot",
            "iva_retained",
        }
        | _MANUAL_MONETARY_COLUMNS
    )

    # Columns used in UI to display the two-column summary ("Base Imp." and
    # "Cred. Fiscal") cleanly on the left without colliding with Column AE
    # (tax_base_general_aliquot).
    _UI_SUMMARY_BASE_COL = "vat"
    _UI_SUMMARY_CREDIT_COL = "partner_name"

    def _get_custom_display_config(self):
        return {
            "css_custom_class": "purchases_book_report",
        }

    def _custom_options_initializer(self, report, options, previous_options):
        super()._custom_options_initializer(
            report, options, previous_options=previous_options
        )
        options["unfold_all"] = options.get("unfold_all", True)
        self._l10n_ve_prepare_book_columns(
            options,
            self.env.company,
            "purchase",
            include_third_party=False,
        )

    @staticmethod
    def _round_without_cents(value):
        return int(
            Decimal(str(value or 0.0)).quantize(
                Decimal("1"), rounding=ROUND_HALF_UP
            )
        )

    def _get_display_currency(self, options, company):
        display_currency_id = (options or {}).get("display_currency_id")
        if display_currency_id:
            currency = self.env["res.currency"].browse(display_currency_id).exists()
            if currency:
                return currency
        return company.currency_id

    def _convert_for_display_currency(
        self, amount, options, company, document_date=None
    ):
        """Convert a company-currency amount to the report's display currency
        using the same rate-date rules as ``account.report._format_value``.
        """
        if not amount:
            return 0.0
        source_currency = company.currency_id
        display_currency = self._get_display_currency(options, company)
        if not display_currency or display_currency == source_currency:
            return amount

        rate_date_type = (options or {}).get("currency_rate_date_type", "current")
        if rate_date_type == "manual":
            rate_date = (options or {}).get(
                "currency_rate_date"
            ) or fields.Date.today()
        elif rate_date_type == "document":
            rate_date = (
                document_date
                or (options or {}).get("date", {}).get("date_to")
                or fields.Date.today()
            )
        else:
            rate_date = fields.Date.today()

        if isinstance(rate_date, str):
            rate_date = fields.Date.from_string(rate_date)

        return source_currency._convert(
            amount, display_currency, company, rate_date
        )

    def _get_retention_percentage(self, ret_line):
        """Return IVA retention percentage from an account.retention.line."""
        if getattr(ret_line, "retention_rate", 0.0):
            return float(ret_line.retention_rate)
        if getattr(ret_line, "related_percentage_tax_base", 0.0):
            return float(ret_line.related_percentage_tax_base)
        iva_amount = getattr(ret_line, "iva_amount", 0.0) or 0.0
        retention_amount = getattr(ret_line, "retention_amount", 0.0) or 0.0
        if iva_amount and retention_amount:
            return round(abs(retention_amount) / abs(iva_amount) * 100.0, 2)
        return 0.0

    def _accumulate_retention_lines(self, move, ret_lines):
        """Aggregate date, voucher number, percentage, and retained IVA."""
        multiplier = -1 if move.move_type == "in_refund" else 1
        ret_vals = {
            "date_retention": "",
            "number_retention": "",
            "retention_percentage": 0.0,
            "iva_retained": 0.0,
        }
        seen_dates = []
        seen_numbers = []

        for ret_line in ret_lines:
            retention = ret_line.retention_id
            if not retention:
                continue

            if retention.date:
                formatted_date = format_date(
                    self.env, retention.date, date_format="dd/MM/yyyy"
                )
                if formatted_date not in seen_dates:
                    seen_dates.append(formatted_date)

            voucher_number = (
                retention.number
                or (
                    move.iva_voucher_number
                    if hasattr(move, "iva_voucher_number")
                    and move.iva_voucher_number
                    else ""
                )
                or ""
            )
            if voucher_number and voucher_number not in seen_numbers:
                seen_numbers.append(voucher_number)

            if not ret_vals["retention_percentage"]:
                ret_vals["retention_percentage"] = self._get_retention_percentage(
                    ret_line
                )

            if move.state != "cancel":
                ret_vals["iva_retained"] += ret_line.retention_amount * multiplier

        ret_vals["date_retention"] = ", ".join(seen_dates)
        ret_vals["number_retention"] = ", ".join(seen_numbers)
        return ret_vals

    def _get_retention_iva_values(self, move, options):
        """Get retention IVA values for a move within the report date range."""
        empty = {
            "date_retention": "",
            "number_retention": "",
            "retention_percentage": 0.0,
            "iva_retained": 0.0,
        }
        if (
            not hasattr(move, "retention_iva_line_ids")
            or not move.retention_iva_line_ids
        ):
            return empty

        date_from_str = options.get("date", {}).get("date_from")
        date_to_str = options.get("date", {}).get("date_to")

        date_from = fields.Date.to_date(date_from_str) if date_from_str else None
        date_to = fields.Date.to_date(date_to_str) if date_to_str else None

        ret_lines = (
            move.retention_iva_line_ids.filtered(
                lambda x: x.retention_id.state == "emitted"
            )
            if move.state == "posted"
            else move.retention_iva_line_ids
        )
        if not ret_lines:
            return empty

        in_range_lines = self.env["account.retention.line"]
        for ret_line in ret_lines:
            retention = ret_line.retention_id
            if not retention:
                continue
            if date_from and retention.date_accounting:
                if retention.date_accounting < date_from or (
                    date_to and retention.date_accounting > date_to
                ):
                    continue
            in_range_lines |= ret_line

        if not in_range_lines:
            return empty
        return self._accumulate_retention_lines(move, in_range_lines)

    def _get_selected_company_ids(self, report, options):
        allowed_ids = set(self.env.companies.ids)
        if options.get("companies") and hasattr(report, "get_report_company_ids"):
            requested = report.get_report_company_ids(options)
            scoped = [cid for cid in requested if cid in allowed_ids]
            if scoped:
                return scoped
        multi_company = options.get("multi_company", [])
        if multi_company:
            scoped = [
                c["id"]
                for c in multi_company
                if c.get("selected") and c["id"] in allowed_ids
            ]
            if scoped:
                return scoped
        return [self.env.company.id]

    def _get_prior_period_retentions_data(self, report, options, current_move_ids):
        """Return IVA retentions accounted in the report period whose bills
        belong to a prior period (``move.date < date_from``).
        """
        date_from_str = options.get("date", {}).get("date_from")
        date_to_str = options.get("date", {}).get("date_to")
        date_from = fields.Date.to_date(date_from_str) if date_from_str else None
        date_to = fields.Date.to_date(date_to_str) if date_to_str else None
        if not date_from or "account.retention" not in self.env:
            return []

        domain = [
            ("type_retention", "=", "iva"),
            ("state", "=", "emitted"),
            ("type", "in", ["in_invoice", "in_refund", "in_debit"]),
            ("date_accounting", ">=", date_from),
            ("company_id", "in", self._get_selected_company_ids(report, options)),
        ]
        if date_to:
            domain.append(("date_accounting", "<=", date_to))

        retentions = self.env["account.retention"].search(
            domain, order="date_accounting asc, id asc"
        )
        if not retentions:
            return []

        selected_journal_ids = [
            journal["id"] for journal in report._get_options_journals(options)
        ]

        grouped_lines = {}
        ordered_moves = []
        for retention in retentions:
            for ret_line in retention.retention_line_ids:
                move = ret_line.move_id
                if not move or move.id in current_move_ids:
                    continue
                if move.move_type not in ("in_invoice", "in_refund"):
                    continue
                if move.state not in ("posted", "cancel"):
                    continue
                if (
                    selected_journal_ids
                    and move.journal_id.id not in selected_journal_ids
                ):
                    continue
                if not move.date or move.date >= date_from:
                    continue
                if move.id not in grouped_lines:
                    grouped_lines[move.id] = self.env["account.retention.line"]
                    ordered_moves.append(move)
                grouped_lines[move.id] |= ret_line

        results = []
        for move in ordered_moves:
            ret_vals = self._accumulate_retention_lines(
                move, grouped_lines[move.id]
            )
            tax_vals = (
                self._get_tax_values_from_stored(move)
                if hasattr(move, "purchase_tax_data") and move.purchase_tax_data
                else self._calculate_tax_values(move)
            )
            results.append(
                {
                    "move": move,
                    "retention_values": ret_vals,
                    "tax_values": tax_vals,
                }
            )
        return results

    def _build_move_columns(
        self, report, move, tax_values, retention_values, options, index
    ):
        doc_type = self._determinate_type_for_move(move)
        doc_number = move.ref or move.name or ""

        line_columns = []
        row_numeric_values = {}
        for column in options["columns"]:
            col_expr_label = column["expression_label"]
            if col_expr_label == "index":
                val = index
            elif col_expr_label == "document_date":
                val = (
                    format_date(
                        self.env, move.invoice_date, date_format="dd/MM/yyyy"
                    )
                    if move.invoice_date
                    else ""
                )
            elif col_expr_label == "vat":
                val = move.partner_id.vat or ""
            elif col_expr_label == "partner_name":
                val = move.invoice_partner_display_name or ""
            elif col_expr_label in self._MANUAL_STRING_COLUMNS:
                val = ""
            elif col_expr_label == "move_type":
                val = doc_type
            elif col_expr_label == "invoice_number":
                val = doc_number if doc_type == "FAC" else ""
            elif col_expr_label == "debit_note_number":
                val = doc_number if doc_type == "ND" else ""
            elif col_expr_label == "credit_note_number":
                val = doc_number if doc_type == "NC" else ""
            elif col_expr_label == "correlative":
                correlative = (
                    move.l10n_ve_control_number
                    if hasattr(move, "l10n_ve_control_number")
                    else (
                        move.correlative if hasattr(move, "correlative") else ""
                    )
                )
                val = correlative or ""
            elif col_expr_label == "transaction_type":
                val = self._determinate_transaction_type(move) or ""
            elif col_expr_label == "number_invoice_affected":
                val = self._get_number_invoice_affected(move)
            elif col_expr_label in self._MANUAL_MONETARY_COLUMNS:
                val = 0.0
            elif col_expr_label == "total_purchases_iva":
                val = tax_values.get("total_taxed", 0.0)
            elif col_expr_label == "total_purchases_not_iva":
                val = tax_values.get("total_exempt", 0.0)
            elif col_expr_label == "tax_base_general_aliquot":
                val = tax_values.get("base_general", 0.0)
            elif col_expr_label == "general_aliquot":
                val = tax_values.get("percent_general", 0.0)
            elif col_expr_label == "amount_general_aliquot":
                val = tax_values.get("amount_general", 0.0)
            elif col_expr_label == "tax_base_reduced_aliquot":
                val = tax_values.get("base_reduced", 0.0)
            elif col_expr_label == "reduced_aliquot":
                val = tax_values.get("percent_reduced", 0.0)
            elif col_expr_label == "amount_reduced_aliquot":
                val = tax_values.get("amount_reduced", 0.0)
            elif col_expr_label == "tax_base_extend_aliquot":
                val = tax_values.get("base_extend", 0.0)
            elif col_expr_label == "extend_aliquot":
                val = tax_values.get("percent_extend", 0.0)
            elif col_expr_label == "amount_extend_aliquot":
                val = tax_values.get("amount_extend", 0.0)
            elif col_expr_label == "date_retention":
                val = retention_values.get("date_retention", "")
            elif col_expr_label == "number_retention":
                val = retention_values.get("number_retention", "")
            elif col_expr_label == "retention_percentage":
                val = retention_values.get("retention_percentage", 0.0)
            elif col_expr_label == "iva_retained":
                val = retention_values.get("iva_retained", 0.0)
            else:
                val = None

            if col_expr_label in self._SUMMABLE_MONETARY_COLUMNS:
                row_numeric_values[col_expr_label] = val or 0.0

            line_columns.append(
                report._build_column_dict(val, column, options=options)
            )
        return line_columns, row_numeric_values

    def _build_totals_line(
        self, report, options, totals_map, name, markup, summable_labels=None
    ):
        allowed = summable_labels or self._SUMMABLE_MONETARY_COLUMNS
        columns = []
        for column in options["columns"]:
            label = column["expression_label"]
            if label in allowed:
                columns.append(
                    report._build_column_dict(
                        totals_map.get(label, 0.0), column, options=options
                    )
                )
            else:
                columns.append(
                    report._build_column_dict(None, column, options=options)
                )
        return {
            "id": report._get_generic_line_id(None, None, markup=markup),
            "name": name,
            "columns": columns,
            "level": 0,
            "unfoldable": False,
            "class": "total",
        }

    def _build_blank_line(self, report, options, markup, name="", line_class=""):
        return {
            "id": report._get_generic_line_id(None, None, markup=markup),
            "name": name,
            "columns": [
                report._build_column_dict(None, col, options=options)
                for col in options["columns"]
            ],
            "level": 0,
            "unfoldable": False,
            "class": line_class,
        }

    def _build_summary_header_line(self, report, options, markup):
        columns = []
        for column in options["columns"]:
            label = column["expression_label"]
            if label == self._UI_SUMMARY_BASE_COL:
                columns.append(
                    report._build_column_dict(
                        _("Base Imp."),
                        {**column, "figure_type": "string"},
                        options=options,
                    )
                )
            elif label == self._UI_SUMMARY_CREDIT_COL:
                columns.append(
                    report._build_column_dict(
                        _("Cred. Fiscal"),
                        {**column, "figure_type": "string"},
                        options=options,
                    )
                )
            else:
                columns.append(
                    report._build_column_dict(None, column, options=options)
                )
        return {
            "id": report._get_generic_line_id(None, None, markup=markup),
            "name": "",
            "columns": columns,
            "level": 1,
            "unfoldable": False,
            "class": "resume_title",
        }

    def _dynamic_lines_generator(
        self, report, options, all_column_groups_expression_totals, warnings=None
    ):
        lines = []

        moves_data = self._get_moves_data(report, options)
        current_move_ids = {m["move"].id for m in moves_data}

        # Upper block: retentions from prior-period invoices applied in current period
        prior_retentions = self._get_prior_period_retentions_data(
            report, options, current_move_ids
        )
        prior_iva_retained_total = 0.0
        next_index = 1
        if prior_retentions:
            lines.append(
                self._build_blank_line(
                    report,
                    options,
                    markup="prior_period_retentions_title",
                    name=_(
                        "RETENCIONES DE OTROS PERIODOS APLICADAS EN EL PERIODO ACTUAL"
                    ),
                    line_class="resume_title",
                )
            )
            for prior_item in prior_retentions:
                move = prior_item["move"]
                ret_vals = prior_item["retention_values"]
                tax_vals = prior_item["tax_values"]
                prior_iva_retained_total += ret_vals.get("iva_retained", 0.0)
                line_columns, _row_nums = self._build_move_columns(
                    report, move, tax_vals, ret_vals, options, next_index
                )
                lines.append(
                    {
                        "id": report._get_generic_line_id(
                            "account.move",
                            move.id,
                            markup="purchases_book_prior_retention_line",
                        ),
                        "name": move.ref or move.name or "",
                        "columns": line_columns,
                        "level": 1,
                        "unfoldable": False,
                        "caret_options": "account.move",
                    }
                )
                next_index += 1

            # Subtotal ONLY sums IVA retained & IVA advance (never prior-period bases)
            lines.append(
                self._build_totals_line(
                    report,
                    options,
                    {"iva_retained": prior_iva_retained_total, "iva_advance": 0.0},
                    name=_("Subtotal Retenciones de Otros Períodos:"),
                    markup="prior_period_retentions_subtotal",
                    summable_labels={"iva_retained", "iva_advance"},
                )
            )
            lines.append(
                self._build_blank_line(
                    report,
                    options,
                    markup="prior_period_retentions_separator",
                    line_class="resume_separator",
                )
            )

        # Current period purchase detail lines
        detail_totals = {label: 0.0 for label in self._SUMMABLE_MONETARY_COLUMNS}
        for move_data in moves_data:
            move = move_data["move"]
            tax_values = (
                self._get_tax_values_from_stored(move)
                if hasattr(move, "purchase_tax_data") and move.purchase_tax_data
                else self._calculate_tax_values(move)
            )
            retention_values = self._get_retention_iva_values(move, options)
            line_columns, row_numeric_values = self._build_move_columns(
                report, move, tax_values, retention_values, options, next_index
            )
            for label, val in row_numeric_values.items():
                detail_totals[label] += val

            lines.append(
                {
                    "id": report._get_generic_line_id(
                        "account.move", move.id, markup="purchases_book_line"
                    ),
                    "name": move.ref or move.name or "",
                    "columns": line_columns,
                    "level": 1,
                    "unfoldable": False,
                    "caret_options": "account.move",
                }
            )
            next_index += 1

        # Detail totals row
        lines.append(
            self._build_totals_line(
                report,
                options,
                detail_totals,
                name=_("Totales:"),
                markup="purchases_book_totals",
            )
        )

        current_iva_retained = detail_totals.get("iva_retained", 0.0)
        total_period_retention = current_iva_retained + prior_iva_retained_total
        lines.append(
            self._build_totals_line(
                report,
                options,
                {"iva_retained": total_period_retention, "iva_advance": 0.0},
                name=_("Total Retención del Período:"),
                markup="purchases_book_total_retention",
                summable_labels={"iva_retained", "iva_advance"},
            )
        )

        # Summary separator and title
        selected_company_ids = self._get_selected_company_ids(report, options)
        company = self.env["res.company"].browse(selected_company_ids[0])
        display_currency = self._get_display_currency(options, company)
        currency_label = (
            display_currency.currency_unit_label
            or display_currency.name
            or "Bolívar"
        )
        lines.append(
            self._build_blank_line(
                report,
                options,
                markup="resume_separator",
                line_class="resume_separator",
            )
        )
        lines.append(
            self._build_blank_line(
                report,
                options,
                markup="resume_title",
                name=_("Crédito Fiscal en %s", currency_label),
                line_class="resume_title",
            )
        )
        lines.append(
            self._build_summary_header_line(
                report, options, markup="resume_column_headers"
            )
        )

        resume_lines = self._generate_resume_lines(
            report,
            options,
            moves_data,
            current_iva_retained=current_iva_retained,
            prior_iva_retained=prior_iva_retained_total,
        )
        lines.extend(resume_lines)

        return [(0, line) for line in lines]

    def _get_moves_data(self, report, options):
        date_from = options.get("date", {}).get("date_from")
        date_to = options.get("date", {}).get("date_to")

        domain = [
            ("move_type", "in", ["in_invoice", "in_refund"]),
            ("state", "in", ["posted", "cancel"]),
        ]

        if date_from:
            domain.append(("date", ">=", date_from))
        if date_to:
            domain.append(("date", "<=", date_to))

        domain.append(
            ("company_id", "in", self._get_selected_company_ids(report, options))
        )

        selected_journal_ids = [
            journal["id"] for journal in report._get_options_journals(options)
        ]
        if selected_journal_ids:
            domain.append(("journal_id", "in", selected_journal_ids))

        if hasattr(self.env["account.move"], "l10n_ve_control_number"):
            domain.append(("l10n_ve_control_number", "not in", ["/", False, None]))
        elif hasattr(self.env["account.move"], "correlative"):
            domain.append(("correlative", "not in", ["/", False, None]))

        moves = self.env["account.move"].search(
            domain, order="invoice_date asc, id asc"
        )

        return [{"move": move} for move in moves]

    def _is_debit_note(self, move):
        return bool(
            (hasattr(move.journal_id, "is_debit") and move.journal_id.is_debit)
            or (hasattr(move, "debit_origin_id") and move.debit_origin_id)
        )

    def _determinate_type_for_move(self, move):
        if self._is_debit_note(move):
            return "ND"
        move_type_map = {
            "out_invoice": "FAC",
            "in_invoice": "FAC",
            "out_refund": "NC",
            "in_refund": "NC",
            "out_debit": "ND",
            "in_debit": "ND",
        }
        return move_type_map.get(move.move_type, "")

    def _determinate_transaction_type(self, move):
        if move.state == "cancel":
            return "03-ANU"

        if move.move_type in ["out_invoice", "in_invoice"] and move.state == "posted":
            if self._is_debit_note(move):
                return "02-REG"
            return "01-REG"

        if move.move_type in ["out_debit", "in_debit"] and move.state == "posted":
            return "02-REG"

        if move.move_type in ["out_refund", "in_refund"] and move.state == "posted":
            return "03-REG"

        return ""

    def _get_number_invoice_affected(self, move):
        if self._is_debit_note(move):
            if hasattr(move, "debit_origin_id") and move.debit_origin_id:
                return move.debit_origin_id.ref or move.debit_origin_id.name or ""
        if hasattr(move, "reversed_entry_id") and move.reversed_entry_id:
            return move.reversed_entry_id.ref or move.reversed_entry_id.name or ""
        return ""

    def _get_tax_values_from_stored(self, move):
        if not hasattr(move, "purchase_tax_data") or not move.purchase_tax_data:
            return self._calculate_tax_values(move)

        company = move.company_id
        purchase_tax_data = move.purchase_tax_data
        result = self._l10n_ve_init_tax_values_result(company, "purchase")
        result["total_taxed"] = purchase_tax_data.get("_total_taxed", 0.0)

        for tax_group_id_str, tax_info in purchase_tax_data.items():
            if tax_group_id_str.startswith("_"):
                continue
            tax_type = tax_info.get("tax_type")
            if tax_type == "exempt":
                result["total_exempt"] += tax_info.get("base", 0.0)
            elif tax_type == "general":
                result["base_general"] = tax_info.get("base", 0.0)
                result["amount_general"] = tax_info.get("amount", 0.0)
                result["percent_general"] = self._l10n_ve_get_tax_rate_for_type(
                    company, "general", "purchase"
                )
            elif tax_type == "reduced":
                result["base_reduced"] = tax_info.get("base", 0.0)
                result["amount_reduced"] = tax_info.get("amount", 0.0)
                result["percent_reduced"] = self._l10n_ve_get_tax_rate_for_type(
                    company, "reduced", "purchase"
                )
            elif tax_type == "extend":
                result["base_extend"] = tax_info.get("base", 0.0)
                result["amount_extend"] = tax_info.get("amount", 0.0)
                result["percent_extend"] = self._l10n_ve_get_tax_rate_for_type(
                    company, "extend", "purchase"
                )

        return result

    def _calculate_tax_values(self, move):
        company = move.company_id
        result = self._l10n_ve_init_tax_values_result(company, "purchase")

        if move.state != "posted":
            return result

        multiplier = -1 if move.move_type == "in_refund" else 1
        tax_totals = move.tax_totals or {}
        tax_config = self._l10n_ve_get_tax_config(company)

        if not tax_totals:
            return result

        subtotals = tax_totals.get("subtotals", [])
        for subtotal in subtotals:
            if not isinstance(subtotal, dict):
                continue
            tax_groups = subtotal.get("tax_groups", [])
            if not isinstance(tax_groups, list):
                continue
            for tax_info in tax_groups:
                if not isinstance(tax_info, dict):
                    continue
                tax_group_id = tax_info.get("id")
                if not tax_group_id:
                    continue

                for ttype, tg_id in tax_config.items():
                    if tg_id == tax_group_id:
                        base = (
                            tax_info.get(
                                "base_amount",
                                tax_info.get("base_amount_currency", 0.0),
                            )
                            * multiplier
                        )
                        amount = (
                            tax_info.get(
                                "tax_amount",
                                tax_info.get("tax_amount_currency", 0.0),
                            )
                            * multiplier
                        )
                        if ttype == "exempt":
                            result["total_exempt"] += base
                        elif ttype == "general":
                            result["base_general"] = base
                            result["amount_general"] = amount
                        elif ttype == "reduced":
                            result["base_reduced"] = base
                            result["amount_reduced"] = amount
                        elif ttype == "extend":
                            result["base_extend"] = base
                            result["amount_extend"] = amount
                        break

        total_taxed_amount = tax_totals.get(
            "total_amount", tax_totals.get("total_amount_currency", 0.0)
        )
        result["total_taxed"] = total_taxed_amount * multiplier
        return result

    def _get_resume_sections(self):
        """Return the 18 summary rows matching the SENIAT reference format."""
        return [
            # Importaciones
            {
                "name": _(
                    "Total de las Compras de Importación afectadas sólo en alícuota General"
                ),
                "key": "imports_general",
                "show_base": True,
                "show_amount": True,
            },
            {
                "name": _(
                    "Total de las Compras de Importación afectadas en alícuota General + Adicional"
                ),
                "key": "imports_extend",
                "show_base": True,
                "show_amount": True,
            },
            {
                "name": _(
                    "Total de las Compras de Importación afectadas en alícuota Reducida"
                ),
                "key": "imports_reduced",
                "show_base": True,
                "show_amount": True,
            },
            {
                "name": _("Totales Exentos Compras de Importación"),
                "key": "imports_exempt",
                "show_base": True,
                "show_amount": False,
            },
            # Compras Internas
            {
                "name": _(
                    "Total de las Compras Internas afectadas sólo en alícuota General"
                ),
                "key": "general",
                "show_base": True,
                "show_amount": True,
            },
            {
                "name": _(
                    "Total de las Compras Internas afectadas en alícuota General + Adicional"
                ),
                "key": "extend",
                "show_base": True,
                "show_amount": True,
            },
            {
                "name": _(
                    "Total de las Compras Internas afectadas en alícuota Reducida"
                ),
                "key": "reduced",
                "show_base": True,
                "show_amount": True,
            },
            {
                "name": _("Total de las Compras Exentas Internas"),
                "key": "exempt",
                "show_base": True,
                "show_amount": False,
            },
            {
                "name": _("Totales de las Compras Exoneradas"),
                "key": "exonerated",
                "show_base": True,
                "show_amount": False,
            },
            {
                "name": _("Totales de las Compras No Sujetas"),
                "key": "not_subject",
                "show_base": True,
                "show_amount": False,
            },
            {
                "name": _("Total de las Compras Sin derecho a Crédito"),
                "key": "no_tax_credit",
                "show_base": True,
                "show_amount": False,
            },
            # Totales Generales (Base + IVA)
            {
                "name": _("Totales Generales"),
                "key": "grand_total",
                "is_total": True,
                "show_base": False,
                "show_amount": True,
            },
            # Créditos Fiscales Deducibles
            {
                "name": _("Créditos Fiscales Totalmente Deducible"),
                "key": "deductible_full",
                "show_base": False,
                "show_amount": True,
            },
            {
                "name": _("Créditos Fiscales Parcialmente Deducible"),
                "key": "deductible_partial",
                "show_base": False,
                "show_amount": True,
            },
            {
                "name": _("Total Créditos Fiscales Deducibles"),
                "key": "deductible_credits",
                "is_total": True,
                "show_base": False,
                "show_amount": True,
            },
            # IVA Retenido y Ajustes
            {
                "name": _("Total IVA Retenido al Vendedor"),
                "key": "iva_retained_total",
                "is_total": True,
                "show_base": False,
                "show_amount": True,
            },
            {
                "name": _("Total IVA Retenido (Importación)"),
                "key": "iva_retained_import",
                "show_base": False,
                "show_amount": True,
            },
            {
                "name": _("Ajuste a los créditos fiscales de períodos anteriores"),
                "key": "adjustments",
                "show_base": False,
                "show_amount": True,
            },
        ]

    def _build_resume_section_line(
        self, report, options, section, section_data, *, rounded=False, company=None
    ):
        base_val = section_data.get("base_net", 0.0)
        amount_val = section_data.get("amount_net", 0.0)
        if rounded:
            comp = company or self.env.company
            base_val = self._round_without_cents(
                self._convert_for_display_currency(base_val, options, comp)
            )
            amount_val = self._round_without_cents(
                self._convert_for_display_currency(amount_val, options, comp)
            )

        fig_type = "integer" if rounded else "monetary"
        line_columns = []
        for column in options["columns"]:
            col_expr_label = column["expression_label"]
            col_meta = {**column, "figure_type": fig_type}
            if col_expr_label == self._UI_SUMMARY_BASE_COL and section.get(
                "show_base", False
            ):
                line_columns.append(
                    report._build_column_dict(
                        base_val,
                        col_meta,
                        options=options,
                    )
                )
            elif col_expr_label == self._UI_SUMMARY_CREDIT_COL and section.get(
                "show_amount", False
            ):
                line_columns.append(
                    report._build_column_dict(
                        amount_val,
                        col_meta,
                        options=options,
                    )
                )
            else:
                line_columns.append(
                    report._build_column_dict(None, column, options=options)
                )

        prefix = "resume_rounded" if rounded else "resume"
        line_class = "total" if section.get("is_total") else "resume"
        return {
            "id": report._get_generic_line_id(
                None, None, markup=f"{prefix}_{section['key']}"
            ),
            "name": section["name"],
            "columns": line_columns,
            "level": 0 if section.get("is_total") else 1,
            "unfoldable": False,
            "class": line_class,
        }

    def _generate_resume_lines(
        self,
        report,
        options,
        moves_data,
        current_iva_retained=0.0,
        prior_iva_retained=0.0,
    ):
        resume_lines = []

        moves = [m["move"] for m in moves_data]
        selected_company_ids = self._get_selected_company_ids(report, options)
        company = self.env["res.company"].browse(selected_company_ids[0])

        resume_data = self._calculate_resume_data(
            moves,
            company,
            current_iva_retained=current_iva_retained,
            prior_iva_retained=prior_iva_retained,
        )
        resume_sections = self._get_resume_sections()
        empty_section = self._empty_resume_bucket()

        for section in resume_sections:
            section_data = resume_data.get(section["key"], empty_section)
            resume_lines.append(
                self._build_resume_section_line(
                    report,
                    options,
                    section,
                    section_data,
                    rounded=False,
                    company=company,
                )
            )

        # Totales sin Céntimos block (rounded without decimals)
        resume_lines.append(
            self._build_blank_line(
                report,
                options,
                markup="resume_rounded_separator",
                line_class="resume_separator",
            )
        )
        resume_lines.append(
            self._build_blank_line(
                report,
                options,
                markup="resume_rounded_title",
                name=_("* * * Totales sin Céntimos * * *"),
                line_class="resume_title",
            )
        )
        resume_lines.append(
            self._build_summary_header_line(
                report, options, markup="resume_rounded_column_headers"
            )
        )
        for section in resume_sections:
            section_data = resume_data.get(section["key"], empty_section)
            resume_lines.append(
                self._build_resume_section_line(
                    report,
                    options,
                    section,
                    section_data,
                    rounded=True,
                    company=company,
                )
            )

        return resume_lines

    @staticmethod
    def _empty_resume_bucket():
        return {
            "base_invoices": 0.0,
            "amount_invoices": 0.0,
            "base_credits": 0.0,
            "amount_credits": 0.0,
            "base_net": 0.0,
            "amount_net": 0.0,
        }

    def _calculate_resume_data(
        self,
        moves,
        company,
        current_iva_retained=0.0,
        prior_iva_retained=0.0,
    ):
        bucket_keys = (
            "imports_exempt",
            "imports_general",
            "imports_reduced",
            "imports_extend",
            "exempt",
            "exonerated",
            "not_subject",
            "no_tax_credit",
            "general",
            "reduced",
            "extend",
            "adjustments",
            "total",
            "grand_total",
            "deductible_full",
            "deductible_partial",
            "deductible_credits",
            "iva_retained_current",
            "iva_retained_prior",
            "iva_retained_total",
            "iva_retained_import",
        )
        result = {key: self._empty_resume_bucket() for key in bucket_keys}

        invoices = [
            m for m in moves if m.move_type == "in_invoice" and m.state == "posted"
        ]
        credit_notes = [
            m for m in moves if m.move_type == "in_refund" and m.state == "posted"
        ]

        for move in invoices:
            tax_values = (
                self._get_tax_values_from_stored(move)
                if hasattr(move, "purchase_tax_data") and move.purchase_tax_data
                else self._calculate_tax_values(move)
            )

            result["exempt"]["base_invoices"] += tax_values.get("total_exempt", 0.0)
            result["general"]["base_invoices"] += tax_values.get("base_general", 0.0)
            result["general"]["amount_invoices"] += tax_values.get(
                "amount_general", 0.0
            )
            result["reduced"]["base_invoices"] += tax_values.get("base_reduced", 0.0)
            result["reduced"]["amount_invoices"] += tax_values.get(
                "amount_reduced", 0.0
            )
            result["extend"]["base_invoices"] += tax_values.get("base_extend", 0.0)
            result["extend"]["amount_invoices"] += tax_values.get(
                "amount_extend", 0.0
            )

        for move in credit_notes:
            tax_values = (
                self._get_tax_values_from_stored(move)
                if hasattr(move, "purchase_tax_data") and move.purchase_tax_data
                else self._calculate_tax_values(move)
            )

            result["exempt"]["base_credits"] += abs(
                tax_values.get("total_exempt", 0.0)
            )
            result["general"]["base_credits"] += abs(
                tax_values.get("base_general", 0.0)
            )
            result["general"]["amount_credits"] += abs(
                tax_values.get("amount_general", 0.0)
            )
            result["reduced"]["base_credits"] += abs(
                tax_values.get("base_reduced", 0.0)
            )
            result["reduced"]["amount_credits"] += abs(
                tax_values.get("amount_reduced", 0.0)
            )
            result["extend"]["base_credits"] += abs(
                tax_values.get("base_extend", 0.0)
            )
            result["extend"]["amount_credits"] += abs(
                tax_values.get("amount_extend", 0.0)
            )

        summary_keys = (
            "imports_exempt",
            "imports_general",
            "imports_reduced",
            "imports_extend",
            "exempt",
            "exonerated",
            "not_subject",
            "no_tax_credit",
            "general",
            "reduced",
            "extend",
            "adjustments",
        )
        for key in summary_keys:
            bucket = result[key]
            bucket["base_net"] = bucket["base_invoices"] - bucket["base_credits"]
            bucket["amount_net"] = (
                bucket["amount_invoices"] - bucket["amount_credits"]
            )

        result["total"]["base_invoices"] = sum(
            result[k]["base_invoices"] for k in summary_keys
        )
        result["total"]["amount_invoices"] = sum(
            result[k]["amount_invoices"] for k in summary_keys
        )
        result["total"]["base_credits"] = sum(
            result[k]["base_credits"] for k in summary_keys
        )
        result["total"]["amount_credits"] = sum(
            result[k]["amount_credits"] for k in summary_keys
        )
        result["total"]["base_net"] = (
            result["total"]["base_invoices"] - result["total"]["base_credits"]
        )
        result["total"]["amount_net"] = (
            result["total"]["amount_invoices"] - result["total"]["amount_credits"]
        )

        # Totales Generales = all net bases + all net fiscal credits (= Total con IVA)
        result["grand_total"]["amount_net"] = (
            result["total"]["base_net"] + result["total"]["amount_net"]
        )

        result["deductible_full"]["amount_net"] = result["total"]["amount_net"]
        result["deductible_partial"]["amount_net"] = 0.0
        result["deductible_credits"]["amount_invoices"] = result["total"][
            "amount_invoices"
        ]
        result["deductible_credits"]["amount_credits"] = result["total"][
            "amount_credits"
        ]
        result["deductible_credits"]["amount_net"] = (
            result["deductible_full"]["amount_net"]
            + result["deductible_partial"]["amount_net"]
        )

        result["iva_retained_current"]["amount_net"] = current_iva_retained
        result["iva_retained_prior"]["amount_net"] = prior_iva_retained
        result["iva_retained_total"]["amount_net"] = (
            current_iva_retained + prior_iva_retained
        )
        result["iva_retained_import"]["amount_net"] = 0.0

        return result

    # ------------------------------------------------------------------
    # Custom SENIAT XLSX Export (parity with reference Purchases Book)
    # ------------------------------------------------------------------

    def _xlsx_row_values(
        self, index, move, tax_values, ret_values, options=None, company=None
    ):
        doc_type = self._determinate_type_for_move(move)
        doc_number = move.ref or move.name or ""
        correlative = (
            move.l10n_ve_control_number
            if hasattr(move, "l10n_ve_control_number")
            else (move.correlative if hasattr(move, "correlative") else "")
        )
        doc_date = (
            format_date(self.env, move.invoice_date, date_format="dd/MM/yyyy")
            if move.invoice_date
            else ""
        )
        comp = company or move.company_id or self.env.company
        move_rate_date = move.invoice_date or move.date

        def _conv(amount):
            return self._convert_for_display_currency(
                amount, options, comp, document_date=move_rate_date
            )

        return [
            index,  # A: N° Op.
            doc_date,  # B: Fecha Documento
            move.partner_id.vat or "",  # C: N° R.I.F.
            move.invoice_partner_display_name or "",  # D: Proveedor o Razón Social
            "",  # E: Tipo Prov.
            ret_values.get("number_retention", ""),  # F: N° de Comprobante
            ret_values.get("date_retention", ""),  # G: Fecha Aplic. Retención
            "",  # H: N° Plan. C-80 C-81
            "",  # I: N° Expediente Importación
            "",  # J: N° Declaración Aduana
            "",  # K: Fecha Declaración Aduana
            doc_number if doc_type == "FAC" else "",  # L: N° Factura
            correlative or "",  # M: N° Control del Documento
            doc_number if doc_type == "ND" else "",  # N: N° de Nota de Débito
            doc_number if doc_type == "NC" else "",  # O: N° Nota de Crédito
            self._determinate_transaction_type(move) or "",  # P: Tipo Transacción
            self._get_number_invoice_affected(move),  # Q: N° Documento Afectado
            # IMPORTACIONES (R..Y, cols 17..24)
            0.0,  # R: Total Import Con IVA
            0.0,  # S: Import Exentas / Exoneradas
            0.0,  # T: Base Import 16%
            0.0,  # U: IVA Import 16%
            0.0,  # V: Base Import 8%
            0.0,  # W: IVA Import 8%
            0.0,  # X: Base Import 31%
            0.0,  # Y: IVA Import 31%
            # INTERNAS (Z..AJ, cols 25..35)
            _conv(tax_values.get("total_taxed", 0.0)),  # Z: Total Compras Inter Con IVA
            0.0,  # AA: Compras Sin Derecho a Crédito IVA
            _conv(tax_values.get("total_exempt", 0.0)),  # AB: Comp Inter Exentas / Exoneradas
            0.0,  # AC: Compras Exoneradas
            0.0,  # AD: Compras No Sujetas
            _conv(tax_values.get("base_general", 0.0)),  # AE: Base 16%
            _conv(tax_values.get("amount_general", 0.0)),  # AF: IVA 16%
            _conv(tax_values.get("base_reduced", 0.0)),  # AG: Base 8%
            _conv(tax_values.get("amount_reduced", 0.0)),  # AH: IVA 8%
            _conv(tax_values.get("base_extend", 0.0)),  # AI: Base 31%
            _conv(tax_values.get("amount_extend", 0.0)),  # AJ: IVA 31%
            # Retenciones y Anticipo (AK..AM, cols 36..38)
            ret_values.get("retention_percentage", 0.0),  # AK: % Ret
            _conv(ret_values.get("iva_retained", 0.0)),  # AL: IVA Ret Vendedor
            0.0,  # AM: Anticipo IVA
        ]

    def export_to_xlsx(self, options, response=None):
        """Generate SENIAT Purchases Book XLSX with grouped super-headers,
        dynamic ``=SUM(...)`` totals, left-aligned Crédito Fiscal summary, and
        rounded ``Totales sin Céntimos`` block matching the reference layout.
        """
        report = self.env["account.report"].browse(options.get("report_id")).exists()
        report.ensure_one()
        print_options = report.get_options(
            previous_options={**options, "export_mode": "print"}
        )

        moves_data = self._get_moves_data(report, print_options)
        current_move_ids = {m["move"].id for m in moves_data}
        prior_retentions = self._get_prior_period_retentions_data(
            report, print_options, current_move_ids
        )

        selected_company_ids = self._get_selected_company_ids(report, print_options)
        company = self.env["res.company"].browse(selected_company_ids[0])
        display_currency = self._get_display_currency(print_options, company)
        currency_label = (
            display_currency.currency_unit_label
            or display_currency.name
            or "Bolívar"
        )
        date_from_str = print_options.get("date", {}).get("date_from")
        date_to_str = print_options.get("date", {}).get("date_to")
        date_from_fmt = (
            format_date(
                self.env, fields.Date.to_date(date_from_str), date_format="dd/MM/yyyy"
            )
            if date_from_str
            else ""
        )
        date_to_fmt = (
            format_date(
                self.env, fields.Date.to_date(date_to_str), date_format="dd/MM/yyyy"
            )
            if date_to_str
            else ""
        )

        output = io.BytesIO()
        workbook = xlsxwriter.Workbook(
            output, {"in_memory": True, "strings_to_formulas": False}
        )
        sheet = workbook.add_worksheet("Libro de Compras")
        sheet.hide_gridlines(2)

        # Formats
        title_fmt = workbook.add_format(
            {"bold": True, "font_size": 11, "align": "center", "valign": "vcenter"}
        )
        subtitle_fmt = workbook.add_format(
            {"bold": True, "font_size": 10, "align": "center", "valign": "vcenter"}
        )
        super_hdr_fmt = workbook.add_format(
            {
                "bold": True,
                "font_size": 9,
                "align": "center",
                "valign": "vcenter",
                "border": 1,
                "bg_color": "#D9E1F2",
            }
        )
        hdr_fmt = workbook.add_format(
            {
                "bold": True,
                "font_size": 8.5,
                "align": "center",
                "valign": "vcenter",
                "text_wrap": True,
                "border": 1,
                "bg_color": "#EDEDED",
            }
        )
        section_fmt = workbook.add_format(
            {
                "bold": True,
                "font_size": 9,
                "align": "left",
                "valign": "vcenter",
                "bg_color": "#F2F2F2",
            }
        )
        text_fmt = workbook.add_format(
            {"font_size": 8.5, "align": "left", "valign": "vcenter"}
        )
        center_fmt = workbook.add_format(
            {"font_size": 8.5, "align": "center", "valign": "vcenter"}
        )
        int_fmt = workbook.add_format(
            {"font_size": 8.5, "align": "center", "num_format": "0"}
        )
        money_fmt = workbook.add_format(
            {"font_size": 8.5, "align": "right", "num_format": "#,##0.00"}
        )
        pct_fmt = workbook.add_format(
            {"font_size": 8.5, "align": "right", "num_format": "0.00"}
        )
        total_label_fmt = workbook.add_format(
            {
                "bold": True,
                "font_size": 8.5,
                "align": "right",
                "valign": "vcenter",
                "top": 1,
                "bottom": 6,
            }
        )
        total_left_fmt = workbook.add_format(
            {
                "bold": True,
                "font_size": 8.5,
                "align": "left",
                "valign": "vcenter",
                "top": 1,
                "bottom": 6,
            }
        )
        total_money_fmt = workbook.add_format(
            {
                "bold": True,
                "font_size": 8.5,
                "align": "right",
                "num_format": "#,##0.00",
                "top": 1,
                "bottom": 6,
            }
        )
        sum_title_fmt = workbook.add_format(
            {"bold": True, "font_size": 9.5, "align": "left", "valign": "vcenter"}
        )
        sum_center_title_fmt = workbook.add_format(
            {"bold": True, "font_size": 9.5, "align": "center", "valign": "vcenter"}
        )
        sum_hdr_fmt = workbook.add_format(
            {
                "bold": True,
                "font_size": 8.5,
                "align": "right",
                "bottom": 1,
            }
        )
        sum_lbl_fmt = workbook.add_format({"font_size": 8.5, "align": "left"})
        sum_lbl_bold_fmt = workbook.add_format(
            {"bold": True, "font_size": 8.5, "align": "left"}
        )
        sum_money_fmt = workbook.add_format(
            {"font_size": 8.5, "align": "right", "num_format": "#,##0.00"}
        )
        sum_money_bold_fmt = workbook.add_format(
            {
                "bold": True,
                "font_size": 8.5,
                "align": "right",
                "num_format": "#,##0.00",
                "top": 1,
            }
        )
        sum_int_fmt = workbook.add_format(
            {"font_size": 8.5, "align": "right", "num_format": "#,##0"}
        )
        sum_int_bold_fmt = workbook.add_format(
            {
                "bold": True,
                "font_size": 8.5,
                "align": "right",
                "num_format": "#,##0",
                "top": 1,
            }
        )

        # Column widths (A..AM)
        col_widths = {
            0: 7,  # N° Op.
            1: 12,  # Fecha
            2: 14,  # RIF
            3: 36,  # Proveedor
            4: 9,  # Tipo Prov.
            5: 17,  # N° Comprobante
            6: 13,  # Fecha Ret.
            7: 13,  # Planilla C-80/C-81
            8: 13,  # Expediente
            9: 14,  # Declaración Aduana
            10: 13,  # Fecha Decl.
            11: 15,  # N° Factura
            12: 16,  # N° Control
            13: 15,  # N° ND
            14: 15,  # N° NC
            15: 13,  # Tipo Trans.
            16: 16,  # Doc Afectado
            36: 9,  # % Ret
        }
        for col_idx in range(39):
            sheet.set_column(col_idx, col_idx, col_widths.get(col_idx, 15))

        # Rows 0..3: Title block
        rif_text = f" - RIF {company.vat}" if company.vat else ""
        sheet.merge_range(0, 0, 0, 8, f"{company.name}{rif_text}", title_fmt)
        sheet.merge_range(1, 0, 1, 8, "Libro de Compras", subtitle_fmt)
        sheet.merge_range(
            2,
            0,
            2,
            8,
            f"Del {date_from_fmt} al {date_to_fmt}"
            if date_from_fmt and date_to_fmt
            else "",
            subtitle_fmt,
        )
        sheet.merge_range(
            3, 0, 3, 8, f"Expresado en {currency_label}", subtitle_fmt
        )

        # Row 4: Super-headers (IMPORTACIONES R..Y, INTERNAS Z..AJ)
        sheet.merge_range(4, 17, 4, 24, "IMPORTACIONES", super_hdr_fmt)
        sheet.merge_range(4, 25, 4, 35, "INTERNAS", super_hdr_fmt)

        # Row 5: Column headers
        headers = [
            "N° Op.",
            "Fecha\nDocumento",
            "N° R.I.F.",
            "Proveedor o Razón Social",
            "Tipo\nProv.",
            "N° de\nComprobante",
            "Fecha Aplic.\nRetención",
            "N° Plan.\nC-80 / C-81",
            "N° Expediente\nImportación",
            "N° Declaración\nAduana",
            "Fecha Declaración\nAduana",
            "N° Factura",
            "N° Control del\nDocumento",
            "N° de Nota de\nDébito",
            "N° Nota de\nCrédito",
            "Tipo\nTransacción",
            "N° Documento\nAfectado",
            "Total Import.\nCon IVA",
            "Import. Exentas\n/ Exoneradas",
            "Base 16,00 %",
            "IVA 16,00 %",
            "Base 8,00 %",
            "IVA 8,00 %",
            "Base 31,00 %",
            "IVA 31,00 %",
            "Total Compras\nInter. Con IVA",
            "Compras Sin Derecho\na Crédito IVA",
            "Comp. Inter. Exentas\n/ Exoneradas",
            "Compras\nExoneradas",
            "Compras\nNo Sujetas",
            "Base 16,00 %",
            "IVA 16,00 %",
            "Base 8,00 %",
            "IVA 8,00 %",
            "Base 31,00 %",
            "IVA 31,00 %",
            "% Ret",
            "IVA Ret.\nVendedor",
            "Anticipo IVA",
        ]
        sheet.set_row(5, 30)
        for col_idx, header_text in enumerate(headers):
            sheet.write(5, col_idx, header_text, hdr_fmt)

        sheet.freeze_panes(6, 4)

        def _write_data_row(row_num, values):
            for col_idx, val in enumerate(values):
                if col_idx == 0:
                    sheet.write_number(row_num, col_idx, val, int_fmt)
                elif col_idx in (1, 2, 4, 5, 6, 10, 11, 12, 13, 14, 15, 16):
                    sheet.write_string(row_num, col_idx, str(val or ""), center_fmt)
                elif col_idx in (3, 7, 8, 9):
                    sheet.write_string(row_num, col_idx, str(val or ""), text_fmt)
                elif col_idx == 36:
                    sheet.write_number(row_num, col_idx, float(val or 0.0), pct_fmt)
                else:
                    sheet.write_number(
                        row_num, col_idx, float(val or 0.0), money_fmt
                    )

        row = 6
        next_op = 1
        prior_tot_excel_row = None

        # Upper block: Prior-period retentions applied in current period
        if prior_retentions:
            sheet.merge_range(
                row,
                3,
                row,
                16,
                "RETENCIONES DE OTROS PERIODOS APLICADAS EN EL PERIODO ACTUAL",
                section_fmt,
            )
            row += 1
            prior_start_excel = row + 1
            for item in prior_retentions:
                vals = self._xlsx_row_values(
                    next_op,
                    item["move"],
                    item["tax_values"],
                    item["retention_values"],
                    options=print_options,
                    company=company,
                )
                _write_data_row(row, vals)
                row += 1
                next_op += 1
            prior_end_excel = row

            # Prior-period Totales row (ONLY sums AL=IVA Ret and AM=Anticipo)
            sheet.write(row, 0, "Totales:", total_left_fmt)
            sheet.write_formula(
                row,
                37,
                f"=SUM(AL{prior_start_excel}:AL{prior_end_excel})",
                total_money_fmt,
            )
            sheet.write_formula(
                row,
                38,
                f"=SUM(AM{prior_start_excel}:AM{prior_end_excel})",
                total_money_fmt,
            )
            prior_tot_excel_row = row + 1
            row += 1

            # Explanatory subtotal row matching reference
            sheet.merge_range(
                row,
                30,
                row,
                36,
                "Monto de Retenciones de Otros Períodos Aplicadas en el Mes Actual",
                total_label_fmt,
            )
            sheet.write_formula(
                row, 37, f"=AL{prior_tot_excel_row}", total_money_fmt
            )
            sheet.write_formula(
                row, 38, f"=AM{prior_tot_excel_row}", total_money_fmt
            )
            row += 1

        # Current period detail rows
        detail_start_excel = row + 1
        for move_data in moves_data:
            move = move_data["move"]
            tax_values = (
                self._get_tax_values_from_stored(move)
                if hasattr(move, "purchase_tax_data") and move.purchase_tax_data
                else self._calculate_tax_values(move)
            )
            ret_values = self._get_retention_iva_values(move, print_options)
            vals = self._xlsx_row_values(
                next_op,
                move,
                tax_values,
                ret_values,
                options=print_options,
                company=company,
            )
            _write_data_row(row, vals)
            row += 1
            next_op += 1
        detail_end_excel = row

        # Detail Totales row with dynamic =SUM(...) in all monetary columns
        sheet.write(row, 0, "Totales:", total_left_fmt)
        monetary_col_indices = list(range(17, 36)) + [37, 38]
        for col_idx in monetary_col_indices:
            col_letter = xlsxwriter.utility.xl_col_to_name(col_idx)
            if moves_data:
                sheet.write_formula(
                    row,
                    col_idx,
                    f"=SUM({col_letter}{detail_start_excel}:{col_letter}{detail_end_excel})",
                    total_money_fmt,
                )
            else:
                sheet.write_number(row, col_idx, 0.0, total_money_fmt)
        detail_tot_excel_row = row + 1
        row += 1

        # Total Retención del Período (current + prior)
        sheet.merge_range(
            row, 32, row, 36, "Total Retención del Período", total_label_fmt
        )
        if prior_tot_excel_row:
            sheet.write_formula(
                row,
                37,
                f"=AL{detail_tot_excel_row}+AL{prior_tot_excel_row}",
                total_money_fmt,
            )
            sheet.write_formula(
                row,
                38,
                f"=AM{detail_tot_excel_row}+AM{prior_tot_excel_row}",
                total_money_fmt,
            )
        else:
            sheet.write_formula(
                row, 37, f"=AL{detail_tot_excel_row}", total_money_fmt
            )
            sheet.write_formula(
                row, 38, f"=AM{detail_tot_excel_row}", total_money_fmt
            )
        total_ret_excel_row = row + 1
        row += 2

        # --------------------------------------------------------------
        # Summary Block 1: Crédito Fiscal (left-aligned: A..E label, F Base, G Credit)
        # --------------------------------------------------------------
        sheet.merge_range(
            row, 0, row, 4, f"Crédito Fiscal en {currency_label}", sum_title_fmt
        )
        row += 1
        sheet.write(row, 5, "Base Imp.", sum_hdr_fmt)
        sheet.write(row, 6, "Cred. Fiscal", sum_hdr_fmt)
        row += 1

        t = detail_tot_excel_row
        summary_start_excel = row + 1
        summary_rows_spec = [
            (
                "Total de las Compras de Importación afectadas sólo en alícuota General",
                f"=T{t}",
                f"=U{t}",
                False,
            ),
            (
                "Total de las Compras de Importación afectadas en alícuota General + Adicional",
                f"=X{t}",
                f"=Y{t}",
                False,
            ),
            (
                "Total de las Compras de Importación afectadas en alícuota Reducida",
                f"=V{t}",
                f"=W{t}",
                False,
            ),
            ("Totales Exentos Compras de Importación", f"=S{t}", None, False),
            (
                "Total de las Compras Internas afectadas sólo en alícuota General",
                f"=AE{t}",
                f"=AF{t}",
                False,
            ),
            (
                "Total de las Compras Internas afectadas en alícuota General + Adicional",
                f"=AI{t}",
                f"=AJ{t}",
                False,
            ),
            (
                "Total de las Compras Internas afectadas en alícuota Reducida",
                f"=AG{t}",
                f"=AH{t}",
                False,
            ),
            ("Total de las Compras Exentas Internas", f"=AB{t}", None, False),
            ("Totales de las Compras Exoneradas", f"=AC{t}", None, False),
            ("Totales de las Compras No Sujetas", f"=AD{t}", None, False),
            ("Total de las Compras Sin derecho a Crédito", f"=AA{t}", None, False),
        ]

        summary_row_map = []
        for label, base_formula, credit_formula, is_bold in summary_rows_spec:
            sheet.merge_range(
                row,
                0,
                row,
                4,
                label,
                sum_lbl_bold_fmt if is_bold else sum_lbl_fmt,
            )
            if base_formula is not None:
                sheet.write_formula(row, 5, base_formula, sum_money_fmt)
            if credit_formula is not None:
                sheet.write_formula(row, 6, credit_formula, sum_money_fmt)
            summary_row_map.append(
                (label, row + 1, base_formula is not None, credit_formula is not None, is_bold)
            )
            row += 1
        summary_base_end_excel = row

        # Totales Generales (= sum of all bases + all credits)
        sheet.merge_range(row, 0, row, 4, "Totales Generales", sum_lbl_bold_fmt)
        sheet.write_formula(
            row,
            6,
            f"=SUM(F{summary_start_excel}:F{summary_base_end_excel})"
            f"+SUM(G{summary_start_excel}:G{summary_base_end_excel})",
            sum_money_bold_fmt,
        )
        summary_row_map.append(("Totales Generales", row + 1, False, True, True))
        row += 1

        # Créditos Fiscales Totalmente Deducible
        ded_full_excel = row + 1
        sheet.merge_range(
            row, 0, row, 4, "Créditos Fiscales Totalmente Deducible", sum_lbl_fmt
        )
        sheet.write_formula(
            row,
            6,
            f"=SUM(G{summary_start_excel}:G{summary_base_end_excel})",
            sum_money_fmt,
        )
        summary_row_map.append(
            ("Créditos Fiscales Totalmente Deducible", ded_full_excel, False, True, False)
        )
        row += 1

        # Créditos Fiscales Parcialmente Deducible
        ded_part_excel = row + 1
        sheet.merge_range(
            row, 0, row, 4, "Créditos Fiscales Parcialmente Deducible", sum_lbl_fmt
        )
        sheet.write_number(row, 6, 0.0, sum_money_fmt)
        summary_row_map.append(
            ("Créditos Fiscales Parcialmente Deducible", ded_part_excel, False, True, False)
        )
        row += 1

        # Total Créditos Fiscales Deducibles
        sheet.merge_range(
            row, 0, row, 4, "Total Créditos Fiscales Deducibles", sum_lbl_bold_fmt
        )
        sheet.write_formula(
            row,
            6,
            f"=G{ded_full_excel}+G{ded_part_excel}",
            sum_money_bold_fmt,
        )
        summary_row_map.append(
            ("Total Créditos Fiscales Deducibles", row + 1, False, True, True)
        )
        row += 1

        # Total IVA Retenido al Vendedor
        sheet.merge_range(
            row, 0, row, 4, "Total IVA Retenido al Vendedor", sum_lbl_bold_fmt
        )
        sheet.write_formula(
            row, 6, f"=AL{total_ret_excel_row}", sum_money_bold_fmt
        )
        summary_row_map.append(
            ("Total IVA Retenido al Vendedor", row + 1, False, True, True)
        )
        row += 1

        # Total IVA Retenido (Importación)
        sheet.merge_range(
            row, 0, row, 4, "Total IVA Retenido (Importación)", sum_lbl_fmt
        )
        sheet.write_number(row, 6, 0.0, sum_money_fmt)
        summary_row_map.append(
            ("Total IVA Retenido (Importación)", row + 1, False, True, False)
        )
        row += 1

        # Ajuste a los créditos fiscales de períodos anteriores
        sheet.merge_range(
            row,
            0,
            row,
            4,
            "Ajuste a los créditos fiscales de períodos anteriores",
            sum_lbl_fmt,
        )
        sheet.write_number(row, 6, 0.0, sum_money_fmt)
        summary_row_map.append(
            (
                "Ajuste a los créditos fiscales de períodos anteriores",
                row + 1,
                False,
                True,
                False,
            )
        )
        row += 2

        # --------------------------------------------------------------
        # Summary Block 2: * * * Totales sin Céntimos * * *
        # --------------------------------------------------------------
        sheet.merge_range(
            row,
            0,
            row,
            6,
            "* * * Totales sin Céntimos * * *",
            sum_center_title_fmt,
        )
        row += 1
        sheet.write(row, 5, "Base Imp.", sum_hdr_fmt)
        sheet.write(row, 6, "Cred. Fiscal", sum_hdr_fmt)
        row += 1

        for label, src_excel_row, has_base, has_credit, is_bold in summary_row_map:
            sheet.merge_range(
                row,
                0,
                row,
                4,
                label,
                sum_lbl_bold_fmt if is_bold else sum_lbl_fmt,
            )
            num_fmt = sum_int_bold_fmt if is_bold else sum_int_fmt
            if has_base:
                sheet.write_formula(row, 5, f"=ROUND(F{src_excel_row},0)", num_fmt)
            if has_credit:
                sheet.write_formula(row, 6, f"=ROUND(G{src_excel_row},0)", num_fmt)
            row += 1

        workbook.close()
        output.seek(0)
        file_content = output.read()
        output.close()

        return {
            "file_name": report.get_default_report_filename(print_options, "xlsx"),
            "file_content": file_content,
            "file_type": "xlsx",
        }
