from odoo import fields
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestInventoryBookMixinCostCurrency(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ves = cls.env.ref("base.VES")
        cls.usd = cls.env.ref("base.USD")
        (cls.ves | cls.usd).sudo().write({"active": True})

        cls.ves_company = cls.env["res.company"].create(
            {
                "name": "VE Inventory Book Cost Currency Company",
                "currency_id": cls.ves.id,
            }
        )
        cls.env["res.currency.rate"].search(
            [
                ("currency_id", "=", cls.usd.id),
                ("company_id", "in", [False, cls.ves_company.id]),
            ]
        ).unlink()
        # 1 VES = 0.01 USD => 100 VES = 1 USD
        cls.env["res.currency.rate"].create(
            {
                "name": fields.Date.today(),
                "rate": 0.01,
                "currency_id": cls.usd.id,
                "company_id": cls.ves_company.id,
            }
        )
        cls.env_ves = cls.env(
            context=dict(
                cls.env.context,
                allowed_company_ids=[cls.ves_company.id],
            )
        )
        cls.mixin = cls.env_ves["l10n.ve.inventory.book.mixin"]

    def test_cost_currency_resolves_company_currency_without_double_conversion(self):
        vals = {
            "name": "Inventory Book Cost Currency Product",
            "is_storable": True,
            "company_id": self.ves_company.id,
            "list_price": 15.0,
            "standard_price": 1000.0,
        }
        if "force_currency_id" in self.env_ves["product.product"]._fields:
            vals["force_currency_id"] = self.usd.id

        product = self.env_ves["product.product"].create(vals)

        cost_currency = self.mixin._get_product_cost_currency(product)
        self.assertEqual(cost_currency, self.ves)

        # Displaying in company currency (VES) must return standard_price untouched.
        ves_value, ves_currency = self.mixin._convert_to_display_currency(
            product.standard_price,
            cost_currency,
            {"display_currency_id": self.ves.id},
            date=fields.Date.today(),
        )
        self.assertEqual(ves_currency, self.ves)
        self.assertAlmostEqual(ves_value, 1000.0)

        # Displaying in USD must convert once from VES to USD (1000 VES -> 10 USD).
        usd_value, usd_currency = self.mixin._convert_to_display_currency(
            product.standard_price,
            cost_currency,
            {"display_currency_id": self.usd.id},
            date=fields.Date.today(),
        )
        self.assertEqual(usd_currency, self.usd)
        self.assertAlmostEqual(usd_value, 10.0)
