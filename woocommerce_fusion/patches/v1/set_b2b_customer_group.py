import frappe


def execute():
	"""
	Sales Orders of B2B portal orders are classed under ELLE-Retail, where that group exists. A site
	without it leaves the setting empty, and the Sales Order takes its Customer's group.
	"""
	if not frappe.db.exists("Customer Group", "ELLE-Retail"):
		return

	frappe.db.set_value(
		"WooCommerce Server",
		{"b2b_customer_group": ("is", "not set")},
		"b2b_customer_group",
		"ELLE-Retail",
		update_modified=False,
	)
