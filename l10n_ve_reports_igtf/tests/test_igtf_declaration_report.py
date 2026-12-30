# Part of Odoo. See LICENSE file for full copyright and licensing details.

from datetime import date
from unittest.mock import patch

from odoo import Command
from odoo.modules.module import get_manifest
from odoo.tests import tagged

from odoo.addons.l10n_ve_igtf.tests.common import TestL10nVeIgtfCommon


@tagged("post_install", "-at_install")
class TestIgtfDeclarationReport(TestL10nVeIgtfCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.report = cls.env.ref(
            "l10n_ve_reports_igtf.igtf_declaration_report"
        )
        cls.handler = cls.env["account.igtf.declaration.report.handler.oca"]

    def _col(self, line, options, label):
        for col_meta, col_val in zip(options["columns"], line["columns"]):
            if col_meta["expression_label"] == label:
                return col_val.get("no_format")
        raise AssertionError(f"Column {label!r} not found")

    def _get_period_options(self, date_from="2026-03-01", date_to="2026-03-15"):
        return self.report.get_options(
            {
                "date": {
                    "mode": "range",
                    "filter": "custom",
                    "date_from": date_from,
                    "date_to": date_to,
                }
            }
        )

    def test_module_manifest_menu_and_columns(self):
        manifest = get_manifest("l10n_ve_reports_igtf")
        self.assertTrue(manifest.get("auto_install"))
        self.assertIn("l10n_ve_reports_seniat", manifest.get("depends", []))
        self.assertIn("l10n_ve_igtf", manifest.get("depends", []))
        self.assertNotIn("l10n_ve_pos_igtf", manifest.get("depends", []))

        action = self.env.ref(
            "l10n_ve_reports_igtf.action_account_report_igtf_declaration"
        )
        menu = self.env.ref(
            "l10n_ve_reports_igtf.menu_seniat_report_igtf_declaration"
        )
        seniat_root = self.env.ref("l10n_ve_seniat.menu_seniat_reports")
        self.assertEqual(menu.parent_id, seniat_root)
        self.assertEqual(menu.action, action)

        options = self.report.get_options({})
        expected_labels = [
            "item_number",
            "document_date",
            "invoice_number",
            "control_number",
            "report_z",
            "fiscal_machine",
            "vat",
            "partner_name",
            "operations_count",
            "foreign_payment_amount",
            "exchange_rate",
            "igtf_base",
            "igtf_amount",
        ]
        self.assertEqual(
            [c["expression_label"] for c in options["columns"]], expected_labels
        )

    def test_biweekly_period_helper_first_and_second_quincena(self):
        self.assertEqual(
            self.handler._get_biweekly_period_dates(date(2026, 3, 12)),
            (date(2026, 3, 1), date(2026, 3, 15)),
        )
        self.assertEqual(
            self.handler._get_biweekly_period_dates(date(2026, 3, 20)),
            (date(2026, 3, 16), date(2026, 3, 31)),
        )
        self.assertEqual(
            self.handler._get_biweekly_period_dates(date(2026, 2, 18)),
            (date(2026, 2, 16), date(2026, 2, 28)),
        )

    def test_standard_invoicing_and_cancelled_flow(self):
        # 1. Standard USD invoice paid in USD with IGTF (payment-split mode)
        inv = self._create_customer_invoice(amount=100.0, currency=self.usd)
        inv.l10n_ve_control_number = "00-001001"
        self._register_invoice_payment(
            inv,
            amount=103.0,
            currency=self.usd,
            apply_igtf=True,
            igtf_included=True,
        )

        # 2. Cancelled USD invoice -> ANULADA row with 0.0 amounts
        reason = self.env["l10n_ve.invoice.cancel.reason"].sudo().search([], limit=1)
        if not reason:
            reason = self.env["l10n_ve.invoice.cancel.reason"].sudo().create(
                {"name": "Anulación IGTF prueba"}
            )
        cancelled_inv = (
            self.env["account.move"]
            .with_company(self.company)
            .create(
                {
                    "name": "INV/2026/03/9999",
                    "move_type": "out_invoice",
                    "company_id": self.company.id,
                    "journal_id": self.sale_journal.id,
                    "partner_id": self.partner.id,
                    "currency_id": self.usd.id,
                    "invoice_date": self.test_date,
                    "date": self.test_date,
                    "l10n_ve_control_number": "00-001002",
                    "l10n_ve_cancel_reason_id": reason.id,
                    "invoice_line_ids": [
                        Command.create(
                            {
                                "name": "Cancelled USD Line",
                                "quantity": 1.0,
                                "price_unit": 50.0,
                                "account_id": self.revenue_account.id,
                                "tax_ids": [Command.clear()],
                            }
                        )
                    ],
                }
            )
        )
        cancelled_inv.button_cancel()

        options = self._get_period_options("2026-03-01", "2026-03-15")
        lines = self.report._get_lines(options)

        # VIENEN first, TOTAL last
        self.assertEqual(lines[0]["name"], "VIENEN")
        self.assertEqual(lines[-1]["name"], "TOTAL")

        inv_line = next(ln for ln in lines if ln["name"] == inv.name)
        self.assertEqual(self._col(inv_line, options, "control_number"), "00-001001")
        self.assertEqual(self._col(inv_line, options, "operations_count"), 1)
        self.assertAlmostEqual(
            self._col(inv_line, options, "foreign_payment_amount"), 100.0, places=2
        )
        self.assertAlmostEqual(
            self._col(inv_line, options, "exchange_rate"),
            self.usd_inverse_rate,
            places=2,
        )
        expected_base_ves = self.ves.round(100.0 * self.usd_inverse_rate)
        expected_igtf_ves = self.ves.round(expected_base_ves * 0.03)
        self.assertAlmostEqual(
            self._col(inv_line, options, "igtf_base"), expected_base_ves, places=2
        )
        self.assertAlmostEqual(
            self._col(inv_line, options, "igtf_amount"), expected_igtf_ves, places=2
        )

        cancelled_line = next(
            ln for ln in lines if ln["name"] == cancelled_inv.name
        )
        self.assertEqual(
            self._col(cancelled_line, options, "partner_name"), "ANULADA"
        )
        self.assertEqual(self._col(cancelled_line, options, "operations_count"), 0)
        self.assertEqual(self._col(cancelled_line, options, "igtf_amount"), 0.0)

        total_line = lines[-1]
        self.assertEqual(self._col(total_line, options, "operations_count"), 1)
        self.assertAlmostEqual(
            self._col(total_line, options, "igtf_base"), expected_base_ves, places=2
        )
        self.assertAlmostEqual(
            self._col(total_line, options, "igtf_amount"),
            expected_igtf_ves,
            places=2,
        )

        # XLSX export works cleanly
        xlsx_result = self.report.export_to_xlsx(options)
        self.assertEqual(xlsx_result["file_type"], "xlsx")
        self.assertTrue(xlsx_result["file_content"].startswith(b"PK"))

    def test_fiscal_machine_grouped_by_report_z_combined_with_standard(self):
        # 2 fiscal-machine invoices on the same Z report & serial
        fm_inv_1 = self._create_customer_invoice(amount=100.0, currency=self.usd)
        fm_inv_1.write(
            {
                "l10n_ve_invoice_number": "000101",
                "l10n_ve_serial_number": "Z1B9000100",
                "l10n_ve_report_z": "0042",
            }
        )
        fm_inv_2 = self._create_customer_invoice(amount=50.0, currency=self.usd)
        fm_inv_2.write(
            {
                "l10n_ve_invoice_number": "000105",
                "l10n_ve_serial_number": "Z1B9000100",
                "l10n_ve_report_z": "0042",
            }
        )

        # 1 standard invoice with IGTF
        std_inv = self._create_customer_invoice(amount=200.0, currency=self.usd)
        std_inv.l10n_ve_control_number = "00-002001"
        self._register_invoice_payment(
            std_inv,
            amount=206.0,
            currency=self.usd,
            apply_igtf=True,
            igtf_included=True,
        )

        fm_base_1 = self.ves.round(100.0 * self.usd_inverse_rate)
        fm_igtf_1 = self.ves.round(fm_base_1 * 0.03)
        fm_base_2 = self.ves.round(50.0 * self.usd_inverse_rate)
        fm_igtf_2 = self.ves.round(fm_base_2 * 0.03)
        std_base = self.ves.round(200.0 * self.usd_inverse_rate)
        std_igtf = self.ves.round(std_base * 0.03)

        pos_map = {
            fm_inv_1.id: (100.0, fm_base_1, 3.0, fm_igtf_1),
            fm_inv_2.id: (50.0, fm_base_2, 1.5, fm_igtf_2),
        }

        move_cls = type(self.env["account.move"])

        def _fake_pos_payments(rec):
            return self.env["account.move"] if rec.id not in pos_map else rec

        def _fake_pos_collect(rec, _payments):
            return pos_map[rec.id]

        options = self._get_period_options("2026-03-01", "2026-03-15")
        with (
            patch.object(
                move_cls,
                "_l10n_ve_pos_igtf_pos_payments_for_move",
                _fake_pos_payments,
                create=True,
            ),
            patch.object(
                move_cls,
                "_l10n_ve_pos_igtf_collect_amounts",
                _fake_pos_collect,
                create=True,
            ),
        ):
            lines = self.report._get_lines(options)

        # Fiscal machine group row ("RESUMEN DE VENTAS")
        fm_lines = [ln for ln in lines if ln["name"] == "RESUMEN DE VENTAS"]
        self.assertEqual(len(fm_lines), 1)
        fm_line = fm_lines[0]
        self.assertEqual(
            self._col(fm_line, options, "invoice_number"), "000101 - 000105"
        )
        self.assertEqual(self._col(fm_line, options, "report_z"), "0042")
        self.assertEqual(
            self._col(fm_line, options, "fiscal_machine"), "Z1B9000100"
        )
        self.assertEqual(self._col(fm_line, options, "vat"), "RESUMEN")
        self.assertEqual(self._col(fm_line, options, "operations_count"), 2)
        self.assertAlmostEqual(
            self._col(fm_line, options, "foreign_payment_amount"), 150.0, places=2
        )
        self.assertAlmostEqual(
            self._col(fm_line, options, "igtf_base"),
            fm_base_1 + fm_base_2,
            places=2,
        )
        self.assertAlmostEqual(
            self._col(fm_line, options, "igtf_amount"),
            fm_igtf_1 + fm_igtf_2,
            places=2,
        )

        # Standard invoice row also present
        std_line = next(ln for ln in lines if ln["name"] == std_inv.name)
        self.assertEqual(self._col(std_line, options, "control_number"), "00-002001")
        self.assertAlmostEqual(
            self._col(std_line, options, "igtf_amount"), std_igtf, places=2
        )

        # TOTAL combines both sources (2 fiscal ops + 1 standard op = 3 ops)
        total_line = lines[-1]
        self.assertEqual(total_line["name"], "TOTAL")
        self.assertEqual(self._col(total_line, options, "operations_count"), 3)
        self.assertAlmostEqual(
            self._col(total_line, options, "foreign_payment_amount"),
            350.0,
            places=2,
        )
        self.assertAlmostEqual(
            self._col(total_line, options, "igtf_base"),
            fm_base_1 + fm_base_2 + std_base,
            places=2,
        )
        self.assertAlmostEqual(
            self._col(total_line, options, "igtf_amount"),
            fm_igtf_1 + fm_igtf_2 + std_igtf,
            places=2,
        )

    def test_payment_split_collected_in_next_quincena_appears_in_payment_period(self):
        # Invoice posted in Quincena 1 (2026-03-12), paid in USD in Quincena 2 (2026-03-20)
        q2_pay_date = date(2026, 3, 20)
        self.env["res.currency.rate"].create(
            {
                "name": q2_pay_date,
                "currency_id": self.usd.id,
                "company_id": self.company.id,
                "inverse_company_rate": self.usd_inverse_rate,
            }
        )
        inv = self._create_customer_invoice(amount=100.0, currency=self.usd)
        inv.l10n_ve_control_number = "00-003001"
        self._register_invoice_payment(
            inv,
            amount=103.0,
            currency=self.usd,
            apply_igtf=True,
            igtf_included=True,
            extra_vals={"payment_date": q2_pay_date},
        )

        # Q1 (Mar 1..15) must NOT include this payment-split invoice
        q1_options = self._get_period_options("2026-03-01", "2026-03-15")
        q1_lines = self.report._get_lines(q1_options)
        self.assertFalse(any(ln["name"] == inv.name for ln in q1_lines))

        # Q2 (Mar 16..31) MUST include it with payment date & IGTF amounts
        q2_options = self._get_period_options("2026-03-16", "2026-03-31")
        q2_lines = self.report._get_lines(q2_options)
        inv_line = next(ln for ln in q2_lines if ln["name"] == inv.name)
        self.assertEqual(self._col(inv_line, q2_options, "control_number"), "00-003001")
        self.assertEqual(self._col(inv_line, q2_options, "document_date"), "20/03/2026")
        expected_base_ves = self.ves.round(100.0 * self.usd_inverse_rate)
        expected_igtf_ves = self.ves.round(expected_base_ves * 0.03)
        self.assertAlmostEqual(
            self._col(inv_line, q2_options, "igtf_amount"),
            expected_igtf_ves,
            places=2,
        )

    def test_security_company_scoping_and_header_sync_and_tz_bounds(self):
        # 1. Default options sync column_headers and period_type with biweekly string
        default_opts = self.report.get_options({})
        self.assertEqual(default_opts["date"]["period_type"], "custom")
        self.assertEqual(
            default_opts["column_headers"][0][0]["name"],
            default_opts["date"]["string"],
        )

        # 2. Unauthorized company IDs injected in RPC options are filtered out
        forged_options = {
            "multi_company": [{"id": 999999, "selected": True}],
            "companies": [{"id": 999999, "name": "Forged"}],
        }
        scoped_ids = self.handler._get_selected_company_ids(
            self.report, forged_options
        )
        self.assertEqual(scoped_ids, [self.company.id])
        self.assertNotIn(999999, scoped_ids)

        # 3. UTC-4 (America/Caracas) evening bounds cover 20:00..23:59 VET
        dt_from_utc, dt_to_utc = self.handler.with_context(
            tz="America/Caracas"
        )._local_date_bounds_to_utc(date(2026, 3, 1), date(2026, 3, 15))
        self.assertEqual(dt_from_utc.hour, 4)
        self.assertEqual(dt_to_utc.day, 16)
        self.assertEqual(dt_to_utc.hour, 3)
