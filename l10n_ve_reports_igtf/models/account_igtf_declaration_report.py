# Part of Odoo. See LICENSE file for full copyright and licensing details.

import calendar
from datetime import datetime, time, timezone
from zoneinfo import ZoneInfo

from odoo import api, fields, models
from odoo.tools.float_utils import float_is_zero
from odoo.tools.misc import format_date


class IgtfDeclarationReportCustomHandler(models.AbstractModel):
    _name = "account.igtf.declaration.report.handler.oca"
    _inherit = "account.report.custom.handler.oca"
    _description = "SENIAT Biweekly IGTF Declaration Report Custom Handler"

    def _get_custom_display_config(self):
        return {
            "css_custom_class": "igtf_declaration_report",
        }

    @api.model
    def _get_biweekly_period_dates(self, reference_date):
        """Return ``(date_from, date_to)`` for the Venezuelan quincena
        containing ``reference_date`` (1..15 or 16..last day of month).
        """
        if reference_date.day <= 15:
            return reference_date.replace(day=1), reference_date.replace(day=15)
        last_day = calendar.monthrange(reference_date.year, reference_date.month)[1]
        return reference_date.replace(day=16), reference_date.replace(day=last_day)

    def _custom_options_initializer(self, report, options, previous_options):
        super()._custom_options_initializer(
            report, options, previous_options=previous_options
        )
        options["unfold_all"] = options.get("unfold_all", True)
        # Default to current biweekly (quincenal) period unless user/caller
        # explicitly provided a date option.
        if not (previous_options and previous_options.get("date")):
            today = fields.Date.context_today(self)
            q_from, q_to = self._get_biweekly_period_dates(today)
            date_opt = options.setdefault("date", {})
            date_opt["mode"] = "range"
            date_opt["filter"] = "custom"
            date_opt["period_type"] = "custom"
            date_opt["date_from"] = fields.Date.to_string(q_from)
            date_opt["date_to"] = fields.Date.to_string(q_to)
            date_opt["string"] = (
                f"{format_date(self.env, q_from, date_format='dd/MM/yyyy')} - "
                f"{format_date(self.env, q_to, date_format='dd/MM/yyyy')}"
            )
            column_headers = options.get("column_headers")
            if (
                column_headers
                and isinstance(column_headers[0], list)
                and column_headers[0]
                and isinstance(column_headers[0][0], dict)
            ):
                column_headers[0][0]["name"] = date_opt["string"]

    def _get_selected_company_ids(self, report, options):
        """Return selected company IDs strictly scoped to ``self.env.companies``.

        Prevents cross-company data disclosure when client-supplied RPC options
        are passed to ``get_report_information`` and later used with ``.sudo()``.
        """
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

    def _get_user_tz(self):
        tz_name = (
            self.env.context.get("tz")
            or self.env.user.tz
            or "America/Caracas"
        )
        try:
            return ZoneInfo(tz_name)
        except Exception:
            return ZoneInfo("America/Caracas")

    def _local_date_bounds_to_utc(self, date_from, date_to):
        """Convert inclusive local date bounds to naive UTC datetimes."""
        user_tz = self._get_user_tz()
        dt_from_utc = None
        dt_to_utc = None
        if date_from:
            dt_from_local = datetime.combine(date_from, time.min, tzinfo=user_tz)
            dt_from_utc = dt_from_local.astimezone(timezone.utc).replace(
                tzinfo=None
            )
        if date_to:
            dt_to_local = datetime.combine(date_to, time.max, tzinfo=user_tz)
            dt_to_utc = dt_to_local.astimezone(timezone.utc).replace(tzinfo=None)
        return dt_from_utc, dt_to_utc

    def _get_primary_igtf_currency(self, company):
        if company.l10n_ve_igtf_currency_ids:
            return company.l10n_ve_igtf_currency_ids[:1]
        usd = self.env.ref("base.USD", raise_if_not_found=False)
        return usd or company.currency_id

    def _convert_to_foreign_and_rate(
        self, base_company, company, doc_date, preferred_currency=None
    ):
        """Return ``(foreign_amount, exchange_rate)`` for a company-currency base."""
        company_currency = company.currency_id
        fx_currency = (
            preferred_currency
            if preferred_currency and preferred_currency != company_currency
            else self._get_primary_igtf_currency(company)
        )
        if not fx_currency or fx_currency == company_currency:
            return base_company, 1.0 if base_company else 0.0

        rate = fx_currency._convert(
            1.0, company_currency, company, doc_date, round=False
        )
        if company_currency.is_zero(base_company):
            return 0.0, round(rate, 4)
        foreign_amount = company_currency._convert(
            base_company, fx_currency, company, doc_date
        )
        effective_rate = (
            round(abs(base_company) / abs(foreign_amount), 4)
            if not fx_currency.is_zero(foreign_amount)
            else round(rate, 4)
        )
        return foreign_amount, effective_rate

    def _is_fiscal_machine_move(self, move):
        return bool(
            getattr(move, "l10n_ve_serial_number", False)
            and getattr(move, "l10n_ve_report_z", False)
        )

    def _extract_pos_payments_igtf(self, move):
        """Extract IGTF data from POS payments linked to ``move`` via hasattr."""
        if not (
            hasattr(move, "_l10n_ve_pos_igtf_pos_payments_for_move")
            and hasattr(move, "_l10n_ve_pos_igtf_collect_amounts")
        ):
            return None

        pos_payments = move._l10n_ve_pos_igtf_pos_payments_for_move()
        if not pos_payments:
            return None

        bi_doc, bi_comp, _igtf_doc, igtf_comp = (
            move._l10n_ve_pos_igtf_collect_amounts(pos_payments)
        )
        company_currency = move.company_currency_id
        if company_currency.is_zero(igtf_comp):
            return None

        multiplier = -1.0 if move.move_type == "out_refund" else 1.0
        base_company = company_currency.round(abs(bi_comp) * multiplier)
        igtf_company = company_currency.round(abs(igtf_comp) * multiplier)
        doc_date = move.invoice_date or move.date or fields.Date.context_today(self)

        igtf_payments = pos_payments.filtered(
            lambda p: getattr(p, "include_igtf", False)
            or not company_currency.is_zero(
                p._l10n_ve_pos_get_effective_igtf_amount()
                if hasattr(p, "_l10n_ve_pos_get_effective_igtf_amount")
                else getattr(p, "igtf_amount", 0.0)
            )
        )
        ops_count = len(igtf_payments) or 1

        # Only sum raw foreign amounts directly when all foreign payments share
        # a single foreign currency; mixed currencies are converted cleanly.
        distinct_fx_currencies = set()
        fx_currency = None
        foreign_total = 0.0
        has_explicit_foreign = False
        for pay in igtf_payments:
            pay_cur = getattr(pay, "payment_currency_id", False) or getattr(
                pay.payment_method_id, "payment_currency_id", False
            )
            if pay_cur and pay_cur != company_currency:
                distinct_fx_currencies.add(pay_cur.id)
                fx_currency = fx_currency or pay_cur
                raw_fx = getattr(pay, "foreign_amount", 0.0)
                if raw_fx:
                    foreign_total += abs(raw_fx) * multiplier
                    has_explicit_foreign = True

        if (
            len(distinct_fx_currencies) == 1
            and has_explicit_foreign
            and fx_currency
            and not fx_currency.is_zero(foreign_total)
        ):
            foreign_amount = fx_currency.round(foreign_total)
            exchange_rate = round(abs(base_company) / abs(foreign_amount), 4)
        elif move.currency_id != company_currency and not move.currency_id.is_zero(
            bi_doc
        ):
            foreign_amount = move.currency_id.round(abs(bi_doc) * multiplier)
            exchange_rate = round(abs(base_company) / abs(foreign_amount), 4)
        else:
            preferred = fx_currency if len(distinct_fx_currencies) == 1 else None
            foreign_amount, exchange_rate = self._convert_to_foreign_and_rate(
                base_company,
                move.company_id,
                doc_date,
                preferred_currency=preferred,
            )

        return {
            "operations_count": ops_count,
            "foreign_payment_amount": foreign_amount,
            "exchange_rate": exchange_rate,
            "igtf_base": base_company,
            "igtf_amount": igtf_company,
            "document_date": doc_date,
        }

    def _get_reconciled_igtf_payments(self, move):
        """Return posted ``account.payment`` records with IGTF reconciled to ``move``."""
        receivable_lines = move.line_ids.filtered(
            lambda l: l.account_id.account_type == "asset_receivable"
        )
        partials = (
            receivable_lines.matched_debit_ids
            | receivable_lines.matched_credit_ids
        )
        payments = self.env["account.payment"]
        for pr in partials:
            pay_line = (
                pr.debit_move_id
                if pr.debit_move_id.payment_id
                else pr.credit_move_id
                if pr.credit_move_id.payment_id
                else False
            )
            if (
                pay_line
                and pay_line.payment_id.l10n_ve_apply_igtf
                and pay_line.payment_id.move_id.state == "posted"
            ):
                payments |= pay_line.payment_id
        return payments

    def _compute_payment_subset_igtf_for_move(self, move, in_period_payments):
        """Compute IGTF base and tax in company currency for a subset of
        reconciled IGTF payments belonging to the current declaration period.
        """
        company = move.company_id
        company_currency = move.company_currency_id
        percent = company.l10n_ve_igtf_percent or 0.0
        if percent <= 0.0 or not in_period_payments:
            return 0.0, 0.0
        rate = percent / 100.0

        igtf_account = company.l10n_ve_igtf_account_id
        total_igtf_comp = 0.0
        total_base_comp = 0.0
        for payment in in_period_payments:
            reconciled_moves = payment.reconciled_invoice_ids.filtered(
                lambda m: m.move_type in ("out_invoice", "out_refund")
            )
            share = 1.0
            if len(reconciled_moves) > 1:
                total_reconciled = sum(
                    abs(m.amount_total_signed) for m in reconciled_moves
                )
                if total_reconciled:
                    share = abs(move.amount_total_signed) / total_reconciled

            pay_igtf_comp = 0.0
            if igtf_account and payment.move_id:
                igtf_lines = payment.move_id.line_ids.filtered(
                    lambda l: l.account_id == igtf_account
                )
                pay_igtf_comp = abs(sum(igtf_lines.mapped("balance")))
            if company_currency.is_zero(pay_igtf_comp):
                _cur_amt, comp_amt = payment._l10n_ve_get_igtf_amounts()
                pay_igtf_comp = abs(comp_amt)

            igtf_share = company_currency.round(pay_igtf_comp * share)
            base_share = company_currency.round(igtf_share / rate)
            total_igtf_comp += igtf_share
            total_base_comp += base_share

        return (
            company_currency.round(total_base_comp),
            company_currency.round(total_igtf_comp),
        )

    def _extract_standard_move_igtf(self, move, date_from=None, date_to=None):
        """Extract IGTF data from standard invoicing (``l10n_ve_igtf``).

        - Invoice-accrual moves (and refunds inheriting accrual) are attributed
          to ``move.date``.
        - Payment-split moves (accrual disabled) are attributed to the payment
          dates within ``[date_from, date_to]`` per SENIAT Providencia
          SNAT/2022/000013 so payments collected in a later quincena are never
          dropped.
        """
        company = move.company_id
        company_currency = move.company_currency_id
        move_doc_date = move.invoice_date or move.date or fields.Date.context_today(self)
        multiplier = -1.0 if move.move_type == "out_refund" else 1.0

        is_accrual = move.l10n_ve_igtf_invoice_has_igtf_accrual() or (
            move.move_type == "out_refund"
            and move.reversed_entry_id
            and move.l10n_ve_igtf_document_has_igtf()
        )

        if is_accrual:
            if (date_from and move.date and move.date < date_from) or (
                date_to and move.date and move.date > date_to
            ):
                return None
            base_cur, base_comp, _igtf_cur, igtf_comp = (
                move._l10n_ve_igtf_get_collected_amounts(include_base=True)
            )
            if company_currency.is_zero(igtf_comp):
                return None
            base_company = company_currency.round(abs(base_comp) * multiplier)
            igtf_company = company_currency.round(abs(igtf_comp) * multiplier)
            ops_count = 1
            effective_date = move_doc_date
            if move.currency_id != company_currency and not move.currency_id.is_zero(
                base_cur
            ):
                foreign_amount = move.currency_id.round(abs(base_cur) * multiplier)
                exchange_rate = round(abs(base_company) / abs(foreign_amount), 4)
            else:
                foreign_amount, exchange_rate = self._convert_to_foreign_and_rate(
                    base_company, company, effective_date
                )
            return {
                "operations_count": ops_count,
                "foreign_payment_amount": foreign_amount,
                "exchange_rate": exchange_rate,
                "igtf_base": base_company,
                "igtf_amount": igtf_company,
                "document_date": effective_date,
            }

        # Payment-split mode: filter reconciled IGTF payments by declaration period
        all_igtf_payments = self._get_reconciled_igtf_payments(move)
        if not all_igtf_payments:
            return None

        in_period_payments = all_igtf_payments.filtered(
            lambda p: (not date_from or (p.date and p.date >= date_from))
            and (not date_to or (p.date and p.date <= date_to))
        )
        if not in_period_payments:
            return None

        ops_count = len(in_period_payments)
        latest_pay_date = max(in_period_payments.mapped("date"))
        move_in_period = (not date_from or (move.date and move.date >= date_from)) and (
            not date_to or (move.date and move.date <= date_to)
        )
        effective_date = move_doc_date if move_in_period else latest_pay_date

        if len(in_period_payments) == len(all_igtf_payments):
            base_cur, base_comp, _igtf_cur, igtf_comp = (
                move._l10n_ve_igtf_get_collected_amounts(include_base=True)
            )
            if company_currency.is_zero(igtf_comp):
                return None
            base_company = company_currency.round(abs(base_comp) * multiplier)
            igtf_company = company_currency.round(abs(igtf_comp) * multiplier)
            if move.currency_id != company_currency and not move.currency_id.is_zero(
                base_cur
            ):
                foreign_amount = move.currency_id.round(abs(base_cur) * multiplier)
                exchange_rate = round(abs(base_company) / abs(foreign_amount), 4)
            else:
                fx_payments = in_period_payments.filtered(
                    lambda p: p.currency_id != company_currency
                )
                preferred_cur = fx_payments[:1].currency_id if fx_payments else None
                foreign_amount, exchange_rate = self._convert_to_foreign_and_rate(
                    base_company,
                    company,
                    effective_date,
                    preferred_currency=preferred_cur,
                )
        else:
            base_comp_abs, igtf_comp_abs = (
                self._compute_payment_subset_igtf_for_move(move, in_period_payments)
            )
            if company_currency.is_zero(igtf_comp_abs):
                return None
            base_company = company_currency.round(base_comp_abs * multiplier)
            igtf_company = company_currency.round(igtf_comp_abs * multiplier)
            fx_payments = in_period_payments.filtered(
                lambda p: p.currency_id != company_currency
            )
            preferred_cur = fx_payments[:1].currency_id if fx_payments else None
            foreign_amount, exchange_rate = self._convert_to_foreign_and_rate(
                base_company,
                company,
                effective_date,
                preferred_currency=preferred_cur,
            )

        return {
            "operations_count": ops_count,
            "foreign_payment_amount": foreign_amount,
            "exchange_rate": exchange_rate,
            "igtf_base": base_company,
            "igtf_amount": igtf_company,
            "document_date": effective_date,
        }

    def _extract_unbilled_pos_order_igtf(self, order):
        """Extract IGTF data from an un-invoiced ``pos.order`` with IGTF."""
        company = order.company_id
        company_currency = company.currency_id
        order_cur = order.currency_id or company_currency
        order_date = (
            fields.Date.context_today(self, timestamp=order.date_order)
            if order.date_order
            else fields.Date.context_today(self)
        )
        order_sign = -1.0 if order.amount_total < 0 else 1.0

        igtf_raw = getattr(order, "igtf_amount", 0.0) or 0.0
        if order_cur.is_zero(igtf_raw):
            igtf_raw = sum(
                order.payment_ids.mapped(
                    lambda p: p._l10n_ve_pos_get_effective_igtf_amount()
                    if hasattr(p, "_l10n_ve_pos_get_effective_igtf_amount")
                    else getattr(p, "igtf_amount", 0.0)
                )
            )
        if order_cur.is_zero(igtf_raw):
            return None

        bi_raw = getattr(order, "bi_igtf", 0.0) or 0.0
        if order_cur.is_zero(bi_raw):
            bi_raw = sum(
                order.payment_ids.mapped(
                    lambda p: p._l10n_ve_pos_get_effective_igtf_base_amount()
                    if hasattr(p, "_l10n_ve_pos_get_effective_igtf_base_amount")
                    else (
                        abs(p.amount) if getattr(p, "include_igtf", False) else 0.0
                    )
                )
            )

        if order_cur == company_currency:
            base_company = company_currency.round(abs(bi_raw) * order_sign)
            igtf_company = company_currency.round(abs(igtf_raw) * order_sign)
        else:
            base_company = company_currency.round(
                order_cur._convert(
                    abs(bi_raw) * order_sign,
                    company_currency,
                    company,
                    order_date,
                )
            )
            igtf_company = company_currency.round(
                order_cur._convert(
                    abs(igtf_raw) * order_sign,
                    company_currency,
                    company,
                    order_date,
                )
            )

        igtf_payments = order.payment_ids.filtered(
            lambda p: getattr(p, "include_igtf", False)
            or not order_cur.is_zero(getattr(p, "igtf_amount", 0.0))
        )
        ops_count = len(igtf_payments) or 1
        foreign_amount, exchange_rate = self._convert_to_foreign_and_rate(
            base_company, company, order_date
        )

        return {
            "operations_count": ops_count,
            "foreign_payment_amount": foreign_amount,
            "exchange_rate": exchange_rate,
            "igtf_base": base_company,
            "igtf_amount": igtf_company,
            "document_date": order_date,
        }

    def _is_cancelled_igtf_move(self, move):
        if move.state != "cancel":
            return False
        company = move.company_id
        if not company.l10n_ve_igtf_feature_active:
            return False
        if move._l10n_ve_igtf_aml():
            return True
        if (
            move.currency_id
            and move.currency_id in company.l10n_ve_igtf_currency_ids
        ):
            return True
        return False

    def _collect_declaration_entries(self, report, options):
        """Collect and combine both data sources:
        1. Fiscal machine POS sales (grouped by date, serial, Report Z).
        2. Standard invoicing and non-fiscal-machine POS sales (one row/doc).
        """
        date_from_str = options.get("date", {}).get("date_from")
        date_to_str = options.get("date", {}).get("date_to")
        date_from = fields.Date.to_date(date_from_str) if date_from_str else None
        date_to = fields.Date.to_date(date_to_str) if date_to_str else None
        company_ids = self._get_selected_company_ids(report, options)
        selected_journal_ids = [
            journal["id"] for journal in report._get_options_journals(options)
        ]

        move_domain = [
            ("move_type", "in", ["out_invoice", "out_refund"]),
            ("state", "in", ["posted", "cancel"]),
            ("company_id", "in", company_ids),
        ]
        if date_from:
            move_domain.append(("date", ">=", date_from))
        if date_to:
            move_domain.append(("date", "<=", date_to))
        if selected_journal_ids:
            move_domain.append(("journal_id", "in", selected_journal_ids))

        moves = self.env["account.move"].search(
            move_domain, order="invoice_date asc, date asc, id asc"
        )

        # Also pull posted moves paid with IGTF during this period even if the
        # invoice itself was posted in an earlier quincena (payment-split mode).
        pay_domain = [
            ("l10n_ve_apply_igtf", "=", True),
            ("move_id.state", "=", "posted"),
            ("company_id", "in", company_ids),
        ]
        if date_from:
            pay_domain.append(("date", ">=", date_from))
        if date_to:
            pay_domain.append(("date", "<=", date_to))
        in_period_payments = self.env["account.payment"].search(pay_domain)
        if in_period_payments:
            paid_moves = in_period_payments.mapped("reconciled_invoice_ids").filtered(
                lambda m: m.move_type in ("out_invoice", "out_refund")
                and m.state == "posted"
                and m.company_id.id in company_ids
                and (not selected_journal_ids or m.journal_id.id in selected_journal_ids)
            )
            extra_moves = paid_moves - moves
            if extra_moves:
                moves = (moves | extra_moves).sorted(
                    key=lambda m: (
                        m.invoice_date or m.date or fields.Date.today(),
                        m.id,
                    )
                )

        # Group dict for fiscal machine sales: key -> (date_obj, serial, report_z)
        fiscal_groups = {}
        standard_entries = []

        for move in moves:
            doc_date = move.invoice_date or move.date
            if self._is_fiscal_machine_move(move):
                if move.state == "cancel":
                    if self._is_cancelled_igtf_move(move):
                        standard_entries.append(
                            {
                                "sort_key": (
                                    doc_date or fields.Date.today(),
                                    1,
                                    move.id,
                                ),
                                "model": "account.move",
                                "res_id": move.id,
                                "markup": "igtf_cancelled_line",
                                "name": move.l10n_ve_invoice_number
                                or move.name
                                or "",
                                "document_date": doc_date,
                                "invoice_number": move.l10n_ve_invoice_number
                                or move.name
                                or "",
                                "control_number": "",
                                "report_z": move.l10n_ve_report_z or "",
                                "fiscal_machine": move.l10n_ve_serial_number or "",
                                "vat": move.partner_id.vat or "",
                                "partner_name": "ANULADA",
                                "operations_count": 0,
                                "foreign_payment_amount": 0.0,
                                "exchange_rate": 0.0,
                                "igtf_base": 0.0,
                                "igtf_amount": 0.0,
                            }
                        )
                    continue

                igtf_data = self._extract_pos_payments_igtf(
                    move
                ) or self._extract_standard_move_igtf(
                    move, date_from=date_from, date_to=date_to
                )
                if not igtf_data:
                    continue

                eff_date = igtf_data.get("document_date") or doc_date
                group_key = (
                    eff_date,
                    move.l10n_ve_serial_number or "",
                    move.l10n_ve_report_z or "",
                )
                grp = fiscal_groups.setdefault(
                    group_key,
                    {
                        "date": eff_date,
                        "serial_number": move.l10n_ve_serial_number or "",
                        "report_z": move.l10n_ve_report_z or "",
                        "invoice_numbers": [],
                        "first_move_id": move.id,
                        "operations_count": 0,
                        "foreign_payment_amount": 0.0,
                        "igtf_base": 0.0,
                        "igtf_amount": 0.0,
                    },
                )
                inv_num = move.l10n_ve_invoice_number or move.name or ""
                if inv_num:
                    grp["invoice_numbers"].append(inv_num)
                grp["operations_count"] += 1
                grp["foreign_payment_amount"] += igtf_data[
                    "foreign_payment_amount"
                ]
                grp["igtf_base"] += igtf_data["igtf_base"]
                grp["igtf_amount"] += igtf_data["igtf_amount"]
                continue

            # Source 2: standard invoicing & non-fiscal-machine POS moves
            if move.state == "cancel":
                if self._is_cancelled_igtf_move(move):
                    standard_entries.append(
                        {
                            "sort_key": (
                                doc_date or fields.Date.today(),
                                1,
                                move.id,
                            ),
                            "model": "account.move",
                            "res_id": move.id,
                            "markup": "igtf_cancelled_line",
                            "name": move.name or "",
                            "document_date": doc_date,
                            "invoice_number": move.name or "",
                            "control_number": (
                                getattr(move, "l10n_ve_control_number", "") or ""
                            ),
                            "report_z": "",
                            "fiscal_machine": "",
                            "vat": move.partner_id.vat or "",
                            "partner_name": "ANULADA",
                            "operations_count": 0,
                            "foreign_payment_amount": 0.0,
                            "exchange_rate": 0.0,
                            "igtf_base": 0.0,
                            "igtf_amount": 0.0,
                        }
                    )
                continue

            igtf_data = self._extract_pos_payments_igtf(
                move
            ) or self._extract_standard_move_igtf(
                move, date_from=date_from, date_to=date_to
            )
            if not igtf_data:
                continue

            eff_date = igtf_data.get("document_date") or doc_date
            standard_entries.append(
                {
                    "sort_key": (eff_date or fields.Date.today(), 1, move.id),
                    "model": "account.move",
                    "res_id": move.id,
                    "markup": "igtf_move_line",
                    "name": move.name or "",
                    "document_date": eff_date,
                    "invoice_number": move.name or "",
                    "control_number": (
                        getattr(move, "l10n_ve_control_number", "") or ""
                    ),
                    "report_z": "",
                    "fiscal_machine": "",
                    "vat": move.partner_id.vat or "",
                    "partner_name": (
                        move.invoice_partner_display_name
                        or move.partner_id.name
                        or ""
                    ),
                    "operations_count": igtf_data["operations_count"],
                    "foreign_payment_amount": igtf_data["foreign_payment_amount"],
                    "exchange_rate": igtf_data["exchange_rate"],
                    "igtf_base": igtf_data["igtf_base"],
                    "igtf_amount": igtf_data["igtf_amount"],
                }
            )

        # Also cover un-invoiced POS orders when l10n_ve_pos_igtf is installed
        if "pos.order" in self.env and hasattr(
            self.env["pos.order"], "igtf_amount"
        ):
            dt_from_utc, dt_to_utc = self._local_date_bounds_to_utc(
                date_from, date_to
            )
            pos_domain = [
                ("account_move", "=", False),
                ("state", "in", ["paid", "done", "invoiced"]),
                ("company_id", "in", company_ids),
            ]
            if dt_from_utc:
                pos_domain.append(("date_order", ">=", dt_from_utc))
            if dt_to_utc:
                pos_domain.append(("date_order", "<=", dt_to_utc))
            if selected_journal_ids:
                pos_domain.append(
                    ("session_id.config_id.journal_id", "in", selected_journal_ids)
                )
            # Accounting-readonly users running SENIAT reports may not hold POS
            # ACLs; company_ids are already strictly intersected with
            # self.env.companies.ids above.
            pos_orders = (
                self.env["pos.order"]
                .sudo()
                .search(pos_domain, order="date_order asc, id asc")
            )
            for order in pos_orders:
                igtf_data = self._extract_unbilled_pos_order_igtf(order)
                if not igtf_data:
                    continue
                order_date = igtf_data["document_date"]
                serial = getattr(order, "l10n_ve_pos_fiscal_serial", "") or ""
                report_z = getattr(order, "l10n_ve_pos_fiscal_report_z", "") or ""
                fiscal_inv = (
                    getattr(order, "l10n_ve_pos_fiscal_invoice_number", "")
                    or order.pos_reference
                    or order.name
                    or ""
                )
                if serial and report_z:
                    group_key = (order_date, serial, report_z)
                    grp = fiscal_groups.setdefault(
                        group_key,
                        {
                            "date": order_date,
                            "serial_number": serial,
                            "report_z": report_z,
                            "invoice_numbers": [],
                            "first_move_id": None,
                            "operations_count": 0,
                            "foreign_payment_amount": 0.0,
                            "igtf_base": 0.0,
                            "igtf_amount": 0.0,
                        },
                    )
                    if fiscal_inv:
                        grp["invoice_numbers"].append(fiscal_inv)
                    grp["operations_count"] += 1
                    grp["foreign_payment_amount"] += igtf_data[
                        "foreign_payment_amount"
                    ]
                    grp["igtf_base"] += igtf_data["igtf_base"]
                    grp["igtf_amount"] += igtf_data["igtf_amount"]
                else:
                    standard_entries.append(
                        {
                            "sort_key": (order_date, 2, order.id),
                            "model": None,
                            "res_id": None,
                            "markup": f"igtf_pos_order_{order.id}",
                            "name": fiscal_inv,
                            "document_date": order_date,
                            "invoice_number": fiscal_inv,
                            "control_number": "",
                            "report_z": "",
                            "fiscal_machine": "",
                            "vat": order.partner_id.vat or "",
                            "partner_name": order.partner_id.name or "",
                            "operations_count": igtf_data["operations_count"],
                            "foreign_payment_amount": igtf_data[
                                "foreign_payment_amount"
                            ],
                            "exchange_rate": igtf_data["exchange_rate"],
                            "igtf_base": igtf_data["igtf_base"],
                            "igtf_amount": igtf_data["igtf_amount"],
                        }
                    )

        # Convert grouped fiscal-machine buckets into report entries
        company_currency = self.env.company.currency_id
        fiscal_entries = []
        for (_d, serial, report_z), grp in sorted(
            fiscal_groups.items(),
            key=lambda item: (
                item[0][0] or fields.Date.today(),
                item[0][1],
                item[0][2],
            ),
        ):
            inv_nums = sorted(
                grp["invoice_numbers"],
                key=lambda x: (0, int(x)) if x.isdigit() else (1, x),
            )
            if not inv_nums:
                inv_range = ""
            elif len(inv_nums) == 1 or inv_nums[0] == inv_nums[-1]:
                inv_range = inv_nums[0]
            else:
                inv_range = f"{inv_nums[0]} - {inv_nums[-1]}"

            fx_amt = round(grp["foreign_payment_amount"], 2)
            base_amt = company_currency.round(grp["igtf_base"])
            igtf_amt = company_currency.round(grp["igtf_amount"])
            rate = (
                round(abs(base_amt) / abs(fx_amt), 4)
                if not float_is_zero(fx_amt, precision_digits=2)
                else 0.0
            )
            grp_date_str = fields.Date.to_string(grp["date"]) if grp["date"] else ""

            fiscal_entries.append(
                {
                    "sort_key": (
                        grp["date"] or fields.Date.today(),
                        0,
                        f"{serial}_{report_z}",
                    ),
                    "model": "account.move" if grp["first_move_id"] else None,
                    "res_id": grp["first_move_id"],
                    "markup": f"igtf_fiscal_group_{grp_date_str}_{serial}_{report_z}",
                    "name": "RESUMEN DE VENTAS",
                    "document_date": grp["date"],
                    "invoice_number": inv_range,
                    "control_number": "",
                    "report_z": report_z,
                    "fiscal_machine": serial,
                    "vat": "RESUMEN",
                    "partner_name": "RESUMEN DE VENTAS",
                    "operations_count": grp["operations_count"],
                    "foreign_payment_amount": fx_amt,
                    "exchange_rate": rate,
                    "igtf_base": base_amt,
                    "igtf_amount": igtf_amt,
                }
            )

        all_entries = fiscal_entries + standard_entries
        all_entries.sort(
            key=lambda e: (e["sort_key"][0], e["sort_key"][1], str(e["sort_key"][2]))
        )
        return all_entries

    def _build_entry_columns(self, report, options, entry, item_number):
        columns = []
        for column in options["columns"]:
            label = column["expression_label"]
            digits = 2
            if label == "item_number":
                val = item_number
            elif label == "document_date":
                val = (
                    format_date(
                        self.env, entry["document_date"], date_format="dd/MM/yyyy"
                    )
                    if entry.get("document_date")
                    else ""
                )
            elif label == "invoice_number":
                val = entry.get("invoice_number", "")
            elif label == "control_number":
                val = entry.get("control_number", "")
            elif label == "report_z":
                val = entry.get("report_z", "")
            elif label == "fiscal_machine":
                val = entry.get("fiscal_machine", "")
            elif label == "vat":
                val = entry.get("vat", "")
            elif label == "partner_name":
                val = entry.get("partner_name", "")
            elif label == "operations_count":
                val = entry.get("operations_count", 0)
            elif label == "foreign_payment_amount":
                val = entry.get("foreign_payment_amount", 0.0)
                digits = 2
            elif label == "exchange_rate":
                val = entry.get("exchange_rate", 0.0)
                digits = 4
            elif label == "igtf_base":
                val = entry.get("igtf_base", 0.0)
            elif label == "igtf_amount":
                val = entry.get("igtf_amount", 0.0)
            else:
                val = None
            columns.append(
                report._build_column_dict(
                    val, column, options=options, digits=digits
                )
            )
        return columns

    def _build_control_line(
        self,
        report,
        options,
        *,
        name,
        markup,
        operations_count,
        foreign_payment_amount,
        igtf_base,
        igtf_amount,
    ):
        columns = []
        for column in options["columns"]:
            label = column["expression_label"]
            digits = 2
            if label == "partner_name":
                val = name
            elif label == "operations_count":
                val = operations_count
            elif label == "foreign_payment_amount":
                val = foreign_payment_amount
                digits = 2
            elif label == "igtf_base":
                val = igtf_base
            elif label == "igtf_amount":
                val = igtf_amount
            else:
                val = None
            columns.append(
                report._build_column_dict(
                    val, column, options=options, digits=digits
                )
            )
        return {
            "id": report._get_generic_line_id(None, None, markup=markup),
            "name": name,
            "columns": columns,
            "level": 0,
            "unfoldable": False,
            "class": "total",
        }

    def _dynamic_lines_generator(
        self, report, options, all_column_groups_expression_totals, warnings=None
    ):
        entries = self._collect_declaration_entries(report, options)

        lines = [
            self._build_control_line(
                report,
                options,
                name="VIENEN",
                markup="igtf_vienen",
                operations_count=0,
                foreign_payment_amount=0.0,
                igtf_base=0.0,
                igtf_amount=0.0,
            )
        ]

        total_ops = 0
        total_foreign = 0.0
        total_base = 0.0
        total_igtf = 0.0

        for idx, entry in enumerate(entries, start=1):
            total_ops += entry.get("operations_count", 0)
            total_foreign += entry.get("foreign_payment_amount", 0.0)
            total_base += entry.get("igtf_base", 0.0)
            total_igtf += entry.get("igtf_amount", 0.0)

            line_dict = {
                "id": report._get_generic_line_id(
                    entry["model"], entry["res_id"], markup=entry["markup"]
                ),
                "name": entry["name"],
                "columns": self._build_entry_columns(report, options, entry, idx),
                "level": 1,
                "unfoldable": False,
            }
            if entry["model"] == "account.move" and entry["res_id"]:
                line_dict["caret_options"] = "account.move"
            lines.append(line_dict)

        lines.append(
            self._build_control_line(
                report,
                options,
                name="TOTAL",
                markup="igtf_total",
                operations_count=total_ops,
                foreign_payment_amount=total_foreign,
                igtf_base=total_base,
                igtf_amount=total_igtf,
            )
        )

        return [(0, line) for line in lines]
