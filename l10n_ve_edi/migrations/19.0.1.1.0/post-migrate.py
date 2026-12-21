import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    """Move vendor bill numbers from l10n_ve_invoice_number to ref.

    ``ref`` is the single source of truth for the vendor invoice number.
    """
    cr.execute(
        """
        UPDATE account_move
           SET ref = l10n_ve_invoice_number
         WHERE move_type IN ('in_invoice', 'in_refund')
           AND (ref IS NULL OR TRIM(ref) = '')
           AND COALESCE(TRIM(l10n_ve_invoice_number), '') <> ''
     RETURNING id
        """
    )
    move_ids = [row[0] for row in cr.fetchall()]
    _logger.info("Copied l10n_ve_invoice_number to ref on %s vendor moves", len(move_ids))

    if move_ids:
        # account.move.line.ref is a stored related field on move_id.ref.
        cr.execute(
            """
            UPDATE account_move_line aml
               SET ref = am.ref
              FROM account_move am
             WHERE aml.move_id = am.id
               AND am.id IN %s
               AND aml.ref IS DISTINCT FROM am.ref
            """,
            (tuple(move_ids),),
        )
        _logger.info("Synced ref on %s journal items", cr.rowcount)

    cr.execute(
        """
        UPDATE account_move
           SET l10n_ve_invoice_number = NULL
         WHERE move_type IN ('in_invoice', 'in_refund')
           AND l10n_ve_invoice_number IS NOT NULL
           AND l10n_ve_invoice_number = ref
        """
    )
    _logger.info("Cleared l10n_ve_invoice_number on %s vendor moves", cr.rowcount)

    cr.execute(
        """
        SELECT id
          FROM account_move
         WHERE move_type IN ('in_invoice', 'in_refund')
           AND COALESCE(TRIM(l10n_ve_invoice_number), '') <> ''
        """
    )
    conflicting_ids = [row[0] for row in cr.fetchall()]
    if conflicting_ids:
        _logger.warning(
            "%s vendor moves keep a l10n_ve_invoice_number that differs from ref "
            "and is no longer shown; review them manually: %s",
            len(conflicting_ids),
            conflicting_ids,
        )
