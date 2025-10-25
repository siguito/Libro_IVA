{
  "name": "Libros IVA + IVA Digital (ARCA)",
  "summary": "Libros IVA Ventas/Compras + Export IVA Digital (ARCA/DGR) con prorrateo, filtro por Diarios y XLSX mejorado",
  "version": "18.0.1.3.2",
  "author": "Siguito + ChatGPT",
  "license": "LGPL-3",
  "depends": ["base","account","l10n_ar","report_xlsx"],
  "data": [
    "security/ir.model.access.csv",
    "data/ir_parameter.xml",
    "views/menu.xml",
    "views/res_company_views.xml",
    "views/iva_book_views.xml",
    "views/iva_export_wizard_views.xml",
    "report/report_actions.xml"
  ],
  "installable": True,
  "application": True
}
