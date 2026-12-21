from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged("post_install", "-at_install")
class TestVendorInvoiceFiscalNumber(TransactionCase):
    def _get_number(self, ref, fiscal_number=False):
        move = self.env["account.move"].new(
            {
                "move_type": "in_invoice",
                "ref": ref,
                "l10n_ve_invoice_number": fiscal_number,
            }
        )
        return self.env["account.retention"]._l10n_ve_edi_get_vendor_invoice_fiscal_number(
            move
        )

    def test_returns_ref(self):
        self.assertEqual(self._get_number(" 00001234 "), "00001234")

    def test_returns_false_without_digits(self):
        self.assertFalse(self._get_number("ABC"))
        self.assertFalse(self._get_number(False))

    def test_ignores_fiscal_machine_number(self):
        self.assertFalse(self._get_number(False, fiscal_number="00009999"))
