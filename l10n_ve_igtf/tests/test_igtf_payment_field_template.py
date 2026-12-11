from lxml import etree

from odoo.tests import TransactionCase, tagged
from odoo.tools.misc import file_open
from odoo.tools.template_inheritance import apply_inheritance_specs


@tagged("post_install", "-at_install")
class TestIgtfPaymentFieldTemplate(TransactionCase):
    """Verify AccountPaymentField QWeb extension targets the line loop row."""

    def test_account_payment_field_igtf_row_inserted_inside_line_loop(self):
        """IGTF row must be placed inside t-foreach='info.lines', never under info.outstanding."""
        parser = etree.XMLParser(remove_comments=True)
        with file_open(
            "account/static/src/components/account_payment_field/account_payment.xml",
            "rb",
        ) as core_file:
            core_doc = etree.fromstring(core_file.read(), parser=parser)

        with file_open(
            "l10n_ve_igtf/static/src/components/account_payment_field/account_payment.xml",
            "rb",
        ) as ext_file:
            ext_doc = etree.fromstring(ext_file.read(), parser=parser)

        base_template = etree.fromstring(
            etree.tostring(
                core_doc.xpath(".//t[@t-name='account.AccountPaymentField']")[0]
            ),
            parser=parser,
        )
        ext_template = ext_doc.xpath(
            ".//t[@t-inherit='account.AccountPaymentField']"
        )[0]

        merged = apply_inheritance_specs(base_template, ext_template)

        # Must NOT appear inside the outstanding header block where `line` is undefined.
        outstanding_block = merged.xpath(".//table/t[@t-if='info.outstanding']")[0]
        self.assertFalse(
            outstanding_block.xpath(
                ".//*[contains(@t-if, 'l10n_ve_igtf_amount_formatted')]"
            ),
            "IGTF condition must not be injected outside t-foreach='info.lines'.",
        )

        # Must appear directly inside t-foreach='info.lines' immediately after the line <tr>.
        foreach_block = merged.xpath(".//t[@t-foreach='info.lines']")[0]
        children = list(foreach_block)
        self.assertEqual(children[0].tag, "tr")
        igtf_nodes = foreach_block.xpath(
            "./t[contains(@t-if, 'l10n_ve_igtf_amount_formatted')]"
        )
        self.assertEqual(len(igtf_nodes), 1)
        self.assertIs(children[1], igtf_nodes[0])
        self.assertIn("!info.outstanding", igtf_nodes[0].get("t-if", ""))
