from odoo import models, fields

class ResCompany(models.Model):
    _inherit = 'res.company'

    iva_digital_delimiter = fields.Char(string="Delimitador IVA Digital", default=',')
    iva_digital_decimal = fields.Char(string="Separador Decimal", default='.')
    iva_digital_date_fmt = fields.Char(string="Formato de Fecha", default='%Y-%m-%d')
    iva_digital_doc_type_map = fields.Text(string="Mapeo Tipo Doc (JSON)",
        help='Ej: {"CUIT":80, "DNI":96, "CDI":87}')
    iva_digital_trim_whitespaces = fields.Boolean(string="Trimear espacios", default=True)

    prorrateo_iva_mode = fields.Selection([
        ('none', 'Sin prorrateo'),
        ('global', 'Global (período)'),
        ('per_invoice', 'Por comprobantes'),
    ], default='none', string='Prorrateo de Crédito Fiscal')
    prorrateo_manual_coef = fields.Float(string='Coeficiente manual (0..1)')
    prorrateo_base = fields.Selection([
        ('ventas', 'Coef. por Ventas (gravadas/totales)'),
        ('compras', 'Coef. por Compras (afect/totales)')
    ], default='ventas', string='Base de cálculo')
