# -*- coding: utf-8 -*-
from odoo import api, fields, models, _


class PurchaseOrder(models.Model):
    _inherit = "purchase.order"

    global_discount = fields.Float(string="Global Discount (%)", default=0.0)
    total_discount_amount = fields.Monetary(string="Discount",
                                            compute="_compute_total_discount_amount",
                                            store=True)
    total_discount_amount_display = fields.Monetary(string="Discount",
                                                    compute="_compute_total_discount_amount",
                                                    store=True)

    total_amount_untaxed = fields.Monetary(string='Untaxed Amount', store=True,
                                           readonly=True,
                                           compute="_compute_total_amount_untaxed")

    discount_tax_totals = fields.Binary(compute='_compute_discount_tax_totals',
                                        exportable=False)

    @api.depends('order_line.price_subtotal', 'order_line.price_total',
                 'global_discount')
    def _compute_total_discount_amount(self):
        for order in self:
            total_discount = 0.0
            for line in order.order_line:
                # Calculate discount amount for each line
                # Price unit * quantity * discount / 100
                discount_amount = line.price_unit * line.product_qty * (
                        line.discount / 100.0)
                total_discount += discount_amount
            order.total_discount_amount = total_discount
            order.total_discount_amount_display = -total_discount

    @api.depends('amount_untaxed', 'total_discount_amount')
    def _compute_total_amount_untaxed(self):
        for order in self:
            order.total_amount_untaxed = order.amount_untaxed + order.total_discount_amount

    @api.depends(
        'tax_totals',
        'total_discount_amount',
        'total_amount_untaxed'
    )
    @api.depends_context('lang')
    def _compute_discount_tax_totals(self):
        for order in self:
            totals = dict(order.tax_totals) if order.tax_totals else {}

            if order.total_discount_amount != 0 and 'subtotals' in totals:
                new_subtotals = []
                for subtotal in totals['subtotals']:
                    if subtotal['name'] == _('Untaxed Amount'):
                        subtotal['name'] = _('Discounted Amount')
                    new_subtotals.append(subtotal)

                totals['subtotals'] = new_subtotals

                if 'groups_by_subtotal' in totals:
                    new_groups = {}
                    for key, val in totals['groups_by_subtotal'].items():
                        if key == _('Untaxed Amount'):
                            new_groups[_('Discounted Amount')] = val
                        else:
                            new_groups[key] = val
                    totals['groups_by_subtotal'] = new_groups

            order.discount_tax_totals = totals

    @api.model_create_multi
    def create(self, vals_list):
        # Create the purchase orders first
        orders = super().create(vals_list)
        for order in orders:
            # Check if global_discount was provided during creation
            if order.global_discount:
                # Apply the discount to all lines created with the order
                order.order_line.write({"discount": order.global_discount})
        return orders

    def write(self, vals):
        data = super().write(vals)
        # Check if the global_discount field is being updated
        if "global_discount" in vals:
            for order in self:
                # Update all existing lines with the new discount
                order.order_line.write({"discount": order.global_discount})
        return data
