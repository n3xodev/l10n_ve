from datetime import timedelta

from odoo import Command, fields
from odoo.tests import tagged

from odoo.addons.l10n_ve_seniat.tests.common import L10nVeSeniatCommon

CREDIT_RATE = 0.02
PRODUCT_PRICE = 500.0


@tagged("post_install", "-at_install")
class TestPosIgtfForeignInvoiceCurrency(L10nVeSeniatCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.group_ids += cls.env.ref("point_of_sale.group_pos_manager")

        cls.today = fields.Date.today()
        cls.company_currency = cls.env.company.currency_id
        usd = cls.env.ref("base.USD")
        eur = cls.env.ref("base.EUR")
        cls.foreign_currency = eur if cls.company_currency == usd else usd
        cls.foreign_currency.sudo().active = True
        cls.env["res.currency.rate"].create(
            {
                "currency_id": cls.foreign_currency.id,
                "company_id": cls.env.company.id,
                "name": cls.today,
                "rate": CREDIT_RATE,
            }
        )

        cls.igtf_account = cls.env["account.account"].create(
            {
                "code": "2102099",
                "name": "IGTF Liability (POS tests)",
                "account_type": "liability_current",
                "reconcile": False,
            }
        )
        cls.env.company.write(
            {
                "taxpayer_type": "special",
                "l10n_ve_igtf_account_id": cls.igtf_account.id,
                "l10n_ve_igtf_percent": 3.0,
                "l10n_ve_igtf_currency_ids": [Command.set(cls.foreign_currency.ids)],
                "l10n_ve_igtf_allow_invoice_accrual": False,
            }
        )

        cls.sale_tax = cls.company_data["default_tax_sale"]
        cls.partner = cls.env["res.partner"].create(
            {
                "name": "POS IGTF Foreign Invoice Partner",
                "country_id": cls.env.ref("base.ve").id,
                "vat": "J12399881",
            }
        )
        cls.product = cls.env["product.product"].create(
            {
                "name": "POS IGTF Test Product",
                "type": "service",
                "available_in_pos": True,
                "list_price": PRODUCT_PRICE,
                "taxes_id": [Command.set(cls.sale_tax.ids)],
                "property_account_income_id": cls.company_data[
                    "default_account_revenue"
                ].id,
            }
        )
        cls.pos_receivable_account = cls.env["account.account"].create(
            {
                "code": "X1098POS",
                "name": "POS Receivable (IGTF tests)",
                "account_type": "asset_receivable",
                "reconcile": True,
            }
        )
        cls.env.company.account_default_pos_receivable_account_id = (
            cls.pos_receivable_account.id
        )
        cls.foreign_cash_journal = cls.env["account.journal"].create(
            {
                "name": "Foreign Cash Journal (IGTF tests)",
                "type": "cash",
                "code": "FCIGT",
                "company_id": cls.env.company.id,
                "currency_id": cls.foreign_currency.id,
            }
        )
        cls.foreign_payment_method = cls.env["pos.payment.method"].create(
            {
                "name": "Foreign Cash (IGTF tests)",
                "journal_id": cls.foreign_cash_journal.id,
                "receivable_account_id": cls.company_data[
                    "default_account_receivable"
                ].id,
            }
        )
        cls.pay_later_payment_method = cls.env["pos.payment.method"].create(
            {
                "name": "Customer Account (IGTF tests)",
                "receivable_account_id": cls.company_data[
                    "default_account_receivable"
                ].id,
                "split_transactions": True,
            }
        )
        cls.non_fiscal_sale_journal = cls.env["account.journal"].create(
            {
                "name": "Non-Fiscal Sale Journal (IGTF tests)",
                "type": "sale",
                "code": "SNFIG",
                "company_id": cls.env.company.id,
            }
        )
        if "l10n_ve_emission_medium" in cls.non_fiscal_sale_journal._fields:
            cls.non_fiscal_sale_journal.l10n_ve_emission_medium = False
        cls.pos_config = cls.env["pos.config"].create(
            {
                "name": "POS IGTF Test Config",
                "company_id": cls.env.company.id,
                "journal_id": cls.company_data["default_journal_sale"].id,
                "invoice_journal_id": cls.company_data["default_journal_sale"].id,
                "allow_multi_currency_payment": True,
                "payment_method_ids": [
                    Command.set(
                        (
                            cls.foreign_payment_method | cls.pay_later_payment_method
                        ).ids
                    )
                ],
            }
        )
        if not cls.pos_config.current_session_id:
            cls.pos_config.open_ui()
        cls.session = cls.pos_config.current_session_id

    def _create_order_with_pos_igtf(
        self,
        move_type="out_invoice",
        invoice_currency=None,
        invoice_rate=None,
        move_date=None,
        reversed_entry=None,
        journal=None,
    ):
        gross = PRODUCT_PRICE * (1 + self.sale_tax.amount / 100.0)
        sign = -1.0 if move_type == "out_refund" else 1.0
        half = gross / 2.0
        igtf_ves = self.company_currency.round(half * 0.03)
        order = self.env["pos.order"].create(
            {
                "company_id": self.env.company.id,
                "session_id": self.session.id,
                "partner_id": self.partner.id,
                "amount_tax": sign * (gross - PRODUCT_PRICE),
                "amount_total": sign * gross,
                "amount_paid": sign * gross,
                "amount_return": 0.0,
                "bi_igtf": sign * half,
                "igtf_amount": sign * igtf_ves,
                "lines": [
                    Command.create(
                        {
                            "product_id": self.product.id,
                            "qty": sign * 1,
                            "price_unit": PRODUCT_PRICE,
                            "price_subtotal": sign * PRODUCT_PRICE,
                            "price_subtotal_incl": sign * gross,
                            "tax_ids": [Command.set(self.sale_tax.ids)],
                        }
                    )
                ],
            }
        )
        self.env["pos.payment"].create(
            {
                "pos_order_id": order.id,
                "payment_method_id": self.foreign_payment_method.id,
                "amount": sign * (half + igtf_ves),
                "include_igtf": True,
                "igtf_amount": sign * igtf_ves,
            }
        )
        self.env["pos.payment"].create(
            {
                "pos_order_id": order.id,
                "payment_method_id": self.pay_later_payment_method.id,
                "amount": sign * half,
            }
        )
        target_currency = invoice_currency or self.company_currency
        rate = (
            invoice_rate
            if invoice_rate is not None
            else (1.0 if target_currency == self.company_currency else CREDIT_RATE)
        )
        doc_date = move_date or self.today
        move_vals = {
            "move_type": move_type,
            "partner_id": self.partner.id,
            "journal_id": (
                journal.id
                if journal
                else self.company_data["default_journal_sale"].id
            ),
            "invoice_date": doc_date,
            "date": doc_date,
            "currency_id": target_currency.id,
            "invoice_currency_rate": rate,
            "invoice_line_ids": [
                Command.create(
                    {
                        "product_id": self.product.id,
                        "quantity": 1,
                        "price_unit": PRODUCT_PRICE * rate,
                        "tax_ids": [Command.set(self.sale_tax.ids)],
                    }
                )
            ],
        }
        if reversed_entry:
            move_vals["reversed_entry_id"] = reversed_entry.id
        invoice = self.env["account.move"].create(move_vals)
        order.write({"account_move": invoice.id})
        invoice.action_post()
        return order, invoice, half, igtf_ves

    def test_pos_igtf_display_amounts_on_foreign_currency_invoice(self):
        """POS `bi_igtf` and `igtf_amount` (in VES) must be converted to the
        invoice's foreign currency instead of being treated as foreign currency
        and converted back to VES a second time."""
        _order, invoice, half_ves, igtf_ves = self._create_order_with_pos_igtf(
            invoice_currency=self.foreign_currency,
            invoice_rate=CREDIT_RATE,
        )
        amounts = invoice._l10n_ve_igtf_get_display_tax_group_amounts_from_pos()
        self.assertIsNotNone(amounts)
        b_loc, b_comp, igtf_cur, igtf_comp = amounts

        expected_b_doc = self.foreign_currency.round(half_ves * CREDIT_RATE)
        expected_igtf_doc = self.foreign_currency.round(igtf_ves * CREDIT_RATE)
        self.assertAlmostEqual(b_loc, expected_b_doc, places=2)
        self.assertAlmostEqual(b_comp, half_ves, places=2)
        self.assertAlmostEqual(igtf_cur, -expected_igtf_doc, places=2)
        self.assertAlmostEqual(igtf_comp, -igtf_ves, places=2)

        totals = invoice.tax_totals
        self.assertIn("l10n_ve_igtf_collected_amount_currency", totals)
        self.assertAlmostEqual(
            totals["l10n_ve_igtf_collected_amount_currency"],
            expected_igtf_doc,
            places=2,
        )
        self.assertAlmostEqual(
            totals["l10n_ve_igtf_collected_amount"], igtf_ves, places=2
        )

    def test_pos_igtf_display_amounts_on_same_currency_invoice(self):
        """Same-currency POS invoices must keep exact VES amounts unchanged."""
        _order, invoice, half_ves, igtf_ves = self._create_order_with_pos_igtf(
            invoice_currency=self.company_currency,
            invoice_rate=1.0,
        )
        amounts = invoice._l10n_ve_igtf_get_display_tax_group_amounts_from_pos()
        self.assertIsNotNone(amounts)
        b_loc, b_comp, igtf_cur, igtf_comp = amounts

        self.assertTrue(invoice._l10n_ve_igtf_tax_totals_should_show_igtf_row_extra())
        self.assertAlmostEqual(b_loc, half_ves, places=2)
        self.assertAlmostEqual(b_comp, half_ves, places=2)
        self.assertAlmostEqual(igtf_cur, -igtf_ves, places=2)
        self.assertAlmostEqual(igtf_comp, -igtf_ves, places=2)
        self.assertAlmostEqual(
            invoice.tax_totals["l10n_ve_igtf_collected_amount"], igtf_ves, places=2
        )

    def test_pos_igtf_display_amounts_on_foreign_currency_refund_uses_invoice_rate(
        self,
    ):
        """A foreign-currency POS credit note reusing an earlier rate must
        convert POS IGTF amounts with `invoice_currency_rate` and reversed
        signs, not a newer rate table entry."""
        later_date = self.today + timedelta(days=5)
        self.env["res.currency.rate"].create(
            {
                "currency_id": self.foreign_currency.id,
                "company_id": self.env.company.id,
                "name": later_date,
                "rate": 0.05,
            }
        )
        _orig_order, orig_invoice, _orig_half, _orig_igtf = (
            self._create_order_with_pos_igtf(
                move_type="out_invoice",
                invoice_currency=self.foreign_currency,
                invoice_rate=CREDIT_RATE,
                journal=self.non_fiscal_sale_journal,
            )
        )
        _order, credit_note, half_ves, igtf_ves = self._create_order_with_pos_igtf(
            move_type="out_refund",
            invoice_currency=self.foreign_currency,
            invoice_rate=CREDIT_RATE,
            move_date=later_date,
            reversed_entry=orig_invoice,
            journal=self.non_fiscal_sale_journal,
        )
        amounts = credit_note._l10n_ve_igtf_get_display_tax_group_amounts_from_pos()
        self.assertIsNotNone(amounts)
        b_loc, b_comp, igtf_cur, igtf_comp = amounts

        expected_b_doc = self.foreign_currency.round(half_ves * CREDIT_RATE)
        expected_igtf_doc = self.foreign_currency.round(igtf_ves * CREDIT_RATE)
        self.assertAlmostEqual(b_loc, -expected_b_doc, places=2)
        self.assertAlmostEqual(b_comp, -half_ves, places=2)
        self.assertAlmostEqual(igtf_cur, expected_igtf_doc, places=2)
        self.assertAlmostEqual(igtf_comp, igtf_ves, places=2)
        self.assertAlmostEqual(
            credit_note.tax_totals["l10n_ve_igtf_collected_amount_currency"],
            expected_igtf_doc,
            places=2,
        )
        self.assertAlmostEqual(
            credit_note.tax_totals["l10n_ve_igtf_collected_amount"],
            igtf_ves,
            places=2,
        )

    def test_pos_igtf_foreign_invoice_without_igtf_payment_has_no_row(self):
        """A foreign-currency POS credit invoice with no foreign cash payment
        must return None / False and omit any IGTF row from tax_totals."""
        gross = PRODUCT_PRICE * (1 + self.sale_tax.amount / 100.0)
        order = self.env["pos.order"].create(
            {
                "company_id": self.env.company.id,
                "session_id": self.session.id,
                "partner_id": self.partner.id,
                "amount_tax": gross - PRODUCT_PRICE,
                "amount_total": gross,
                "amount_paid": gross,
                "amount_return": 0.0,
                "lines": [
                    Command.create(
                        {
                            "product_id": self.product.id,
                            "qty": 1,
                            "price_unit": PRODUCT_PRICE,
                            "price_subtotal": PRODUCT_PRICE,
                            "price_subtotal_incl": gross,
                            "tax_ids": [Command.set(self.sale_tax.ids)],
                        }
                    )
                ],
            }
        )
        self.env["pos.payment"].create(
            {
                "pos_order_id": order.id,
                "payment_method_id": self.pay_later_payment_method.id,
                "amount": gross,
            }
        )
        invoice = self.env["account.move"].create(
            {
                "move_type": "out_invoice",
                "partner_id": self.partner.id,
                "journal_id": self.company_data["default_journal_sale"].id,
                "invoice_date": self.today,
                "date": self.today,
                "currency_id": self.foreign_currency.id,
                "invoice_currency_rate": CREDIT_RATE,
                "invoice_line_ids": [
                    Command.create(
                        {
                            "product_id": self.product.id,
                            "quantity": 1,
                            "price_unit": PRODUCT_PRICE * CREDIT_RATE,
                            "tax_ids": [Command.set(self.sale_tax.ids)],
                        }
                    )
                ],
            }
        )
        order.write({"account_move": invoice.id})
        invoice.action_post()

        self.assertIsNone(
            invoice._l10n_ve_igtf_get_display_tax_group_amounts_from_pos()
        )
        self.assertFalse(invoice._l10n_ve_igtf_tax_totals_should_show_igtf_row_extra())
        self.assertNotIn("l10n_ve_igtf_collected_amount", invoice.tax_totals)

    def test_pos_igtf_payment_fallback_converts_to_foreign_currency(self):
        """When order-level `igtf_amount`/`bi_igtf` are zero, fallback to
        payment effective amounts must still convert from POS currency to
        the foreign invoice currency."""
        order, invoice, _half_ves, igtf_ves = self._create_order_with_pos_igtf(
            invoice_currency=self.foreign_currency,
            invoice_rate=CREDIT_RATE,
        )
        order.write({"igtf_amount": 0.0, "bi_igtf": 0.0})
        amounts = invoice._l10n_ve_igtf_get_display_tax_group_amounts_from_pos()
        self.assertIsNotNone(amounts)
        b_loc, b_comp, igtf_cur, igtf_comp = amounts

        foreign_pay = order.payment_ids.filtered(
            lambda p: p.payment_method_id == self.foreign_payment_method
        )
        expected_bi_comp = abs(foreign_pay.amount)
        self.assertAlmostEqual(
            b_loc, self.foreign_currency.round(expected_bi_comp * CREDIT_RATE), places=2
        )
        self.assertAlmostEqual(b_comp, expected_bi_comp, places=2)
        self.assertAlmostEqual(
            igtf_cur, -self.foreign_currency.round(igtf_ves * CREDIT_RATE), places=2
        )
        self.assertAlmostEqual(igtf_comp, -igtf_ves, places=2)

    def test_pos_igtf_consolidated_sale_and_return_nets_amounts(self):
        """A consolidated invoice linking a sale order and a return order must
        net their signed IGTF amounts instead of summing absolute values."""
        _sale_order, invoice, half_ves, igtf_ves = self._create_order_with_pos_igtf(
            invoice_currency=self.foreign_currency,
            invoice_rate=CREDIT_RATE,
        )
        gross = PRODUCT_PRICE * (1 + self.sale_tax.amount / 100.0)
        partial_base = self.company_currency.round(half_ves / 2.0)
        partial_igtf = self.company_currency.round(partial_base * 0.03)
        return_order = self.env["pos.order"].create(
            {
                "company_id": self.env.company.id,
                "session_id": self.session.id,
                "partner_id": self.partner.id,
                "amount_tax": -(gross - PRODUCT_PRICE) / 2.0,
                "amount_total": -half_ves,
                "amount_paid": -half_ves,
                "amount_return": 0.0,
                "bi_igtf": -partial_base,
                "igtf_amount": -partial_igtf,
                "lines": [
                    Command.create(
                        {
                            "product_id": self.product.id,
                            "qty": -0.5,
                            "price_unit": PRODUCT_PRICE,
                            "price_subtotal": -PRODUCT_PRICE / 2.0,
                            "price_subtotal_incl": -half_ves,
                            "tax_ids": [Command.set(self.sale_tax.ids)],
                        }
                    )
                ],
            }
        )
        self.env["pos.payment"].create(
            {
                "pos_order_id": return_order.id,
                "payment_method_id": self.foreign_payment_method.id,
                "amount": -(partial_base + partial_igtf),
                "include_igtf": True,
                "igtf_amount": -partial_igtf,
            }
        )
        return_order.write({"account_move": invoice.id})

        amounts = invoice._l10n_ve_igtf_get_display_tax_group_amounts_from_pos()
        self.assertIsNotNone(amounts)
        b_loc, b_comp, igtf_cur, igtf_comp = amounts

        net_bi = self.company_currency.round(half_ves - partial_base)
        net_igtf = self.company_currency.round(igtf_ves - partial_igtf)
        self.assertAlmostEqual(
            b_loc, self.foreign_currency.round(net_bi * CREDIT_RATE), places=2
        )
        self.assertAlmostEqual(b_comp, net_bi, places=2)
        self.assertAlmostEqual(
            igtf_cur, -self.foreign_currency.round(net_igtf * CREDIT_RATE), places=2
        )
        self.assertAlmostEqual(igtf_comp, -net_igtf, places=2)
