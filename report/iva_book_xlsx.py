from odoo import models 
import json
from datetime import datetime, date

def _parse_rates(line):
    """Parse line.aliquots_json into {'21.00%': {'base': x, 'tax': y}, ...}"""
    labels = {}
    if not getattr(line, 'aliquots_json', False):
        return labels
    try:
        data = line.aliquots_json
        if isinstance(data, str):
            data = json.loads(data)
        # data puede ser un dict con 'rate', 'base', 'tax'
        for _, v in (data.items() if isinstance(data, dict) else []):
            rate = float(v.get('rate') or 0.0)
            base = float(v.get('base') or 0.0)
            tax  = float(v.get('tax')  or 0.0)
            lab = f"{rate:.2f}%"
            acc = labels.setdefault(lab, {'base': 0.0, 'tax': 0.0})
            acc['base'] += base
            acc['tax']  += tax
    except Exception:
        # toleramos datos raros
        pass
    return labels

def _to_datetime(val):
    if isinstance(val, (datetime, date)):
        return datetime(val.year, val.month, val.day)
    if isinstance(val, str):
        for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%Y/%m/%d"):
            try:
                d = datetime.strptime(val, fmt)
                return datetime(d.year, d.month, d.day)
            except Exception:
                pass
    return None

class IvaBookXlsx(models.AbstractModel):
    _name = 'report.l10n_ar_iva_digital_arca.iva_book_xlsx'
    _inherit = 'report.report_xlsx.abstract'

    def generate_xlsx_report(self, workbook, data, books):
        # formatos
        fmt_title = workbook.add_format({'bold': True, 'font_size': 14})
        fmt_sub   = workbook.add_format({'italic': True})
        fmt_head  = workbook.add_format({'bold': True, 'bg_color': '#D9E1F2', 'border': 1})
        fmt_cell  = workbook.add_format({'border': 1})
        # >>> dd-mm-aaaa <<<
        fmt_date  = workbook.add_format({'num_format': 'dd-mm-yyyy', 'border': 1})
        fmt_money = workbook.add_format({'num_format': '#,##0.00', 'border': 1})
        fmt_total = workbook.add_format({'bold': True, 'bg_color': '#FFF2CC', 'num_format': '#,##0.00', 'border': 1})

        for book in books:
            # etiquetas dinámicas de alícuotas
            all_labels = []
            for ln in book.line_ids:
                for lab in _parse_rates(ln).keys():
                    if lab not in all_labels:
                        all_labels.append(lab)
            def rkey(s):
                try:
                    return float(s.replace('%',''))
                except Exception:
                    return 0.0
            all_labels.sort(key=rkey)

            # ---- Hoja DETALLE
            sh = workbook.add_worksheet(("Detalle " + (book.name or 'IVA'))[:31])
            sh.write(0, 0, book.company_id.name or '', fmt_title)
            sh.write(1, 0, (book.name or 'Libro IVA'), fmt_sub)
            kind_map = dict(book._fields['kind'].selection)
            sh.write(2, 0, f"Periodo: {book.date_from} a {book.date_to}  |  Tipo: {kind_map.get(book.kind, book.kind)}", fmt_sub)
            jtxt = ', '.join(book.journal_ids.mapped('name')) if getattr(book, 'journal_ids', False) else 'Todos los diarios'
            sh.write(3, 0, f"Diarios: {jtxt}  |  Incluye recibos: {'Sí' if getattr(book, 'include_receipts', False) else 'No'}", fmt_sub)

            # columnas base
            base_cols = [
                ('Fecha', 12),
                ('Tipo CBTE', 10),
                ('Desc Tipo', 18),
                ('Pto Vta', 9),
                ('Número', 18),
                ('CUIT', 14),
                ('Razón Social', 28),
                ('Resp. AFIP', 16),
                ('Neto Gravado', 14),
                ('IVA', 12),
                ('Exento', 12),
            ]
            # columnas dinámicas por alícuota
            dyn_cols = []
            for lab in all_labels:
                dyn_cols.append((f"Neto {lab}", 14))
                dyn_cols.append((f"IVA {lab}", 14))
            # columnas de cierre (pedido): Otros Impuestos anteúltima, Total última
            tail_cols = [
                ('Otros Impuestos', 16),
                ('Total', 14),
            ]
            cols = base_cols + dyn_cols + tail_cols

            start_row = 5
            col_index = {}
            for c, (title, width) in enumerate(cols):
                sh.write(start_row, c, title, fmt_head)
                sh.set_column(c, c, width)
                col_index[title] = c
            sh.freeze_panes(start_row+1, 0)

            # índices cómodos
            idx_fecha   = col_index['Fecha']
            idx_tipo    = col_index['Tipo CBTE']
            idx_desc    = col_index['Desc Tipo']
            idx_pvta    = col_index['Pto Vta']
            idx_numero  = col_index['Número']
            idx_cuit    = col_index['CUIT']
            idx_razon   = col_index['Razón Social']
            idx_resp    = col_index['Resp. AFIP']
            idx_neto    = col_index['Neto Gravado']
            idx_iva     = col_index['IVA']
            idx_exento  = col_index['Exento']
            idx_otros   = col_index['Otros Impuestos']
            idx_total   = col_index['Total']
            first_dyn_col = len(base_cols)

            row = start_row + 1
            totals_by_label = {lab: {'base': 0.0, 'tax': 0.0} for lab in all_labels}
            other_total = 0.0

            for ln in book.line_ids:
                # Fecha (dd-mm-aaaa)
                dval = _to_datetime(getattr(ln, 'date', None))
                if dval:
                    sh.write_datetime(row, idx_fecha, dval, fmt_date)
                else:
                    sh.write(row, idx_fecha, getattr(ln, 'date', '') or '', fmt_cell)

                # Fijos
                sh.write(row, idx_tipo, getattr(ln, 'doc_type_code', '') or '', fmt_cell)

                desc = ''
                try:
                    mv = getattr(ln, 'move_id', False)
                    doc = getattr(mv, 'l10n_ar_afip_document_type_id', False) \
                          or getattr(mv, 'l10n_ar_edi_document_type_id', False) \
                          or getattr(mv, 'l10n_latam_document_type_id', False)
                    desc = getattr(doc, 'name', '') or getattr(doc, 'display_name', '') or ''
                except Exception:
                    pass
                sh.write(row, idx_desc, desc, fmt_cell)
                sh.write(row, idx_pvta,   getattr(ln, 'pos_number', '') or '', fmt_cell)
                sh.write(row, idx_numero, getattr(ln, 'doc_number', '') or '', fmt_cell)
                sh.write(row, idx_cuit,   getattr(ln, 'partner_vat', '') or '', fmt_cell)
                partner = getattr(ln, 'partner_id', False)
                sh.write(row, idx_razon,  getattr(partner, 'name', '') or '', fmt_cell)
                sh.write(row, idx_resp,   getattr(ln, 'partner_responsibility', '') or '', fmt_cell)

                # Importes
                neto   = float(getattr(ln, 'amount_untaxed', 0.0) or 0.0)
                iva    = float(getattr(ln, 'amount_tax', 0.0) or 0.0)
                exento = float(getattr(ln, 'amount_exempt', 0.0) or 0.0)
                otros  = float(getattr(ln, 'amount_other_taxes', 0.0) or 0.0)
                amount_total = getattr(ln, 'amount_total', None)
                total_calc = float(amount_total) if amount_total is not None else (neto + iva + exento + otros)

                sh.write_number(row, idx_neto,   neto, fmt_money)
                sh.write_number(row, idx_iva,    iva,  fmt_money)
                sh.write_number(row, idx_exento, exento, fmt_money)

                # Dinámicas por alícuota
                parsed = _parse_rates(ln)
                col = first_dyn_col
                for lab in all_labels:
                    vals = parsed.get(lab, {'base': 0.0, 'tax': 0.0})
                    sh.write_number(row, col,   float(vals['base']), fmt_money)
                    sh.write_number(row, col+1, float(vals['tax']),  fmt_money)
                    totals_by_label[lab]['base'] += float(vals['base'])
                    totals_by_label[lab]['tax']  += float(vals['tax'])
                    col += 2

                # Otros + Total (al final de la fila)
                sh.write_number(row, idx_otros, otros, fmt_money)
                sh.write_number(row, idx_total, total_calc, fmt_money)
                other_total += otros

                row += 1

            # Totales
            sh.write(row, idx_razon, "TOTAL", fmt_head)
            sum_neto   = sum((float(getattr(ln, 'amount_untaxed', 0.0) or 0.0)) for ln in book.line_ids)
            sum_iva    = sum((float(getattr(ln, 'amount_tax', 0.0) or 0.0)) for ln in book.line_ids)
            sum_exento = sum((float(getattr(ln, 'amount_exempt', 0.0) or 0.0)) for ln in book.line_ids)
            grand_total = sum_neto + sum_iva + sum_exento + other_total

            sh.write_number(row, idx_neto,   sum_neto, fmt_total)
            sh.write_number(row, idx_iva,    sum_iva,  fmt_total)
            sh.write_number(row, idx_exento, sum_exento, fmt_total)

            col = first_dyn_col
            for lab in all_labels:
                vals = totals_by_label[lab]
                sh.write_number(row, col,   float(vals['base']), fmt_total)
                sh.write_number(row, col+1, float(vals['tax']),  fmt_total)
                col += 2

            sh.write_number(row, idx_otros, other_total, fmt_total)
            sh.write_number(row, idx_total, grand_total, fmt_total)

            # ---- Resumen por Alícuota
            s2 = workbook.add_worksheet(("Resumen Alic " + (book.name or 'IVA'))[:31])
            s2.write(0, 0, "Resumen por Alícuota", fmt_title)
            s2.write(1, 0, (book.name or ''), fmt_sub)
            s2.write(3, 0, "Alícuota", fmt_head); s2.set_column(0,0,14)
            s2.write(3, 1, "Base", fmt_head);     s2.set_column(1,1,16)
            s2.write(3, 2, "IVA", fmt_head);      s2.set_column(2,2,16)
            r = 4; gb = gt = 0.0
            for lab in all_labels:
                vals = totals_by_label[lab]
                s2.write(r, 0, lab, fmt_cell)
                s2.write_number(r, 1, float(vals['base']), fmt_money)
                s2.write_number(r, 2, float(vals['tax']),  fmt_money)
                gb += float(vals['base']); gt += float(vals['tax']); r += 1
            s2.write(r, 0, "TOTAL", fmt_head)
            s2.write_number(r, 1, gb, fmt_total)
            s2.write_number(r, 2, gt, fmt_total)

            # ---- Otros Impuestos por grupo (no IVA)
            s3 = workbook.add_worksheet(("Otros Imp. " + (book.name or 'IVA'))[:31])
            s3.write(0, 0, "Otros Impuestos (no IVA)", fmt_title)
            s3.write(1, 0, (book.name or ''), fmt_sub)
            s3.write(3, 0, "Grupo Impuesto", fmt_head); s3.set_column(0,0,32)
            s3.write(3, 1, "Importe", fmt_head);       s3.set_column(1,1,18)
            totals_groups = {}
            for ln in book.line_ids:
                mv = getattr(ln, 'move_id', False)
                if not mv:
                    continue
                for tl in mv.line_ids.filtered('tax_line_id'):
                    grp = getattr(tl.tax_line_id, 'tax_group_id', False)
                    if not grp:
                        continue
                    gname = (getattr(grp, 'name', '') or '').upper()
                    is_vat = bool(getattr(grp, 'l10n_ar_vat_afip_code', False) or ('IVA' in gname) or ('VAT' in gname))
                    if is_vat:
                        continue
                    key = getattr(grp, 'name', None) or 'Sin grupo'
                    totals_groups[key] = totals_groups.get(key, 0.0) + abs(float(tl.balance or 0.0))
            r = 4; grand = 0.0
            for k, v in sorted(totals_groups.items(), key=lambda x: x[0].lower() if isinstance(x[0], str) else str(x[0]).lower()):
                s3.write(r, 0, k, fmt_cell)
                s3.write_number(r, 1, float(v), fmt_money); grand += float(v); r += 1
            s3.write(r, 0, "TOTAL", fmt_head)
            s3.write_number(r, 1, grand, fmt_total)

            # ---- Resumen por Responsabilidad AFIP
            s4 = workbook.add_worksheet(("Resp AFIP " + (book.name or 'IVA'))[:31])
            s4.write(0, 0, "Resumen por Responsabilidad AFIP", fmt_title)
            s4.write(1, 0, (book.name or ''), fmt_sub)
            headers = [("Responsabilidad", 28), ("Comprobantes", 14), ("Neto Gravado", 16),
                       ("IVA", 16), ("Exento", 16), ("Otros Impuestos", 18), ("Total", 16)]
            for i, (h, w) in enumerate(headers):
                s4.write(3, i, h, fmt_head); s4.set_column(i, i, w)
            aggr = {}
            for ln in book.line_ids:
                key = getattr(ln, 'partner_responsibility', None) or 'Sin dato'
                cur = aggr.setdefault(key, {'cnt':0,'neto':0.0,'iva':0.0,'ex':0.0,'otros':0.0,'tot':0.0})
                cur['cnt']   += 1
                cur['neto']  += float(getattr(ln, 'amount_untaxed', 0.0) or 0.0)
                cur['iva']   += float(getattr(ln, 'amount_tax', 0.0) or 0.0)
                cur['ex']    += float(getattr(ln, 'amount_exempt', 0.0) or 0.0)
                cur['otros'] += float(getattr(ln, 'amount_other_taxes', 0.0) or 0.0)
                cur['tot']   += float(getattr(ln, 'amount_total', None) or (
                    float(getattr(ln, 'amount_untaxed', 0.0) or 0.0) +
                    float(getattr(ln, 'amount_tax', 0.0) or 0.0) +
                    float(getattr(ln, 'amount_exempt', 0.0) or 0.0) +
                    float(getattr(ln, 'amount_other_taxes', 0.0) or 0.0)
                ))
            r = 4; sc = 0; sn = si = se = so = st = 0.0
            for k in sorted(aggr.keys(), key=lambda x: x or ''):
                v = aggr[k]
                s4.write(r, 0, k, fmt_cell)
                s4.write_number(r, 1, v['cnt'], fmt_cell)
                s4.write_number(r, 2, v['neto'], fmt_money)
                s4.write_number(r, 3, v['iva'],  fmt_money)
                s4.write_number(r, 4, v['ex'],   fmt_money)
                s4.write_number(r, 5, v['otros'],fmt_money)
                s4.write_number(r, 6, v['tot'],  fmt_money)
                sc += v['cnt']; sn += v['neto']; si += v['iva']; se += v['ex']; so += v['otros']; st += v['tot']; r += 1
            s4.write(r, 0, "TOTAL", fmt_head)
            s4.write_number(r, 1, sc, fmt_total)
            s4.write_number(r, 2, sn, fmt_total)
            s4.write_number(r, 3, si, fmt_total)
            s4.write_number(r, 4, se, fmt_total)
            s4.write_number(r, 5, so, fmt_total)
            s4.write_number(r, 6, st, fmt_total)
