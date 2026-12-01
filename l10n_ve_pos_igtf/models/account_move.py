import logging

from odoo import api, fields, models

_logger = logging.getLogger(__name__)


class AccountMove(models.Model):
    _inherit = "account.move"

    def _l10n_ve_pos_igtf_pos_orders(self):
        self.ensure_one()
        orders = self.sudo().pos_order_ids
        if orders:
            return orders
        return (
            self.env["pos.order"]
            .sudo()
            .search([("account_move", "=", self.id)])
        )

    def _l10n_ve_pos_igtf_pos_payments_for_move(self):
        self.ensure_one()
        orders = self._l10n_ve_pos_igtf_pos_orders()
        if orders:
            pay = orders.payment_ids
            if pay:
                return pay
        return self.env["pos.payment"].sudo().search(
            [("pos_order_id.account_move", "=", self.id)]
        )

    def _l10n_ve_pos_igtf_convert_order_amount(self, amount, source_currency):
        """Convert a POS order amount from `source_currency` (the POS order's
        currency) into `(document_currency_amount, company_currency_amount)`.

        POS `igtf_amount` and `bi_igtf` are stored in `order.currency_id`
        (typically VES). When the invoice itself is issued in a different
        currency (e.g. a USD credit invoice), treating those amounts as
        `self.currency_id` would display VES magnitudes as USD and multiply
        company-currency totals by the exchange rate a second time.
        """
        self.ensure_one()
        source_cur = source_currency or self.company_currency_id
        if source_cur.is_zero(amount):
            return 0.0, 0.0
        conv_date = (
            self.invoice_date or self.date or fields.Date.context_today(self)
        )
        if source_cur == self.company_currency_id:
            amount_comp = self.company_currency_id.round(amount)
        elif source_cur == self.currency_id and self.invoice_currency_rate:
            amount_comp = self.company_currency_id.round(
                amount / self.invoice_currency_rate
            )
        else:
            amount_comp = self.company_currency_id.round(
                source_cur._convert(
                    amount,
                    self.company_currency_id,
                    self.company_id,
                    conv_date,
                )
            )
        if source_cur == self.currency_id:
            amount_doc = self.currency_id.round(amount)
        elif self.invoice_currency_rate:
            amount_doc = self.currency_id.round(
                amount_comp * self.invoice_currency_rate
            )
        else:
            amount_doc = self.currency_id.round(
                source_cur._convert(
                    amount,
                    self.currency_id,
                    self.company_id,
                    conv_date,
                )
            )
        return amount_doc, amount_comp

    def _l10n_ve_pos_igtf_collect_amounts(self, payments):
        """Collect netted POS IGTF base and tax magnitudes converted into both
        document currency (`self.currency_id`) and company currency
        (`self.company_currency_id`).
        """
        self.ensure_one()
        orders = payments.mapped("pos_order_id")
        payments_by_order = {}
        for payment in payments:
            order_id = payment.pos_order_id.id
            if order_id in payments_by_order:
                payments_by_order[order_id] |= payment
            else:
                payments_by_order[order_id] = payment

        igtf_by_currency = {}
        bi_by_currency = {}
        for order in orders:
            order_cur = order.currency_id or self.company_currency_id
            order_payments = payments_by_order.get(
                order.id, self.env["pos.payment"]
            )
            order_sign = -1.0 if order.amount_total < 0 else 1.0
            order_igtf = order.igtf_amount
            if order_cur.is_zero(order_igtf):
                order_igtf = sum(
                    order_payments.mapped(
                        lambda p: p._l10n_ve_pos_get_effective_igtf_amount()
                    )
                )
            order_bi = order.bi_igtf
            if order_cur.is_zero(order_bi):
                order_bi = sum(
                    order_payments.mapped(
                        lambda p: p._l10n_ve_pos_get_effective_igtf_base_amount()
                    )
                )
            igtf_by_currency[order_cur] = (
                igtf_by_currency.get(order_cur, 0.0)
                + order_sign * abs(order_igtf)
            )
            bi_by_currency[order_cur] = (
                bi_by_currency.get(order_cur, 0.0) + order_sign * abs(order_bi)
            )

        igtf_doc = 0.0
        igtf_comp = 0.0
        for order_cur, amount in igtf_by_currency.items():
            doc_val, comp_val = self._l10n_ve_pos_igtf_convert_order_amount(
                amount, order_cur
            )
            igtf_doc += doc_val
            igtf_comp += comp_val

        bi_doc = 0.0
        bi_comp = 0.0
        for order_cur, amount in bi_by_currency.items():
            doc_val, comp_val = self._l10n_ve_pos_igtf_convert_order_amount(
                amount, order_cur
            )
            bi_doc += doc_val
            bi_comp += comp_val

        return (
            self.currency_id.round(abs(bi_doc)),
            self.company_currency_id.round(abs(bi_comp)),
            self.currency_id.round(abs(igtf_doc)),
            self.company_currency_id.round(abs(igtf_comp)),
        )

    def _l10n_ve_igtf_get_display_tax_group_amounts_from_pos(self):
        self.ensure_one()
        payments = self._l10n_ve_pos_igtf_pos_payments_for_move()
        if not payments:
            return None
        bi_doc, bi_comp, igtf_doc, igtf_comp = self._l10n_ve_pos_igtf_collect_amounts(
            payments
        )
        if self.currency_id.is_zero(igtf_doc) and self.company_currency_id.is_zero(
            igtf_comp
        ):
            orders = payments.mapped("pos_order_id")
            _logger.info(
                "l10n_ve_pos_igtf from_pos move_id=%s pos_order_ids=%s "
                "order_igtf_sum=%s payment_igtf_sum=%s",
                self.id,
                len(self.sudo().pos_order_ids),
                sum(orders.mapped("igtf_amount")),
                sum(
                    payments.mapped(
                        lambda p: p._l10n_ve_pos_get_effective_igtf_amount()
                    )
                ),
            )
            return None
        sign = -1.0 if self.move_type == "out_refund" else 1.0
        b_loc = self.currency_id.round(sign * bi_doc) if bi_doc else 0.0
        b_comp = self.company_currency_id.round(sign * bi_comp) if bi_comp else 0.0
        igtf_cur = self.currency_id.round(-sign * igtf_doc) if igtf_doc else 0.0
        igtf_comp_signed = (
            self.company_currency_id.round(-sign * igtf_comp)
            if igtf_comp
            else 0.0
        )
        return b_loc, b_comp, igtf_cur, igtf_comp_signed

    def _l10n_ve_igtf_tax_totals_should_show_igtf_row_extra(self):
        payments = self._l10n_ve_pos_igtf_pos_payments_for_move()
        if not payments:
            return False
        _bi_doc, _bi_comp, igtf_doc, igtf_comp = self._l10n_ve_pos_igtf_collect_amounts(
            payments
        )
        return not (
            self.currency_id.is_zero(igtf_doc)
            and self.company_currency_id.is_zero(igtf_comp)
        )

    @api.depends_context("lang")
    @api.depends(
        "invoice_line_ids.currency_rate",
        "invoice_line_ids.tax_base_amount",
        "invoice_line_ids.tax_line_id",
        "invoice_line_ids.price_total",
        "invoice_line_ids.price_subtotal",
        "invoice_payment_term_id",
        "invoice_currency_rate",
        "invoice_date",
        "date",
        "partner_id",
        "currency_id",
        "reversed_entry_id",
        "line_ids.amount_residual",
        "line_ids.amount_residual_currency",
        "line_ids.display_type",
        "line_ids.amount_currency",
        "line_ids.balance",
        "move_type",
        "state",
        "payment_state",
        "country_code",
        "company_id.l10n_ve_igtf_feature_active",
        "company_id.l10n_ve_igtf_allow_invoice_accrual",
        "pos_order_ids.currency_id",
        "pos_order_ids.igtf_amount",
        "pos_order_ids.bi_igtf",
        "pos_order_ids.payment_ids.igtf_amount",
        "pos_order_ids.payment_ids.include_igtf",
        "pos_order_ids.payment_ids.amount",
        "pos_order_ids.payment_ids.account_move_id",
        "pos_order_ids.account_move",
    )
    def _compute_tax_totals(self):
        super()._compute_tax_totals()
        for move in self:
            merged = move._l10n_ve_igtf_tax_totals_merge_igtf_row()
            if merged is not False:
                move.tax_totals = merged
