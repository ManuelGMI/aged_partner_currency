# -*- coding: utf-8 -*-
from odoo import models, api, fields, _
from odoo.tools.misc import formatLang
import copy


class AgedPartnerBalanceCustomHandler(models.AbstractModel):
    _inherit = 'account.aged.partner.balance.report.handler'

    def _custom_line_postprocessor(self, report, options, lines):
        # ---- FORCE CHILD LINES TO LOAD IN FIRST RENDER ----
        options = dict(options)  # avoid mutating original
        options['unfold_all'] = True

        # 1. Standard Odoo processing
        lines = super()._custom_line_postprocessor(report, options, lines)

        col_map = {col['expression_label']: i for i, col in
                   enumerate(options['columns'])}
        total_index = col_map.get('total', -1)
        period_indices = [
            i for i, col in enumerate(options['columns'])
            if col['expression_label'].startswith('period')
        ]

        partner_line_map = {}
        company_currency = self.env.company.currency_id

        # Determine report type and sign
        report_type = report.filter_account_type
        if report_type == 'receivable':
            target_account_types = ('asset_receivable',)
            sign = 1
        elif report_type == 'payable':
            target_account_types = ('liability_payable',)
            sign = -1
        else:
            target_account_types = ('asset_receivable', 'liability_payable')
            sign = 1

        # --- PASS 1: Identify Partners and Format Visible Invoice Lines ---
        partner_ids_to_process = set()

        for line in lines:
            res_model, res_id = report._get_model_info_from_id(line['id'])

            if res_model == 'res.partner':
                partner_line_map[res_id] = line
                partner_ids_to_process.add(res_id)

            elif res_model == 'account.move.line':
                parent_id = line.get('parent_id')
                if parent_id:
                    p_model, p_id = report._get_model_info_from_id(parent_id)
                    if p_model == 'res.partner':
                        partner_ids_to_process.add(p_id)

                aml = self.env['account.move.line'].browse(res_id)
                currency = aml.currency_id
                if currency and currency != company_currency:
                    foreign_amount = aml.amount_residual_currency * sign
                    formatted = '' if currency.is_zero(
                        foreign_amount) else formatLang(
                        self.env, foreign_amount, currency_obj=currency
                    )

                    if total_index != -1:
                        line['columns'][total_index].update({
                            'name': formatted,
                            'no_format': foreign_amount
                        })

                    for p_idx in period_indices:
                        current_val = line['columns'][p_idx].get('no_format', 0)
                        if current_val != 0:
                            line['columns'][p_idx].update({
                                'name': formatted,
                                'no_format': foreign_amount
                            })
                        else:
                            line['columns'][p_idx]['name'] = ''

        # --- PASS 2: Reliable Calculation for Partner Totals per Period ---
        partner_company_totals = {}
        partner_foreign_totals = {}

        if partner_ids_to_process:
            date_to = fields.Date.from_string(options['date']['date_to'])
            interval = options.get('aging_interval', 30)
            aging_based_on = options.get('aging_based_on',
                                         'base_on_maturity_date')

            amls = self.env['account.move.line'].search([
                ('partner_id', 'in', list(partner_ids_to_process)),
                ('account_id.account_type', 'in', target_account_types),
                ('parent_state', '=', 'posted'),
                ('reconciled', '=', False),
                ('date', '<=', date_to)
            ])

            partner_buckets = {}

            for aml in amls:
                pid = aml.partner_id.id
                ref_date = aml.date_maturity if aging_based_on == 'base_on_maturity_date' else aml.invoice_date
                ref_date = ref_date or aml.date
                days = (date_to - ref_date).days

                if days <= 0:
                    bucket_idx = 0
                else:
                    bucket_idx = ((days - 1) // interval) + 1

                if bucket_idx >= len(period_indices):
                    bucket_idx = len(period_indices) - 1

                partner_buckets.setdefault(pid, {})
                partner_company_totals.setdefault(pid, {'total': 0.0})
                partner_buckets[pid].setdefault(bucket_idx,
                                                {'company': 0.0, 'foreign': {}})

                partner_buckets[pid][bucket_idx][
                    'company'] += aml.amount_residual * sign

                if aml.currency_id and aml.currency_id != company_currency:
                    amount_foreign = aml.amount_residual_currency * sign
                    cur_id = aml.currency_id.id
                    partner_buckets[pid][bucket_idx]['foreign'][cur_id] = (
                            partner_buckets[pid][bucket_idx]['foreign'].get(
                                cur_id, 0.0)
                            + amount_foreign
                    )
                else:
                    amount_company = aml.amount_residual * sign
                    partner_company_totals[pid][bucket_idx] = (
                            partner_company_totals[pid].get(bucket_idx, 0.0)
                            + amount_company
                    )
                    partner_company_totals[pid]['total'] += amount_company

            # --- UPDATE PARTNER LINES ---
            for pid, line in partner_line_map.items():
                buckets = partner_buckets.get(pid, {})
                partner_foreign_totals[pid] = {'total': 0.0}
                total_foreign = {}

                for i, p_idx in enumerate(period_indices):
                    bucket = buckets.get(i, {})
                    foreign_map = bucket.get('foreign', {})

                    for cur_id, val in foreign_map.items():
                        total_foreign[cur_id] = total_foreign.get(cur_id,
                                                                  0.0) + val

                    if len(foreign_map) == 1:
                        cur_id = list(foreign_map.keys())[0]
                        val = foreign_map[cur_id]
                        currency = self.env['res.currency'].browse(cur_id)
                        line['columns'][p_idx]['name'] = formatLang(
                            self.env, val, currency_obj=currency
                        )
                        partner_foreign_totals[pid][i] = {
                            'val': val, 'currency': currency
                        }

                if len(total_foreign) == 1:
                    cur_id = list(total_foreign.keys())[0]
                    val = total_foreign[cur_id]
                    currency = self.env['res.currency'].browse(cur_id)
                    line['columns'][total_index]['name'] = formatLang(
                        self.env, val, currency_obj=currency
                    )
                    partner_foreign_totals[pid]['total'] = {
                        'val': val, 'currency': currency
                    }

        # --- PASS 3: Inject Extra Total Line ---
        final_lines = []

        def update_line_with_foreign_totals(line, pid):
            foreign_data = partner_foreign_totals.get(pid, {})
            if not foreign_data.get('total'):
                return

            for i, p_idx in enumerate(period_indices):
                data = foreign_data.get(i)
                if data:
                    line['columns'][p_idx]['name'] = formatLang(
                        self.env, data['val'], currency_obj=data['currency']
                    )
                    line['columns'][p_idx]['no_format'] = data['val']

            total_data = foreign_data.get('total')
            if total_data:
                line['columns'][total_index]['name'] = formatLang(
                    self.env, total_data['val'],
                    currency_obj=total_data['currency']
                )
                line['columns'][total_index]['no_format'] = total_data['val']

            line['name'] = 'Total'

        def create_company_total_line(template_line, pid,
                                      is_parent_template=False):
            extra_line = copy.deepcopy(template_line)
            parent_id = template_line[
                'id'] if is_parent_template else template_line.get('parent_id')

            new_id = report._get_generic_line_id(
                'company', None, parent_line_id=parent_id, markup='total'
            )

            comp_totals = partner_company_totals.get(pid, {})

            for col in extra_line['columns']:
                col['name'] = ''
                col['no_format'] = None

            for i, p_idx in enumerate(period_indices):
                val = comp_totals.get(i, 0.0)
                if not company_currency.is_zero(val):
                    extra_line['columns'][p_idx]['name'] = formatLang(
                        self.env, val, currency_obj=company_currency
                    )
                    extra_line['columns'][p_idx]['no_format'] = val

            total_val = comp_totals.get('total', 0.0)
            if not company_currency.is_zero(total_val):
                extra_line['columns'][total_index]['name'] = formatLang(
                    self.env, total_val, currency_obj=company_currency
                )
                extra_line['columns'][total_index]['no_format'] = total_val

            extra_line.update({
                'id': new_id,
                'name': _('Total in Company Currency'),
                'level': template_line['level'] + (
                    1 if is_parent_template else 0),
                'parent_id': parent_id,
                'unfoldable': False,
                'unfolded': False,
                'caret_options': None,
            })
            return extra_line

        for i, line in enumerate(lines):
            markup = report._get_markup(line['id'])

            # ---- HARD REMOVE GRAND TOTAL ----
            if markup == 'total' and not line.get('parent_id'):
                continue

            final_lines.append(line)

            res_model, res_id = report._get_model_info_from_id(line['id'])

            parent_id = line.get('parent_id')
            if parent_id:
                is_last_child = (
                        i + 1 >= len(lines) or lines[i + 1].get(
                    'parent_id') != parent_id
                )
                if is_last_child:
                    p_model, p_id = report._get_model_info_from_id(parent_id)
                    if p_model == 'res.partner':
                        final_lines.append(
                            create_company_total_line(line, p_id, False)
                        )

        # ---- FINAL ABSOLUTE KILL OF GRAND TOTAL LINE ----
        # For English and Spanish Language the total aged  is removed if any new language need to remove ,
        # add or l['name'].startswith() in startswith give that language total name.
        # final_lines = [
        #     l for l in final_lines
        #     if not (
        #             l.get('name') and (
        #             l['name'].startswith('Total Aged')
        #             or l['name'].startswith('Total Cuentas')
        #     )
        #     )
        # ]
        clean_lines = []
        for l in final_lines:
            markup = report._get_markup(l['id'])

            # remove report grand total
            if markup == 'total' and not l.get('parent_id'):
                continue

            # also safeguard account.report.line totals
            parent_id = l.get('parent_id')
            if parent_id:
                model, _id = report._get_model_info_from_id(parent_id)
                if markup == 'total' and model == 'account.report.line':
                    continue

            clean_lines.append(l)

        final_lines = clean_lines

        return final_lines
