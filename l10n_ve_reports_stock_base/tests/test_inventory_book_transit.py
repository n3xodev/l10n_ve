# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo import fields
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestInventoryBookTransit(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env["res.company"].create(
            {
                "name": "VE Transit Inventory Company",
                "currency_id": cls.env.ref("base.USD").id,
            }
        )
        cls.company.partner_id.tz = "America/Caracas"
        cls.env_co = cls.env(
            context=dict(
                cls.env.context,
                allowed_company_ids=[cls.company.id],
                tz="America/Caracas",
            )
        )
        cls.warehouse = cls.env_co["stock.warehouse"].search(
            [("company_id", "=", cls.company.id)], limit=1
        )
        cls.warehouse.delivery_steps = "pick_ship"
        cls.stock_location = cls.warehouse.lot_stock_id
        cls.output_location = cls.warehouse.wh_output_stock_loc_id
        cls.supplier_location = cls.env_co.ref("stock.stock_location_suppliers")
        cls.customer_location = cls.env_co.ref("stock.stock_location_customers")
        cls.transit_location = cls.env_co["stock.location"].create(
            {
                "name": "Consignment / Customer VE",
                "usage": "transit",
                "company_id": cls.company.id,
            }
        )
        cls.mixin = cls.env_co["l10n.ve.inventory.book.mixin"]
        cls.date_from = fields.Date.from_string("2026-01-01")
        cls.date_to = fields.Date.from_string("2026-01-31")

    def _create_product(self, name):
        return self.env_co["product.product"].create(
            {
                "name": name,
                "is_storable": True,
                "company_id": self.company.id,
                "standard_price": 25.0,
            }
        )

    def _do_move(self, product, source, destination, qty, dt_utc_str):
        move = self.env_co["stock.move"].create(
            {
                "product_id": product.id,
                "product_uom_qty": qty,
                "uom_id": product.uom_id.id,
                "location_id": source.id,
                "location_dest_id": destination.id,
                "company_id": self.company.id,
            }
        )
        move._action_confirm()
        move.quantity = qty
        move.picked = True
        move._action_done()
        move.date = dt_utc_str
        return move

    def test_one_step_and_two_step_transit_dispatch_and_return_are_neutral(self):
        product = self._create_product("Transit Consignment Product")
        # Opening receipt before period
        self._do_move(
            product,
            self.supplier_location,
            self.stock_location,
            50.0,
            "2025-12-20 15:00:00",
        )
        # 1-step dispatch to company transit location
        self._do_move(
            product,
            self.stock_location,
            self.transit_location,
            15.0,
            "2026-01-05 15:00:00",
        )
        # 2-step dispatch via WH/Output -> company transit location
        self._do_move(
            product,
            self.stock_location,
            self.output_location,
            10.0,
            "2026-01-10 15:00:00",
        )
        self._do_move(
            product,
            self.output_location,
            self.transit_location,
            10.0,
            "2026-01-10 16:00:00",
        )
        # Unsold return from transit back to WH/Stock
        self._do_move(
            product,
            self.transit_location,
            self.stock_location,
            5.0,
            "2026-01-15 15:00:00",
        )

        data = self.mixin._get_product_data(
            self.warehouse,
            self.date_from,
            self.date_to,
            self.company.currency_id,
            include_transit=True,
        )[product.id]
        self.assertEqual(data["inv_initial_qty"], 50.0)
        self.assertEqual(data["entradas_qty"], 0.0)
        self.assertEqual(data["salidas_qty"], 0.0)
        self.assertEqual(data["inv_final_qty"], 50.0)

        # Liquidation exit from transit to customer records exact salidas
        self._do_move(
            product,
            self.transit_location,
            self.customer_location,
            8.0,
            "2026-01-20 15:00:00",
        )
        data = self.mixin._get_product_data(
            self.warehouse,
            self.date_from,
            self.date_to,
            self.company.currency_id,
            include_transit=True,
        )[product.id]
        self.assertEqual(data["entradas_qty"], 0.0)
        self.assertEqual(data["salidas_qty"], 8.0)
        self.assertEqual(data["inv_final_qty"], 42.0)

    def test_late_evening_caracas_month_end_move_buckets_in_closing_month(self):
        product = self._create_product("Caracas Timezone Product")
        self._do_move(
            product,
            self.supplier_location,
            self.stock_location,
            20.0,
            "2025-12-15 16:00:00",
        )
        self._do_move(
            product,
            self.stock_location,
            self.transit_location,
            20.0,
            "2026-01-05 16:00:00",
        )
        # 2026-01-31 22:30 America/Caracas (UTC-4) == 2026-02-01 02:30:00 UTC
        self._do_move(
            product,
            self.transit_location,
            self.customer_location,
            6.0,
            "2026-02-01 02:30:00",
        )

        jan_data = self.mixin._get_product_data(
            self.warehouse,
            self.date_from,
            self.date_to,
            self.company.currency_id,
            include_transit=True,
        )[product.id]
        self.assertEqual(jan_data["inv_initial_qty"], 20.0)
        self.assertEqual(jan_data["salidas_qty"], 6.0)
        self.assertEqual(jan_data["inv_final_qty"], 14.0)

        feb_data = self.mixin._get_product_data(
            self.warehouse,
            fields.Date.from_string("2026-02-01"),
            fields.Date.from_string("2026-02-28"),
            self.company.currency_id,
            include_transit=True,
        )[product.id]
        self.assertEqual(feb_data["inv_initial_qty"], 14.0)
        self.assertEqual(feb_data["salidas_qty"], 0.0)
        self.assertEqual(feb_data["inv_final_qty"], 14.0)

    def test_archived_transit_location_preserves_prior_period_balances(self):
        product = self._create_product("Archived Transit Product")
        archived_transit = self.env_co["stock.location"].create(
            {
                "name": "Consignment / Archived Customer",
                "usage": "transit",
                "company_id": self.company.id,
            }
        )
        self._do_move(
            product,
            self.supplier_location,
            self.stock_location,
            30.0,
            "2025-12-20 15:00:00",
        )
        self._do_move(
            product,
            self.stock_location,
            archived_transit,
            12.0,
            "2026-01-05 15:00:00",
        )
        self._do_move(
            product,
            archived_transit,
            self.customer_location,
            12.0,
            "2026-01-12 15:00:00",
        )
        archived_transit.active = False

        data = self.mixin._get_product_data(
            self.warehouse,
            self.date_from,
            self.date_to,
            self.company.currency_id,
            include_transit=True,
        )[product.id]
        self.assertEqual(data["inv_initial_qty"], 30.0)
        self.assertEqual(data["entradas_qty"], 0.0)
        self.assertEqual(data["salidas_qty"], 12.0)
        self.assertEqual(data["inv_final_qty"], 18.0)

    def test_single_warehouse_filter_excludes_transit_locations(self):
        product = self._create_product("Warehouse Filter Product")
        self._do_move(
            product,
            self.supplier_location,
            self.stock_location,
            40.0,
            "2025-12-20 15:00:00",
        )
        self._do_move(
            product,
            self.stock_location,
            self.transit_location,
            10.0,
            "2026-01-08 15:00:00",
        )

        # Explicitly excluding transit (as _dynamic_lines_generator does when
        # options["warehouse_ids"] is set) treats WH -> transit as leaving WH.
        wh_only_data = self.mixin._get_product_data(
            self.warehouse,
            self.date_from,
            self.date_to,
            self.company.currency_id,
            include_transit=False,
        )[product.id]
        self.assertEqual(wh_only_data["salidas_qty"], 10.0)
        self.assertEqual(wh_only_data["inv_final_qty"], 30.0)

        # Verify _dynamic_lines_generator wires include_transit=not bool(warehouse_ids)
        class DummyReport:
            def _get_generic_line_id(self, parent_line_id, model, value):
                return f"{model}-{value}"

            def _build_column_dict(self, value, column, **kwargs):
                return {
                    "name": str(value) if value is not None else "",
                    "no_format": value,
                    "expression_label": column.get("expression_label"),
                }

        base_options = {
            "date": {"date_from": "2026-01-01", "date_to": "2026-01-31"},
            "columns": [
                {"expression_label": "salidas_qty"},
                {"expression_label": "inv_final_qty"},
            ],
            "warehouse_ids": [],
        }
        all_lines = self.mixin._dynamic_lines_generator(DummyReport(), base_options, {})
        prod_line_all = next(
            line for _, line in all_lines if line["name"] == product.display_name
        )
        self.assertEqual(prod_line_all["columns"][0]["no_format"], 0.0)
        self.assertEqual(prod_line_all["columns"][1]["no_format"], 40.0)

        wh_options = dict(base_options, warehouse_ids=[self.warehouse.id])
        wh_lines = self.mixin._dynamic_lines_generator(DummyReport(), wh_options, {})
        prod_line_wh = next(
            line for _, line in wh_lines if line["name"] == product.display_name
        )
        self.assertEqual(prod_line_wh["columns"][0]["no_format"], 10.0)
        self.assertEqual(prod_line_wh["columns"][1]["no_format"], 30.0)
