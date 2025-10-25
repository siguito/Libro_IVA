from odoo import fields, models
import base64

def _nz(v): return 0 if v is None else v

class L10nArIvaExportWizard(models.TransientModel):
    _name = 'l10n.ar.iva.export.wizard'
    _description = 'Exportar IVA Digital (ARCA/DGR)'

    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company)
    kind = fields.Selection([('sales','Ventas'),('purchases','Compras')], default='sales', required=True)
    date_from = fields.Date(required=True)
    date_to = fields.Date(required=True)

    delimiter = fields.Char(default=lambda self: self.env.company.iva_digital_delimiter or ',')
    decimal_sep = fields.Char(default=lambda self: self.env.company.iva_digital_decimal or '.')
    date_fmt = fields.Char(default=lambda self: self.env.company.iva_digital_date_fmt or '%Y-%m-%d')
    doc_type_map = fields.Text(string='Mapeo Tipo Doc (JSON)', default=lambda self: self.env.company.iva_digital_doc_type_map or '{"CUIT":80,"DNI":96}')
    trim_whitespaces = fields.Boolean(default=lambda self: self.env.company.iva_digital_trim_whitespaces)

    apply_prorrateo = fields.Boolean(string='Aplicar prorrateo')
    prorrateo_mode = fields.Selection([('global','Global'),('per_invoice','Por comprobantes')], default='global')
    prorrateo_coef = fields.Float(string='Coeficiente (0..1)')
    prorrateo_base = fields.Selection([('ventas','Ventas'),('compras','Compras')], default='ventas')

    file_data = fields.Binary(readonly=True)
    file_name = fields.Char(readonly=True)
    file_data_zip = fields.Binary(readonly=True)
    file_name_zip = fields.Char(readonly=True)

    def _build_books(self):
        Book = self.env['l10n.ar.iva.book']
        book_sales = Book.create({ 'name': f"IVA VENTAS {self.date_from} a {self.date_to}", 'company_id': self.company_id.id, 'kind': 'sales', 'date_from': self.date_from, 'date_to': self.date_to })
        book_sales.action_compute()
        book_purch = Book.create({ 'name': f"IVA COMPRAS {self.date_from} a {self.date_to}", 'company_id': self.company_id.id, 'kind': 'purchases', 'date_from': self.date_from, 'date_to': self.date_to })
        book_purch.action_compute()
        return book_sales, book_purch

    def action_export_xlsx(self):
        Book = self.env['l10n.ar.iva.book']
        book = Book.create({ 'name': f"IVA {self.kind.upper()} {self.date_from} a {self.date_to}", 'company_id': self.company_id.id, 'kind': self.kind, 'date_from': self.date_from, 'date_to': self.date_to })
        book.action_compute()
        return book.action_export_xlsx()

    def action_export_txt_zip(self):
        self.write({'file_name_zip': 'no_implementado.txt', 'file_data_zip': base64.b64encode(b'Pendiente de implementar')})
        return { 'type': 'ir.actions.act_window', 'res_model': self._name, 'view_mode': 'form', 'res_id': self.id, 'target': 'new' }
