from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from woocommerce_fusion.patches.v1 import apply_pricing_rules_on_b2b_sales_orders as b2b_patch

PATCH_MODULE = "woocommerce_fusion.patches.v1.apply_pricing_rules_on_b2b_sales_orders"


class TestB2BPricingRulePatchLeavesWebOrdersAlone(IntegrationTestCase):
	"""
	Only the Sales Orders of a WooCommerce Server ticked as the B2B Portal Server are changed: a web
	(B2C) store's orders are never looked at
	"""

	def test_without_a_b2b_server_no_sales_order_is_read(self):
		with (
			patch(f"{PATCH_MODULE}.frappe.get_all", return_value=[]) as get_all,
			patch(f"{PATCH_MODULE}.undiscounted_sales_orders_of") as query,
		):
			self.assertEqual(b2b_patch.get_undiscounted_b2b_sales_orders(), [])
		get_all.assert_called_once_with(
			"WooCommerce Server", filters={"is_b2b_portal_server": 1}, pluck="name"
		)
		query.assert_not_called()

	def test_only_the_b2b_servers_sales_orders_are_read(self):
		with (
			patch(f"{PATCH_MODULE}.frappe.get_all", return_value=["b2b.example.com"]),
			patch(f"{PATCH_MODULE}.undiscounted_sales_orders_of") as query,
		):
			b2b_patch.get_undiscounted_b2b_sales_orders()
		query.assert_called_once_with(["b2b.example.com"])
		self.assertIn(
			"`woocommerce_server` IN ('b2b.example.com')",
			str(b2b_patch.undiscounted_sales_orders_of(["b2b.example.com"])),
		)

	def test_an_order_that_fails_does_not_stop_the_rest(self):
		with (
			patch(f"{PATCH_MODULE}.get_undiscounted_b2b_sales_orders", return_value=["SO-1", "SO-2"]),
			patch(f"{PATCH_MODULE}.apply_pricing_rules", side_effect=[Exception("locked"), None]) as apply,
			patch(f"{PATCH_MODULE}.frappe.log_error") as log_error,
		):
			b2b_patch.execute()
		self.assertEqual([call.args[0] for call in apply.call_args_list], ["SO-1", "SO-2"])
		log_error.assert_called_once()
