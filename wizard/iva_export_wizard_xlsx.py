
from odoo import models
import base64, io, json

class L10nArIvaExportWizardXlsx(models.TransientModel):
    _inherit = 'l10n.ar.iva.export.wizard'

    # Helpers
    def _rates_from_line(self, line):
        res = {}
        data = getattr(line, 'aliquots_json', None)
        if isinstance(data, str):
            try:
                data = json.loads(data)
            except Exception:
                data = {}
        for _, v in (data or {}).items():
            try:
                rate = float(v.get('rate') or 0.0)
            except Exception:
                rate = 0.0
            try:
                base = float(v.get('base') or 0.0)
            except Exception:
                base = 0.0
            try:
                tax  = float(v.get('tax') or 0.0)
            except Exception:
                tax = 0.0
            lbl = f"{rate:.2f}%"
            agg = res.setdefault(lbl, {'base':0.0, 'tax':0.0})
            agg['base'] += base; agg['tax'] += tax
        return res

    def _other_taxes_buckets(self, line):
        buckets = None
        for name in ('other_taxes_json','tax_breakdown_json','l10n_other_taxes_json'):
            val = getattr(line, name, None)
            if val:
                buckets = val; break
        if isinstance(buckets, str):
            try:
                buckets = json.loads(buckets)
            except Exception:
                buckets = None
        if isinstance(buckets, dict) and buckets:
            return {k: float(v or 0.0) for k, v in buckets.items()}
        amt = float(getattr(line, 'amount_other_taxes', 0.0) or 0.0)
        return {'Otros Impuestos': amt} if amt else {}

    def _rk(self, s):
        try: return float((s or '0').replace('%',''))
        except: return 0.0

    def action_export_xlsx(self):
        # Genera el XLSX desde el wizard (sin report_xlsx)
        import xlsxwriter
        Book = self.env['l10n.ar.iva.book']

        # crear un libro temporario de acuerdo al filtro del wizard
        vals = {
            'name': f"Libro IVA {'Ventas' if self.kind=='sales' else 'Compras'} {self.date_from} a {self.date_to}",
            'company_id': self.company_id.id,
            'kind': self.kind,
            'date_from': self.date_from,
            'date_to': self.date_to,
        }
        book = Book.create(vals)
        if 'journal_ids' in self._fields and self.journal_ids:
            book.journal_ids = [(6,0,self.journal_ids.ids)]
        if 'include_receipts' in self._fields:
            book.include_receipts = bool(self.include_receipts)

        book.action_compute()

        buf = io.BytesIO()
        wb = xlsxwriter.Workbook(buf, {'in_memory': True})
        fmt_head  = wb.add_format({'bold': True, 'bg_color': '#D9E1F2', 'border': 1})
        fmt_cell  = wb.add_format({'border': 1})
        fmt_date  = wb.add_format({'num_format': 'dd-mm-yyyy', 'border': 1})
        fmt_money = wb.add_format({'num_format': '#,##0.00', 'border': 1})
        fmt_total = wb.add_format({'bold': True, 'bg_color': '#FFF2CC', 'num_format': '#,##0.00', 'border': 1})
        title_r   = wb.add_format({'bold': True, 'align': 'right', 'font_size': 13})
        title_b   = wb.add_format({'bold': True, 'font_size': 12})
        sub       = wb.add_format({'italic': True})

        company_vat = ''
        if book.company_id:
            partner = getattr(book.company_id, 'partner_id', False)
            company_vat = (getattr(partner, 'vat', '') or getattr(book.company_id, 'vat', '') or '')

        # ---------- Hoja Detalle ----------
        labels = []
        for ln in book.line_ids:
            for k in self._rates_from_line(ln).keys():
                if k not in labels:
                    labels.append(k)
        labels.sort(key=self._rk)

        sh = wb.add_worksheet(("Detalle " + (book.name or ''))[:31])
        sh.write(0, 9, book.company_id.name or '', title_r)
        sh.write(1, 9, f"CUIT: {company_vat}", title_r)
        sh.write(0, 1, (book.name or 'Libro IVA'), title_b)
        kind_map = dict(book._fields['kind'].selection)
        sh.write(2, 1, f"Periodo: {book.date_from} a {book.date_to}  |  Tipo: {kind_map.get(book.kind, book.kind)}", sub)
        try:
            jtxt = ', '.join(book.journal_ids.mapped('name')) if book.journal_ids else 'Todos los diarios'
            inc = 'Sí' if getattr(book, 'include_receipts', False) else 'No'
            sh.write(3, 1, f"Diarios: {jtxt}  |  Incluye recibos: {inc}", sub)
        except Exception:
            pass

        cols = [
            ('Fecha', 12), ('Tipo CBTE', 10), ('Desc Tipo', 18), ('Pto Vta', 9),
            ('Número', 18), ('CUIT', 14), ('Razón Social', 28), ('Resp. AFIP', 16),
            ('Neto Gravado', 14), ('IVA', 12), ('Exento', 12),
        ]
        dyn_start = len(cols)
        for lab in labels:
            cols.append((f"Neto {lab}", 14))
            cols.append((f"IVA {lab}", 14))
        cols.append(('Otros Impuestos', 16))  # anteúltima
        cols.append(('Total', 14))            # última

        start = 6
        for j,(t,w) in enumerate(cols):
            sh.write(start, j, t, fmt_head); sh.set_column(j, j, w)
        sh.freeze_panes(start+1, 0)

        r = start+1
        totals_by_label = {lab:{'base':0.0,'tax':0.0} for lab in labels}
        total_untaxed=total_tax=total_exempt=total_other=total_total=0.0

        for ln in book.line_ids:
            c = 0
            # fecha
            try: sh.write_datetime(r, c, ln.date, fmt_date)
            except Exception: sh.write(r, c, str(ln.date or ''), fmt_cell)
            c += 1
            # tipo + desc
            sh.write(r, c, getattr(ln,'doc_type_code','') or '', fmt_cell); c += 1
            desc = ''
            try:
                mv = getattr(ln,'move_id', False)
                doc = getattr(mv, 'l10n_ar_afip_document_type_id', False) or getattr(mv, 'l10n_ar_edi_document_type_id', False) or getattr(mv, 'l10n_latam_document_type_id', False)
                desc = getattr(doc, 'name', '') or getattr(doc, 'display_name', '') or ''
            except Exception:
                pass
            sh.write(r, c, desc, fmt_cell); c += 1

            sh.write(r, c, getattr(ln,'pos_number','') or '', fmt_cell); c += 1
            sh.write(r, c, getattr(ln,'doc_number','') or '', fmt_cell); c += 1
            sh.write(r, c, getattr(ln,'partner_vat','') or '', fmt_cell); c += 1
            partner = getattr(ln,'partner_id', False)
            sh.write(r, c, getattr(partner,'name','') or '', fmt_cell); c += 1
            sh.write(r, c, getattr(ln,'partner_responsibility','') or '', fmt_cell); c += 1

            a_untaxed = float(getattr(ln,'amount_untaxed',0.0) or 0.0)
            a_tax     = float(getattr(ln,'amount_tax',0.0) or 0.0)
            a_exempt  = float(getattr(ln,'amount_exempt',0.0) or 0.0)
            a_other   = float(getattr(ln,'amount_other_taxes',0.0) or 0.0)
            a_total   = float(getattr(ln,'amount_total',0.0) or (a_untaxed + a_tax + a_exempt + a_other))

            sh.write_number(r, c, a_untaxed, fmt_money); total_untaxed += a_untaxed; c += 1
            sh.write_number(r, c, a_tax,     fmt_money); total_tax     += a_tax;     c += 1
            sh.write_number(r, c, a_exempt,  fmt_money); total_exempt  += a_exempt;  c += 1

            parsed = self._rates_from_line(ln)
            for lab in labels:
                vals = parsed.get(lab, {'base':0.0,'tax':0.0})
                sh.write_number(r, c, vals['base'], fmt_money); c += 1
                sh.write_number(r, c, vals['tax'],  fmt_money); c += 1
                totals_by_label[lab]['base'] += vals['base']
                totals_by_label[lab]['tax']  += vals['tax']

            sh.write_number(r, c, a_other, fmt_money); total_other += a_other; c += 1
            sh.write_number(r, c, a_total, fmt_money); total_total += a_total
            r += 1

        # Totales fila
        idx_untaxed = [i for i,x in enumerate(cols) if x[0]=='Neto Gravado'][0]
        idx_tax     = [i for i,x in enumerate(cols) if x[0]=='IVA'][0]
        idx_exempt  = [i for i,x in enumerate(cols) if x[0]=='Exento'][0]
        idx_other   = [i for i,x in enumerate(cols) if x[0]=='Otros Impuestos'][0]
        idx_total   = [i for i,x in enumerate(cols) if x[0]=='Total'][0]

        sh.write(r, 6, "TOTAL", fmt_head)
        sh.write_number(r, idx_untaxed, total_untaxed, fmt_total)
        sh.write_number(r, idx_tax,     total_tax,     fmt_total)
        sh.write_number(r, idx_exempt,  total_exempt,  fmt_total)
        i = dyn_start
        for lab in labels:
            sh.write_number(r, i,   totals_by_label[lab]['base'], fmt_total); i += 1
            sh.write_number(r, i,   totals_by_label[lab]['tax'],  fmt_total); i += 1
        sh.write_number(r, idx_other, total_other, fmt_total)
        sh.write_number(r, idx_total, total_total, fmt_total)

        # ---------- Hoja Resumen Alicuotas ----------
        sh2 = wb.add_worksheet("Resumen Alicuotas")
        sh2.write(6,0,"Alicuota",fmt_head); sh2.set_column(0,0,16)
        sh2.write(6,1,"Neto",fmt_head);     sh2.set_column(1,1,14)
        sh2.write(6,2,"IVA",fmt_head);      sh2.set_column(2,2,14)
        rr = 7
        for lab in labels:
            sh2.write(rr,0, lab)
            sh2.write_number(rr,1, totals_by_label[lab]['base'], fmt_money)
            sh2.write_number(rr,2, totals_by_label[lab]['tax'],  fmt_money)
            rr += 1

        # ---------- Hoja Otros Impuestos (por TIPO) ----------
        sh3 = wb.add_worksheet("Otros Impuestos")
        buckets = {}
        for ln in book.line_ids:
            for name, amount in self._other_taxes_buckets(ln).items():
                buckets[name] = buckets.get(name, 0.0) + amount
        sh3.write(6,0,"Tipo de Impuesto",fmt_head); sh3.set_column(0,0,36)
        sh3.write(6,1,"Importe",fmt_head);          sh3.set_column(1,1,18)
        rr = 7; tot = 0.0
        for k in sorted(buckets.keys()):
            v = buckets[k]; tot += v
            sh3.write(rr,0,k,fmt_cell)
            sh3.write_number(rr,1,v,fmt_money); rr += 1
        sh3.write(rr,0,"TOTAL",fmt_head)
        sh3.write_number(rr,1,tot,fmt_total)

        # ---------- Hoja Resumen Resp. AFIP ----------
        sh4 = wb.add_worksheet("Resumen Resp. AFIP")
        sh4.write(6,0,"Responsabilidad",fmt_head); sh4.set_column(0,0,28)
        sh4.write(6,1,"Neto Gravado",fmt_head);    sh4.set_column(1,1,16)
        sh4.write(6,2,"IVA",fmt_head);             sh4.set_column(2,2,14)
        sh4.write(6,3,"Exento",fmt_head);          sh4.set_column(3,3,14)
        sh4.write(6,4,"Otros Impuestos",fmt_head); sh4.set_column(4,4,18)
        sh4.write(6,5,"Total",fmt_head);           sh4.set_column(5,5,16)
        agg = {}
        for ln in book.line_ids:
            key = getattr(ln,'partner_responsibility', '') or 'Sin Definir'
            rec = agg.setdefault(key, {'neto':0.0,'iva':0.0,'exento':0.0,'otros':0.0,'total':0.0})
            rec['neto']  += float(getattr(ln,'amount_untaxed',0.0) or 0.0)
            rec['iva']   += float(getattr(ln,'amount_tax',0.0) or 0.0)
            rec['exento']+= float(getattr(ln,'amount_exempt',0.0) or 0.0)
            rec['otros'] += float(getattr(ln,'amount_other_taxes',0.0) or 0.0)
            rec['total'] += float(getattr(ln,'amount_total',0.0) or 0.0)
        rr = 7; tn=ti=te=to=tt=0.0
        for k in sorted(agg.keys()):
            v = agg[k]
            sh4.write(rr,0,k,fmt_cell)
            sh4.write_number(rr,1,v['neto'], fmt_money); tn+=v['neto']
            sh4.write_number(rr,2,v['iva'],  fmt_money); ti+=v['iva']
            sh4.write_number(rr,3,v['exento'],fmt_money); te+=v['exento']
            sh4.write_number(rr,4,v['otros'], fmt_money); to+=v['otros']
            sh4.write_number(rr,5,v['total'], fmt_money); tt+=v['total']
            rr += 1
        sh4.write(rr,0,"TOTAL",fmt_head)
        sh4.write_number(rr,1,tn,fmt_total)
        sh4.write_number(rr,2,ti,fmt_total)
        sh4.write_number(rr,3,te,fmt_total)
        sh4.write_number(rr,4,to,fmt_total)
        sh4.write_number(rr,5,tt,fmt_total)

        wb.close()
        self.file_name = f"{(book.name or 'libro_iva').replace(' ','_')}.xlsx"
        self.file_data = base64.b64encode(buf.getvalue())
        return {
            'type': 'ir.actions.act_window',
            'res_model': self._name,
            'view_mode': 'form',
            'res_id': self.id,
            'target': 'new',
        }
