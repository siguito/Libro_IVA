from odoo import api, fields, models, _
import json
from collections import defaultdict

class L10nArIvaBook(models.Model):
    _name = 'l10n.ar.iva.book'
    _description = 'Libro IVA (Ventas/Compras)'
    _order = 'date_from desc, id desc'

    name = fields.Char(required=True, default=lambda self: _('Libro IVA'))
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company)
    kind = fields.Selection([('sales','Ventas'), ('purchases','Compras')], default='sales', required=True)
    date_from = fields.Date(required=True)
    date_to = fields.Date(required=True)

    journal_ids = fields.Many2many('account.journal', string='Diarios')
    include_receipts = fields.Boolean(string='Incluir recibos (banco/caja)', default=True)

    line_ids = fields.One2many('l10n.ar.iva.book.line', 'book_id', string='Líneas')

    move_count = fields.Integer(compute='_compute_counters')
    state = fields.Selection([('draft','Borrador'),('done','Listo')], default='draft')

    sum_total = fields.Monetary(currency_field='currency_id', compute='_compute_totals')
    sum_exempt = fields.Monetary(currency_field='currency_id', compute='_compute_totals')
    sum_untaxed = fields.Monetary(currency_field='currency_id', compute='_compute_totals')
    sum_tax = fields.Monetary(currency_field='currency_id', compute='_compute_totals')
    currency_id = fields.Many2one('res.currency', default=lambda self: self.env.company.currency_id)

    def _extract_doc_info(self, mv):
        doc = getattr(mv, 'l10n_ar_afip_document_type_id', False)             or getattr(mv, 'l10n_ar_edi_document_type_id', False)             or getattr(mv, 'l10n_latam_document_type_id', False)
        doc_code = ''
        if doc:
            doc_code = getattr(doc, 'code', '') or getattr(doc, 'l10n_ar_afip_code', '') or ''
        doc_number = getattr(mv, 'l10n_latam_document_number', False)             or getattr(mv, 'l10n_ar_document_number', False)             or mv.name or mv.ref or ''
        pos = getattr(mv, 'l10n_ar_pos_number', False)             or getattr(mv, 'l10n_ar_point_of_sale_number', False)             or None
        if not pos and isinstance(doc_number, str) and '-' in doc_number:
            pos = doc_number.split('-')[0]
        return str(doc_code or ''), str(pos or '0'), str(doc_number or '0')

    @api.depends('line_ids.amount_total','line_ids.amount_exempt','line_ids.amount_untaxed','line_ids.amount_tax')
    def _compute_totals(self):
        for rec in self:
            rec.sum_total = sum(rec.line_ids.mapped('amount_total'))
            rec.sum_exempt = sum(rec.line_ids.mapped('amount_exempt'))
            rec.sum_untaxed = sum(rec.line_ids.mapped('amount_untaxed'))
            rec.sum_tax = sum(rec.line_ids.mapped('amount_tax'))

    def _allowed_move_types(self):
        types_sales = ['out_invoice', 'out_refund']
        types_purch = ['in_invoice', 'in_refund']
        if self.include_receipts:
            types_sales += ['out_receipt']
            types_purch += ['in_receipt']
        return types_sales if self.kind == 'sales' else types_purch

    def _domain_moves(self):
        self.ensure_one()
        domain = [
            ('company_id', '=', self.company_id.id),
            ('state', '=', 'posted'),
            ('move_type', 'in', self._allowed_move_types()),
            ('date', '>=', self.date_from),
            ('date', '<=', self.date_to),
        ]
        if self.journal_ids:
            domain.append(('journal_id', 'in', self.journal_ids.ids))
        return domain

    def action_compute(self):
        for rec in self:
            rec.line_ids.unlink()
            moves = self.env['account.move'].search(rec._domain_moves(), order='invoice_date, date, name')

            def in_period(mv):
                d = mv.invoice_date or mv.date
                return (not rec.date_from or d >= rec.date_from) and (not rec.date_to or d <= rec.date_to)

            moves = moves.filtered(in_period)

            lines = []
            for mv in moves:
                doc_code, pos, doc_number = self._extract_doc_info(mv)

                aliquots = defaultdict(lambda: {'base': 0.0, 'tax': 0.0, 'rate': 0.0})
                exempt = 0.0
                untaxed = 0.0

                for ml in mv.invoice_line_ids:
                    base = ml.price_subtotal
                    taxes = ml.tax_ids
                    groups = taxes.mapped('tax_group_id')
                    gnames = [(g.name or '').upper() for g in groups]

                    # Exento / No Gravado / IVA no corresponde / tasa 0%
                    if any(('EXENTO' in n) or ('NO GRAV' in n) or ('NO CORRESP' in n) for n in gnames)                         or any((t.amount_type == 'percent' and abs(t.amount) < 1e-7) for t in taxes):
                        exempt += base
                        continue

                    # IVA gravado: grupo IVA/VAT con tasa > 0
                    tax_iva = taxes.filtered(
                        lambda t: t.tax_group_id
                        and (t.tax_group_id.l10n_ar_vat_afip_code
                             or 'IVA' in (t.tax_group_id.name or '').upper()
                             or 'VAT' in (t.tax_group_id.name or '').upper())
                        and t.amount_type == 'percent' and abs(t.amount) > 1e-7
                    )
                    if not tax_iva:
                        untaxed += base
                        continue

                    for t in tax_iva:
                        rate = t.amount
                        tax_amt = base * rate / 100.0
                        k = f"{rate:.2f}"
                        aliquots[k]['base'] += base
                        aliquots[k]['tax'] += tax_amt
                        aliquots[k]['rate'] = rate

                amount_tax = sum(a['tax'] for a in aliquots.values())
                amount_untaxed = sum(a['base'] for a in aliquots.values())
                amount_total = amount_untaxed + amount_tax + exempt + untaxed

                lines.append((0,0,{
                    'book_id': rec.id,
                    'date': mv.invoice_date or mv.date,
                    'move_id': mv.id,
                    'partner_id': mv.partner_id.id,
                    'partner_vat': (mv.partner_id.vat or '').replace('-', ''),
                    'partner_responsibility': (getattr(mv.partner_id, 'l10n_ar_afip_responsibility_type_id', False) and mv.partner_id.l10n_ar_afip_responsibility_type_id.name) or '',
                    'doc_type_code': doc_code,
                    'pos_number': pos,
                    'doc_number': doc_number,
                    'amount_total': amount_total,
                    'amount_exempt': exempt,
                    'amount_untaxed': amount_untaxed,
                    'amount_tax': amount_tax,
                    'amount_other_taxes': 0.0,
                    'aliquots_json': json.dumps(aliquots),
                }))

            # Calcular Otros Impuestos (no IVA) por comprobante
            other_by_move = {}
            for mv in moves:
                other = 0.0
                for tl in mv.line_ids.filtered('tax_line_id'):
                    grp = getattr(tl.tax_line_id, 'tax_group_id', False)
                    is_vat = False
                    if grp:
                        code = getattr(grp, 'l10n_ar_vat_afip_code', False)
                        name = (grp.name or '').upper()
                        if code or 'IVA' in name or 'VAT' in name:
                            is_vat = True
                    if not is_vat:
                        other += abs(tl.balance)
                other_by_move[mv.id] = other

            # Inyectar el monto en cada línea y sumar al total
            new_lines = []
            line_model_fields = set(self.env['l10n.ar.iva.book.line']._fields.keys())
            for cmd, _id, vals in lines:
                mv_id = vals.get('move_id')
                vals['amount_other_taxes'] = other_by_move.get(mv_id, 0.0)
                vals['amount_total'] = (vals.get('amount_total') or 0.0) + (vals['amount_other_taxes'] or 0.0)
                # guardado defensivo
                vals = {k:v for k,v in vals.items() if k in line_model_fields}
                new_lines.append((cmd, _id, vals))
            lines = new_lines

            rec.write({'line_ids': lines, 'state': 'done'})
        return True

    def action_reset(self):
        self.write({'state': 'draft'})
        self.mapped('line_ids').unlink()

    def _compute_counters(self):
        for rec in self:
            rec.move_count = len(rec.line_ids)

    def action_export_xlsx(self):
        try:
            rep = self.env.ref('l10n_ar_iva_digital_arca.action_report_iva_book_xlsx')
            return rep.report_action(self)
        except Exception:
            pass
        rep = self.env['ir.actions.report'].search([('report_type','=','xlsx'),('model','=','l10n.ar.iva.book')], limit=1)
        if rep:
            return rep.report_action(self)
        rep = self.env['ir.actions.report'].create({
            'name': 'Libro IVA XLSX',
            'report_name': 'l10n_ar_iva_digital_arca.iva_book_xlsx',
            'report_type': 'xlsx',
            'model': 'l10n.ar.iva.book',
            'report_file': 'LibroIVA',
        })
        return rep.report_action(self)


