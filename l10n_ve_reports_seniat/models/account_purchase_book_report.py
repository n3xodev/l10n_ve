# Part of Odoo. See LICENSE file for full copyright and licensing details.

from decimal import ROUND_HALF_UP, Decimal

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
                if selected_journal_ids and move.journal_id.id not in selected_journal_ids:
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
            results.append({"move": move, "retention_values": ret_vals})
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
            zero_tax_values = {
                "total_taxed": 0.0,
                "total_exempt": 0.0,
                "base_general": 0.0,
                "amount_general": 0.0,
                "percent_general": 0.0,
                "base_reduced": 0.0,
                "amount_reduced": 0.0,
                "percent_reduced": 0.0,
                "base_extend": 0.0,
                "amount_extend": 0.0,
                "percent_extend": 0.0,
            }
            for prior_idx, prior_item in enumerate(prior_retentions, start=1):
                move = prior_item["move"]
                ret_vals = prior_item["retention_values"]
                prior_iva_retained_total += ret_vals.get("iva_retained", 0.0)
                line_columns, _row_nums = self._build_move_columns(
                    report, move, zero_tax_values, ret_vals, options, prior_idx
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

            lines.append(
                self._build_totals_line(
                    report,
                    options,
                    {"iva_retained": prior_iva_retained_total},
                    name=_("Subtotal Retenciones de Otros Períodos:"),
                    markup="prior_period_retentions_subtotal",
                    summable_labels={"iva_retained"},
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
        for index, move_data in enumerate(moves_data, start=1):
            move = move_data["move"]
            tax_values = (
                self._get_tax_values_from_stored(move)
                if hasattr(move, "purchase_tax_data") and move.purchase_tax_data
                else self._calculate_tax_values(move)
            )
            retention_values = self._get_retention_iva_values(move, options)
            line_columns, row_numeric_values = self._build_move_columns(
                report, move, tax_values, retention_values, options, index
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

        # Summary separator and title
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
                name=_("RESUMEN - CRÉDITO FISCAL"),
                line_class="resume_title",
            )
        )

        current_iva_retained = detail_totals.get("iva_retained", 0.0)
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
        return "--"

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
        return [
            # Importaciones
            {
                "name": _("Importaciones Exentas o Exoneradas"),
                "key": "imports_exempt",
                "show_base": True,
                "show_amount": True,
            },
            {
                "name": _("Importaciones Gravadas por Alícuota General (16%)"),
                "key": "imports_general",
                "show_base": True,
                "show_amount": True,
            },
            {
                "name": _("Importaciones Gravadas por Alícuota Reducida (8%)"),
                "key": "imports_reduced",
                "show_base": True,
                "show_amount": True,
            },
            {
                "name": _("Importaciones Gravadas por Alícuota Adicional (31%)"),
                "key": "imports_extend",
                "show_base": True,
                "show_amount": True,
            },
            # Compras Internas
            {
                "name": _("Compras Internas Exentas o No Gravadas"),
                "key": "exempt",
                "show_base": True,
                "show_amount": True,
            },
            {
                "name": _("Compras Internas Gravadas por Alícuota General (16%)"),
                "key": "general",
                "show_base": True,
                "show_amount": True,
            },
            {
                "name": _("Compras Internas Gravadas por Alícuota Reducida (8%)"),
                "key": "reduced",
                "show_base": True,
                "show_amount": True,
            },
            {
                "name": _("Compras Internas Gravadas por Alícuota Adicional (31%)"),
                "key": "extend",
                "show_base": True,
                "show_amount": True,
            },
            # Totales Generales
            {
                "name": _("Total Compras y Créditos Fiscales del Período"),
                "key": "total",
                "is_total": True,
                "show_base": True,
                "show_amount": True,
            },
            # Créditos Deducibles
            {
                "name": _("Total Créditos Fiscales Deducibles"),
                "key": "deductible_credits",
                "is_total": True,
                "show_base": False,
                "show_amount": True,
            },
            # IVA Retenido
            {
                "name": _("IVA Retenido a Proveedores (Período Actual)"),
                "key": "iva_retained_current",
                "show_base": False,
                "show_amount": True,
            },
            {
                "name": _("IVA Retenido de Otros Períodos"),
                "key": "iva_retained_prior",
                "show_base": False,
                "show_amount": True,
            },
            {
                "name": _("Total IVA Retenido"),
                "key": "iva_retained_total",
                "is_total": True,
                "show_base": False,
                "show_amount": True,
            },
            # Ajustes
            {
                "name": _("Ajustes a los Créditos Fiscales de Períodos Anteriores"),
                "key": "adjustments",
                "show_base": True,
                "show_amount": True,
            },
        ]

    def _build_resume_section_line(
        self, report, options, section, section_data, *, rounded=False
    ):
        base_val = section_data.get("base_net", 0.0)
        amount_val = section_data.get("amount_net", 0.0)
        if rounded:
            base_val = self._round_without_cents(base_val)
            amount_val = self._round_without_cents(amount_val)

        line_columns = []
        for column in options["columns"]:
            col_expr_label = column["expression_label"]
            col_meta = (
                {**column, "figure_type": "integer"} if rounded else column
            )
            if col_expr_label == "tax_base_general_aliquot" and section.get(
                "show_base", True
            ):
                line_columns.append(
                    report._build_column_dict(
                        base_val,
                        col_meta,
                        options=options,
                    )
                )
            elif col_expr_label == "amount_general_aliquot" and section.get(
                "show_amount", True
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
        company = self.env.company

        resume_data = self._calculate_resume_data(
            moves,
            company,
            current_iva_retained=current_iva_retained,
            prior_iva_retained=prior_iva_retained,
        )
        resume_sections = self._get_resume_sections()
        empty_section = {
            "base_invoices": 0.0,
            "amount_invoices": 0.0,
            "base_credits": 0.0,
            "amount_credits": 0.0,
            "base_net": 0.0,
            "amount_net": 0.0,
        }

        for section in resume_sections:
            section_data = resume_data.get(section["key"], empty_section)
            resume_lines.append(
                self._build_resume_section_line(
                    report, options, section, section_data, rounded=False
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
                name=_("Totales sin Céntimos"),
                line_class="resume_title",
            )
        )
        for section in resume_sections:
            section_data = resume_data.get(section["key"], empty_section)
            resume_lines.append(
                self._build_resume_section_line(
                    report, options, section, section_data, rounded=True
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
            "general",
            "reduced",
            "extend",
            "adjustments",
            "total",
            "deductible_credits",
            "iva_retained_current",
            "iva_retained_prior",
            "iva_retained_total",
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

        result["deductible_credits"]["amount_invoices"] = result["total"][
            "amount_invoices"
        ]
        result["deductible_credits"]["amount_credits"] = result["total"][
            "amount_credits"
        ]
        result["deductible_credits"]["amount_net"] = result["total"]["amount_net"]

        result["iva_retained_current"]["amount_net"] = current_iva_retained
        result["iva_retained_prior"]["amount_net"] = prior_iva_retained
        result["iva_retained_total"]["amount_net"] = (
            current_iva_retained + prior_iva_retained
        )

        return result
