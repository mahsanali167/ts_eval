# -*- coding: utf-8 -*-
import logging
from datetime import date, datetime

from odoo import fields, models, api, _

_logger = logging.getLogger(__name__)


class TsSequence(models.Model):
    """ Sequence model.

        The sequence model allows to define and use so-called sequence objects.
        Such objects are used to generate unique identifiers in a transaction-safe
        way.

        """
    _name = 'ts.sequence'
    _description = 'Eval Sheets Sequence'
    _order = 'name'

    def _update_nogap(self, revision=None):
        if not revision:
            number_next = self.number_next
            self.write({'number_next': (number_next + self.number_increment)})
            return number_next
        # if self.child_id:
        #     number_next_rev = self.child_id.number_next
        #     self.child_id.write({'number_next': (number_next_rev + self.child_id.number_increment)})
        #     return number_next_rev
        return 0

    def _next(self, sheet=None):
        number_next = self._update_nogap(revision=sheet.is_revision)
        return self.get_next_char(number_next, sheet=sheet) or False

    @api.model
    def _prepare_sequence(self, vals):
        submit_date = vals.get('submission_date_sales')
        if type(submit_date) is str:
            submit_date = datetime.strptime(submit_date, "%Y-%m-%d").strftime("%y")
        else:
            submit_date = submit_date.strftime("%y")
        year = submit_date or date.today().strftime("%y")
        client = self.env['res.partner'].browse(int(vals.get('client_name')))
        if client and year:
            prefix = "RITIS 01 %s %s " % (year, str(client.ref or 0).zfill(4))
            # 'implementation': 'no_gap',
            seq_vals = {
                'name': _('RITIS of %s-%s') % (year, client.ref),
                'code': 'RITIS%s-%s' % (year, client.ref),
                'prefix': prefix,
                'suffix': ' R ',
                'padding': 3,
                'rev_padding': 2,
                'company_id': vals.get("company_id") or self.env.company.id
            }
            return seq_vals
        return False

    name = fields.Char(required=True)
    code = fields.Char(string='Sequence Code')
    active = fields.Boolean(default=True)
    prefix = fields.Char(help="Prefix value of the record for the sequence", trim=False)
    suffix = fields.Char(help="Suffix value of the record for the sequence", trim=False)
    number_next = fields.Integer(string='Next Number', required=True, default=1, help="Next number of this sequence")
    number_increment = fields.Integer(string='Step', required=True, default=1)
    padding = fields.Integer(string='Sequence Size', required=True, default=0)
    rev_padding = fields.Integer(string='Rev Sequence Size', required=True, default=0)
    company_id = fields.Many2one('res.company', string='Company', default=lambda s: s.env.company)
    number_next_revision = fields.Integer(string='Next Revision', default=1)
    child_id = fields.Many2one('ts.sequence', string='Revision')

    def get_next_char(self, number_next, sheet=None):
        if not sheet.is_revision:
            return self.prefix + '%%0%sd' % self.padding % number_next + self.suffix + '%%0%sd' % self.rev_padding % 0
        # sequence = self.prefix + '%%0%sd' % self.padding % (self.number_next - 1)
        if sheet.parent_id:
            sequence = sheet.parent_id.name.split(" R ")[0]
            count = sheet.parent_id.revision_count
        else:
            sequence = sheet.name.split(" R ")[0]
            count = sheet.revision_count
        return sequence + self.suffix + '%%0%sd' % self.rev_padding % count

    @api.model
    def next_by_id(self, sheet=None):
        return self._next(sheet=self.env['eval.sheet'].browse(sheet))

    @api.model
    def next_by_code(self, sequence_code, sequence_date=None):
        self.check_access_rights('read')
        company_id = self.env.company.id
        seq_ids = self.search([('code', '=', sequence_code), ('company_id', 'in', [company_id, False])],
                              order='company_id')
        if not seq_ids:
            _logger.debug(
                "No ts.sequence has been found for code '%s'. Please make sure a sequence is set for current company."
                % sequence_code
            )
            return False
        seq_id = seq_ids[0]
        return seq_id._next()

    @api.model
    def get_sequence_by(self, submit_date, partner_ref: str = "_______", company_id: int = None):
        if type(submit_date) is str:
            submit_date = datetime.strptime(submit_date, "%Y-%m-%d").strftime("%y")
        else:
            submit_date = submit_date.strftime("%y")
        year = submit_date or date.today().strftime("%y")
        domain = [('code', '=', 'RITIS%s-%s' % (year, partner_ref)),
                  ('company_id', '=', company_id or self.env.company.id),]
        return self.search(domain)
