from odoo import fields, models, api


class ProbabilityRange(models.Model):
    _name = 'eval.sheet.probability.range'
    _description = 'Probability Range'
    _order = 'name'

    name = fields.Char("Probability Range",required=True)