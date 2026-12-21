# Part of Odoo. See LICENSE file for full copyright and licensing details.

from datetime import date
from io import BytesIO
from xml.etree import ElementTree as ET
from zipfile import ZipFile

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
        bill_75 = self._create_purchase_move(
            ref="FAC-100", control_number="00-200001", price_unit=1000.0
        )
        bill_100 = self._create_purchase_move(
            ref="FAC-101", control_number="00-200004", price_unit=500.0
        )
        debit = self._create_purchase_move(
            ref="ND-100",
            control_number="00-200002",
            price_unit=100.0,
            debit_origin_id=bill_75.id,
        )
        credit = self._create_purchase_move(
            move_type="in_refund",
            ref="NC-100",
            control_number="00-200003",
            price_unit=200.0,
            reversed_entry_id=bill_75.id,
        )
        self._create_iva_retention(
            bill_75, number="202611000100", retention_rate=75.0
        )
        self._create_iva_retention(
            bill_100, number="202611000101", retention_rate=100.0
        )

        options = self._get_november_options()
        labels = [c["expression_label"] for c in options["columns"]]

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

        # FAC populates only invoice_number and leaves affected invoice empty (not '--')
        bill_line = by_name["FAC-100"]
        self.assertEqual(self._col(bill_line, options, "invoice_number"), "FAC-100")
        self.assertEqual(self._col(bill_line, options, "debit_note_number"), "")
        self.assertEqual(self._col(bill_line, options, "credit_note_number"), "")
        self.assertEqual(
            self._col(bill_line, options, "number_invoice_affected"), ""
        )
        self.assertAlmostEqual(
            self._col(bill_line, options, "retention_percentage"), 75.0, places=2
        )
        self.assertAlmostEqual(
            self._col(bill_line, options, "iva_retained"), 120.0, places=2
        )
        self.assertEqual(self._col(bill_line, options, "provider_type"), "")
        self.assertEqual(self._col(bill_line, options, "import_form_c80_c81"), "")
        self.assertEqual(self._col(bill_line, options, "import_total_iva"), 0.0)
        self.assertEqual(self._col(bill_line, options, "iva_advance"), 0.0)

        # 100% retention case
        bill_100_line = by_name["FAC-101"]
        self.assertAlmostEqual(
            self._col(bill_100_line, options, "retention_percentage"),
            100.0,
            places=2,
        )
        self.assertAlmostEqual(
            self._col(bill_100_line, options, "iva_retained"), 80.0, places=2
        )

        # ND populates only debit_note_number + affected invoice
        debit_line = by_name["ND-100"]
        self.assertEqual(self._col(debit_line, options, "invoice_number"), "")
        self.assertEqual(self._col(debit_line, options, "debit_note_number"), "ND-100")
        self.assertEqual(self._col(debit_line, options, "credit_note_number"), "")
        self.assertEqual(
            self._col(debit_line, options, "number_invoice_affected"), "FAC-100"
        )

        # NC populates only credit_note_number + affected invoice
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
        # Exempt invoice: base 300.00, IVA 0.00
        self._create_purchase_move(
            ref="FAC-EX",
            control_number="00-300004",
            price_unit=300.00,
            tax=self.tax_purchase_exempt,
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
        self.assertAlmostEqual(
            self._col(totals_line, options, "total_purchases_not_iva"),
            300.00,
            places=2,
        )

        # 2. Summary sits cleanly in dedicated left columns (NOT mixing into AE 16%)
        base_col = self.handler._UI_SUMMARY_BASE_COL
        credit_col = self.handler._UI_SUMMARY_CREDIT_COL

        resume_general = self._find_line(lines, "resume_general")
        self.assertIsNone(
            self._col(resume_general, options, "tax_base_general_aliquot")
        )
        self.assertAlmostEqual(
            self._col(resume_general, options, base_col), 800.40, places=2
        )
        self.assertAlmostEqual(
            self._col(resume_general, options, credit_col), 128.06, places=2
        )

        resume_extend = self._find_line(lines, "resume_extend")
        self.assertAlmostEqual(
            self._col(resume_extend, options, base_col), 500.00, places=2
        )
        self.assertAlmostEqual(
            self._col(resume_extend, options, credit_col), 155.00, places=2
        )

        resume_exempt = self._find_line(lines, "resume_exempt")
        self.assertAlmostEqual(
            self._col(resume_exempt, options, base_col), 300.00, places=2
        )
        self.assertIsNone(self._col(resume_exempt, options, credit_col))

        # Totales Generales = (800.40 + 500.00 + 300.00) + (128.06 + 155.00) = 1883.46
        resume_grand = self._find_line(lines, "resume_grand_total")
        self.assertAlmostEqual(
            self._col(resume_grand, options, credit_col), 1883.46, places=2
        )

        # Deductible credits breakdown
        ded_full = self._find_line(lines, "resume_deductible_full")
        ded_part = self._find_line(lines, "resume_deductible_partial")
        ded_tot = self._find_line(lines, "resume_deductible_credits")
        self.assertAlmostEqual(
            self._col(ded_full, options, credit_col), 283.06, places=2
        )
        self.assertAlmostEqual(
            self._col(ded_part, options, credit_col), 0.0, places=2
        )
        self.assertAlmostEqual(
            self._col(ded_tot, options, credit_col), 283.06, places=2
        )

        # 3. Totales sin Céntimos block rounds without decimals
        rounded_title = self._find_line(lines, "resume_rounded_title")
        self.assertIn("Totales sin Céntimos", rounded_title["name"])
        rounded_grand = self._find_line(lines, "resume_rounded_grand_total")
        rounded_ded = self._find_line(lines, "resume_rounded_deductible_credits")
        self.assertEqual(self._col(rounded_grand, options, credit_col), 1883)
        self.assertEqual(self._col(rounded_ded, options, credit_col), 283)

    def test_purchase_book_prior_period_retentions_and_custom_xlsx_export(self):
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

        # Current-period bill (November 2026) with 100% retention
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
            retention_rate=100.0,
        )

        options = self._get_november_options()
        lines = self.report._get_lines(options)

        prior_title = self._find_line(lines, "prior_period_retentions_title")
        prior_subtotal = self._find_line(
            lines, "prior_period_retentions_subtotal"
        )
        detail_totals = self._find_line(lines, "purchases_book_totals")
        total_ret_line = self._find_line(lines, "purchases_book_total_retention")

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
            self._col(detail_totals, options, "iva_retained"), 80.0, places=2
        )

        # Total retention of period = 80 + 120 = 200.0
        self.assertAlmostEqual(
            self._col(total_ret_line, options, "iva_retained"), 200.0, places=2
        )
        credit_col = self.handler._UI_SUMMARY_CREDIT_COL
        ret_total = self._find_line(lines, "resume_iva_retained_total")
        self.assertAlmostEqual(
            self._col(ret_total, options, credit_col), 200.0, places=2
        )

        # Verify custom SENIAT XLSX export layout and dynamic formulas
        xlsx_data = self.report.dispatch_report_action(options, "export_to_xlsx")
        self.assertEqual(xlsx_data["file_type"], "xlsx")
        with ZipFile(BytesIO(xlsx_data["file_content"])) as zf:
            ns = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
            shared_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            shared_strings = [
                "".join(si.itertext()) for si in shared_root.findall("s:si", ns)
            ]
            sheet_root = ET.fromstring(zf.read("xl/worksheets/sheet1.xml"))
            cells = {}
            formulas = {}
            for cell in sheet_root.findall(".//s:sheetData/s:row/s:c", ns):
                ref = cell.attrib["r"]
                f_node = cell.find("s:f", ns)
                if f_node is not None and f_node.text:
                    formulas[ref] = f_node.text
                v_node = cell.find("s:v", ns)
                if v_node is not None and v_node.text is not None:
                    if cell.attrib.get("t") == "s":
                        cells[ref] = shared_strings[int(v_node.text)]
                    else:
                        cells[ref] = v_node.text

            # Super-headers IMPORTACIONES and INTERNAS present
            self.assertEqual(cells.get("R5"), "IMPORTACIONES")
            self.assertEqual(cells.get("Z5"), "INTERNAS")

            # Prior-period title present
            self.assertIn(
                "RETENCIONES DE OTROS PERIODOS APLICADAS EN EL PERIODO ACTUAL",
                cells.values(),
            )
            # Dynamic =SUM(...) formulas in Totales and =ROUND(...,0) in Totales sin Céntimos
            self.assertTrue(
                any(f.startswith("SUM(AE") for f in formulas.values()),
                "Expected dynamic SUM formula on Base 16% (AE) in Totales row",
            )
            self.assertTrue(
                any(f.startswith("SUM(AL") for f in formulas.values()),
                "Expected dynamic SUM formula on IVA Ret Vendedor (AL)",
            )
            self.assertTrue(
                any(f.startswith("ROUND(F") for f in formulas.values()),
                "Expected dynamic ROUND formula in Totales sin Céntimos (col F)",
            )
            self.assertTrue(
                any(f.startswith("ROUND(G") for f in formulas.values()),
                "Expected dynamic ROUND formula in Totales sin Céntimos (col G)",
            )
            # All key summary titles present on the left (columns A..G)
            all_texts = set(cells.values())
            for expected_text in (
                "Base Imp.",
                "Cred. Fiscal",
                "Totales Generales",
                "Créditos Fiscales Totalmente Deducible",
                "Créditos Fiscales Parcialmente Deducible",
                "Total Créditos Fiscales Deducibles",
                "Total IVA Retenido al Vendedor",
                "Total IVA Retenido (Importación)",
                "* * * Totales sin Céntimos * * *",
            ):
                self.assertIn(expected_text, all_texts)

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
        self.assertEqual(
            self.handler._get_retention_percentage(zero_ret_line), 0.0
        )

    def test_purchase_book_xlsx_respects_display_currency_and_empty_period(self):
        # 1. Empty period must not emit invalid SUM ranges in Totales
        empty_opts = self.report.get_options(
            {
                "date": {
                    "mode": "range",
                    "filter": "custom",
                    "date_from": "2026-01-01",
                    "date_to": "2026-01-15",
                }
            }
        )
        empty_xlsx = self.report.dispatch_report_action(
            empty_opts, "export_to_xlsx"
        )
        with ZipFile(BytesIO(empty_xlsx["file_content"])) as zf:
            ns = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
            sheet_root = ET.fromstring(zf.read("xl/worksheets/sheet1.xml"))
            formulas = [
                f.text
                for f in sheet_root.findall(".//s:sheetData/s:row/s:c/s:f", ns)
                if f.text
            ]
            self.assertFalse(
                any(f.startswith("SUM(AE") for f in formulas),
                "Empty period must write 0.0 instead of inverted SUM range",
            )

        # 2. Display currency conversion applies to UI rounded block & XLSX
        alt_currency = (
            self.env.ref("base.EUR")
            if self.company.currency_id == self.env.ref("base.USD")
            else self.env.ref("base.USD")
        )
        alt_currency.active = True
        rate_date = date(2026, 11, 15)
        self.env["res.currency.rate"].create(
            {
                "name": rate_date,
                "currency_id": alt_currency.id,
                "company_id": self.company.id,
                "rate": 0.02,  # 1 company currency = 0.02 alt (1000 -> 20)
            }
        )
        self._create_purchase_move(
            ref="FAC-FX-BOOK",
            control_number="00-500001",
            move_date=rate_date,
            price_unit=1000.0,
            tax=self.tax_purchase_16,
        )
        fx_opts = self.report.get_options(
            {
                "date": {
                    "mode": "range",
                    "filter": "custom",
                    "date_from": "2026-11-01",
                    "date_to": "2026-11-30",
                },
                "display_currency_id": alt_currency.id,
                "currency_rate_date_type": "manual",
                "currency_rate_date": "2026-11-15",
            }
        )
        fx_lines = self.report._get_lines(fx_opts)
        rounded_general = self._find_line(fx_lines, "resume_rounded_general")
        # 1000 * 0.02 = 20 in alt_currency (not unconverted 1000!)
        self.assertEqual(
            self._col(
                rounded_general, fx_opts, self.handler._UI_SUMMARY_BASE_COL
            ),
            20,
        )

        fx_xlsx = self.report.dispatch_report_action(fx_opts, "export_to_xlsx")
        with ZipFile(BytesIO(fx_xlsx["file_content"])) as zf:
            ns = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
            shared_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            shared_strings = [
                "".join(si.itertext()) for si in shared_root.findall("s:si", ns)
            ]
            sheet_root = ET.fromstring(zf.read("xl/worksheets/sheet1.xml"))
            cells = {}
            for cell in sheet_root.findall(".//s:sheetData/s:row/s:c", ns):
                v_node = cell.find("s:v", ns)
                if v_node is not None and v_node.text is not None:
                    cells[cell.attrib["r"]] = (
                        shared_strings[int(v_node.text)]
                        if cell.attrib.get("t") == "s"
                        else v_node.text
                    )
            expected_label = (
                alt_currency.currency_unit_label or alt_currency.name
            )
            self.assertEqual(cells.get("A4"), f"Expresado en {expected_label}")
            # Row 7 (index 6) is FAC-FX-BOOK: Base 16% (AE7) = 20.0
            self.assertAlmostEqual(float(cells["AE7"]), 20.0, places=2)
