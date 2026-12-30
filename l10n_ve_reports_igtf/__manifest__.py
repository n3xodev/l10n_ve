# Part of Odoo. See LICENSE file for full copyright and licensing details.
{
    "name": "Venezuelan Reports - SENIAT IGTF Declaration",
    "version": "19.0.1.0.0",
    "icon": "/poweredbyandy_saas/static/description/icon.png",
    "website": "https://github.com/n3xodev/l10n_ve",
    "summary": "Biweekly SENIAT IGTF declaration report bridge for Venezuelan localization",
    "category": "Accounting/Localizations",
    "author": "n3xodev",
    "countries": ["ve"],
    "description": """
SENIAT IGTF Declaration Report
==============================

Bridge module between SENIAT fiscal reports (``l10n_ve_reports_seniat``)
and Venezuelan IGTF (``l10n_ve_igtf``).

Provides the biweekly (quincenal) IGTF declaration report with XLSX and PDF
export, combining:
- Fiscal-machine POS sales with IGTF (``l10n_ve_pos_igtf``, read softly via
  ``hasattr`` so POS is never required on non-POS installations), grouped by
  Report Z and fiscal machine serial.
- Standard invoicing and non-fiscal-machine POS sales with IGTF
  (``l10n_ve_igtf``), one row per document with control number.
    """,
    "depends": [
        "l10n_ve_reports_seniat",
        "l10n_ve_igtf",
    ],
    "data": [
        "data/igtf_declaration_report.xml",
        "data/igtf_declaration_report_actions.xml",
        "views/seniat_menuitems.xml",
    ],
    "installable": True,
    "auto_install": True,
    "license": "OEEL-1",
}
