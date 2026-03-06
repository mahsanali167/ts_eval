# -*- coding: utf-8 -*-
import logging
import re
from collections import defaultdict

from odoo.exceptions import ValidationError, AccessError

from odoo import models, fields, api, _

_logger = logging.getLogger(__name__)

GREEN = '\033[92m'
RESET = '\033[0m'


class EvalSheet(models.Model):
    _name = 'eval.sheet'
    _inherit = ['mail.thread', 'mail.activity.mixin', 'portal.mixin']
    _description = 'Evaluation sheet'

    def action_print_chatter_logs(self, message_type='comment', hours_limit=20):
        from datetime import datetime, timedelta
        model_name = self._name
        cutoff_date = datetime.now() - timedelta(hours=hours_limit)

        for record in self:
            domain = [
                ('model', '=', model_name),
                ('res_id', '=', record.id),
                ('message_type', '=', message_type),
                ('date', '>=', cutoff_date)
            ]
            logs = self.env['mail.message'].search(domain, order='date asc')
            print(f"\n=== Chatter for {model_name} ID {record.name} ===")
            print(f"Domain: {domain}")
            print(f"Total Logs: {len(logs)}")

            for log in logs:
                author = log.author_id.name or 'System'
                print(f"[{log.date.strftime('%Y-%m-%d %H:%M')}] {author}\n→ {log.body}\n")

                for change in log.tracking_value_ids:
                    field = change.field_desc or change.field
                    old = change.old_value_char or change.old_value_text or ''
                    new = change.new_value_char or change.new_value_text or ''
                    print(f"   ↪ Field '{field}' changed from '{old}' to '{new}'")

                    # ✅ Selectively revert 'stage_id' only
                    if change.field.name == 'stage_id':
                        try:
                            record.revert_field_from_log(log.id, change.field.name)
                        except Exception as e:
                            print(f"   ❌ Revert failed: {e}")

    def revert_field_from_log(self, message_id, field_name):
        self.ensure_one()
        msg = self.env['mail.message'].browse(message_id)
        if msg.model != self._name or msg.res_id != self.id:
            raise ValueError("Log does not belong to this record.")

        # ✅ FIXED: use 'field' (string), not 'field_id'
        print(msg.tracking_value_ids.mapped('field').mapped('name'))
        track = msg.tracking_value_ids.filtered(lambda t: t.field.name == field_name)
        if not track:
            raise ValueError(f"No tracking for field '{field_name}'")

        old_val = track.old_value_char or track.old_value_text
        if old_val is None:
            raise ValueError("Old value not found.")

        field_obj = self._fields.get(field_name)
        if field_obj and field_obj.type == 'many2one':
            rel_model = self.env[field_obj.comodel_name]
            rec = rel_model.search([('name', '=', old_val)], limit=1)
            if not rec:
                raise ValueError(f"Cannot find related record '{old_val}' for field '{field_name}'")
            old_val = rec.id

        self.write({field_name: old_val})
        print(f"   ✅ Reverted '{field_name}' to '{old_val}'")

    @api.model
    def action_cleanup_malformed_sequences(self):
        Sequence = self.env['ts.sequence']
        malformed = []
        pattern = re.compile(r'^RITIS\d{2}-(\d{1,3})$')  # Matches client_ref with < 4 digits

        for seq in Sequence.search([]):
            if pattern.match(seq.code):
                malformed.append(seq)

        count = len(malformed)
        if count:
            _logger.info(GREEN + f"💥 Removing {count} malformed sequences..." + RESET)
            for seq in malformed:
                _logger.info(GREEN + f" - Deleted: {seq.code}" + RESET)
                seq.unlink()
        else:
            _logger.info(GREEN + "✅ No malformed sequences found." + RESET)

    @api.model
    def action_check_missing_sequences(self):
        Sequence = self.env['ts.sequence']
        pattern = re.compile(
            r'RITIS?\s+01\s+(?P<year>\d{2})\s+(?P<client_ref>[^\s]+)\s+(?P<sheet_no>\d{3})\s+R\s+(?P<rev_no>\d{2})',
            re.IGNORECASE
        )

        grouped = defaultdict(list)
        for sheet in self.search([]):
            match = pattern.search(sheet.name)
            if not match:
                continue
            year = match.group("year")
            client_ref = match.group("client_ref")
            grouped[(year, client_ref, sheet.company_id.id)].append((sheet, match))
        created = []

        for (year, client_ref, company_id), sheet_matches in grouped.items():
            seq = Sequence.get_sequence_by(
                submit_date=sheet_matches[0][0].submission_date_sales,
                partner_ref=sheet_matches[0][0].client_name.ref if sheet_matches[0][0].client_name.ref else "False",
                company_id=company_id,
            )
            # skip if client_ref is missing or false or have  spaces in between
            if seq:
                continue

            max_sheet = 0
            max_rev = 0

            for sheet, match in sheet_matches:
                try:
                    sheet_no = int(match.group("sheet_no"))
                    rev_no = int(match.group("rev_no"))
                    max_sheet = max(max_sheet, sheet_no)
                    max_rev = max(max_rev, rev_no)
                except Exception:
                    continue

            vals = {
                'submission_date_sales': sheet_matches[0][0].submission_date_sales,
                'client_name': sheet_matches[0][0].client_name.id,
                'company_id': company_id,
            }

            seq_data = Sequence._prepare_sequence(vals)
            if not seq_data:
                continue

            seq_data['number_next'] = max_sheet + 1
            # seq_data['number_next_revision'] = max_rev + 1

            new_seq = Sequence.create(seq_data)
            created.append(f"[Created] {new_seq.code} → number_next={max_sheet + 1}, rev={max_rev + 1}")

        if created:
            _logger.info(GREEN + "===== Created Missing Sequences =====" + RESET)
            for line in created:
                _logger.info(GREEN + line + RESET)
            _logger.info(GREEN + f"======== Total Created: {len(created)} ========" + RESET)
        else:
            _logger.info(GREEN + "✅ All sequences already exist." + RESET)

    def _count_purchase_orders(self):
        for item in self:
            return self.env['purchase.order'].search_count([('e_sheets_id', '=', item.id)]) or 0

    def _count_sales(self):
        for item in self:
            return self.env['sale.order'].search_count([('e_sheets_id', '=', item.id)]) or 0

    def _count_vendor_bills(self):
        for item in self:
            return self.env['account.move'].search_count(
                [('e_sheets_id', '=', item.id), ('move_type', '=', 'in_invoice')]) or 0

    def _count_invoices(self):
        for item in self:
            return self.env['account.move'].search_count(
                [('e_sheets_id', '=', item.id), ('move_type', '=', 'out_invoice')]) or 0

    def _count_payment(self):
        for item in self:
            return self.env['account.payment'].search_count([('e_sheets_id', '=', item.id)]) or 0

    def _count_stock_picking(self):
        for item in self:
            return self.env['stock.picking'].search_count([('e_sheets_id', '=', item.id)]) or 0

    @api.model
    def _create_sequence(self, vals, revision=False):
        seq_vals = self.env['ts.sequence']._prepare_sequence(vals)  # {'client_id': self.client_name.id}
        return self.env["ts.sequence"].create(seq_vals) if seq_vals else False

    def _get_default_stage_id(self):
        return self.env['eval.stage'].search([('sequence', 'in', [0, 1])], limit=1, order='sequence asc')

    @api.model
    def _read_group_stage_ids(self, stages, domain, order):
        return self.env['eval.stage'].search([])

    def _compute_amounts(self):
        """Compute the total amounts of the SO."""
        for sheet in self:
            order_lines = sheet.env['sale.order.line'].search([('order_id', 'in', sheet.sale_ids.ids)])
            q_order_lines = order_lines.filtered(lambda x: not x.display_type and x.state == 'draft')
            s_order_lines = order_lines.filtered(lambda x: not x.display_type and x.state == 'sale')
            sheet.quote_untaxed = sum(q_order_lines.mapped('price_subtotal'))
            sheet.q_amount_tax = sum(q_order_lines.mapped('price_tax'))
            sheet.q_amount_total = sheet.quote_untaxed + sheet.q_amount_tax
            # SALE ORDER
            sheet.sales_untaxed = sum(s_order_lines.mapped('price_subtotal'))
            sheet.s_amount_tax = sum(s_order_lines.mapped('price_tax'))
            sheet.s_amount_total = sheet.sales_untaxed + sheet.s_amount_tax
            # TOTAL SALES
            sheet.total_sales = sheet.s_amount_total + sheet.q_amount_total

    @api.depends('company_id')
    def _compute_user_company_ids(self):
        all_companies = self.env['res.company'].search([])
        for lead in self:
            if not lead.company_id:
                lead.user_company_ids = all_companies
            else:
                lead.user_company_ids = lead.company_id

    @api.depends('user_id')
    def _compute_company_id(self):
        """ Compute company_id coherency. """
        for sheet in self:
            proposal = sheet.company_id
            # propose a new company based on team > user (respecting context) > partner
            if not proposal:
                if sheet.user_id:
                    if self.env.company in sheet.user_id.company_ids:
                        sheet.company_id = self.env.company
                    else:
                        sheet.company_id = sheet.user_id.company_id & self.env.companies
                else:
                    sheet.company_id = False

    def _default_salesperson(self):
        us_id = self.env['res.users'].search([('name', 'ilike', self.account_manager_name)])
        return us_id.id if us_id else self.env.user

    @api.onchange('account_manager_name')
    def _assign_salesperson_if_missing(self):
        for rec in self:
            if rec.account_manager_name:
                rec.salesperson_id = rec.account_manager_name.user_id

    def _compute_latest_sale_create_date(self):
        for rec in self:
            latest_order = self.env['sale.order'].search(
                [('e_sheets_id', '=', rec.id)],
                order='create_date desc',
                limit=1
            )
            rec.latest_sale_create_date = latest_order.create_date if latest_order else False

    name = fields.Char(string="Ritis Ref. No.", default="New", required=True, copy=False)
    is_active = fields.Boolean("Active", default=True)
    lead_id = fields.Many2one("crm.lead", string="Lead")
    company_id = fields.Many2one(
        'res.company', string='Company', index=True, default=lambda self: self.env.company,
        readonly=False, store=True)
    salesperson_id = fields.Many2one('res.users', string='Salesperson', index=True, readonly=False, store=True,
                                     default=lambda self: self.env.user)  # related='lead_id.user_id',
    user_id = fields.Many2one(
        'res.users', string='User',
        default=lambda self: self.env.user,
        domain="['&', ('share', '=', False), ('company_ids', 'in', user_company_ids)]",
        check_company=True, index=True, tracking=True)
    user_company_ids = fields.Many2many(
        'res.company', compute='_compute_user_company_ids',
        help='UX: Limit to lead company or all if no company')
    stage_id = fields.Many2one(
        'eval.stage', string='Stage', index=True, tracking=True, readonly=False, store=True,
        copy=False, ondelete='restrict', default=_get_default_stage_id, group_expand='_read_group_stage_ids')
    color = fields.Integer('Color Index', default=0)
    currency_id = fields.Many2one('res.currency', string='Currency', default=lambda self: self.env.company.currency_id)
    account_manager_name = fields.Many2one('eval.managers', string="Account Manager Name", required=True)
    referrer_name = fields.Char(string="Referred By (Name)")
    region = fields.Char(string="Region")
    project_name = fields.Char(string="Project Name")
    is_revised = fields.Boolean("State", default=False, copy=False)
    submission_date_sales = fields.Date(string="Submission Date (Sales)", store=True, help='Last date',
                                        default=fields.Date.today())
    due_date_pre_sales = fields.Date(string='Due Date (Pre-Sales)', store=True, help='Last date', required=True,
                                     default=fields.Date.today())
    expected_order_date = fields.Date(string='Expected Order Date', store=True, help='Expected Order Date')
    due_date = fields.Date(string='Client Due Date', store=True, help='Client Due Date')

    # Client Details
    client_name = fields.Many2one(
        "res.partner", string="Client Name", required=True,
        domain="[('is_company', '=', True),('company_id', 'in', [allowed_company_ids[0], False])]")
    client_arabic_name = fields.Char(related='client_name.arabic_name', string="Client Arabic Name",
                                     readonly=False)

    client_industry = fields.Char(string="Client's Industry/Business")
    client_industry_id = fields.Many2one('client.industry', string="Client's Industry/Business")
    client_contact_person = fields.Many2one(
        "res.partner", string="Contact Person", required=True,
        domain="[('is_company', '=', False)]")
    client_office_tel = fields.Char(string="Office Tel No.")
    client_office_fax = fields.Char(string="Office Fax No.")
    client_mobile_no = fields.Char(string="Mobile No.", required=True, )
    client_email = fields.Char(string="Email", required=True)

    # Client's Address in Details
    client_street_name = fields.Char(string="Street Name")
    client_postal_address = fields.Char(string="Postal Address")
    client_region = fields.Char(string="Region", required=True)
    client_city = fields.Char(string="City")
    client_zip = fields.Char(string="ZIP")
    client_country = fields.Many2one('res.country', string='Country')
    # Client's Requirements / Products Details
    client_product_ids = fields.One2many('eval.sheet.product', 'eval_sheet_id', string="Products", required=True)
    client_contact_person_position = fields.Char(string="Position", related='client_contact_person.function',
                                                 readonly=False)
    end_user = fields.Char(string="End-User")
    consultant = fields.Char(string="Consultant")
    # Scope
    material_supply = fields.Boolean('Material Supply')
    cable_pulling = fields.Boolean('Cable Pulling')
    installation = fields.Boolean('Installation')
    termination = fields.Boolean('Termination')
    testing = fields.Boolean('Testing & Commissioning')
    training = fields.Boolean('Training')
    e_other = fields.Boolean('Other')
    e_other_description = fields.Text('Description')
    # Project Type
    proj_type = fields.Many2many('eval.project.type', string="Project Type")
    budgetary = fields.Boolean('Budgetary', readonly=False)
    bidding = fields.Boolean('Bidding', readonly=False)
    on_hand = fields.Boolean('On-hand', readonly=False)
    awarded = fields.Boolean('Awarded', readonly=False)
    # requirements
    req_commercial = fields.Boolean('Commercial Proposal')
    req_technical = fields.Boolean('Technical Submittal')
    # List of Competitors
    competitor_ids = fields.Many2many('res.partner', string='Competitors')
    # Client's RFQ / REQ #
    rfq_req_no = fields.Char(string="RFQ/REQ No.")
    # Projects Details & Notes
    note = fields.Html(string='Notes', placeholder="Projects Details & Notes.",
                       help="Filled up by Pre sales , Sales and Manager")
    # counters
    purchases_count = fields.Integer(default=_count_purchase_orders, store=False)
    sales_count = fields.Integer(default=_count_sales, store=False)
    vendor_bills_count = fields.Integer(default=_count_vendor_bills, store=False)
    invoices_count = fields.Integer(default=_count_invoices, store=False)
    payment_count = fields.Integer(default=_count_payment, store=False)
    stock_picking_count = fields.Integer(default=_count_stock_picking, store=False)
    sequence_id = fields.Many2one('ts.sequence', string='Entry Sequence', copy=False)
    is_revision = fields.Boolean('Revision', default=False)
    revision_count = fields.Integer('Revisions', default=1)
    revision_id = fields.Many2one('eval.revision')
    parent_id = fields.Many2one('eval.sheet', string='Revision')
    child_ids = fields.One2many('eval.sheet', 'parent_id', string='Entry Sequence', required=True, copy=False)
    # Sales(Quotations)
    sale_ids = fields.One2many("sale.order", "e_sheets_id", string="Sale Orders",
                               domain="[('state', 'in', ['draft', 'sale'])]")
    sales_done_ids = fields.One2many("sale.order", "e_sheets_id", string="Done Sale Orders",
                                     domain="[('state', 'in', ['done'])]")
    quote_untaxed = fields.Monetary(string="Quoted Amount", compute='_compute_amounts', store=False)
    q_amount_tax = fields.Monetary(string="Taxes", compute='_compute_amounts', store=False)
    q_amount_total = fields.Monetary(string="Total", compute='_compute_amounts', store=False)
    # Sales(DONE)
    sales_untaxed = fields.Monetary(string="Confirmed Sales Amount", compute='_compute_amounts', store=False)
    s_amount_tax = fields.Monetary(string="Taxes", compute='_compute_amounts', store=False)
    s_amount_total = fields.Monetary(string="Total", compute='_compute_amounts', store=False)
    total_sales = fields.Monetary(string="Total Sales", compute='_compute_amounts', store=False)
    #  Other fields
    why_participate = fields.Text(string="WHY TO. PARTICIPATE", required=1)
    suggested_margin = fields.Float(string="SUGGESTED MARGIN % ")

    is_submitted_for_approval = fields.Boolean("Submitted for approval", store=False,
                                               compute="_compute_is_submitted_for_approval")
    issue_date = fields.Date(string="Issue date")
    latest_sale_create_date = fields.Datetime(
        string="Sale Creation Date",
        compute='_compute_latest_sale_create_date',
        store=False
    )
    probability_range_id = fields.Many2one('eval.sheet.probability.range', string='Probability Range')

    @api.constrains('name')
    def _check_unique_name(self):
        for record in self:
            if not record.name or record.name == "New":
                continue  # Skipping check for uninitialized or placeholder names
            if self.search_count([('name', '=', record.name), ('id', '!=', record.id)]) > 0:
                raise ValidationError("Ritis Ref. No. must be unique.")

    def _compute_is_submitted_for_approval(self):
        if self.stage_id and self.stage_id.is_approval_stage == 'approval':
            self.is_submitted_for_approval = True
        else:
            self.is_submitted_for_approval = False

    @api.constrains('proj_type')
    def _check_proj_type(self):
        for record in self:
            if not record.proj_type:
                raise ValidationError("You must select at least one project type.")

    @api.constrains('material_supply', 'installation', 'testing', 'cable_pulling', 'termination', 'training', 'e_other')
    def _check_scope_of_work(self):
        for record in self:
            if not any(getattr(record, field) for field in
                       ['material_supply', 'installation', 'testing', 'cable_pulling', 'termination', 'training',
                        'e_other']):
                raise ValidationError("At least one scope of work option must be selected.")

    def copy(self, default=None):
        default = dict(default or {})
        default.setdefault('name', 'New')  # Always override name
        return super().copy(default)

    def write(self, vals):
        res = super().write(vals)
        if 'salesperson_id' in vals:
            for sheet in self:
                orders = sheet.sale_ids + sheet.sales_done_ids
                for order in orders:
                    if order.user_id != sheet.salesperson_id:
                        # Manually unsubscribe old user if needed
                        if order.user_id and order.user_id.partner_id:
                            order.message_unsubscribe(partner_ids=[order.user_id.partner_id.id])

                        # Now subscribe only if not already subscribed
                        new_partner_id = sheet.salesperson_id.partner_id.id
                        existing_followers = self.env['mail.followers'].search_count([
                            ('res_model', '=', 'sale.order'),
                            ('res_id', '=', order.id),
                            ('partner_id', '=', new_partner_id)
                        ])
                        if not existing_followers:
                            order.message_subscribe(partner_ids=[new_partner_id])

                        # Finally assign user_id without triggering auto-subscribe
                        order.with_context(mail_auto_subscribe_no_notify=True).write({
                            'user_id': sheet.salesperson_id.id
                        })
        return res

    def archive_previous_versions_by_core_segment(self):
        self.ensure_one()
        name = self.name.strip()
        match = re.match(r'^RITIS 01 (\d{2}) (\d{4}) (\d{3}) R (\d+)$', name)
        if not match:
            return

        # Extract core and current revision
        core_segment = f"{match.group(1)} {match.group(2)} {match.group(3)}"  # e.g. '22 0486 003'
        current_revision = int(match.group(4))

        # Search for candidates with same core and active
        domain = [
            ('id', '!=', self.id),
            ('is_active', '=', True),
            ('name', 'ilike', core_segment),
        ]
        candidates = self.search(domain)

        # Get inactive stage once (reuse for all)
        inactive_stage = self.env['eval.stage'].search([('is_inactive_stage', '=', True)], limit=1)

        for rec in candidates:
            rec_name = (rec.name or "").strip()
            other_match = re.match(r'^RITIS 01 \d{2} \d{4} \d{3} R (\d+)$', rec_name)
            if other_match:
                other_revision = int(other_match.group(1))
                if other_revision < current_revision:
                    rec.is_active = False
                    if inactive_stage:
                        rec.stage_id = inactive_stage.id
                    rec.message_post(
                        body=f"Archived automatically due to creation of revision R {current_revision} for the same "
                             f"core segment: {core_segment}."
                    )

    def move_to_stage(self, stage_id: int):
        self.ensure_one()
        self.write({'stage_id': stage_id})

    @api.model
    def create(self, vals):
        group_xml_id = "ts_eval_sheet.group_confirm_eval_sheet_access"
        if self.env.user.has_group(group_xml_id):
            vals = self._assign_sequence(vals)
        result = super(EvalSheet, self).create(vals)
        if result and not self.env.user.has_group(group_xml_id):
            # Notify group members
            group_users = self.env.ref(group_xml_id).users
            for user in group_users:
                self.env['bus.bus']._sendone(
                    user.partner_id, 'simple_notification',
                    {'title': _('Notification'),
                     'message': 'You have approval notification for Eval Sheet %s' % (result.name)}
                )
            for rec in result:
                rec.message_post(
                    body=_("A pre-order has been marked for 'Approval'. Please Approve it after review."),
                    subject=_("Pre-Order Approved"),
                    message_type='notification',
                    partner_ids=[user.partner_id.id for user in group_users],
                )
        if result.name:
            result.archive_previous_versions_by_core_segment()
        return result

    def _assign_sequence(self, vals):
        res_partner = self.env['res.partner'].browse(int(vals.get('client_name')))
        res_ref = res_partner.ref if res_partner.ref else "_______"
        sequence = self.env['ts.sequence'].get_sequence_by(vals.get('submission_date_sales'), res_ref,
                                                           vals.get("company_id"))

        if not vals.get("sequence_id") and not sequence:
            sequence = self._create_sequence(vals)
            vals['name'] = sequence.next_by_id()
        elif len(sequence) > 0:
            vals['name'] = sequence.next_by_id(sheet=self.id)
        vals["sequence_id"] = sequence.id
        return vals

    def action_approve_sheet(self):
        force = self.env.context.get('force_approve', False)
        for rec in self:
            if not rec.sequence_id:
                if force or self.env.user.has_group('ts_eval_sheet.group_confirm_eval_sheet_access'):
                    vals = rec._assign_sequence({
                        'client_name': rec.client_name.id if rec.client_name else None,
                        'submission_date_sales': rec.submission_date_sales,
                        'company_id': rec.company_id.id if rec.company_id else None,
                        'sequence_id': None,
                    })
                    stage_id = self.env['eval.stage'].search([('is_approval_stage', '=', 'approved')], limit=1)
                    rec.write({
                        'name': vals.get('name', 'New'),
                        'sequence_id': vals.get('sequence_id', None),
                        'stage_id': stage_id.id
                    })
                else:
                    stage_id = self.env['eval.stage'].search([('is_approval_stage', '=', 'approval')], limit=1)
                    if rec.stage_id.id == stage_id.id:
                        raise AccessError("You do have Permission for this Action. Please contact Admin/HR.")
                    if not stage_id:
                        raise ValidationError("A stage must be set for approvals first. Please contact Admin/HR.")
                    rec.write({'stage_id': stage_id.id})

    def action_revise(self):
        self.is_revision = True
        new_sheet_stage = self.env['eval.stage'].search([('is_approval_stage', '=', 'approved')], limit=1)
        rec_cp = self.env['eval.sheet'].browse(self.id).copy({
            'name': "New",
            'is_revision': True,
            'parent_id': self.parent_id.id if self.parent_id else self.id,
            'stage_id': new_sheet_stage.id if new_sheet_stage else None,
        })
        if self.parent_id:
            self.parent_id.write({'revision_count': self.parent_id.revision_count + 1, 'child_ids': [(4, rec_cp.id)]})
            self.write({'revision_count': self.parent_id.revision_count, 'child_ids': [(4, rec_cp.id)]})
        else:
            self.write({'revision_count': self.revision_count + 1, 'child_ids': [(4, rec_cp.id)]})
        self.is_revision = False
        self.is_revised = True
        self.stage_id = self.env['eval.stage'].search([('is_revised', '=', True)], limit=1)

        rec_cp.with_context(force_approve=True).action_approve_sheet()

        return {
            'name': _("Copied Sheet"),
            'type': 'ir.actions.act_window',
            'view_mode': 'form',
            'views': [(False, 'form')],
            'res_model': 'eval.sheet',
            'res_id': rec_cp.id,
            'target': 'current',
        }

    def action_create_quotation(self):
        action = self.env['ir.actions.act_window']._for_xml_id("sale.action_quotations")
        action['context'] = dict(self._context, default_e_sheets_id=self.id, default_partner_id=self.client_name.id)
        action['view_mode'] = 'form'
        form_view_ref = self.env.ref('sale.view_order_form', False)
        action['views'] = [(form_view_ref.id, 'form')]
        return action

    # @api.onchange('budgetary', 'bidding', 'on_hand', 'awarded')
    def update_project(self):
        if self.proj_type:
            self.proj_type.write({
                'budgetary': self.budgetary,
                'bidding': self.bidding,
                'on_hand': self.on_hand,
                'awarded': self.awarded,
            })
        else:
            self.proj_type = self.env['eval.project.type'].create({
                'e_sheet_id': self.id,
                'budgetary': self.budgetary,
                'bidding': self.bidding,
                'on_hand': self.on_hand,
                'awarded': self.awarded,
            })

    @api.onchange('client_contact_person')
    def onchange_client_contact(self):
        if self.client_contact_person:
            # self.client_office_tel = self.client_contact_person.phone
            self.client_mobile_no = self.client_contact_person.phone
            self.client_email = self.client_contact_person.email
            self.client_street_name = str(self.client_contact_person.street) + ", " + str(
                self.client_contact_person.street2)
            self.client_postal_address = self.client_contact_person.contact_address
            self.client_region = self.client_contact_person.region
            self.client_city = self.client_contact_person.city
            self.client_zip = self.client_contact_person.zip
            self.client_country = self.client_contact_person.country_id
        else:
            # self.client_office_tel = None
            self.client_mobile_no = None
            self.client_email = None
            self.client_street_name = None
            self.client_postal_address = None
            self.client_region = None
            self.client_city = None
            self.client_zip = None
            self.client_country = None

    @api.onchange('client_name')
    def fill_fields(self):
        self.client_contact_person = None
        # self.client_office_tel = self.client_name.phone
        # self.client_mobile_no = self.client_name.mobile
        # self.client_email = self.client_name.email
        # self.client_street_name = str(self.client_name.street) + ", " + str(self.client_name.street2)
        # self.client_postal_address = self.client_name.contact_address
        # self.client_region = self.client_name.region
        # self.client_city = self.client_name.city
        # self.client_zip = self.client_name.zip
        # self.client_country = self.client_name.country_id

    def action_view_lead(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _("Lead"),
            'res_model': 'crm.lead',
            'view_mode': 'kanban,list,form',
            'domain': [('id', '=', self.lead_id.id)],
            'views': [(self.env.ref('crm.crm_case_list_view_oppor').id, 'list'),
                      (self.env.ref('crm.crm_case_kanban_view_leads').id, 'kanban'),
                      (self.env.ref('crm.crm_lead_view_form').id, 'form')],
        }

    def action_view_pickings(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _("Transfers"),
            'res_model': 'stock.picking',
            'view_mode': 'list,form',
            'domain': [('e_sheets_id', '=', self.id)],
            'views': [(self.env.ref('stock.vpicktree').id, 'list'),
                      (self.env.ref('stock.view_picking_form').id, 'form')],
        }

    def action_view_payments(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _("Account Payments"),
            'res_model': 'account.payment',
            'domain': [('e_sheets_id', '=', self.id)],
            'view_mode': 'list,form',
            'views': [(self.env.ref('account.view_account_payment_tree').id, 'list'),
                      (self.env.ref('account.view_account_payment_form').id, 'form')],
        }

    def action_view_vendor_bills(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _("Vendor Bills"),
            'res_model': 'account.move',
            'view_mode': 'list,form',
            'domain': [('e_sheets_id', '=', self.id), ('move_type', '=', 'in_invoice')],
            'views': [(self.env.ref('account.view_out_invoice_tree').id, 'list'),
                      (self.env.ref('account.view_move_form').id, 'form')],
        }

    def action_view_invoices(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _("Invoices"),
            'res_model': 'account.move',
            'view_mode': 'list,form',
            'domain': [('e_sheets_id', '=', self.id), ('move_type', '=', 'out_invoice')],
            'view_id': False,
            'views': [(self.env.ref('account.view_out_invoice_tree').id, 'list'),
                      (self.env.ref('account.view_move_form').id, 'form')],
        }

    def action_view_sales(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _("Sale Orders"),
            'res_model': 'sale.order',
            'view_mode': 'list,form',
            'domain': [('e_sheets_id', '=', self.id)],
            'views': [(self.env.ref('sale.view_order_tree').id, 'list'),
                      (self.env.ref('sale.view_order_form').id, 'form')],
        }

    def action_view_purchases(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _("Purchase Order"),
            'res_model': 'purchase.order',
            'view_mode': 'list,form',
            'domain': [('e_sheets_id', '=', self.id)],
            'views': [(self.env.ref('purchase.purchase_order_view_tree').id, 'list'),
                      (self.env.ref('purchase.purchase_order_form').id, 'form')],
        }


class Product(models.Model):
    _name = 'eval.sheet.product'
    _description = 'ts_eval_sheet_product'
    rec_name = 'product_id'

    product_id = fields.Many2one('product.product', 'Product')
    details = fields.Char(string="details")
    category = fields.Many2one('eval.category', string="category")
    sub_category = fields.Many2one('eval.category', domain="[('parent_id', '=', category)]", string="Sub Category")
    brands = fields.Many2one('eval.brands', string="brands")
    qty = fields.Char(string="qty")

    eval_sheet_id = fields.Many2one('eval.sheet', string="Eval Sheet")