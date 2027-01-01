# Part of Odoo. See LICENSE file for full copyright and licensing details.

from lxml import etree

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import tagged

from .test_stock_picking_dispatch_guide import TestL10nVeStockDispatchGuide


@tagged("post_install", "-at_install")
class TestL10nVeStockPickingReports(TestL10nVeStockDispatchGuide):
    def test_dispatch_guide_bound_to_stock_picking(self):
        picking_model = self.env["ir.model"]._get("stock.picking")
        dispatch_report = self.env.ref(
            "l10n_ve_stock.action_report_l10n_ve_dispatch_guide"
        )
        self.assertEqual(dispatch_report.binding_model_id, picking_model)
        self.assertEqual(dispatch_report.binding_type, "report")

    def test_ve_outgoing_picking_allows_dispatch_guide_report(self):
        product = self._create_product(
            name="Prod reportes",
            is_storable=True,
            taxes_id=[Command.set(self.tax_sale_a.ids)],
        )
        picking = self._prepare_outgoing_sale_picking(product, 1)
        picking.l10n_ve_is_dispatch_guide = True
        for move in picking.move_ids:
            move.quantity = move.product_uom_qty
            move.picked = True
        self._button_validate_through_wizards(picking)
        dispatch_report = self.env.ref(
            "l10n_ve_stock.action_report_l10n_ve_dispatch_guide"
        )
        valid_ids = dispatch_report.get_valid_action_reports(
            "stock.picking", picking.ids
        )
        self.assertIn(dispatch_report.id, valid_ids)

    def test_normal_outgoing_picking_excludes_dispatch_guide_report(self):
        picking = self._create_ve_sale_and_validate_delivery()
        dispatch_report = self.env.ref(
            "l10n_ve_stock.action_report_l10n_ve_dispatch_guide"
        )
        valid_ids = dispatch_report.get_valid_action_reports(
            "stock.picking", picking.ids
        )
        self.assertNotIn(dispatch_report.id, valid_ids)
        self.assertFalse(picking._l10n_ve_dispatch_guide_print_available())
        with self.assertRaises(UserError):
            picking.l10n_ve_dispatch_guide_report_check()

    def test_dispatch_guide_not_in_print_actions_before_delivery_done(self):
        product = self._create_product(
            name="Prod acciones print",
            is_storable=True,
            taxes_id=[Command.set(self.tax_sale_a.ids)],
        )
        picking = self._prepare_outgoing_sale_picking(product, 1)
        picking.l10n_ve_is_dispatch_guide = True
        dispatch_report = self.env.ref(
            "l10n_ve_stock.action_report_l10n_ve_dispatch_guide"
        )
        valid_ids = dispatch_report.get_valid_action_reports(
            "stock.picking", picking.ids
        )
        self.assertNotIn(dispatch_report.id, valid_ids)
        self.assertFalse(picking._l10n_ve_dispatch_guide_print_available())

    def test_do_print_picking_prints_dispatch_guide_for_ve_outgoing(self):
        product = self._create_product(
            name="Prod print btn",
            is_storable=True,
            taxes_id=[Command.set(self.tax_sale_a.ids)],
        )
        picking = self._prepare_outgoing_sale_picking(product, 1)
        picking.l10n_ve_is_dispatch_guide = True
        for move in picking.move_ids:
            move.quantity = move.product_uom_qty
            move.picked = True
        self._button_validate_through_wizards(picking)
        self.assertEqual(picking.state, "done")
        self.assertTrue(picking._l10n_ve_dispatch_guide_print_available())
        action = picking.action_l10n_ve_print_dispatch_guide()
        self.assertEqual(
            action.get("report_name"),
            "l10n_ve_stock.report_dispatch_guide",
        )

    def test_do_print_picking_uses_standard_report_when_dispatch_disabled(self):
        self.env.company.l10n_ve_dispatch_guide_enabled = False
        product = self._create_product(
            name="Prod print estándar",
            is_storable=True,
            taxes_id=[Command.set(self.tax_sale_a.ids)],
        )
        picking = self._prepare_outgoing_sale_picking(product, 1)
        picking.move_ids.quantity = picking.move_ids.product_uom_qty
        picking.move_ids.picked = True
        picking.button_validate()
        # Odoo 19: ir.actions.report.report_action() returns the external report
        # layout configurator wizard (no report_name) when the admin user runs it
        # and the company has no external_report_layout_id. discard_logo_check
        # skips that branch so the underlying report action is returned directly.
        action = picking.with_context(discard_logo_check=True).do_print_picking()
        self.assertEqual(action.get("report_name"), "stock.report_picking")

    def test_standard_delivery_report_has_no_dispatch_guide_override(self):
        combined_arch = self.env.ref(
            "stock.report_delivery_document"
        )._get_combined_arch()
        arch_text = etree.tostring(combined_arch, encoding="unicode")

        self.assertNotIn("GUIA DE DESPACHO - ", arch_text)
        self.assertNotIn("Sin derecho a Crédito Fiscal", arch_text)

    def test_portal_pdf_report_xmlid_normal_vs_dispatch_guide(self):
        normal_picking = self._create_ve_sale_and_validate_delivery()
        self.assertEqual(
            normal_picking._l10n_ve_get_portal_pdf_report_xmlid(),
            "stock.action_report_delivery",
        )
        dispatch_picking = self._create_ve_sale_and_validate_delivery(
            is_dispatch_guide=True,
        )
        self.assertEqual(
            dispatch_picking._l10n_ve_get_portal_pdf_report_xmlid(),
            "l10n_ve_stock.action_report_l10n_ve_dispatch_guide",
        )

    def test_portal_picking_control_number_display(self):
        product = self._create_product(
            name="Prod portal label",
            is_storable=True,
            taxes_id=[Command.set(self.tax_sale_a.ids)],
        )
        picking = self._prepare_outgoing_sale_picking(product, 1)
        picking.write(
            {
                "l10n_ve_is_dispatch_guide": True,
                "l10n_ve_control_number": "01-40000020",
            }
        )
        for move in picking.move_ids:
            move.quantity = move.product_uom_qty
            move.picked = True
        self._button_validate_through_wizards(picking)
        self.assertEqual(picking.l10n_ve_control_number, "01-40000020")
        self.assertEqual(
            picking.l10n_ve_portal_control_number_display(),
            "01-40000020",
        )

    def test_portal_template_shows_control_number(self):
        product = self._create_product(
            name="Prod portal qweb",
            is_storable=True,
            taxes_id=[Command.set(self.tax_sale_a.ids)],
        )
        order = self._prepare_outgoing_sale_picking(product, 1).sale_id
        picking = order.picking_ids.filtered(
            lambda p: p.picking_type_id.code == "outgoing"
        )[:1]
        picking.write(
            {
                "l10n_ve_is_dispatch_guide": True,
                "l10n_ve_control_number": "01-40000021",
            }
        )
        for move in picking.move_ids:
            move.quantity = move.product_uom_qty
            move.picked = True
        self._button_validate_through_wizards(picking)
        combined_arch = self.env.ref(
            "sale.sale_order_portal_content"
        )._get_combined_arch()
        arch_text = etree.tostring(combined_arch, encoding="unicode")
        self.assertIn("l10n_ve_portal_control_number_display", arch_text)
        self.assertNotIn("l10n_ve_portal_dispatch_guides", arch_text)
        from odoo.tools import is_html_empty

        delivery_orders = order.picking_ids.filtered(
            lambda p: p.picking_type_id.code == "outgoing"
        )
        html = self.env["ir.qweb"]._render(
            "sale.sale_order_portal_content",
            {
                "sale_order": order,
                "delivery_orders": delivery_orders,
                "has_info_cards": bool(delivery_orders),
                "keep_query": lambda **kw: "",
                "report_type": "html",
                "product_documents": order._get_product_documents(),
                "is_html_empty": is_html_empty,
            },
        )
        html_text = html.decode() if isinstance(html, bytes) else str(html)
        self.assertIn(picking.l10n_ve_control_number, html_text)
        self.assertIn("N° de control:", html_text)
        self.assertIn("Delivery", html_text)

    def test_portal_invoice_control_number_on_invoices_only(self):
        product = self._create_product(
            name="Prod portal facturado",
            is_storable=True,
            taxes_id=[Command.set(self.tax_sale_a.ids)],
        )
        product.invoice_policy = "order"
        picking = self._prepare_outgoing_sale_picking(product, 1)
        invoice = picking.sale_id._create_invoices()
        invoice.action_post()
        invoice.l10n_ve_control_number = "00-00001234"
        for move in picking.move_ids:
            move.quantity = move.product_uom_qty
            move.picked = True
        self._button_validate_through_wizards(picking)
        self.assertFalse((picking.l10n_ve_control_number or "").strip())
        self.assertFalse(picking.l10n_ve_portal_control_number_display())
        self.assertEqual(
            invoice.l10n_ve_portal_control_number_display(),
            "00-00001234",
        )
        from odoo.tools import is_html_empty

        order = picking.sale_id
        delivery_orders = order.picking_ids.filtered(
            lambda p: p.picking_type_id.code == "outgoing"
        )
        html = self.env["ir.qweb"]._render(
            "sale.sale_order_portal_content",
            {
                "sale_order": order,
                "delivery_orders": delivery_orders,
                "has_info_cards": bool(delivery_orders),
                "keep_query": lambda **kw: "",
                "report_type": "html",
                "product_documents": order._get_product_documents(),
                "is_html_empty": is_html_empty,
            },
        )
        html_text = html.decode() if isinstance(html, bytes) else str(html)
        self.assertIn("Delivery", html_text)
        self.assertNotIn("N° de control", html_text)

        template_arch = self.env.ref(
            "sale.sale_order_portal_template"
        )._get_combined_arch()
        sidebar_invoices = order.invoice_ids.filtered(
            lambda i: i.state not in ["draft", "cancel"]
        )
        invoice_display = invoice.l10n_ve_portal_control_number_display()
        self.assertEqual(invoice_display, "00-00001234")

        sidebar_nodes = template_arch.xpath("//div[@id='sidebar_invoices']")
        self.assertEqual(len(sidebar_nodes), 1)
        sidebar_text = etree.tostring(sidebar_nodes[0], encoding="unicode")
        self.assertIn("inv.l10n_ve_portal_control_number_display()", sidebar_text)
        sidebar_html = self.env["ir.qweb"]._render(
            sidebar_nodes[0],
            {"sale_order": order, "sidebar_invoices": sidebar_invoices},
        )
        sidebar_rendered = (
            sidebar_html.decode()
            if isinstance(sidebar_html, bytes)
            else str(sidebar_html)
        )
        self.assertIn(invoice_display, sidebar_rendered)
        self.assertIn("N° de control:", sidebar_rendered)

        mobile_nodes = template_arch.xpath(
            "//div[contains(@class, 'd-lg-none')][.//a[@t-att-href='inv.get_portal_url()']]"
        )
        self.assertEqual(len(mobile_nodes), 1)
        mobile_text = etree.tostring(mobile_nodes[0], encoding="unicode")
        self.assertIn("inv.l10n_ve_portal_control_number_display()", mobile_text)
        mobile_html = self.env["ir.qweb"]._render(
            mobile_nodes[0],
            {"sale_order": order, "sidebar_invoices": sidebar_invoices},
        )
        mobile_rendered = (
            mobile_html.decode()
            if isinstance(mobile_html, bytes)
            else str(mobile_html)
        )
        self.assertIn(invoice_display, mobile_rendered)
        self.assertIn("N° de control:", mobile_rendered)

    def test_dispatch_guide_print_blocked_before_delivery_done(self):
        product = self._create_product(
            name="Prod print bloqueado",
            is_storable=True,
            taxes_id=[Command.set(self.tax_sale_a.ids)],
        )
        picking = self._prepare_outgoing_sale_picking(product, 1)
        picking.l10n_ve_is_dispatch_guide = True
        with self.assertRaises(UserError):
            picking.action_l10n_ve_print_dispatch_guide()

    def test_internal_picking_has_no_print_reports(self):
        picking_type = self.env["stock.picking.type"].search(
            [
                ("code", "=", "internal"),
                ("company_id", "=", self.env.company.id),
            ],
            limit=1,
        )
        if not picking_type:
            warehouse = self.env["stock.warehouse"].search(
                [("company_id", "=", self.env.company.id)], limit=1
            )
            self.assertTrue(warehouse)
            picking_type = self.env["stock.picking.type"].create(
                {
                    "name": "Internal Transfers Test",
                    "code": "internal",
                    "sequence_code": "INTT",
                    "company_id": self.env.company.id,
                    "warehouse_id": warehouse.id,
                    "default_location_src_id": warehouse.lot_stock_id.id,
                    "default_location_dest_id": warehouse.lot_stock_id.id,
                }
            )
        self.assertTrue(picking_type)
        picking = self.env["stock.picking"].create(
            {
                "picking_type_id": picking_type.id,
                "location_id": picking_type.default_location_src_id.id,
                "location_dest_id": picking_type.default_location_dest_id.id,
            }
        )
        report_model = self.env["ir.actions.report"]
        domain_reports = report_model.search(
            [
                ("model", "=", "stock.picking"),
                ("report_type", "=", "qweb-pdf"),
                ("binding_model_id.model", "=", "stock.picking"),
                ("domain", "!=", False),
            ]
        )
        valid_ids = domain_reports.get_valid_action_reports(
            "stock.picking", picking.ids
        )
        self.assertEqual(valid_ids, [])

    def test_extra_picking_report_keeps_binding_on_create(self):
        picking_model = self.env["ir.model"]._get("stock.picking")
        extra_report = self.env["ir.actions.report"].create(
            {
                "name": "Reporte extra test",
                "model": "stock.picking",
                "report_type": "qweb-pdf",
                "report_name": "l10n_ve_stock.report_extra_test",
                "binding_model_id": picking_model.id,
                "binding_type": "report",
            }
        )
        self.assertEqual(extra_report.binding_model_id, picking_model)
        self.assertEqual(extra_report.binding_type, "report")

    def test_dispatch_guide_shows_company_header_without_control_number(self):
        product = self._create_product(name="Prod header guía", is_storable=True)
        product.invoice_policy = "order"
        picking = self._prepare_outgoing_sale_picking(product, 1)
        invoice = picking.sale_id._create_invoices()
        invoice.action_post()
        self.assertFalse((picking.l10n_ve_control_number or "").strip())
        self.assertTrue(picking._l10n_ve_dispatch_guide_shows_company_header())

    def test_dispatch_guide_hides_company_header_with_control_number(self):
        picking = self._create_ve_sale_and_validate_delivery(
            is_dispatch_guide=True,
            control_number="01-40000030",
        )
        self.assertTrue(picking.l10n_ve_control_number)
        self.assertFalse(picking._l10n_ve_dispatch_guide_shows_company_header())

    def test_dispatch_guide_paperformat_letter_when_no_talonario(self):
        product = self._create_product(
            name="Prod formato guía",
            is_storable=True,
            taxes_id=[Command.set(self.tax_sale_a.ids)],
        )
        product.invoice_policy = "order"
        picking = self._prepare_outgoing_sale_picking(product, 1)
        invoice = picking.sale_id._create_invoices()
        invoice.action_post()
        paperformat = picking._l10n_ve_dispatch_guide_paperformat()
        letter_format = self.env.ref(
            "l10n_ve_stock.paperformat_l10n_ve_dispatch_guide_letter"
        )
        self.assertEqual(paperformat, letter_format)
        self.assertEqual(paperformat.format, "Letter")
        self.assertEqual(paperformat.margin_top, 7)

    def test_dispatch_guide_paperformat_uses_book_when_has_talonario(self):
        picking = self._create_ve_sale_and_validate_delivery(
            is_dispatch_guide=True,
            control_number="01-40000031",
        )
        section = picking._l10n_ve_dispatch_guide_section()
        self.assertTrue(section)
        book = section.book_id
        book._l10n_ve_ensure_paperformat()
        self.assertTrue(book.paperformat_id)
        paperformat = picking._l10n_ve_dispatch_guide_paperformat()
        self.assertEqual(paperformat, book.paperformat_id)
        self.assertNotEqual(
            paperformat,
            self.env.ref("l10n_ve_stock.paperformat_l10n_ve_dispatch_guide_letter"),
        )

    def _ensure_product_stock(self, product, qty=10.0):
        warehouse = self.env["stock.warehouse"].search(
            [("company_id", "=", self.env.company.id)], limit=1
        )
        self.env["stock.quant"]._update_available_quantity(
            product, warehouse.lot_stock_id, qty
        )

    def test_dispatch_guide_shows_sale_global_discount(self):
        if "l10n.ve.sale.order.discount" not in self.env:
            self.skipTest("requires l10n_ve_sale_loyalty")
        journal = self.company_data["default_journal_sale"]
        if "l10n_ve_emission_medium" in journal._fields:
            self._l10n_ve_configure_journal_digital(journal)
        product = self._create_product(
            name="Prod desc global guía",
            is_storable=True,
            taxes_id=[Command.set(self.tax_sale_a.ids)],
        )
        self._ensure_product_stock(product)
        picking = self._prepare_outgoing_sale_picking(product, 1)
        order = picking.sale_id
        reason = self.env["l10n.ve.discount.reason"]._l10n_ve_get_default()
        if not reason:
            reason = self.env["l10n.ve.discount.reason"].create({"name": "Descuento"})
        subtotal = sum(
            line.price_subtotal
            for line in order.order_line
            if not line.display_type
        )
        self.env["l10n.ve.sale.order.discount"].create(
            {
                "sale_order_id": order.id,
                "reason_id": reason.id,
                "amount": subtotal * 0.1,
                "discount_type": "percentage",
                "discount_percentage": 0.1,
            }
        )
        self.assertTrue(order.l10n_ve_global_discount_ids)
        self.assertGreater(picking.l10n_ve_dispatch_display_discount, 0.0)
        amount, currency, lines = picking._l10n_ve_dispatch_guide_discount_display()
        self.assertAlmostEqual(amount, picking.l10n_ve_dispatch_display_discount)
        self.assertEqual(currency, order.currency_id)
        self.assertTrue(lines)
        report_html = self.env["ir.actions.report"]._render_qweb_html(
            "l10n_ve_stock.report_dispatch_guide", picking.ids
        )[0]
        html = report_html.decode() if isinstance(report_html, bytes) else report_html
        self.assertIn("Subtotal:", html)
        self.assertIn("Descuento", html)

    def test_dispatch_guide_shows_product_line_discount(self):
        if "sale_discount_product_id" not in self.env["res.company"]._fields:
            self.skipTest("sale_discount_product_id requires sale module")
        journal = self.company_data["default_journal_sale"]
        if "l10n_ve_emission_medium" in journal._fields:
            self._l10n_ve_configure_journal_digital(journal)
        product = self._create_product(
            name="Prod desc línea guía",
            is_storable=True,
            taxes_id=[Command.set(self.tax_sale_a.ids)],
        )
        self._ensure_product_stock(product)
        picking = self._prepare_outgoing_sale_picking(product, 1)
        order = picking.sale_id
        product_subtotal = sum(
            line.price_subtotal
            for line in order.order_line
            if not line.display_type
        )
        discount_amount = product_subtotal * 0.1
        discount_product = self.env["product.product"].create(
            {
                "name": "Descuento producto guía",
                "type": "service",
                "list_price": 1.0,
                "company_id": self.env.company.id,
            }
        )
        self.env.company.sale_discount_product_id = discount_product
        self.env["sale.order.line"].create(
            {
                "order_id": order.id,
                "product_id": discount_product.id,
                "name": "Descuento promocional",
                "product_uom_qty": 1.0,
                "price_unit": -discount_amount,
            }
        )
        if "l10n_ve_global_discount_ids" in order._fields:
            self.assertFalse(order.l10n_ve_global_discount_ids)
        self.assertGreater(picking.l10n_ve_dispatch_display_discount, 0.0)
        self.assertGreater(picking.l10n_ve_dispatch_display_subtotal, 0.0)
        report_html = self.env["ir.actions.report"]._render_qweb_html(
            "l10n_ve_stock.report_dispatch_guide", picking.ids
        )[0]
        html = report_html.decode() if isinstance(report_html, bytes) else report_html
        self.assertIn("Subtotal:", html)
        self.assertIn("Descuento", html)
