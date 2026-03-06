from odoo.exceptions import ValidationError

from odoo import models, fields, api


class ResPartner(models.Model):
    _inherit = 'res.partner'

    @api.constrains('ref', 'company_type')
    def _check_unique_ref_for_companies(self):
        for record in self:
            if record.company_type == 'company' and record.ref:
                duplicate = self.search([
                    ('ref', '=', record.ref),
                    ('id', '!=', record.id),
                    ('company_type', '=', 'company')
                ], limit=1)
                if duplicate:
                    raise ValidationError("Ref must be unique for companies.")

    def _sync_ref_to_contacts(self):
        for company in self:
            if company.company_type == 'company' and company.ref:
                contacts = self.search([
                    ('parent_id', '=', company.id),
                    # ('company_type', '=', 'person')
                ])
                contacts.write({'ref': company.ref})

    def write(self, vals):
        res = super().write(vals)
        if 'ref' in vals:
            companies = self.filtered(lambda r: r.company_type == 'company')
            companies._sync_ref_to_contacts()
        return res

    # is_coa_installed = fields.Boolean()