class L10nArIvaBookLine(models.Model):
    _name = 'l10n.ar.iva.book.line'
    _description = 'Línea Libro IVA'
    _order = 'date, id'

    book_id = fields.Many2one('l10n.ar.iva.book', required=True, ondelete='cascade')
    date = fields.Date(required=True)
    move_id = fields.Many2one('account.move', string='Factura')
    partner_id = fields.Many2one('res.partner', string='Partner')
    partner_vat = fields.Char(string='CUIT/CUIL/DNI')
    partner_responsibility = fields.Char(string='Resp. AFIP')

    doc_type_code = fields.Char(string='Tipo CBTE (AFIP)')
    pos_number = fields.Char(string='Pto Vta')
    doc_number = fields.Char(string='Número')

    amount_total = fields.Monetary(currency_field='currency_id')
    amount_exempt = fields.Monetary(currency_field='currency_id')
    amount_untaxed = fields.Monetary(currency_field='currency_id')
    amount_tax = fields.Monetary(currency_field='currency_id')
    amount_other_taxes = fields.Monetary(currency_field='currency_id', string='Otros Impuestos')
    currency_id = fields.Many2one(related='book_id.currency_id', store=False)

    aliquots_json = fields.Text(string='Alícuotas (JSON)')

from odoo import models as _models, fields as _fields
class AccountMove(_models.Model):
    _inherit = 'account.move'
    x_coef_prorrateo = _fields.Float(string='Coef. prorrateo (0..1)')
