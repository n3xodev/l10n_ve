# Part of Odoo. See LICENSE file for full copyright and licensing details.

from unittest.mock import patch

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.l10n_ve_seniat.tests.common import L10nVeSeniatCommon


@tagged("post_install", "-at_install")
class TestL10nVeFiscalSerialPos(L10nVeSeniatCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.sudo().write(
            {
                "group_ids": [
                    Command.link(cls.env.ref("l10n_ve_seniat.group_seniat").id),
                    Command.link(cls.env.ref("point_of_sale.group_pos_manager").id),
                ]
            }
        )
        cls.machine = cls.env["l10n.ve.fiscal.machine"].create(
            {
                "name": "POS Fiscal Machine Test",
                "company_id": cls.env.company.id,
                "registered_serial": "POSFM00001",
                "fiscal_rif": "J123456789",
                "use_emulator": True,
            }
        )
        cls.fiscal_journal = cls.env["account.journal"].create(
            {
                "name": "POS Fiscal Machine Sales",
                "code": "PFMS",
                "type": "sale",
                "company_id": cls.env.company.id,
            }
        )
        cls._l10n_ve_configure_journal_fiscal_machine(
            cls.fiscal_journal,
            l10n_ve_fiscal_machine_id=cls.machine.id,
            l10n_ve_invoice_section_id=False,
            l10n_ve_credit_note_section_id=False,
        )
        cls.non_fiscal_journal = cls.env["account.journal"].create(
            {
                "name": "POS Non-Fiscal Sales",
                "code": "PNFS",
                "type": "sale",
                "company_id": cls.env.company.id,
                "l10n_ve_emission_medium": False,
            }
        )
        cls.free_journal = cls.company_data["default_journal_sale"]
        cls.pos_general_journal = cls.env["account.journal"].create(
            {
                "name": "POS Orders Journal",
                "code": "PORD",
                "type": "general",
                "company_id": cls.env.company.id,
            }
        )
        cls.pos_cash_journal = cls.env["account.journal"].create(
            {
                "name": "POS Cash Journal",
                "code": "PCSH",
                "type": "cash",
                "company_id": cls.env.company.id,
            }
        )
        cls.payment_method = cls.env["pos.payment.method"].create(
            {
                "name": "POS Cash Test",
                "journal_id": cls.pos_cash_journal.id,
                "company_id": cls.env.company.id,
            }
        )
        cls.pos_config = cls.env["pos.config"].create(
            {
                "name": "POS Fiscal Machine Terminal",
                "company_id": cls.env.company.id,
                "journal_id": cls.pos_general_journal.id,
                "invoice_journal_id": cls.fiscal_journal.id,
                "payment_method_ids": [Command.set([cls.payment_method.id])],
            }
        )
        cls.pos_session = cls.env["pos.session"].create(
            {
                "config_id": cls.pos_config.id,
                "user_id": cls.env.user.id,
            }
        )

    def _create_pos_order_with_invoice(self, journal, state="paid"):
        move = self._l10n_ve_create_invoice(
            move_type="out_invoice",
            partner=self.partner_a,
            journal=journal,
            amounts=[100.0],
            post=True,
        )
        order = self.env["pos.order"].create(
            {
                "session_id": self.pos_session.id,
                "partner_id": self.partner_a.id,
                "amount_tax": move.amount_tax,
                "amount_total": move.amount_total,
                "amount_paid": move.amount_total,
                "amount_return": 0.0,
                "to_invoice": True,
                "state": state,
                "account_move": move.id,
            }
        )
        return order

    def test_pos_order_fiscal_action_payload_allows_fiscal_machine_journal(self):
        order = self._create_pos_order_with_invoice(self.fiscal_journal)
        payload = order.l10n_ve_fiscal_serial_pos_fiscal_action_payload()
        self.assertEqual(payload["l10n_ve_print_action"], "print_out_invoice")
        self.assertEqual(payload["fiscal_machine"]["machine_id"], self.machine.id)

    def test_pos_order_fiscal_action_payload_rejects_empty_emission_medium_journal(self):
        order = self._create_pos_order_with_invoice(self.non_fiscal_journal)
        with self.assertRaises(UserError):
            order.l10n_ve_fiscal_serial_pos_fiscal_action_payload()
        with self.assertRaises(UserError):
            order.l10n_ve_fiscal_serial_check_print_move()

    def test_pos_order_fiscal_action_payload_rejects_free_form_journal(self):
        self._l10n_ve_set_company_emission_medium_codes("free_form")
        order = self._create_pos_order_with_invoice(self.free_journal)
        with self.assertRaises(UserError):
            order.l10n_ve_fiscal_serial_pos_fiscal_action_payload()

    def test_pos_config_emission_preview_non_fiscal_journal(self):
        preview_fiscal = self.pos_config.l10n_ve_get_invoice_emission_preview(
            journal_id=self.fiscal_journal.id
        )
        self.assertEqual(preview_fiscal["next_fiscal_serial"], "POSFM00001")

        preview_non_fiscal = self.pos_config.l10n_ve_get_invoice_emission_preview(
            journal_id=self.non_fiscal_journal.id
        )
        self.assertEqual(preview_non_fiscal["next_fiscal_serial"], "")
        self.assertEqual(preview_non_fiscal["next_fiscal_invoice_number"], "")
        self.assertEqual(preview_non_fiscal["next_fiscal_report_z"], "")

    def test_pos_session_z_report_button_visibility(self):
        session = self.pos_session
        session.state = "opened"
        session._compute_l10n_ve_show_fiscal_report_z_button()
        self.assertFalse(session.l10n_ve_show_fiscal_report_z_button)

        session.state = "closing_control"
        session._compute_l10n_ve_show_fiscal_report_z_button()
        self.assertTrue(session.l10n_ve_show_fiscal_report_z_button)

        non_fiscal_cash_journal = self.env["account.journal"].create(
            {
                "name": "POS Cash Non-Fiscal Journal",
                "code": "PCNF",
                "type": "cash",
                "company_id": self.env.company.id,
            }
        )
        non_fiscal_payment_method = self.env["pos.payment.method"].create(
            {
                "name": "POS Cash Non-Fiscal Test",
                "journal_id": non_fiscal_cash_journal.id,
                "company_id": self.env.company.id,
            }
        )
        non_fiscal_config = self.env["pos.config"].create(
            {
                "name": "POS Non-Fiscal Terminal",
                "company_id": self.env.company.id,
                "journal_id": self.pos_general_journal.id,
                "invoice_journal_id": self.non_fiscal_journal.id,
                "payment_method_ids": [Command.set([non_fiscal_payment_method.id])],
            }
        )
        non_fiscal_session = self.env["pos.session"].create(
            {
                "config_id": non_fiscal_config.id,
                "user_id": self.env.user.id,
            }
        )
        non_fiscal_session.state = "closing_control"
        non_fiscal_session._compute_l10n_ve_show_fiscal_report_z_button()
        self.assertFalse(non_fiscal_session.l10n_ve_show_fiscal_report_z_button)

        # When config exposes an alternate l10n_ve_fiscal_invoice_journal_id
        # pointing to a fiscal_machine journal, Z-report button must show even
        # if config.invoice_journal_id is non-fiscal.
        config_model = type(non_fiscal_config)
        if "l10n_ve_fiscal_invoice_journal_id" in non_fiscal_config._fields:
            non_fiscal_config.l10n_ve_fiscal_invoice_journal_id = self.fiscal_journal
            non_fiscal_session._compute_l10n_ve_show_fiscal_report_z_button()
            self.assertTrue(non_fiscal_session.l10n_ve_show_fiscal_report_z_button)
        else:
            with patch.object(
                config_model,
                "l10n_ve_fiscal_invoice_journal_id",
                new=property(lambda rec: self.fiscal_journal),
                create=True,
            ):
                non_fiscal_session._compute_l10n_ve_show_fiscal_report_z_button()
                self.assertTrue(non_fiscal_session.l10n_ve_show_fiscal_report_z_button)

    def test_operativo_journal_scope_blocked_even_on_fiscal_machine(self):
        order = self._create_pos_order_with_invoice(self.fiscal_journal)
        journal_model = type(self.fiscal_journal)
        with patch.object(
            journal_model,
            "journal_scope",
            new=property(lambda rec: "operativo"),
            create=True,
        ):
            with self.assertRaises(UserError):
                order.l10n_ve_fiscal_serial_pos_fiscal_action_payload()
            with self.assertRaises(UserError):
                order.l10n_ve_fiscal_serial_check_print_move()
            preview = self.pos_config.l10n_ve_get_invoice_emission_preview(
                journal_id=self.fiscal_journal.id
            )
            self.assertEqual(preview["next_fiscal_serial"], "")
            self.pos_session.state = "closing_control"
            self.pos_session._compute_l10n_ve_show_fiscal_report_z_button()
            self.assertFalse(self.pos_session.l10n_ve_show_fiscal_report_z_button)
