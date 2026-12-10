from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from woocommerce_fusion.patches.v1 import apply_pricing_rules_on_b2b_sales_orders as b2b_patch

PATCH_MODULE = "woocommerce_fusion.patches.v1.apply_pricing_rules_on_b2b_sales_orders"


class TestB2BPricingRulePatchLeavesWebOrdersAlone(IntegrationTestCase):
	"""
	ERPNext keeps no record of how an order was created, so the patch asks WooCommerce: only an order
	that came through the B2B portal is changed, and a web (B2C) order is never touched
	"""

	def setUp(self):
		server = frappe._dict(b2b_portal_created_via="b2b-portal")
		for target, kwargs in (
			("woocommerce_fusion.tasks.sync_sales_orders.frappe.get_cached_doc", {"return_value": server}),
			(f"{PATCH_MODULE}.frappe.db.get_value", {"return_value": ("patch-test-server", "5119")}),
			(f"{PATCH_MODULE}.frappe.log_error", {}),
		):
			patcher = patch(target, **kwargs)
			setattr(self, target.rsplit(".", 1)[-1], patcher.start())
			self.addCleanup(patcher.stop)

	def wc_order(self, created_via):
		return frappe._dict(woocommerce_server="patch-test-server", created_via=created_via)

	def run_patch(self, wc_order=None, error=None):
		with (
			patch(f"{PATCH_MODULE}.get_undiscounted_b2b_sales_orders", return_value=["WEB1-005119"]),
			patch(f"{PATCH_MODULE}.frappe.get_doc", return_value=wc_order, side_effect=error) as get_doc,
			patch(f"{PATCH_MODULE}.apply_pricing_rules") as apply_pricing_rules,
		):
			b2b_patch.execute()
		get_doc.assert_called_once_with("WooCommerce Order", "patch-test-server~5119")
		return apply_pricing_rules

	def test_a_b2b_portal_order_is_fixed(self):
		self.run_patch(self.wc_order("b2b-portal")).assert_called_once_with("WEB1-005119")

	def test_a_web_order_is_left_alone(self):
		self.run_patch(self.wc_order("checkout")).assert_not_called()

	def test_an_order_woocommerce_cannot_confirm_is_left_alone_and_logged(self):
		self.run_patch(error=Exception("WooCommerce is down")).assert_not_called()
		self.log_error.assert_called_once()
