import logging

from odoo import fields, models, api

_logger = logging.getLogger(__name__)


class ResIndustry(models.Model):
    _name = 'client.industry'
    _description = "Client Industry"

    name = fields.Char(required=True, index=True)

    _sql_constraints = [
        ('name_uniq', 'unique(lower(name))', 'Industry must be unique (case-insensitive).'),
    ]
    # todo remove this code later in clean up
    @api.model
    def migrate_client_industries(self):
        Industry = self.env['client.industry']
        Sheet = self.env['eval.sheet']

        sheets = Sheet.search([('client_industry', '!=', False)])
        for sheet in sheets:
            raw_name = sheet.client_industry.strip()
            if not raw_name:
                continue
            normalized = raw_name.lower()

            # Find or create industry record (case-insensitive)
            existing = Industry.search([('name', 'ilike', normalized)], limit=1)
            if not existing:
                existing = Industry.create({'name': raw_name})

            # Assign
            sheet.client_industry_id = existing

        _logger.info("Migration from char to many2one complete.")
