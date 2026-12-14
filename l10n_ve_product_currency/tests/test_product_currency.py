from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestProductCurrency(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ves = cls.env.ref("base.VES")
        cls.usd = cls.env.ref("base.USD")
        cls.eur = cls.env.ref("base.EUR")
        (cls.ves | cls.usd | cls.eur).sudo().write({"active": True})

        cls.ves_company = cls.env["res.company"].create(
            {
                "name": "VE Product Currency Test Company",
                "currency_id": cls.ves.id,
            }
        )
        cls.env["ir.config_parameter"].sudo().set_str(
            "l10n_ve_product_currency.default_force_currency_id", False
        )
        cls.env_ves = cls.env(
            context=dict(
                cls.env.context,
                allowed_company_ids=[cls.ves_company.id],
            )
        )

    def test_forced_currency_keeps_cost_currency_in_company_currency(self):
        tmpl = self.env_ves["product.template"].create(
            {
                "name": "Forced USD Product",
                "company_id": self.ves_company.id,
                "force_currency_id": self.usd.id,
                "list_price": 25.0,
                "standard_price": 1500.0,
            }
        )
        variant = tmpl.product_variant_id

        self.assertEqual(tmpl.currency_id, self.usd)
        self.assertEqual(variant.currency_id, self.usd)
        self.assertEqual(tmpl.cost_currency_id, self.ves)
        self.assertEqual(variant.cost_currency_id, self.ves)
        self.assertEqual(tmpl.standard_price, 1500.0)
        self.assertEqual(variant.standard_price, 1500.0)

        # Changing or clearing force_currency_id must not alter cost currency or cost value.
        tmpl.force_currency_id = self.eur
        self.assertEqual(tmpl.currency_id, self.eur)
        self.assertEqual(tmpl.cost_currency_id, self.ves)
        self.assertEqual(tmpl.standard_price, 1500.0)

        tmpl.force_currency_id = False
        self.assertEqual(tmpl.currency_id, self.ves)
        self.assertEqual(tmpl.cost_currency_id, self.ves)
        self.assertEqual(tmpl.standard_price, 1500.0)

    def test_without_forced_currency_both_currencies_are_company_currency(self):
        tmpl = self.env_ves["product.template"].create(
            {
                "name": "Company Currency Product",
                "company_id": self.ves_company.id,
                "force_currency_id": False,
                "list_price": 2000.0,
                "standard_price": 1200.0,
            }
        )
        variant = tmpl.product_variant_id

        self.assertEqual(tmpl.currency_id, self.ves)
        self.assertEqual(variant.currency_id, self.ves)
        self.assertEqual(tmpl.cost_currency_id, self.ves)
        self.assertEqual(variant.cost_currency_id, self.ves)
        self.assertEqual(tmpl.standard_price, 1200.0)

    def test_shared_product_without_company_uses_env_company_cost_currency(self):
        tmpl = self.env_ves["product.template"].create(
            {
                "name": "Shared Forced USD Product",
                "company_id": False,
                "force_currency_id": self.usd.id,
                "list_price": 10.0,
                "standard_price": 600.0,
            }
        )
        self.assertEqual(tmpl.currency_id, self.usd)
        self.assertEqual(tmpl.cost_currency_id, self.ves)
        self.assertEqual(tmpl.standard_price, 600.0)
