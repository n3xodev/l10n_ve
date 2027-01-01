# Part of Odoo. See LICENSE file for full copyright and licensing details.


def migrate(cr, version):
    if not version:
        return
    cr.execute(
        """
        SELECT 1
          FROM information_schema.columns
         WHERE table_schema = current_schema()
           AND table_name = 'stock_picking'
           AND column_name = 'l10n_ve_edi_send_state'
        """
    )
    has_edi_state = bool(cr.fetchone())
    if has_edi_state:
        cr.execute(
            """
            UPDATE stock_picking sp
               SET l10n_ve_is_dispatch_guide = TRUE
              FROM stock_picking_type spt
             WHERE sp.picking_type_id = spt.id
               AND spt.code = 'outgoing'
               AND COALESCE(sp.l10n_ve_is_dispatch_guide, FALSE) IS FALSE
               AND (
                   NULLIF(BTRIM(COALESCE(sp.l10n_ve_control_number, '')), '') IS NOT NULL
                   OR sp.l10n_ve_edi_send_state IN ('sent', 'failed', 'queued')
               )
            """
        )
    else:
        cr.execute(
            """
            UPDATE stock_picking sp
               SET l10n_ve_is_dispatch_guide = TRUE
              FROM stock_picking_type spt
             WHERE sp.picking_type_id = spt.id
               AND spt.code = 'outgoing'
               AND COALESCE(sp.l10n_ve_is_dispatch_guide, FALSE) IS FALSE
               AND NULLIF(BTRIM(COALESCE(sp.l10n_ve_control_number, '')), '') IS NOT NULL
            """
        )
