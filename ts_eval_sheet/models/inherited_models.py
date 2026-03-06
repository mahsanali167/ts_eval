# -*- coding: utf-8 -*-
import logging

from odoo.exceptions import UserError
from odoo.osv import expression

from odoo import fields, models, api, _

_logger = logging.getLogger(__name__)


class CrmStage(models.Model):
    _inherit = 'crm.stage'

    def get_selection_options_from_model_sale_order(self):
        if 'state' in self.env['sale.order']._fields:
            field_options = self.env['sale.order']._fields['state'].selection
            return field_options
        else:
            return []

    order_state = fields.Selection(selection=get_selection_options_from_model_sale_order, string='Quotation State')


class CrmLeadInherited(models.Model):
    _inherit = 'crm.lead'

    def _count_sheets(self):
        for sheet in self:
            return len(sheet.sheet_ids)

    sheet_ids = fields.One2many('eval.sheet', 'lead_id', string="E-Sheets")
    is_sale_created = fields.Boolean(string='Sale Created', default=False, readonly=True)
    subject_name = fields.Char(string="Subject")
    project = fields.Char(string="Project")
    scope_of_work = fields.Html(string="Scope of work")
    issue_date = fields.Date(string="Issue date")
    sheets_count = fields.Integer(string="E-Sheets Count", compute="_count_sheets")

    @api.depends('sheet_ids')
    def _count_sheets(self):
        for lead in self:
            lead.sheets_count = len(lead.sheet_ids)

    def action_create_e_sheet(self):
        action = self.env['ir.actions.actions']._for_xml_id("ts_eval_sheet.eval_sheet_action_new")
        action['context'] = dict(self._context, default_lead_id=self.id)
        return action

    def action_open_e_sheet(self):
        action = self.env['ir.actions.actions']._for_xml_id("ts_eval_sheet.eval_sheet_action")
        action['domain'] = [('lead_id', '=', self.id)]
        action['context'] = dict(self._context, create=False)
        return action

    def _get_lead_quotation_domain(self):
        return expression.OR([[('state', '=', 'pre')], super(CrmLeadInherited, self)._get_lead_quotation_domain()])

    def action_sale_quotations_new(self):
        if not self.is_sale_created:
            res = super(CrmLeadInherited, self).action_sale_quotations_new()
            if 'context' not in res or not isinstance(res['context'], dict):
                res['context'] = {}
            res['context']['default_e_sheets_id'] = self.sheet_ids[:1].id if self.sheet_ids else None
            return res
        else:
            raise UserError(
                _("You cannot create a new sale quotation because a sale has already been created for this lead.")
            )

    @api.model
    def re_arrange_eval_sheets(self, records=None, batch_size=1000):
        try:
            if not records:
                records = self.search([])

            if not records:
                return

            eval_stages = self.env['eval.stage'].search([])
            if not eval_stages:
                raise UserError("No evaluation stages found.")

            stage_mapping = {
                lead_stage.id: stage.id
                for stage in eval_stages
                for lead_stage in stage.relevant_lead_stages
            }

            for batch_start in range(0, len(records), batch_size):
                record_batch = records[batch_start:batch_start + batch_size]

                for record in record_batch:
                    if not record.sheet_ids:
                        continue

                    lead_stage = record.stage_id
                    stage_id = stage_mapping.get(lead_stage.id)
                    if stage_id:
                        for sheet in record.sheet_ids:
                            sheet.move_to_stage(int(stage_id))

        except UserError as e:
            _logger.error(f"User error occurred: {e}")
        except Exception as e:
            _logger.error(f"An unexpected error occurred: {e}")

    def write(self, vals):
        if 'stage_id' in vals:
            for lead in self:
                old_stage_ids = lead.stage_id.ids
                new_stage_id = vals.get('stage_id')
                if old_stage_ids and new_stage_id:
                    try:
                        # Fetch and process eval sheets based on the old stage
                        eval_sheets = self.env['eval.sheet'].search([
                            ('id', 'in', self.sheet_ids.ids),
                            ('stage_id.relevant_lead_stages', 'in', old_stage_ids),
                        ])
                        sheet_stage_id = self.env['eval.stage'].search([
                            ('relevant_lead_stages', 'in', [new_stage_id]),
                        ], limit=1)

                        if not sheet_stage_id:
                            self.env['bus.bus']._sendone(self.env.user.partner_id, 'simple_notification', {
                                'title': _("Warning"),
                                'message': _(
                                    "Evaluation sheet update failed, but the rest of the process completed successfully."),
                                'warning': True
                            })
                            _logger.warning("No matching evaluation stage found for the new lead stage.")
                            raise UserError("No matching evaluation stage found for the new lead stage.")

                        for sheet in eval_sheets:
                            sheet.write({'stage_id': sheet_stage_id.id})
                        _logger.info("Evaluation sheets updated successfully for lead stage change.")

                    except Exception as e:
                        # Log the error and notify the user
                        _logger.error("Error processing evaluation sheets: %s", e)

        return super(CrmLeadInherited, self).write(vals)


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    e_sheets_id = fields.Many2one('eval.sheet', string="E-Sheet")
    e_sheets_id_salesperson = fields.Many2one(related='e_sheets_id.salesperson_id', readonly=False)
    state = fields.Selection(
        selection_add=[
            ('negotiation', "Negotiation"),
            ('closing', "Closing"), ('draft',),
            ('duplicated', "Duplicated"),
            ('hold', "On-hold"),
            ('declined', "Declined"),
            ('revised', "Revised"), ('cancel',)
        ])

    @api.onchange('e_sheets_id_salesperson')
    def _onchange_e_sheets_id_salesperson(self):
        for rec in self:
            if rec.e_sheets_id and rec.e_sheets_id.salesperson_id:
                rec.user_id = rec.e_sheets_id.salesperson_id

    @api.onchange('user_id')
    def _onchange_user_id(self):
        for rec in self:
            if rec.e_sheets_id and rec.user_id:
                rec.e_sheets_id.salesperson_id = rec.user_id

    def create_lead_from_sale_order(self, sale_order):
        context = self._prepare_lead_context(sale_order)
        return self.env['crm.lead'].with_context(context).create({})

    def _prepare_lead_context(self, quotation):
        """ Prepares the context for a new quotation (sale.order) by sharing the values of common fields """
        quotation.ensure_one()
        lead_context = {
            # 'default_opportunity_id': self.id,
            'default_is_sale_created': True,
            'default_stage_id': quotation._get_lead_stage_id(),
            'default_partner_id': quotation.partner_id.id,
            'default_campaign_id': quotation.campaign_id.id,
            'default_medium_id': quotation.medium_id.id,
            'default_name': f"{quotation.partner_id.name}'s opportunity",
            'default_source_id': quotation.source_id.id,
            'default_company_id': quotation.company_id.id or self.env.company.id,
            'default_tag_ids': [(6, 0, quotation.tag_ids.ids)]
        }
        if quotation.user_id:
            lead_context['default_user_id'] = quotation.user_id.id
        if quotation.e_sheets_id:
            lead_context['default_sheet_ids'] = [(4, quotation.e_sheets_id.id, False)]
        if quotation.subject_name:
            lead_context['default_subject_name'] = quotation.subject_name
        if quotation.project:
            lead_context['default_project'] = quotation.project
        if quotation.scope_of_work:
            lead_context['default_scope_of_work'] = quotation.scope_of_work
        if quotation.amount_total:
            lead_context['default_expected_revenue'] = quotation.amount_total

        return lead_context

    def _get_lead_stage_id(self, state=False):
        stage_id = self.env['crm.stage'].sudo().search([('order_state', '=', state or self.state)], limit=1)
        if stage_id:
            return stage_id.id
        return None

    def handle_leads_creation(self, orders):
        for order in orders:
            if not (self.env.context.get('default_opportunity_id') or self.env.context.get(
                    'active_model') == 'crm.lead'):
                try:
                    lead = self.create_lead_from_sale_order(order)
                    if lead:
                        order.opportunity_id = lead.id
                except Exception as e:
                    # Handle any exceptions gracefully
                    _logger.error(f"Error occurred while creating lead from sale order: {e}")
        return orders

    # CURD METHODS
    @api.model_create_multi
    def create(self, vals_list):
        res = super(SaleOrder, self).create(vals_list)
        res = self.handle_leads_creation(res)
        return res

    def write(self, values):
        if 'state' in values:
            new_state = values.get('state')
            stage_id = self.opportunity_id.stage_id
            self._update_lead_stage(stage_id, new_state)
        old_sheet_ids = self.e_sheets_id.ids or False
        result = super(SaleOrder, self).write(values)
        if any(field in ['subject_name', 'scope_of_work', 'amount_total', 'project', 'e_sheets_id'] for field in
               values):
            self.update_lead_props(old_sheet_ids)
        return result

    def update_lead_props(self, old_sheet_ids):
        self.ensure_one()
        try:
            vals = {
                'subject_name': self.subject_name,
                'scope_of_work': self.scope_of_work,
                'expected_revenue': self.amount_total,
                'project': self.project,
                'sheet_ids': [(6, 1, self.e_sheets_id.ids), (3, old_sheet_ids, 0)],
            }
            self.opportunity_id.write(vals)
        except Exception as e:
            raise UserError(_(f"Error occurred while updating stage of CRM lead: {e}"))

    def _update_lead_stage(self, stage_id, new_state):
        self.ensure_one()
        if stage_id.order_state != new_state:
            new_stage_id = self._get_lead_stage_id(new_state)
            if not new_stage_id:
                raise UserError(_("Please configure proper states on lead stages before updating sale order states."))
            try:
                self.opportunity_id.write({
                    'stage_id': new_stage_id,
                })
            except Exception as e:
                raise UserError(_(f"Error occurred while updating stage of CRM lead: {e}"))

    def action_create_leads_from_quotations(self):
        for order in self:
            if order.opportunity_id:
                continue
            if not (self.env.context.get('default_opportunity_id') or self.env.context.get(
                    'active_model') == 'crm.lead'):
                try:
                    lead = self.create_lead_from_sale_order(order)
                    if lead:
                        order.opportunity_id = lead.id
                except Exception as e:
                    _logger.error(f"Error occurred while creating lead from sale order: {e}")

    @api.model
    def action_sync_salespersons(self, batch_size=100):
        offset = 0
        while True:
            query = f"""
                    SELECT so.id, es.salesperson_id
                    FROM sale_order so
                    JOIN eval_sheet es ON so.e_sheets_id = es.id
                    WHERE so.user_id IS DISTINCT FROM es.salesperson_id
                      AND so.e_sheets_id IS NOT NULL
                      AND es.salesperson_id IS NOT NULL
                    ORDER BY so.id
                    LIMIT {batch_size} OFFSET {offset}
                """
            self._cr.execute(query)
            results = self._cr.fetchall()
            if not results:
                break
            updates = {order_id: salesperson_id for order_id, salesperson_id in results}
            for order_id, salesperson_id in updates.items():
                self.browse(order_id).write({'user_id': salesperson_id})
            offset += batch_size


class PurchaseOrder(models.Model):
    _inherit = 'purchase.order'

    e_sheets_id = fields.Many2one('eval.sheet', string="E-Sheet")


class AccountMove(models.Model):
    _inherit = 'account.move'

    e_sheets_id = fields.Many2one('eval.sheet', string="E-Sheet")


class AccountPayment(models.Model):
    _inherit = 'account.payment'

    e_sheets_id = fields.Many2one('eval.sheet', string="E-Sheet")


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    e_sheets_id = fields.Many2one('eval.sheet', string="E-Sheet")
