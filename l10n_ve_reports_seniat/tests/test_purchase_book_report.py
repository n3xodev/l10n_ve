# Part of Odoo. See LICENSE file for full copyright and licensing details.

from datetime import date

from odoo import Command
from odoo.tests import tagged

from odoo.addons.l10n_ve_seniat.tests.common import L10nVeSeniatCommon


@tagged("post_install", "-at_install")
class TestPurchaseBookReport(L10nVeSeniatCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.report = cls.env.ref("l10n_ve_reports_seniat.purchases_book_report")
        cls.handler = cls.env["account.purchase.book.report.handler.oca"]
        cls.ve_country = cls.env.ref("base.ve")
        cls.supplier = cls.env["res.partner"].create(
            {
                "name": "Proveedor Libro Compras",
                "country_id": cls.ve_country.id,
                "vat": "J301234567",
                "supplier_rank": 1,
            }
        )

        cls.general_group = cls._ensure_tax_group("general", sequence=10)
        cls.reduced_group = cls._ensure_tax_group("reduced", sequence=20)
        cls.extend_group = cls._ensure_tax_group("extend", sequence=30)
        cls.exempt_group = cls._ensure_tax_group(exclude=True, sequence=40)

        cls.tax_purchase_16 = cls.env["account.tax"].create(
            {
                "name": "IVA Compras 16% Test",
                "amount": 16.0,
                "amount_type": "percent",
                "type_tax_use": "purchase",
                "tax_group_id": cls.general_group.id,
                "company_id": cls.company.id,
            }
        )
        cls.tax_purchase_31 = cls.env["account.tax"].create(
            {
                "name": "IVA Compras 31% Test",
                "amount": 31.0,
                "amount_type": "percent",
                "type_tax_use": "purchase",
                "tax_group_id": cls.extend_group.id,
                "company_id": cls.company.id,
            }
        )
        cls.tax_purchase_exempt = cls.env["account.tax"].create(
            {
                "name": "Compras Exentas Test",
                "amount": 0.0,
                "amount_type": "percent",
                "type_tax_use": "purchase",
                "tax_group_id": cls.exempt_group.id,
                "company_id": cls.company.id,
            }
        )

    @classmethod
    def _ensure_tax_group(cls, aliquot_type=None, exclude=False, sequence=10):
        domain = [
            ("company_id", "=", cls.company.id),
            ("country_id", "=", cls.ve_country.id),
        ]
        if exclude:
            domain.append(("l10n_ve_exclude_from_reports", "=", True))
        else:
            domain.append(("l10n_ve_aliquot_type", "=", aliquot_type))
        group = cls.env["account.tax.group"].search(domain, limit=1)
        vals = {
            "sequence": sequence,
            "l10n_ve_exclude_from_reports": exclude,
            "l10n_ve_aliquot_type": False if exclude else aliquot_type,
        }
        if group:
            group.write(vals)
            return group
        return cls.env["account.tax.group"].create(
            {
                "name": f"Grupo {aliquot_type or 'exento'} compras test",
                "company_id": cls.company.id,
                "country_id": cls.ve_country.id,
                **vals,
            }
        )

    def _create_purchase_move(
        self,
        *,
        move_type="in_invoice",
        ref="FAC-001",
        control_number="00-100001",
        move_date=date(2026, 11, 15),
        price_unit=1000.0,
        tax=None,
        reversed_entry_id=False,
        debit_origin_id=False,
    ):
        tax = tax or self.tax_purchase_16
        vals = {
            "move_type": move_type,
            "partner_id": self.supplier.id,
            "invoice_date": move_date,
            "date": move_date,
            "ref": ref,
            "l10n_ve_control_number": control_number,
            "invoice_line_ids": [
                Command.create(
                    {
                        "name": "Compra test",
                        "quantity": 1.0,
                        "price_unit": price_unit,
                        "account_id": self.company_data[
                            "default_account_expense"
                        ].id,
                        "tax_ids": [Command.set([tax.id])],
                    }
                )
            ],
        }
        if reversed_entry_id:
            vals["reversed_entry_id"] = reversed_entry_id
        if debit_origin_id:
            vals["debit_origin_id"] = debit_origin_id
        move = self.env["account.move"].create(vals)
        move.action_post()
        return move

    def _create_iva_retention(
        self,
        move,
        *,
        ret_type="in_invoice",
        date_voucher=date(2026, 11, 15),
        date_accounting=date(2026, 11, 15),
        number="202611000001",
        retention_rate=75.0,
    ):
        iva_amount = abs(move.amount_tax_signed)
        ret_amount = round(iva_amount * (retention_rate / 100.0), 2)
        return self.env["account.retention"].create(
            {
                "name": f"Ret IVA {number}",
                "type_retention": "iva",
                "type": ret_type,
                "partner_id": move.partner_id.id,
                "date": date_voucher,
                "date_accounting": date_accounting,
                "number": number,
                "state": "emitted",
                "retention_line_ids": [
                    Command.create(
                        {
                            "name": "Línea IVA Compras",
                            "move_id": move.id,
                            "invoice_amount": abs(move.amount_untaxed_signed),
                            "iva_amount": iva_amount,
                            "invoice_total": abs(move.amount_total_signed),
                            "aliquot": 16.0,
                            "retention_rate": retention_rate,
                            "related_percentage_tax_base": retention_rate,
                            "retention_amount": ret_amount,
                        }
                    )
                ],
            }
        )

    def _get_november_options(self):
        return self.report.get_options(
            {
                "date": {
                    "mode": "range",
                    "filter": "custom",
                    "date_from": "2026-11-01",
                    "date_to": "2026-11-30",
                }
            }
        )

    def _col(self, line, options, label):
        for col_meta, col_val in zip(options["columns"], line["columns"]):
            if col_meta["expression_label"] == label:
                return col_val.get("no_format")
        raise AssertionError(f"Column {label!r} not found")

    def _find_line(self, lines, markup_suffix):
        expected_id = self.report._get_generic_line_id(
            None, None, markup=markup_suffix
        )
        for line in lines:
            if line["id"] == expected_id:
                return line
        raise AssertionError(f"Line with markup {markup_suffix!r} not found")

    def test_purchase_book_columns_seniat_parity_and_separated_doc_numbers(self):
        bill = self._create_purchase_move(
            ref="FAC-100", control_number="00-200001", price_unit=1000.0
        )
        debit = self._create_purchase_move(
            ref="ND-100",
            control_number="00-200002",
            price_unit=100.0,
            debit_origin_id=bill.id,
        )
        credit = self._create_purchase_move(
            move_type="in_refund",
            ref="NC-100",
            control_number="00-200003",
            price_unit=200.0,
            reversed_entry_id=bill.id,
        )
        self._create_iva_retention(
            bill, number="202611000100", retention_rate=75.0
        )

        options = self._get_november_options()
        labels = [c["expression_label"] for c in options["columns"]]

        # Verify separated doc number columns and SENIAT parity columns exist
        for expected_col in (
            "provider_type",
            "invoice_number",
            "debit_note_number",
            "credit_note_number",
            "import_form_c80_c81",
            "import_file_number",
            "import_customs_declaration",
            "import_declaration_date",
            "import_total_iva",
            "import_exempt",
            "import_base_general",
            "import_amount_general",
            "import_base_reduced",
            "import_amount_reduced",
            "import_base_extend",
            "import_amount_extend",
            "purchases_no_tax_credit",
            "purchases_exonerated",
            "purchases_not_subject",
            "retention_percentage",
            "iva_advance",
        ):
            self.assertIn(expected_col, labels)
        self.assertNotIn("document_number", labels)

        lines = self.report._get_lines(options)
        by_name = {ln["name"]: ln for ln in lines}

        # FAC populates only invoice_number
        bill_line = by_name["FAC-100"]
        self.assertEqual(self._col(bill_line, options, "invoice_number"), "FAC-100")
        self.assertEqual(self._col(bill_line, options, "debit_note_number"), "")
        self.assertEqual(self._col(bill_line, options, "credit_note_number"), "")
        self.assertAlmostEqual(
            self._col(bill_line, options, "retention_percentage"), 75.0, places=2
        )
        self.assertAlmostEqual(
            self._col(bill_line, options, "iva_retained"), 120.0, places=2
        )
        # Manual columns default to empty / 0.0
        self.assertEqual(self._col(bill_line, options, "provider_type"), "")
        self.assertEqual(self._col(bill_line, options, "import_form_c80_c81"), "")
        self.assertEqual(self._col(bill_line, options, "import_total_iva"), 0.0)
        self.assertEqual(self._col(bill_line, options, "iva_advance"), 0.0)

        # ND populates only debit_note_number
        debit_line = by_name["ND-100"]
        self.assertEqual(self._col(debit_line, options, "invoice_number"), "")
        self.assertEqual(self._col(debit_line, options, "debit_note_number"), "ND-100")
        self.assertEqual(self._col(debit_line, options, "credit_note_number"), "")
        self.assertEqual(
            self._col(debit_line, options, "number_invoice_affected"), "FAC-100"
        )

        # NC populates only credit_note_number
        credit_line = by_name["NC-100"]
        self.assertEqual(self._col(credit_line, options, "invoice_number"), "")
        self.assertEqual(self._col(credit_line, options, "debit_note_number"), "")
        self.assertEqual(self._col(credit_line, options, "credit_note_number"), "NC-100")
        self.assertEqual(
            self._col(credit_line, options, "number_invoice_affected"), "FAC-100"
        )

    def test_purchase_book_totals_credit_notes_extend_31_and_rounded_summary(self):
        # Invoice 16%: base 1000.40, IVA 160.06
        bill_16 = self._create_purchase_move(
            ref="FAC-16",
            control_number="00-300001",
            price_unit=1000.40,
            tax=self.tax_purchase_16,
        )
        # Credit note 16%: base -200.00, IVA -32.00
        self._create_purchase_move(
            move_type="in_refund",
            ref="NC-16",
            control_number="00-300002",
            price_unit=200.00,
            tax=self.tax_purchase_16,
            reversed_entry_id=bill_16.id,
        )
        # Invoice 31% (extend): base 500.00, IVA 155.00
        self._create_purchase_move(
            ref="FAC-31",
            control_number="00-300003",
            price_unit=500.00,
            tax=self.tax_purchase_31,
        )

        options = self._get_november_options()
        lines = self.report._get_lines(options)

        # 1. Detail "Totales:" row sums all detail lines
        totals_line = self._find_line(lines, "purchases_book_totals")
        self.assertEqual(totals_line["name"], "Totales:")
        self.assertAlmostEqual(
            self._col(totals_line, options, "tax_base_general_aliquot"),
            800.40,
            places=2,
        )
        self.assertAlmostEqual(
            self._col(totals_line, options, "amount_general_aliquot"),
            128.06,
            places=2,
        )
        self.assertAlmostEqual(
            self._col(totals_line, options, "tax_base_extend_aliquot"),
            500.00,
            places=2,
        )
        self.assertAlmostEqual(
            self._col(totals_line, options, "amount_extend_aliquot"),
            155.00,
            places=2,
        )

        # 2. Summary subtracts credit notes (1000.40 - 200 = 800.40) and includes 31%
        resume_general = self._find_line(lines, "resume_general")
        self.assertAlmostEqual(
            self._col(resume_general, options, "tax_base_general_aliquot"),
            800.40,
            places=2,
        )
        self.assertAlmostEqual(
            self._col(resume_general, options, "amount_general_aliquot"),
            128.06,
            places=2,
        )

        resume_extend = self._find_line(lines, "resume_extend")
        self.assertAlmostEqual(
            self._col(resume_extend, options, "tax_base_general_aliquot"),
            500.00,
            places=2,
        )
        self.assertAlmostEqual(
            self._col(resume_extend, options, "amount_general_aliquot"),
            155.00,
            places=2,
        )

        # Total summary = 800.40 + 500.00 = 1300.40 base; 128.06 + 155.00 = 283.06 IVA
        resume_total = self._find_line(lines, "resume_total")
        self.assertAlmostEqual(
            self._col(resume_total, options, "tax_base_general_aliquot"),
            1300.40,
            places=2,
        )
        self.assertAlmostEqual(
            self._col(resume_total, options, "amount_general_aliquot"),
            283.06,
            places=2,
        )

        # 3. Totales sin Céntimos block rounds without decimals
        rounded_title = self._find_line(lines, "resume_rounded_title")
        self.assertEqual(rounded_title["name"], "Totales sin Céntimos")
        rounded_total = self._find_line(lines, "resume_rounded_total")
        self.assertEqual(
            self._col(rounded_total, options, "tax_base_general_aliquot"), 1300
        )
        self.assertEqual(
            self._col(rounded_total, options, "amount_general_aliquot"), 283
        )

    def test_purchase_book_prior_period_retentions_upper_block_and_subtotal(self):
        # Prior-period bill (October 2026) whose IVA retention is accounted in November
        oct_bill = self._create_purchase_move(
            ref="FAC-OCT-01",
            control_number="00-400001",
            move_date=date(2026, 10, 20),
            price_unit=1000.0,
            tax=self.tax_purchase_16,
        )
        self._create_iva_retention(
            oct_bill,
            date_voucher=date(2026, 11, 3),
            date_accounting=date(2026, 11, 3),
            number="202611000900",
            retention_rate=75.0,
        )

        # Current-period bill (November 2026) with its own retention
        nov_bill = self._create_purchase_move(
            ref="FAC-NOV-01",
            control_number="00-400002",
            move_date=date(2026, 11, 10),
            price_unit=500.0,
            tax=self.tax_purchase_16,
        )
        self._create_iva_retention(
            nov_bill,
            date_voucher=date(2026, 11, 10),
            date_accounting=date(2026, 11, 10),
            number="202611000901",
            retention_rate=75.0,
        )

        options = self._get_november_options()
        lines = self.report._get_lines(options)

        # Upper block appears first (before current-period lines)
        prior_title = self._find_line(lines, "prior_period_retentions_title")
        prior_subtotal = self._find_line(
            lines, "prior_period_retentions_subtotal"
        )
        detail_totals = self._find_line(lines, "purchases_book_totals")

        self.assertLess(lines.index(prior_title), lines.index(prior_subtotal))
        self.assertLess(lines.index(prior_subtotal), lines.index(detail_totals))

        # Prior retention subtotal = 160 * 0.75 = 120.0
        self.assertAlmostEqual(
            self._col(prior_subtotal, options, "iva_retained"), 120.0, places=2
        )

        # Current period detail totals do NOT include October bill's base/IVA
        self.assertAlmostEqual(
            self._col(detail_totals, options, "tax_base_general_aliquot"),
            500.0,
            places=2,
        )
        self.assertAlmostEqual(
            self._col(detail_totals, options, "iva_retained"), 60.0, places=2
        )

        # Summary reflects current (60), prior (120), and total retained (180)
        ret_current = self._find_line(lines, "resume_iva_retained_current")
        ret_prior = self._find_line(lines, "resume_iva_retained_prior")
        ret_total = self._find_line(lines, "resume_iva_retained_total")
        self.assertAlmostEqual(
            self._col(ret_current, options, "amount_general_aliquot"),
            60.0,
            places=2,
        )
        self.assertAlmostEqual(
            self._col(ret_prior, options, "amount_general_aliquot"),
            120.0,
            places=2,
        )
        self.assertAlmostEqual(
            self._col(ret_total, options, "amount_general_aliquot"),
            180.0,
            places=2,
        )

    def test_retention_percentage_does_not_fallback_to_tax_aliquot(self):
        zero_ret_line = self.env["account.retention.line"].new(
            {
                "aliquot": 16.0,
                "retention_rate": 0.0,
                "related_percentage_tax_base": 0.0,
                "iva_amount": 160.0,
                "retention_amount": 0.0,
            }
        )
        self.assertEqual(self.handler._get_retention_percentage(zero_ret_line), 0.0)
