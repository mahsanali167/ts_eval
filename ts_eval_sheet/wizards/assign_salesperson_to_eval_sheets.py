from odoo import models, fields


class EvalSheetAssignSalespersonWizard(models.TransientModel):
    _name = 'eval.sheet.assign.salesperson.wizard'
    _description = 'Assign Salesperson to Eval Sheets'

    salesperson_id = fields.Many2one('res.users', string="Salesperson", required=True)

    def action_assign_salesperson(self):
        active_ids = self.env.context.get('active_ids', [])
        if not active_ids:
            return
        eval_sheets = self.env['eval.sheet'].browse(active_ids)
        eval_sheets.write({'salesperson_id': self.salesperson_id.id})
