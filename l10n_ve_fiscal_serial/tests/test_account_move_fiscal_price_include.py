# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo import Command, fields
from odoo.tests import tagged

from odoo.addons.l10n_ve_seniat.tests.common import L10nVeSeniatCommon


@tagged("post_install", "-at_install")
class TestAccountMoveFiscalPriceInclude(L10nVeSeniatCommon):
    """TFHKA fiscal payload sends tax-excluded unit prices for price-included taxes."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        company = cls.company_data["company"]
        cls.partner_ve = cls.env["res.partner"].create(
            {
                "name": "Partner fiscal price include",
                "country_id": cls.env.ref("base.ve").id,
                "vat": "J12345678",
            }
        )
        cls.fiscal_product = cls._create_product(
            name="Fiscal Product",
            list_price=100.0,
        )
        cls.tax_16_incl = cls.env["account.tax"].create(
            {
                "name": "IVA 16% Incluido Test",
                "type_tax_use": "sale",
                "amount_type": "percent",
                "amount": 16.0,
                "price_include_override": "tax_included",
                "company_id": company.id,
            }
        )
        cls.tax_8_incl = cls.env["account.tax"].create(
            {
                "name": "IVA 8% Incluido Test",
                "type_tax_use": "sale",
                "amount_type": "percent",
                "amount": 8.0,
                "price_include_override": "tax_included",
                "company_id": company.id,
            }
        )
        cls.tax_16_excl = cls.env["account.tax"].create(
            {
                "name": "IVA 16% Excluido Test",
                "type_tax_use": "sale",
                "amount_type": "percent",
                "amount": 16.0,
                "price_include_override": "tax_excluded",
                "company_id": company.id,
            }
        )
        cls.tax_exempt_incl = cls.env["account.tax"].create(
            {
                "name": "IVA 0% Exento Incluido Test",
                "type_tax_use": "sale",
                "amount_type": "percent",
                "amount": 0.0,
                "price_include_override": "tax_included",
                "company_id": company.id,
            }
        )
        cls.tax_16_inherit = cls.env["account.tax"].create(
            {
                "name": "IVA 16% Inherit Test",
                "type_tax_use": "sale",
                "amount_type": "percent",
                "amount": 16.0,
                "price_include_override": False,
                "company_id": company.id,
            }
        )
        cls.tax_group_incl = cls.env["account.tax"].create(
            {
                "name": "Grupo IVA 16% Incluido Test",
                "type_tax_use": "sale",
                "amount_type": "group",
                "children_tax_ids": [Command.set(cls.tax_16_incl.ids)],
                "company_id": company.id,
            }
        )
        cls.tax_fixed_incl = cls.env["account.tax"].create(
            {
                "name": "Fixed 2 Incluido Test",
                "type_tax_use": "sale",
                "amount_type": "fixed",
                "amount": 2.0,
                "price_include_override": "tax_included",
                "company_id": company.id,
            }
        )

    def _create_move(
        self,
        price_unit,
        tax,
        quantity=1.0,
        discount=0.0,
        currency=None,
        move_type="out_invoice",
    ):
        vals = {
            "move_type": move_type,
            "partner_id": self.partner_ve.id,
            "invoice_date": fields.Date.today(),
            "invoice_line_ids": [
                Command.create(
                    {
                        "product_id": self.fiscal_product.id,
                        "name": "Fiscal Product",
                        "quantity": quantity,
                        "price_unit": price_unit,
                        "discount": discount,
                        "account_id": self.company_data["default_account_revenue"].id,
                        "tax_ids": [Command.set(tax.ids)],
                    }
                )
            ],
        }
        if currency:
            vals["currency_id"] = currency.id
        return self.env["account.move"].create(vals)

    def _ensure_foreign_currency_rate(self, rate_value):
        company = self.company_data["company"]
        foreign_currency = (
            self.env.ref("base.EUR")
            if company.currency_id == self.env.ref("base.USD")
            else self.env.ref("base.USD")
        )
        foreign_currency.active = True
        today = fields.Date.today()
        Rate = self.env["res.currency.rate"].with_context(
            l10n_ve_skip_currency_rate_validation=True
        )
        existing = Rate.search(
            [
                ("currency_id", "=", foreign_currency.id),
                ("company_id", "=", company.id),
                ("name", "=", today),
            ],
            limit=1,
        )
        if existing:
            existing.write({"rate": rate_value})
        else:
            Rate.create(
                {
                    "name": today,
                    "rate": rate_value,
                    "currency_id": foreign_currency.id,
                    "company_id": company.id,
                }
            )
        return foreign_currency

    def test_tax_included_16_strips_vat_from_unit_price(self):
        move = self._create_move(116.0, self.tax_16_incl)
        lines = move._l10n_ve_fiscal_serial_invoice_lines_payload()
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0]["tax"], "1")
        self.assertAlmostEqual(lines[0]["price_unit"], 100.0, places=2)

    def test_tax_included_8_strips_vat_from_unit_price(self):
        move = self._create_move(108.0, self.tax_8_incl)
        lines = move._l10n_ve_fiscal_serial_invoice_lines_payload()
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0]["tax"], "2")
        self.assertAlmostEqual(lines[0]["price_unit"], 100.0, places=2)

    def test_tax_included_with_line_discount_matches_untaxed_subtotal(self):
        move = self._create_move(116.0, self.tax_16_incl, quantity=2.0, discount=10.0)
        lines = move._l10n_ve_fiscal_serial_invoice_lines_payload()
        self.assertEqual(len(lines), 1)
        # Gross untaxed unit = 100.0, qty = 2 => 200.0, 10% discount = 20.0.
        # Net untaxed = 180.0 => +16% VAT = 208.80 (matches move.amount_total).
        self.assertAlmostEqual(lines[0]["price_unit"], 100.0, places=2)
        self.assertAlmostEqual(lines[0]["discount_amount"], 20.0, places=2)
        gross = lines[0]["price_unit"] * lines[0]["quantity"]
        tfhka_total = (gross - lines[0]["discount_amount"]) * 1.16
        self.assertAlmostEqual(tfhka_total, move.amount_total, places=2)

    def test_tax_included_high_discount_does_not_exceed_untaxed_line(self):
        move = self._create_move(116.0, self.tax_16_incl, quantity=1.0, discount=99.0)
        lines = move._l10n_ve_fiscal_serial_invoice_lines_payload()
        self.assertEqual(len(lines), 1)
        self.assertAlmostEqual(lines[0]["price_unit"], 100.0, places=2)
        self.assertAlmostEqual(lines[0]["discount_amount"], 99.0, places=2)

    def test_tax_excluded_keeps_unit_price_unchanged(self):
        move = self._create_move(100.0, self.tax_16_excl)
        lines = move._l10n_ve_fiscal_serial_invoice_lines_payload()
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0]["tax"], "1")
        self.assertAlmostEqual(lines[0]["price_unit"], 100.0, places=2)

    def test_exempt_tax_included_keeps_unit_price_unchanged(self):
        move = self._create_move(100.0, self.tax_exempt_incl)
        lines = move._l10n_ve_fiscal_serial_invoice_lines_payload()
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0]["tax"], "0")
        self.assertAlmostEqual(lines[0]["price_unit"], 100.0, places=2)

    def test_company_tax_included_default_strips_vat(self):
        company = self.company_data["company"]
        company.account_price_include = "tax_included"
        move = self._create_move(116.0, self.tax_16_inherit)
        lines = move._l10n_ve_fiscal_serial_invoice_lines_payload()
        self.assertAlmostEqual(lines[0]["price_unit"], 100.0, places=2)

    def test_tax_group_with_included_child_strips_vat(self):
        move = self._create_move(116.0, self.tax_group_incl)
        lines = move._l10n_ve_fiscal_serial_invoice_lines_payload()
        self.assertAlmostEqual(lines[0]["price_unit"], 100.0, places=2)

    def test_credit_note_strips_vat(self):
        refund = self._create_move(116.0, self.tax_16_incl, move_type="out_refund")
        refund_lines = refund._l10n_ve_fiscal_serial_invoice_lines_payload()
        self.assertAlmostEqual(refund_lines[0]["price_unit"], 100.0, places=2)

    def test_flag_21_four_decimals_preserves_precision(self):
        company = self.company_data["company"]
        company.l10n_ve_fiscal_flag_21 = "02"
        move = self._create_move(1.0, self.tax_16_incl, quantity=100.0)
        lines = move._l10n_ve_fiscal_serial_invoice_lines_payload()
        self.assertAlmostEqual(lines[0]["price_unit"], 0.8621, places=4)

    def test_tax_included_foreign_currency_percentage_and_fixed(self):
        # 1 company currency = 0.02 foreign => 1 foreign = 50 company currency.
        foreign_currency = self._ensure_foreign_currency_rate(0.02)

        # 10.00 foreign (IVA 16% incl) => 10/1.16 / 0.02 = 431.0345 => 431.03.
        move_pct = self._create_move(10.0, self.tax_16_incl, currency=foreign_currency)
        lines_pct = move_pct._l10n_ve_fiscal_serial_invoice_lines_payload()
        self.assertEqual(lines_pct[0]["tax"], "1")
        self.assertAlmostEqual(lines_pct[0]["price_unit"], 431.03, places=2)

        # 10.00 foreign (fixed 2.00 incl) => (10 - 2) / 0.02 = 400.00.
        move_fix = self._create_move(
            10.0, self.tax_fixed_incl, currency=foreign_currency
        )
        lines_fix = move_fix._l10n_ve_fiscal_serial_invoice_lines_payload()
        self.assertAlmostEqual(lines_fix[0]["price_unit"], 400.0, places=2)
