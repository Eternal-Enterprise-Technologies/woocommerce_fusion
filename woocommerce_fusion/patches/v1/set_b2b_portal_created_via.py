import frappe


def execute():
	"""
	Existing WooCommerce Servers get the field empty, which would turn B2B portal handling off: give
	them the same "b2b-portal" default a new server starts with
	"""
	frappe.db.set_value(
		"WooCommerce Server",
		{"b2b_portal_created_via": ("is", "not set")},
		"b2b_portal_created_via",
		"b2b-portal",
		update_modified=False,
	)
