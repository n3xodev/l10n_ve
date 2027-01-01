from odoo import Command
from odoo.exceptions import UserError, ValidationError
from odoo.tests import Form, tagged

from odoo.addons.l10n_ve_seniat.tests.common import L10nVeSeniatCommon


@tagged("post_install", "-at_install")
class TestL10nVeStockDispatchGuide(L10nVeSeniatCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._l10n_ve_configure_journal_digital(cls.company_data["default_journal_sale"])
        cls._setup_l10n_ve_dispatch_section()

    @classmethod
    def _setup_l10n_ve_dispatch_section(cls):
        company = cls.env.company
        book = cls.env["account.book"].create(
            {
                "name": "Talonario guías test",
                "company_id": company.id,
                "number_from": 1,
                "number_to": 99_999_999,
                "l10n_ve_series_prefix": "01",
            }
        )
        sec = cls.env["account.book.section"].create(
            {
                "book_id": book.id,
                "name": "Guías despacho",
                "number_from": 40_000_000,
                "number_to": 49_999_999,
            }
        )
        warehouse = cls.env["stock.warehouse"].search(
            [("company_id", "=", company.id)], limit=1
        )
        warehouse.l10n_ve_dispatch_guide_section_id = sec

    def _prepare_outgoing_sale_picking(self, product, qty):
        so = self.env["sale.order"].create(
            {
                "partner_id": self.partner_a.id,
                "order_line": [
                    Command.create(
                        {
                            "product_id": product.id,
                            "product_uom_qty": qty,
                        }
                    )
                ],
            }
        )
        so.action_confirm()
        picking = so.picking_ids.filtered(
            lambda p: p.picking_type_id.code == "outgoing" and p.state != "done"
        )[:1]
        self.assertTrue(picking)
        picking.action_assign()
        return picking

    def _button_validate_through_wizards(self, picking):
        action = picking.button_validate()
        while isinstance(action, dict) and action.get("res_model"):
            model = action["res_model"]
            if model == "stock.backorder.confirmation":
                wiz = Form(
                    self.env[model].with_context(**action["context"])
                ).save()
                action = wiz.process()
            else:
                break
        return action

    def _create_ve_sale_and_validate_delivery(
        self, is_dispatch_guide=False, control_number=False
    ):
        product = self._create_product(
            name="Prod guía despacho",
            is_storable=True,
            taxes_id=[Command.set(self.tax_sale_a.ids)],
        )
        picking = self._prepare_outgoing_sale_picking(product, 1)
        vals = {}
        if is_dispatch_guide:
            vals["l10n_ve_is_dispatch_guide"] = True
        if control_number:
            vals["l10n_ve_control_number"] = control_number
        if vals:
            picking.write(vals)
        for move in picking.move_ids:
            move.quantity = move.product_uom_qty
            move.picked = True
        self._button_validate_through_wizards(picking)
        return picking

    def test_validate_outgoing_never_opens_wizard_or_auto_assigns_control_number(self):
        product = self._create_product(
            name="Prod entrega normal",
            is_storable=True,
            taxes_id=[Command.set(self.tax_sale_a.ids)],
        )
        picking = self._prepare_outgoing_sale_picking(product, 1)
        picking.move_ids.quantity = picking.move_ids.product_uom_qty
        picking.move_ids.picked = True
        action = picking.button_validate()
        self.assertFalse(
            isinstance(action, dict)
            and action.get("res_model")
            == "l10n_ve.stock.picking.validate.confirmation"
        )
        self.assertEqual(picking.state, "done")
        self.assertFalse(picking.l10n_ve_is_dispatch_guide)
        self.assertFalse((picking.l10n_ve_control_number or "").strip())
        self.assertFalse(picking.l10n_ve_show_control_number_ui)
        self.assertFalse(picking._l10n_ve_is_ve_outgoing_dispatch_guide_picking())
        doc = self.env["account.book.document"].search(
            [
                ("res_model", "=", "stock.picking"),
                ("res_id", "=", picking.id),
            ]
        )
        self.assertFalse(doc)

    def test_opt_in_dispatch_guide_manual_control_number_propagates_to_invoice(self):
        picking = self._create_ve_sale_and_validate_delivery(
            is_dispatch_guide=True,
            control_number="01-40000001",
        )
        self.assertTrue(picking.l10n_ve_is_dispatch_guide)
        self.assertTrue(picking.l10n_ve_show_control_number_ui)
        self.assertTrue(picking._l10n_ve_is_ve_outgoing_dispatch_guide_picking())
        self.assertEqual(picking.l10n_ve_control_number, "01-40000001")

        so = picking.sale_id
        invoice = so._create_invoices()
        self.assertIn(invoice, picking._l10n_ve_get_linked_invoices())
        self.assertEqual(invoice._l10n_ve_get_dispatch_guide_pickings(), picking)
        self.assertEqual(
            invoice.l10n_ve_invoice_dispatch_guides,
            "Guía de Despacho: 01-40000001",
        )

    def test_disabled_dispatch_guides_hides_ui_and_skips_dispatch_mode(self):
        self.env.company.l10n_ve_dispatch_guide_enabled = False
        product = self._create_product(
            name="Prod guía desactivada",
            is_storable=True,
            taxes_id=[Command.set(self.tax_sale_a.ids)],
        )
        picking = self._prepare_outgoing_sale_picking(product, 1)
        picking.l10n_ve_is_dispatch_guide = True
        self.assertFalse(picking.l10n_ve_show_control_number_ui)
        self.assertFalse(picking._l10n_ve_is_ve_outgoing_dispatch_guide_picking())
        picking.move_ids.quantity = picking.move_ids.product_uom_qty
        picking.move_ids.picked = True
        picking.button_validate()
        self.assertEqual(picking.state, "done")
        self.assertFalse((picking.l10n_ve_control_number or "").strip())

    def test_section_other_company_raises(self):
        company_b = self.env["res.company"].create({"name": "Empresa B VE guía"})
        book_b = self.env["account.book"].create(
            {
                "name": "Talonario B",
                "company_id": company_b.id,
                "number_from": 1,
                "number_to": 99_999_999,
            }
        )
        sec_b = self.env["account.book.section"].create(
            {
                "book_id": book_b.id,
                "name": "Guías B",
                "number_from": 1,
                "number_to": 9_999_999,
            }
        )
        wh = self.env["stock.warehouse"].search(
            [("company_id", "=", self.env.company.id)], limit=1
        )
        with self.assertRaises(UserError):
            wh.l10n_ve_dispatch_guide_section_id = sec_b

    def test_dispatch_journal_resolution_explicit_and_sale_fallback(self):
        extra_journal = self.env["account.journal"].create(
            {
                "name": "Diario Guía Extra",
                "code": "GEXT",
                "type": "sale",
                "company_id": self.env.company.id,
            }
        )
        product = self._create_product(
            name="Prod diario guía",
            is_storable=True,
            taxes_id=[Command.set(self.tax_sale_a.ids)],
        )
        picking = self._prepare_outgoing_sale_picking(product, 1)
        self.assertEqual(
            picking._l10n_ve_get_dispatch_journal(),
            picking.sale_id.journal_id,
        )
        picking.l10n_ve_dispatch_journal_id = extra_journal
        self.assertEqual(
            picking._l10n_ve_get_dispatch_journal(),
            extra_journal,
        )

    def test_partial_delivery_and_backorder_fully_invoiced_tracking(self):
        product = self._create_product(
            name="Prod guía entrega parcial",
            is_storable=True,
            taxes_id=[Command.set(self.tax_sale_a.ids)],
        )
        product.invoice_policy = "delivery"
        so = self.env["sale.order"].create(
            {
                "partner_id": self.partner_a.id,
                "order_line": [
                    Command.create(
                        {
                            "product_id": product.id,
                            "product_uom_qty": 10,
                        }
                    )
                ],
            }
        )
        so.action_confirm()
        picking = so.picking_ids.filtered(
            lambda p: p.picking_type_id.code == "outgoing" and p.state != "done"
        )[:1]
        self.assertTrue(picking)
        picking.action_assign()
        picking.move_ids.quantity = 5
        picking.move_ids.picked = True
        self._button_validate_through_wizards(picking)
        pick1 = so.picking_ids.filtered(
            lambda p: p.picking_type_id.code == "outgoing" and p.state == "done"
        )
        self.assertEqual(len(pick1), 1)
        pick1 = pick1[0]
        self.assertFalse(pick1._l10n_ve_dispatch_outgoing_moves_fully_invoiced())

        invoice = so._create_invoices()
        self.assertTrue(invoice)
        invoice.action_post()
        self.assertTrue(pick1._l10n_ve_dispatch_outgoing_moves_fully_invoiced())

        pick2 = so.picking_ids.filtered(
            lambda p: p.picking_type_id.code == "outgoing" and p.state != "done"
        )[:1]
        self.assertTrue(pick2)
        pick2.action_assign()
        pick2.move_ids.quantity = pick2.move_ids.product_uom_qty
        pick2.move_ids.picked = True
        self._button_validate_through_wizards(pick2)
        self.assertFalse(pick2._l10n_ve_dispatch_outgoing_moves_fully_invoiced())

    def test_no_control_number_when_fully_invoiced_before_delivery(self):
        product = self._create_product(
            name="Prod factura antes entrega",
            is_storable=True,
            taxes_id=[Command.set(self.tax_sale_a.ids)],
        )
        product.invoice_policy = "order"
        so = self.env["sale.order"].create(
            {
                "partner_id": self.partner_a.id,
                "order_line": [
                    Command.create(
                        {
                            "product_id": product.id,
                            "product_uom_qty": 1,
                        }
                    )
                ],
            }
        )
        so.action_confirm()
        invoice = so._create_invoices()
        invoice.action_post()
        picking = so.picking_ids.filtered(
            lambda p: p.picking_type_id.code == "outgoing" and p.state != "done"
        )[:1]
        self.assertTrue(picking)
        picking.action_assign()
        picking.move_ids.quantity = picking.move_ids.product_uom_qty
        picking.move_ids.picked = True
        picking.button_validate()
        self.assertTrue(picking._l10n_ve_dispatch_outgoing_moves_fully_invoiced())
        self.assertFalse((picking.l10n_ve_control_number or "").strip())

    def test_invoice_dispatch_guide_snapshot_on_post_and_non_leakage(self):
        storable = self._create_product(
            name="Prod storable snapshot",
            is_storable=True,
            taxes_id=[Command.set(self.tax_sale_a.ids)],
        )
        storable.invoice_policy = "delivery"
        service = self._create_product(
            name="Servicio sin entrega",
            type="service",
            taxes_id=[Command.set(self.tax_sale_a.ids)],
        )
        service.invoice_policy = "order"

        so = self.env["sale.order"].create(
            {
                "partner_id": self.partner_a.id,
                "order_line": [
                    Command.create(
                        {
                            "product_id": storable.id,
                            "product_uom_qty": 1,
                            "price_unit": 100.0,
                        }
                    ),
                    Command.create(
                        {
                            "product_id": service.id,
                            "product_uom_qty": 1,
                            "price_unit": 50.0,
                        }
                    ),
                ],
            }
        )
        so.action_confirm()

        # Service-only invoice created before delivery must not pull SO pickings via invoice_origin.
        service_invoice = so._create_invoices()
        picking = so.picking_ids.filtered(
            lambda p: p.picking_type_id.code == "outgoing"
        )[:1]
        picking.write(
            {
                "l10n_ve_is_dispatch_guide": True,
                "l10n_ve_control_number": "01-40000055",
            }
        )
        picking.action_assign()
        picking.move_ids.quantity = 1
        picking.move_ids.picked = True
        picking.button_validate()

        self.assertFalse(service_invoice._l10n_ve_get_dispatch_guide_pickings())
        self.assertFalse(service_invoice.l10n_ve_invoice_dispatch_guides)

        # Vendor bill with matching invoice_origin must never pull customer dispatch guides.
        vendor_bill = self.env["account.move"].create(
            {
                "move_type": "in_invoice",
                "partner_id": self.partner_a.id,
                "invoice_origin": so.name,
                "invoice_line_ids": [
                    Command.create(
                        {
                            "name": "Compra proveedor",
                            "quantity": 1.0,
                            "price_unit": 50.0,
                        }
                    )
                ],
            }
        )
        self.assertFalse(vendor_bill._l10n_ve_get_dispatch_guide_pickings())
        self.assertFalse(vendor_bill.l10n_ve_invoice_dispatch_guides)

        # Delivery invoice snapshots dispatch guide on post and stays immutable afterwards.
        delivery_invoice = so._create_invoices()
        delivery_invoice.action_post()
        self.assertEqual(
            delivery_invoice.l10n_ve_invoice_dispatch_guides,
            "Guía de Despacho: 01-40000055",
        )
        picking.write({"l10n_ve_control_number": "01-40000099"})
        delivery_invoice.invalidate_recordset(["l10n_ve_invoice_dispatch_guides"])
        self.assertEqual(
            delivery_invoice.l10n_ve_invoice_dispatch_guides,
            "Guía de Despacho: 01-40000055",
        )

    def test_dispatch_journal_must_be_sale_type(self):
        purchase_journal = self.company_data["default_journal_purchase"]
        product = self._create_product(
            name="Prod diario invalido",
            is_storable=True,
            taxes_id=[Command.set(self.tax_sale_a.ids)],
        )
        picking = self._prepare_outgoing_sale_picking(product, 1)
        with self.assertRaises(ValidationError):
            picking.write({"l10n_ve_dispatch_journal_id": purchase_journal.id})
