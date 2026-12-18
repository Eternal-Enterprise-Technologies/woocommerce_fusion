import frappe

ERROR_TITLE = "WooCommerce B2B Pricing Rule Patch"


def execute():
	"""
	B2B portal Sales Orders were synced with the portal's price as the Rate and no Price List Rate, so
	the Pricing Rule they matched had nothing to discount. Give those lines the price as their Price
	List Rate and save, so the rule takes its discount off. A submitted order is cancelled and amended;
	one already delivered, billed or paid is left alone and logged, for fixing by hand.

	Only the orders of a WooCommerce Server ticked as the B2B Portal Server are changed: a web (B2C)
	store's orders are never touched. Run it again by hand once the B2B server is ticked.
	"""
	for name in get_undiscounted_b2b_sales_orders():
		frappe.db.savepoint("b2b_pricing_rule")
		try:
			apply_pricing_rules(name)
		except Exception:
			frappe.db.rollback(save_point="b2b_pricing_rule")
			frappe.log_error(ERROR_TITLE, f"Sales Order {name}\n\n{frappe.get_traceback()}")


def get_undiscounted_b2b_sales_orders() -> list[str]:
	"""
	Sales Orders of a B2B Portal Server, not cancelled, with a line that matched a Pricing Rule but
	has no Price List Rate for it to discount
	"""
	b2b_servers = frappe.get_all("WooCommerce Server", filters={"is_b2b_portal_server": 1}, pluck="name")
	if not b2b_servers:
		return []
	return undiscounted_sales_orders_of(b2b_servers).run(pluck=True)


def undiscounted_sales_orders_of(woocommerce_servers: list[str]):
	so = frappe.qb.DocType("Sales Order")
	so_item = frappe.qb.DocType("Sales Order Item")
	return (
		frappe.qb.from_(so)
		.join(so_item)
		.on(so_item.parent == so.name)
		.select(so.name)
		.distinct()
		.where(
			so.woocommerce_server.isin(woocommerce_servers) & (so.docstatus < 2) & is_undiscounted(so_item)
		)
		.orderby(so.creation)
	)


def is_undiscounted(so_item):
	return (
		(so_item.price_list_rate == 0)
		& (so_item.rate > 0)
		& so_item.pricing_rules.isnotnull()
		& (so_item.pricing_rules != "")
	)


def apply_pricing_rules(name: str) -> None:
	sales_order = frappe.get_doc("Sales Order", name)
	if sales_order.docstatus == 1:
		if reason := get_reason_to_leave_alone(sales_order):
			frappe.log_error(
				ERROR_TITLE,
				f"Sales Order {name} still lacks its B2B Pricing Rule discount: {reason}. Amend it by hand.",
			)
			return
		sales_order = cancel_and_amend(sales_order)

	for item in sales_order.items:
		if not item.price_list_rate and item.rate and item.pricing_rules:
			item.price_list_rate = item.rate

	keep_woocommerce_out(sales_order)
	sales_order.flags.ignore_mandatory = True
	if sales_order.is_new():
		sales_order.insert()
		sales_order.submit()
	else:
		sales_order.save()


def get_reason_to_leave_alone(sales_order) -> str | None:
	if sales_order.per_delivered:
		return "it is delivered"
	if sales_order.per_billed:
		return "it is billed"
	if sales_order.woocommerce_payment_entry or sales_order.advance_paid:
		return "it has a payment against it"
	return None


def cancel_and_amend(sales_order):
	keep_woocommerce_out(sales_order)
	sales_order.cancel()

	amended = frappe.copy_doc(sales_order)
	amended.amended_from = sales_order.name
	amended.status = "Draft"
	return amended


def keep_woocommerce_out(sales_order) -> None:
	"""The WooCommerce order is already right: nothing here may push a status or line change to it"""
	sales_order.flags.created_by_sync = True
	sales_order.flags.skip_woocommerce_status_sync = True
