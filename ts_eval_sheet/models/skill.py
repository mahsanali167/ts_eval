# -*- coding: utf-8 -*-
from odoo import fields, models
from odoo import api


class Category(models.Model):
    _name = "eval.category"

    name = fields.Char("category")
    parent_id = fields.Many2one("eval.category", string="Parent Category")
    child_ids = fields.One2many("eval.category", "parent_id", string="Sub-Categories")


class Brands(models.Model):
    _name = "eval.brands"

    name = fields.Char("Requirements")


class ResPartner(models.Model):
    _inherit = "res.partner"
    _sql_constraints = [
        ('ref_unique',
         'unique(ref)',
         'Choose another value - it has to be unique!')
    ]

    ref = fields.Char(string='Reference', index=True, required=True)
    region = fields.Char(string="Region")
    arabic_name = fields.Char(string="Arabic Name")
    client_business = fields.Char(string="Client Business")
    client_business_id = fields.Many2one('client.industry', string="Client Business")


class Stage(models.Model):
    _name = "eval.stage"
    _description = "Stage"
    _rec_name = 'name'
    _order = "sequence, name, id"

    name = fields.Char('Stage', required=True)
    sequence = fields.Integer('Sequence', default=1, help="Used to order stages. Lower is better.")
    fold = fields.Boolean('Folded by Default')
    is_revised = fields.Boolean('Revised', default=False)
    is_approval_stage = fields.Selection([('approval', 'Approval'), ('approved', 'Approved')],
                                         help="""if set approval this stage will be considered for records that needs approval and vice versa""")
    relevant_lead_stages = fields.Many2many('crm.stage', string="CRM Pipeline Stages",
                                            domain="[('id', 'not in', assigned_stage_ids)]")
    assigned_stage_ids = fields.Many2many('crm.stage', string="Assigned Stages", readonly=True, store=False,
                                          compute='_compute_assigned_stages', precompute=True)

    is_inactive_stage = fields.Boolean('Inactive stage', default=False)

    def _compute_assigned_stages(self):
        self.ensure_one()
        eval_stage_with_lead_stages = self.search([('relevant_lead_stages', '!=', False)])
        relevant_lead_stages = eval_stage_with_lead_stages.mapped('relevant_lead_stages').ids
        self.assigned_stage_ids = relevant_lead_stages


class Revision(models.Model):
    _name = "eval.revision"
    _description = "revision"
    _rec_name = 'count'

    count = fields.Integer("Count", default=0)

    def increment(self, val=0):
        self.write({'count': self.count + (int(val) if val > 0 else 1)})

    def get_rev_count(self):
        return self.count or 0


class Managers(models.Model):
    _name = "eval.managers"

    name = fields.Char("Name")
    user_id = fields.Many2one('res.users', string="Respective User", required=True)

    @api.onchange('user_id')
    def _onchange_user_id(self):
        if self.user_id:
            self.name = self.user_id.name

class ProjectType(models.Model):
    _name = "eval.project.type"

    e_sheet_id = fields.Many2one('eval.sheet', string="Sheet")
    name = fields.Char('Type')
    value = fields.Boolean('Value', default=True)
