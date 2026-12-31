from odoo import _, api, fields, models


class AccountMove(models.Model):
    _inherit = "account.move"

    l10n_ve_invoice_dispatch_guides = fields.Char(
        string="Guías de despacho",
        compute="_compute_l10n_ve_invoice_dispatch_guides",
        store=True,
        copy=False,
        readonly=True,
    )

    def l10n_ve_portal_control_number_display(self):
        self.ensure_one()
        return (self.sudo().l10n_ve_control_number or "").strip()

    def _l10n_ve_get_dispatch_guide_pickings(self):
        self.ensure_one()
        if (
            self.move_type not in ("out_invoice", "out_refund")
            or not self.company_id.l10n_ve_dispatch_guide_enabled
            or self.company_id.account_fiscal_country_id.code != "VE"
        ):
            return self.env["stock.picking"]
        sale_lines = self.invoice_line_ids.sale_line_ids
        pickings = sale_lines.move_ids.picking_id
        if not pickings and not sale_lines and self.invoice_origin:
            sale = self.env["sale.order"].search(
                [
                    ("name", "=", self.invoice_origin),
                    ("company_id", "=", self.company_id.id),
                ],
                limit=1,
            )
            if sale:
                pickings = sale.picking_ids
        return pickings.filtered(
            lambda picking: picking.state == "done"
            and picking.company_id == self.company_id
            and picking.picking_type_id.code == "outgoing"
            and bool((picking.l10n_ve_control_number or "").strip())
        )

    def _l10n_ve_dispatch_guides_text_from_pickings(self):
        self.ensure_one()
        numbers = []
        seen = set()
        for picking in self._l10n_ve_get_dispatch_guide_pickings().sorted(
            lambda picking: (
                picking.l10n_ve_control_number or "",
                picking.name or "",
                picking.id if isinstance(picking.id, int) else 0,
            )
        ):
            n = (picking.l10n_ve_control_number or "").strip()
            if n and n not in seen:
                seen.add(n)
                numbers.append(n)
        if not numbers:
            return False
        return _("Guía de Despacho: %s") % ",".join(numbers)

    @api.depends(
        "move_type",
        "company_id",
        "company_id.account_fiscal_country_id",
        "company_id.l10n_ve_dispatch_guide_enabled",
        "invoice_line_ids.sale_line_ids.move_ids.picking_id",
        "invoice_line_ids.sale_line_ids.move_ids.picking_id.picking_type_id",
        "invoice_line_ids.sale_line_ids.move_ids.picking_id.state",
        "invoice_line_ids.sale_line_ids.move_ids.picking_id.l10n_ve_control_number",
        "invoice_origin",
        "state",
    )
    def _compute_l10n_ve_invoice_dispatch_guides(self):
        for move in self:
            if move.state == "posted":
                continue
            move.l10n_ve_invoice_dispatch_guides = (
                move._l10n_ve_dispatch_guides_text_from_pickings()
            )

    def _post(self, soft=True):
        for move in self:
            if (
                move.state != "posted"
                and move.move_type in ("out_invoice", "out_refund")
                and move.company_id.l10n_ve_dispatch_guide_enabled
                and move.company_id.account_fiscal_country_id.code == "VE"
            ):
                move.l10n_ve_invoice_dispatch_guides = (
                    move._l10n_ve_dispatch_guides_text_from_pickings()
                )
        return super()._post(soft=soft)
