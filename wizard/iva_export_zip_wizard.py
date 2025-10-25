from odoo import api, fields, models, _
from odoo.exceptions import UserError
import io, zipfile, base64
from datetime import datetime, date

class IvaExportZipWizard(models.TransientModel):
    _name = "l10n.ar.iva.export.zip.wizard"
    _description = "Exportar IVA Digital (ZIP)"

    # Origen
    company_id = fields.Many2one("res.company", required=True, default=lambda s: s.env.company)
    date_from = fields.Date(string="Desde", required=True, default=lambda s: fields.Date.today().replace(day=1))
    date_to   = fields.Date(string="Hasta", required=True, default=lambda s: fields.Date.today())
    kind = fields.Selection([("sale","Ventas"),("purchase","Compras")], string="Libro", required=True, default="sale")
    journal_ids = fields.Many2many("account.journal", string="Diarios")

    # Formato
    delimiter = fields.Selection([(";", "Punto y coma (;)"), (",", "Coma (,)"), ("\t", "Tabulador (TAB)")],
                                 default=";", string="Delimitador")
    decimal_sep = fields.Selection([(".", "Punto (.)"), (",", "Coma (,)")],
                                   default=".", string="Separador decimal")
    date_fmt = fields.Selection([("dd-mm-aaaa","dd-mm-aaaa"), ("aaaa-mm-dd","aaaa-mm-dd")],
                                default="dd-mm-aaaa", string="Formato fecha")

    # Salida
    file_name_zip = fields.Char(string="Nombre ZIP", readonly=True)
    file_data_zip = fields.Binary(string="ZIP", readonly=True)

    # ---- helpers de formato
    def _fmt_date(self, d):
        if not d:
            return ""
        if isinstance(d, (datetime, date)):
            y, m, dd = d.year, d.month, d.day
        else:
            d = fields.Date.from_string(d)
            y, m, dd = d.year, d.month, d.day
        return f"{dd:02d}-{m:02d}-{y:04d}" if self.date_fmt == "dd-mm-aaaa" else f"{y:04d}-{m:02d}-{dd:02d}"

    def _fmt_num(self, n):
        s = f"{float(n or 0.0):.2f}"
        return s.replace(".", ",") if self.decimal_sep == "," else s

    # ---- dominio de comprobantes
    def _domain_moves(self):
        dom = [("state","=","posted"),
               ("date",">=",self.date_from),
               ("date","<=",self.date_to)]
        if self.kind == "sale":
            dom.append(("move_type","in",["out_invoice","out_refund"]))
        else:
            dom.append(("move_type","in",["in_invoice","in_refund"]))
        if self.journal_ids:
            dom.append(("journal_id","in",self.journal_ids.ids))
        return dom

    # ---- fila del TXT
    def _line_to_row(self, mv):
        doc = getattr(mv, "l10n_ar_edi_document_type_id", False) or getattr(mv, "l10n_latam_document_type_id", False)
        doc_code = getattr(doc, "code", "") or getattr(doc, "l10n_ar_letter", "") or ""
        pto_vta = getattr(mv, "l10n_ar_vat_point_of_sale_number", False) or getattr(mv, "l10n_ar_pos_number", False) or ""
        number = getattr(mv, "l10n_ar_vat_document_number", False) or mv.name or ""
        partner_vat = getattr(mv.partner_id, "vat", "") or ""
        partner_name = (mv.partner_id.name or "").replace(self.delimiter, " ")

        amount_untaxed = mv.amount_untaxed
        amount_tax = mv.amount_tax
        amount_total = mv.amount_total

        # “Exento” y “Otros impuestos” (heurística simple y estable)
        amount_exempt = 0.0
        amount_other = 0.0
        for line in mv.line_ids:
            if line.tax_line_id:
                grp = line.tax_line_id.tax_group_id
                gname = (grp.name or "").upper()
                is_vat = "IVA" in gname or "VAT" in gname or getattr(grp, "l10n_ar_vat_afip_code", False)
                if not is_vat:
                    amount_other += abs(line.balance)
            if not line.tax_line_id and not line.tax_ids and line.account_id.user_type_id.type in ("income","expense"):
                amount_exempt += max(line.credit, line.debit)

        return [
            self._fmt_date(mv.invoice_date or mv.date or mv.create_date),
            str(doc_code or ""),
            str(pto_vta or ""),
            str(number or ""),
            partner_vat,
            partner_name,
            self._fmt_num(amount_untaxed),
            self._fmt_num(amount_tax),
            self._fmt_num(amount_exempt),
            self._fmt_num(amount_other),
            self._fmt_num(amount_total),
        ]

    def _build_txt(self, moves):
        headers = ["Fecha","Tipo","PtoVta","Numero","CUIT","RazonSocial","NetoGravado","IVA","Exento","OtrosImpuestos","Total"]
        delim = self.delimiter
        out = [delim.join(headers)]
        for mv in moves:
            out.append(delim.join(self._line_to_row(mv)))
        return "\n".join(out)

    # ---- botón principal
    def action_export_zip(self):
        self.ensure_one()
        moves = self.env["account.move"].search(self._domain_moves(), order="date, id")
        if not moves:
            raise UserError(_("No hay comprobantes para el rango seleccionado."))

        ventas = moves.filtered(lambda m: m.move_type in ("out_invoice","out_refund"))
        compras = moves.filtered(lambda m: m.move_type in ("in_invoice","in_refund"))

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            if ventas:
                zf.writestr("iva_ventas.txt", self._build_txt(ventas))
            if compras:
                zf.writestr("iva_compras.txt", self._build_txt(compras))

        self.file_name_zip = f"IVA_Digital_{self.company_id.vat or self.company_id.name}_{self.date_from}_{self.date_to}.zip"
        self.file_data_zip = base64.b64encode(buf.getvalue())

        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "view_mode": "form",
            "res_id": self.id,
            "target": "new",
        }
