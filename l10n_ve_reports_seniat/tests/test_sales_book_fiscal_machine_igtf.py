# Part of Odoo. See LICENSE file for full copyright and licensing details.

from datetime import date
from unittest.mock import patch

from odoo import Command
from odoo.tests import tagged

from odoo.addons.l10n_ve_seniat.tests.common import L10nVeSeniatCommon


@tagged("post_install", "-at_install")
class TestSalesBookFiscalMachineIgtf(L10nVeSeniatCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.report = cls.env.ref(
            "l10n_ve_reports_seniat.sales_book_fiscal_machine_report"
        )
        cls.handler = cls.env[
            "account.sales.book.fiscal.machine.report.handler.oca"
        ]
        cls.test_date = date(2026, 11, 15)

        cls.juridical_partner = cls.env["res.partner"].create(
            {
                "name": "Cliente Juridico Fiscal",
                "country_id": cls.env.ref("base.ve").id,
                "prefix_vat": "J",
                "vat": "123456789",
                "taxpayer_type": "special",
                "customer_rank": 1,
            }
        )
        cls.ordinary_partner = cls.env["res.partner"].create(
            {
                "name": "Cliente Natural Fiscal",
                "country_id": cls.env.ref("base.ve").id,
                "prefix_vat": "V",
                "vat": "19876543",
                "taxpayer_type": "ordinary",
                "customer_rank": 1,
            }
        )

    def _create_fiscal_move(
        self,
        *,
        partner,
        invoice_number,
        serial_number="Z1B8000001",
        report_z="0001",
        move_type="out_invoice",
        price_unit=1000.0,
        reversed_entry_id=False,
        cancel=False,
    ):
        vals = {
            "move_type": move_type,
            "partner_id": partner.id,
            "invoice_date": self.test_date,
            "date": self.test_date,
            "l10n_ve_invoice_number": invoice_number,
            "l10n_ve_serial_number": serial_number,
            "l10n_ve_report_z": report_z,
            "invoice_line_ids": [
                Command.create(
                    {
                        "name": "Venta Maquina Fiscal",
                        "quantity": 1.0,
                        "price_unit": price_unit,
                        "account_id": self.company_data[
                            "default_account_revenue"
                        ].id,
                        "tax_ids": [
                            Command.set(
                                [self.company_data["default_tax_sale"].id]
                            )
                        ],
                    }
                )
            ],
        }
        if reversed_entry_id:
            vals["reversed_entry_id"] = reversed_entry_id
        if cancel:
            reason = self.env["l10n_ve.invoice.cancel.reason"].sudo().search([], limit=1)
            if not reason:
                reason = self.env["l10n_ve.invoice.cancel.reason"].sudo().create(
                    {"name": "Anulación de prueba"}
                )
            vals["name"] = f"CANCEL/{invoice_number}"
            vals["l10n_ve_cancel_reason_id"] = reason.id
        move = self.env["account.move"].create(vals)
        if cancel:
            move.button_cancel()
        else:
            move.action_post()
        return move

    def _get_col_value(self, line, options, label):
        for col_meta, col_val in zip(options["columns"], line["columns"]):
            if col_meta["expression_label"] == label:
                return col_val.get("no_format")
        raise AssertionError(f"Column {label!r} not found in report options")

    def test_fiscal_machine_report_has_igtf_column_and_stays_separate(self):
        sales_report = self.env.ref("l10n_ve_reports_seniat.sales_book_report")
        self.assertNotEqual(self.report.id, sales_report.id)
        options = self.report.get_options({})
        labels = [col["expression_label"] for col in options["columns"]]
        self.assertIn("igtf", labels)

    def test_igtf_column_aggregates_individual_grouped_and_summary_totals(self):
        # 2 ordinary moves -> grouped into "Resumen Diario de Ventas"
        ord_1 = self._create_fiscal_move(
            partner=self.ordinary_partner, invoice_number="000010"
        )
        ord_2 = self._create_fiscal_move(
            partner=self.ordinary_partner, invoice_number="000011"
        )
        # 1 juridical invoice -> individual line
        jur_inv = self._create_fiscal_move(
            partner=self.juridical_partner, invoice_number="000012"
        )
        # 1 credit note -> individual negative line
        jur_cn = self._create_fiscal_move(
            partner=self.juridical_partner,
            invoice_number="000013",
            move_type="out_refund",
            price_unit=500.0,
            reversed_entry_id=jur_inv.id,
        )
        # 1 cancelled invoice -> zero IGTF
        cancelled = self._create_fiscal_move(
            partner=self.juridical_partner,
            invoice_number="000014",
            cancel=True,
        )

        igtf_by_move_id = {
            ord_1.id: 15.0,
            ord_2.id: 20.0,
            jur_inv.id: 30.0,
            jur_cn.id: -10.0,
            cancelled.id: 0.0,
        }

        options = self.report.get_options(
            {
                "date": {
                    "mode": "range",
                    "filter": "custom",
                    "date_from": "2026-11-01",
                    "date_to": "2026-11-30",
                }
            }
        )

        with patch.object(
            type(self.handler),
            "_get_move_igtf_amount",
            side_effect=lambda m: igtf_by_move_id.get(m.id, 0.0),
        ):
            lines = self.report._get_lines(options)

        group_lines = [
            ln for ln in lines if ln.get("name") == "Resumen Diario de Ventas"
        ]
        self.assertEqual(len(group_lines), 1)
        self.assertAlmostEqual(
            self._get_col_value(group_lines[0], options, "igtf"), 35.0, places=2
        )

        jur_inv_line = next(
            ln for ln in lines if ln.get("name") == jur_inv.name
        )
        self.assertAlmostEqual(
            self._get_col_value(jur_inv_line, options, "igtf"), 30.0, places=2
        )

        jur_cn_line = next(ln for ln in lines if ln.get("name") == jur_cn.name)
        self.assertAlmostEqual(
            self._get_col_value(jur_cn_line, options, "igtf"), -10.0, places=2
        )

        cancelled_line = next(
            ln for ln in lines if ln.get("name") == cancelled.name
        )
        self.assertAlmostEqual(
            self._get_col_value(cancelled_line, options, "igtf"), 0.0, places=2
        )

        total_line = next(ln for ln in lines if ln.get("class") == "total")
        # 15 + 20 + 30 - 10 + 0 = 55.0
        self.assertAlmostEqual(
            self._get_col_value(total_line, options, "igtf"), 55.0, places=2
        )

    def test_get_move_igtf_amount_reads_pos_and_standard_igtf_hooks(self):
        inv = self._create_fiscal_move(
            partner=self.juridical_partner, invoice_number="000020"
        )
        refund = self._create_fiscal_move(
            partner=self.juridical_partner,
            invoice_number="000021",
            move_type="out_refund",
            reversed_entry_id=inv.id,
        )
        cancelled = self._create_fiscal_move(
            partner=self.juridical_partner,
            invoice_number="000022",
            cancel=True,
        )

        self.assertEqual(self.handler._get_move_igtf_amount(cancelled), 0.0)

        move_cls = type(self.env["account.move"])
        # Simulate l10n_ve_pos_igtf installed and returning 45.0 Bs IGTF
        with (
            patch.object(
                move_cls,
                "_l10n_ve_pos_igtf_pos_payments_for_move",
                create=True,
                return_value=True,
            ),
            patch.object(
                move_cls,
                "_l10n_ve_pos_igtf_collect_amounts",
                create=True,
                return_value=(1500.0, 1500.0, 45.0, 45.0),
            ),
        ):
            self.assertAlmostEqual(
                self.handler._get_move_igtf_amount(inv), 45.0, places=2
            )
            self.assertAlmostEqual(
                self.handler._get_move_igtf_amount(refund), -45.0, places=2
            )

        # Simulate l10n_ve_igtf accrual hook (without POS payments)
        with (
            patch.object(
                move_cls,
                "_l10n_ve_pos_igtf_pos_payments_for_move",
                create=True,
                return_value=False,
            ),
            patch.object(
                move_cls,
                "l10n_ve_igtf_document_has_igtf",
                create=True,
                return_value=True,
            ),
            patch.object(
                move_cls,
                "_l10n_ve_igtf_get_origin_igtf_line_totals",
                create=True,
                return_value=(-30.0, -30.0),
            ),
        ):
            self.assertAlmostEqual(
                self.handler._get_move_igtf_amount(inv), 30.0, places=2
            )
            self.assertAlmostEqual(
                self.handler._get_move_igtf_amount(refund), -30.0, places=2
            )
