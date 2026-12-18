import json
import unittest
from unittest.mock import Mock, call, patch

import frappe
from erpnext import get_default_company
from erpnext.selling.doctype.sales_order.sales_order import SalesOrder
from frappe.tests import IntegrationTestCase

from woocommerce_fusion.tasks.sync_sales_orders import (
	SynchroniseSalesOrder,
	encode_line_item_meta_display_values,
	enqueue_woocommerce_order_sync,
	find_b2b_portal_customer,
	find_customer_by_email_domain,
	find_customer_by_phone,
	find_existing_contact,
	find_existing_customer,
	get_customer_selling_price_list,
	get_woocommerce_line_price,
	is_b2b_portal_order,
	prices_include_tax,
	sync_woocommerce_order_and_notify,
)
from woocommerce_fusion.woocommerce.woocommerce_api import (
	generate_woocommerce_record_name_from_domain_and_id,
)

default_company = get_default_company()
default_bank = "Test Bank"
default_bank_account = "Checking Account"


@patch("woocommerce_fusion.tasks.sync_sales_orders.frappe.get_cached_doc")
class TestWooCommerceSync(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()  # important to call super() methods when extending TestCase.
		customer = create_customer()
		create_contact(customer)

	@patch.object(SynchroniseSalesOrder, "update_sales_order")
	def test_sync_sales_order_should_update_sales_order_if_so_is_older(
		self, mock_update_sales_order, mock_get_wc_servers
	):
		"""
		Test that the 'sync_sales_orders' function should update the sales order
		if the sales order is older than the corresponding WooCommerce order
		"""
		# Initialise class
		sync = SynchroniseSalesOrder()

		woocommerce_server = "site1.example.com"
		woocommerce_id = 1

		# Create dummy Sales Order
		sales_order = frappe.get_doc({"doctype": "Sales Order"})
		sales_order.name = "SO-0001"
		sales_order.woocommerce_server = woocommerce_server
		sales_order.woocommerce_id = woocommerce_id
		sales_order.modified = "2023-01-01"
		sync.sales_order = sales_order

		# Create dummy WooCommerce Order
		wc_order = frappe.get_doc({"doctype": "WooCommerce Order"})
		wc_order.woocommerce_server = woocommerce_server
		wc_order.id = woocommerce_id
		wc_order.name = generate_woocommerce_record_name_from_domain_and_id(
			woocommerce_server, woocommerce_id
		)
		wc_order.woocommerce_date_modified = "2023-12-31"
		sync.woocommerce_order = wc_order

		# Call the method under test
		sync.sync_wc_order_with_erpnext_order()

		# Assert that the sales order need to be updated
		mock_update_sales_order.assert_called_once_with(wc_order, sales_order)

	@patch.object(SynchroniseSalesOrder, "create_and_link_payment_entry")
	@patch.object(SynchroniseSalesOrder, "update_woocommerce_order")
	def test_sync_sales_order_should_update_wc_order_if_so_is_newer(
		self,
		mock_update_woocommerce_order,
		mock_create_and_link_payment_entry,
		mock_get_wc_servers,
	):
		"""
		Test that the 'sync_sales_order' function should update the WooCommerce order
		if the sales order is newer than the corresponding WooCommerce order
		"""
		# Initialise class
		sync = SynchroniseSalesOrder()

		woocommerce_server = "site1.example.com"
		woocommerce_id = 1

		# Create dummy Sales Order
		sales_order = frappe._dict()
		sales_order.name = "SO-0001"
		sales_order.woocommerce_server = woocommerce_server
		sales_order.woocommerce_id = woocommerce_id
		sales_order.modified = "2023-12-25"
		sales_order.docstatus = 1
		sales_order.reload = Mock()
		sales_order.save = Mock()
		sync.sales_order = sales_order

		# Create dummy WooCommerce Order
		wc_order = frappe.get_doc({"doctype": "WooCommerce Order"})
		wc_order.woocommerce_server = woocommerce_server
		wc_order.id = woocommerce_id
		wc_order.name = generate_woocommerce_record_name_from_domain_and_id(
			woocommerce_server, woocommerce_id
		)
		wc_order.woocommerce_date_modified = "2023-01-01"
		sync.woocommerce_order = wc_order

		# Call the method under test
		sync.sync_wc_order_with_erpnext_order()

		# Assert that the sales order need to be updated
		mock_update_woocommerce_order.assert_called_once_with(wc_order, sales_order)

	@patch.object(SynchroniseSalesOrder, "create_sales_order")
	def test_sync_sales_order_should_create_so_if_no_so(self, mock_create_sales_order, mock_get_wc_servers):
		"""
		Test that the 'sync_sales_order' function should create a Sales Order if
		there are no corresponding Sales orders
		"""
		# Initialise class
		sync = SynchroniseSalesOrder()

		woocommerce_server = "site1.example.com"
		woocommerce_id = 1

		# Create dummy WooCommerce Order
		wc_order = frappe.get_doc({"doctype": "WooCommerce Order"})
		wc_order.woocommerce_server = woocommerce_server
		wc_order.id = woocommerce_id
		wc_order.name = generate_woocommerce_record_name_from_domain_and_id(
			woocommerce_server, woocommerce_id
		)
		sync.woocommerce_order = wc_order

		# Call the method under test
		sync.sync_wc_order_with_erpnext_order()

		# Assert that the sales order need to be created
		mock_create_sales_order.assert_called_once()
		self.assertEqual(mock_create_sales_order.call_args.args[0], wc_order)

	@patch("woocommerce_fusion.tasks.sync_sales_orders.frappe.new_doc")
	def test_successful_payment_entry_creation(self, mock_frappe_new_doc, mock_get_wc_servers):
		# Initialise class
		sync = SynchroniseSalesOrder()

		# Arrange
		wc_order = frappe._dict(
			{
				"payment_method": "PayPal",
				"date_paid": "2023-01-01",
				"name": "wc_order_1",
				"payment_method_title": "PayPal",
				"total": 100,
			}
		)

		mock_sales_order = frappe._dict(
			woocommerce_server="example.com",
			woocommerce_payment_entry=None,
			customer="customer_1",
			grand_total=100,
			name="SO-0001",
			docstatus=1,
			per_billed=0,
		)

		mock_get_wc_servers.return_value = frappe._dict(
			enable_payments_sync=1,
			woocommerce_server_url="http://example.com",
			payment_method_bank_account_mapping=json.dumps({"PayPal": "Bank Account"}),
			payment_method_gl_account_mapping=json.dumps({"PayPal": "GL Account"}),
		)

		# Act
		sync.create_and_link_payment_entry(wc_order, mock_sales_order)

		# Assert
		self.assertIsNotNone(mock_sales_order.woocommerce_payment_entry)
		mock_frappe_new_doc.assert_called_once_with("Payment Entry")

	@patch("woocommerce_fusion.tasks.sync_sales_orders.frappe.new_doc")
	def test_that_no_payment_entry_is_created_when_mapping_is_null(
		self, mock_frappe_new_doc, mock_get_wc_servers
	):
		# Arrange
		sync = SynchroniseSalesOrder()
		wc_order = frappe._dict(
			{
				"payment_method": "EFT",
				"date_paid": "2023-01-01",
				"name": "wc_order_1",
				"payment_method_title": "EFT",
			}
		)

		mock_sales_order = frappe._dict(
			woocommerce_server="example.com",
			woocommerce_payment_entry=None,
			customer="customer_1",
			grand_total=100,
			name="SO-0001",
			docstatus=1,
			per_billed=0,
		)

		mock_get_wc_servers.return_value = frappe._dict(
			enable_payments_sync=1,
			woocommerce_server_url="http://example.com",
			payment_method_bank_account_mapping=json.dumps({"EFT": None}),
			payment_method_gl_account_mapping=json.dumps({"EFT": None}),
		)

		# Act
		sync.create_and_link_payment_entry(wc_order, mock_sales_order)

		# Assert
		self.assertIsNone(mock_sales_order.woocommerce_payment_entry)
		mock_frappe_new_doc.assert_not_called()

	@patch("woocommerce_fusion.tasks.sync_sales_orders.frappe.new_doc")
	@patch("woocommerce_fusion.tasks.sync_sales_orders.frappe.get_all")
	def test_payment_entry_created_with_sales_invoice_as_reference(
		self, mock_frappe_get_all, mock_frappe_new_doc, mock_get_wc_servers
	):
		"""
		Test that the created Payment Entry's reference is set to the linked Sales Invoice when
		a Sales Invoice is already created for the Sales Order
		"""
		# Initialise class
		sync = SynchroniseSalesOrder()

		# Arrange
		wc_order = frappe._dict(
			{
				"payment_method": "PayPal",
				"date_paid": "2023-01-01",
				"name": "wc_order_1",
				"payment_method_title": "PayPal",
				"total": 100,
			}
		)

		mock_sales_order = frappe._dict(
			woocommerce_server="example.com",
			woocommerce_payment_entry=None,
			customer="customer_1",
			grand_total=100,
			name="SO-0001",
			docstatus=1,
			per_billed=1,
		)

		mock_sales_invoice_item = frappe._dict(parent="INVOICE-12345")

		mock_get_wc_servers.return_value = frappe._dict(
			enable_payments_sync=1,
			woocommerce_server_url="http://example.com",
			payment_method_bank_account_mapping=json.dumps({"PayPal": "Bank Account"}),
			payment_method_gl_account_mapping=json.dumps({"PayPal": "GL Account"}),
		)
		mock_frappe_get_all.return_value = [mock_sales_invoice_item]

		mock_payment_entry = frappe._dict(name="PE-000001")

		mock_payment_entry.update = Mock()
		mock_row = frappe._dict()
		mock_payment_entry.append = Mock()
		mock_payment_entry.append.return_value = mock_row
		mock_payment_entry.save = Mock()
		mock_frappe_new_doc.return_value = mock_payment_entry

		# Act
		sync.create_and_link_payment_entry(wc_order, mock_sales_order)

		# Assert
		self.assertEqual(mock_sales_order.woocommerce_payment_entry, "PE-000001")
		mock_frappe_new_doc.assert_called_once_with("Payment Entry")
		self.assertEqual(mock_row.reference_name, "INVOICE-12345")

	@patch.object(SynchroniseSalesOrder, "create_address")
	@patch.object(SynchroniseSalesOrder, "update_address")
	@patch("woocommerce_fusion.tasks.sync_sales_orders.frappe.new_doc")
	def test_create_single_address_created_when_same(
		self,
		mock_frappe_new_doc,
		mock_update_address,
		mock_create_address,
		mock_get_wc_servers,
	):
		# Initialise class
		sync = SynchroniseSalesOrder()
		sync.customer = frappe._dict({"name": "Test Customer"})

		# Arrange
		address = {
			"first_name": "Samwise",
			"last_name": "Gangee",
			"company": "",
			"address_1": "Ring Lane",
			"address_2": "",
			"city": "Shire",
			"state": "ME",
			"postcode": "12121",
			"country": "DE",
			"email": "samwise@me.net",
			"phone": "0123323216",
		}

		wc_order = frappe._dict(
			{
				"payment_method": "PayPal",
				"date_paid": "2023-01-01",
				"name": "wc_order_1",
				"payment_method_title": "PayPal",
				"total": 100,
				"billing": json.dumps(address),
				"shipping": json.dumps(address),
			}
		)

		mock_get_wc_servers.return_value = frappe._dict(
			woocommerce_server_url="http://example.com",
		)

		# Act
		sync.create_or_update_address(wc_order)

		# Assert that a single address is created
		# mock_update_address.assert_called_once_with("Payment Entry")
		mock_create_address.assert_called_once_with(
			address,
			sync.customer,
			"Billing",
			is_primary_address=1,
			is_shipping_address=1,
		)

	@patch.object(SynchroniseSalesOrder, "create_address")
	@patch.object(SynchroniseSalesOrder, "update_address")
	@patch("woocommerce_fusion.tasks.sync_sales_orders.frappe.new_doc")
	def test_create_multiple_addresses_created_when_different(
		self,
		mock_frappe_new_doc,
		mock_update_address,
		mock_create_address,
		mock_get_wc_servers,
	):
		# Initialise class
		sync = SynchroniseSalesOrder()
		sync.customer = frappe._dict({"name": "Test Customer"})

		# Arrange
		address_billing = {
			"first_name": "Samwise",
			"last_name": "Gangee",
			"company": "",
			"address_1": "Ring Lane",
			"address_2": "",
			"city": "Shire",
			"state": "ME",
			"postcode": "12121",
			"country": "DE",
			"email": "samwise@me.net",
			"phone": "0123323216",
		}
		address_shipping = address_billing.copy()
		address_shipping["postcode"] = "42069"

		wc_order = frappe._dict(
			{
				"payment_method": "PayPal",
				"date_paid": "2023-01-01",
				"name": "wc_order_1",
				"payment_method_title": "PayPal",
				"total": 100,
				"billing": json.dumps(address_billing),
				"shipping": json.dumps(address_shipping),
			}
		)

		mock_get_wc_servers.return_value = frappe._dict(
			woocommerce_server_url="http://example.com",
		)

		# Act
		sync.create_or_update_address(wc_order)

		# Assert that a single address is created
		expected_calls = [
			call(
				address_billing,
				sync.customer,
				"Billing",
				is_primary_address=1,
				is_shipping_address=0,
			),
			call(
				address_shipping,
				sync.customer,
				"Shipping",
				is_primary_address=0,
				is_shipping_address=1,
			),
		]

		mock_create_address.assert_has_calls(expected_calls)

	@patch("woocommerce_fusion.tasks.sync_sales_orders.frappe.new_doc")
	@patch("woocommerce_fusion.tasks.sync_sales_orders.frappe.log_error")
	def test_no_payment_entry_created_when_total_is_zero(
		self, mock_log_error, mock_frappe_new_doc, mock_get_wc_servers
	):
		"""
		Test that no payment entry is created when the WooCommerce order total is 0
		"""
		# Initialise class
		sync = SynchroniseSalesOrder()

		# Arrange
		wc_order = frappe._dict(
			{
				"payment_method": "PayPal",
				"date_paid": "2023-01-01",
				"name": "wc_order_1",
				"payment_method_title": "PayPal",
				"total": 0,
				"id": "123",
			}
		)

		mock_sales_order = frappe._dict(
			woocommerce_server="example.com",
			woocommerce_payment_entry=None,
			customer="customer_1",
			grand_total=0,
			name="SO-0001",
			docstatus=1,
			per_billed=0,
		)

		mock_get_wc_servers.return_value = frappe._dict(
			enable_payments_sync=1,
			woocommerce_server_url="http://example.com",
			payment_method_bank_account_mapping=json.dumps({"PayPal": "Bank Account"}),
			payment_method_gl_account_mapping=json.dumps({"PayPal": "GL Account"}),
		)

		# Act
		result = sync.create_and_link_payment_entry(wc_order, mock_sales_order)

		# Assert
		self.assertTrue(result)
		self.assertIsNone(mock_sales_order.woocommerce_payment_entry)
		mock_frappe_new_doc.assert_not_called()

	def test_contact_found_with_email(self, mock_get_cached_doc):
		result = find_existing_contact(email="test@test.test", phone=None)
		self.assertIsNotNone(result)

	def test_contact_found_with_phone(self, mock_get_cached_doc):
		result = find_existing_contact(email=None, phone="0123456789")
		self.assertIsNotNone(result)

	def test_contact_email_doesnt_exist(self, mock_get_cached_doc):
		result = find_existing_contact(email="doesntexist@db.test", phone=None)
		self.assertEqual(result, None)


class TestCustomerSellingPriceList(IntegrationTestCase):
	"""
	A Sales Order created from a WooCommerce order used to keep the Selling Settings default price
	list, so its rates showed next to the ones WooCommerce charged as if the customer got a discount.
	"""

	def setUp(self):
		self.price_list = create_price_list("_Test Woo Trade Selling", currency="ZAR")
		self.customer = frappe.get_doc(
			{
				"doctype": "Customer",
				"customer_name": "Test Customer for Price List",
				"customer_type": "Individual",
				"default_price_list": self.price_list,
			}
		).insert(ignore_permissions=True)

	def test_the_customers_own_price_list_is_used(self):
		self.assertEqual(
			get_customer_selling_price_list(self.customer.name, "ZAR"),
			self.price_list,
		)

	def test_the_customer_groups_price_list_is_used_as_a_fallback(self):
		self.customer.default_price_list = None
		self.customer.save()
		frappe.db.set_value(
			"Customer Group", self.customer.customer_group, "default_price_list", self.price_list
		)
		frappe.clear_cache(doctype="Customer Group")

		self.assertEqual(get_customer_selling_price_list(self.customer.name, "ZAR"), self.price_list)

		frappe.db.set_value("Customer Group", self.customer.customer_group, "default_price_list", None)

	def test_a_price_list_in_another_currency_is_declined(self):
		"""
		Converting would need an exchange rate, and a missing one would fail the whole order sync
		"""
		self.assertIsNone(get_customer_selling_price_list(self.customer.name, "USD"))

	def test_a_customer_without_a_price_list_keeps_the_default(self):
		self.customer.default_price_list = None
		self.customer.save()

		self.assertIsNone(get_customer_selling_price_list(self.customer.name, "ZAR"))


class TestCustomerMatching(IntegrationTestCase):
	"""
	Guest orders were keyed on the WooCommerce order ID, so every order from the same person created
	another Customer. `find_existing_contact` could already find the person by email, but its result
	was only used to set `customer_primary_contact`, after the duplicate had been created.
	"""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		# One Customer for the whole class: a fixture per test would accumulate autonamed duplicates
		# on the same domain, and the domain lookup deliberately returns the oldest of them
		cls.email = "match-me@corporate-test.example"
		cls.customer_name = frappe.db.get_value("Customer", {"woocommerce_identifier": cls.email}, "name")
		if not cls.customer_name:
			cls.customer_name = (
				frappe.get_doc(
					{
						"doctype": "Customer",
						"customer_name": "Test Customer for Matching",
						"customer_type": "Company",
						"woocommerce_identifier": cls.email,
					}
				)
				.insert(ignore_permissions=True)
				.name
			)

	def setUp(self):
		self.server = frappe._dict(customer_matching_email_domains=None, enable_dual_accounts=0)

	def test_a_customer_is_found_on_its_identifier(self):
		self.assertEqual(find_existing_customer(self.email, self.server), self.customer_name)

	def test_the_lookup_is_case_insensitive(self):
		self.assertEqual(find_existing_customer(self.email.upper(), self.server), self.customer_name)

	def test_a_customer_is_found_through_a_contact_holding_the_address(self):
		contact = frappe.get_doc({"doctype": "Contact", "first_name": "Contact For Matching"})
		contact.add_email("through-contact@corporate-test.example", is_primary=1)
		contact.append("links", {"link_doctype": "Customer", "link_name": self.customer_name})
		contact.insert(ignore_permissions=True)

		self.assertEqual(
			find_existing_customer("through-contact@corporate-test.example", self.server),
			self.customer_name,
		)

	def test_an_unknown_address_matches_nothing(self):
		self.assertIsNone(find_existing_customer("nobody@corporate-test.example", self.server))
		self.assertIsNone(find_existing_customer("", self.server))

	def test_a_listed_domain_links_a_second_buyer_at_the_same_company(self):
		self.server.customer_matching_email_domains = "corporate-test.example"

		self.assertEqual(
			find_existing_customer("someone-else@corporate-test.example", self.server),
			self.customer_name,
		)

	def test_an_unlisted_domain_does_not(self):
		"""
		Most customers order from a free mail provider, so matching every domain would put all of them
		on one account
		"""
		self.server.customer_matching_email_domains = "acme.co.za\nother.example"

		self.assertIsNone(find_existing_customer("someone-else@corporate-test.example", self.server))

	def test_the_domain_list_tolerates_blanks_and_an_at_prefix(self):
		self.server.customer_matching_email_domains = "\n  @Corporate-Test.Example  \n\n"

		self.assertEqual(
			find_customer_by_email_domain("someone-else@corporate-test.example", self.server),
			self.customer_name,
		)


class TestB2BPortalCustomer(IntegrationTestCase):
	"""
	B2B portal orders belong to a Customer set up by hand in ERPNext. The sync finds it on the billing
	email, then the billing phone, and never creates a Customer of its own.
	"""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.customer_name = frappe.db.get_value("Customer", {"customer_name": "Test B2B Portal Customer"})
		if not cls.customer_name:
			cls.customer_name = (
				frappe.get_doc(
					{
						"doctype": "Customer",
						"customer_name": "Test B2B Portal Customer",
						"customer_type": "Company",
					}
				)
				.insert(ignore_permissions=True)
				.name
			)
			contact = frappe.get_doc({"doctype": "Contact", "first_name": "B2B Buyer"})
			contact.add_email("buyer@b2b-portal-test.example", is_primary=1)
			contact.add_phone("+91 98290 12345", is_primary_mobile_no=1)
			contact.append("links", {"link_doctype": "Customer", "link_name": cls.customer_name})
			contact.insert(ignore_permissions=True)

		cls.meta_customer_name = frappe.db.get_value("Customer", {"customer_name": "Test B2B Meta Customer"})
		if not cls.meta_customer_name:
			cls.meta_customer_name = (
				frappe.get_doc(
					{
						"doctype": "Customer",
						"customer_name": "Test B2B Meta Customer",
						"customer_type": "Company",
					}
				)
				.insert(ignore_permissions=True)
				.name
			)

	def setUp(self):
		self.server = frappe._dict(
			customer_matching_email_domains=None,
			enable_dual_accounts=0,
			is_b2b_portal_server=1,
		)
		patcher = patch(
			"woocommerce_fusion.tasks.sync_sales_orders.frappe.get_cached_doc", return_value=self.server
		)
		patcher.start()
		self.addCleanup(patcher.stop)

	def b2b_order(self, email="", phone="", erp_customer=None):
		meta_data = [{"id": 1, "key": "_pc_b2b_erp_customer", "value": erp_customer}] if erp_customer else []
		return frappe._dict(
			id=901,
			created_via="admin",
			woocommerce_server="b2b-test-server",
			billing=json.dumps({"email": email, "phone": phone}),
			meta_data=json.dumps(meta_data),
		)

	def test_the_customer_named_in_the_order_meta_comes_first(self):
		"""The portal's own Customer ID wins over a different Customer holding the billing email"""
		order = self.b2b_order(email="buyer@b2b-portal-test.example", erp_customer=self.meta_customer_name)
		self.assertEqual(find_b2b_portal_customer(order), self.meta_customer_name)

	def test_an_unknown_customer_in_the_meta_falls_back_to_the_email(self):
		order = self.b2b_order(email="buyer@b2b-portal-test.example", erp_customer="No Such Customer")
		self.assertEqual(find_b2b_portal_customer(order), self.customer_name)

	def test_every_order_of_a_b2b_portal_server_is_b2b_however_it_was_created(self):
		for created_via in ("b2b-portal", "admin", "checkout", "rest-api", ""):
			order = frappe._dict(self.b2b_order(), created_via=created_via)
			self.assertTrue(is_b2b_portal_order(order), created_via)

	def test_no_order_of_a_web_server_is_b2b(self):
		self.server.is_b2b_portal_server = 0
		for created_via in ("b2b-portal", "admin", "checkout"):
			order = frappe._dict(self.b2b_order(), created_via=created_via)
			self.assertFalse(is_b2b_portal_order(order), created_via)

	def test_the_customer_is_found_on_the_billing_email(self):
		order = self.b2b_order(email="buyer@b2b-portal-test.example")
		self.assertEqual(find_b2b_portal_customer(order), self.customer_name)

	def test_the_customer_is_found_on_the_phone_when_the_email_is_unknown(self):
		order = self.b2b_order(email="someone@unknown.example", phone="9829012345")
		self.assertEqual(find_b2b_portal_customer(order), self.customer_name)

	def test_the_phone_matches_whatever_its_format(self):
		self.assertEqual(find_customer_by_phone("0091-98290-12345"), self.customer_name)

	def test_a_short_phone_matches_nothing(self):
		self.assertIsNone(find_customer_by_phone("12345"))

	@patch("woocommerce_fusion.tasks.sync_sales_orders.frappe.log_error")
	def test_no_match_logs_an_error(self, mock_log_error):
		order = self.b2b_order(email="someone@unknown.example", phone="1111111111")

		self.assertIsNone(find_b2b_portal_customer(order))
		mock_log_error.assert_called_once()

	@patch("woocommerce_fusion.tasks.sync_sales_orders.frappe.log_error")
	def test_no_customer_or_sales_order_is_created_without_a_match(self, _mock_log_error):
		sync = SynchroniseSalesOrder()
		sync.create_or_link_customer_and_address = Mock()
		sync.create_missing_items = Mock()

		sync.create_sales_order(self.b2b_order(email="someone@unknown.example"))

		sync.create_or_link_customer_and_address.assert_not_called()
		sync.create_missing_items.assert_not_called()
		self.assertIsNone(getattr(sync, "sales_order", None))


class TestB2BSalesOrderCustomerGroup(IntegrationTestCase):
	"""
	The Sales Order of a B2B portal order is classed under the server's B2B Customer Group, whatever
	the group of its hand-made Customer. Other orders keep their Customer's group.
	"""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		for group in ("Test B2B Order Group", "Test B2B Customer Own Group"):
			if not frappe.db.exists("Customer Group", group):
				frappe.get_doc(
					{
						"doctype": "Customer Group",
						"customer_group_name": group,
						"parent_customer_group": "All Customer Groups",
					}
				).insert(ignore_permissions=True)

		cls.customer = frappe.db.get_value("Customer", {"customer_name": "Test B2B Group Customer"})
		if not cls.customer:
			cls.customer = (
				frappe.get_doc(
					{
						"doctype": "Customer",
						"customer_name": "Test B2B Group Customer",
						"customer_type": "Company",
						"customer_group": "Test B2B Customer Own Group",
					}
				)
				.insert(ignore_permissions=True)
				.name
			)

	def sales_order_group(self, b2b_server, b2b_customer_group="Test B2B Order Group"):
		"""The customer group the Sales Order is inserted with"""
		server = frappe._dict(
			is_b2b_portal_server=b2b_server,
			b2b_customer_group=b2b_customer_group,
			company=get_default_company(),
			delivery_after_days=7,
			enable_shipping_methods_sync=0,
			shipping_rule_map=[],
			submit_sales_orders=0,
			sales_taxes_and_charges_template=None,
			f_n_f_account=None,
			f_n_f_tax_account=None,
		)
		order = frappe._dict(
			id=903,
			number="903",
			created_via="admin",
			woocommerce_server="group-test-server",
			status="processing",
			currency=frappe.db.get_value("Company", server.company, "default_currency"),
			customer_note="",
			date_created="2026-12-09T10:00:00",
			payment_method="cod",
			payment_method_title="Cash on delivery",
			line_items="[]",
			shipping_lines="[]",
			shipping_tax="0",
			shipping_total="0",
			meta_data=json.dumps([{"key": "_pc_b2b_erp_customer", "value": self.customer}]),
			billing=json.dumps({}),
		)
		sync = SynchroniseSalesOrder()
		for method in (
			"create_or_link_customer_and_address",
			"create_missing_items",
			"set_items_in_sales_order",
			"set_fee_lines_in_sales_order",
			"mark_taxes_included_in_rate",
			"create_and_link_payment_entry",
		):
			setattr(sync, method, Mock(return_value=self.customer))

		inserted = []
		get_cached_doc = frappe.get_cached_doc
		with (
			patch(
				"woocommerce_fusion.tasks.sync_sales_orders.frappe.get_cached_doc",
				side_effect=lambda doctype, *args, **kwargs: (
					server if doctype == "WooCommerce Server" else get_cached_doc(doctype, *args, **kwargs)
				),
			),
			patch.object(
				SalesOrder, "insert", autospec=True, side_effect=lambda so: inserted.append(so.customer_group)
			),
			patch.object(SalesOrder, "calculate_taxes_and_totals"),
			patch.object(SalesOrder, "reload"),
			patch.object(SalesOrder, "save"),
		):
			sync.create_sales_order(order)
		return inserted[0]

	def test_a_b2b_sales_order_gets_the_b2b_customer_group(self):
		self.assertEqual(self.sales_order_group(b2b_server=1), "Test B2B Order Group")

	def untouched_group(self):
		"""The group ERPNext gives a Sales Order for this Customer on its own: the site's default
		Customer Group where one is set, else the Customer's"""
		return frappe.new_doc("Sales Order").customer_group or "Test B2B Customer Own Group"

	def test_without_a_b2b_group_the_sales_order_group_is_left_to_erpnext(self):
		self.assertEqual(
			self.sales_order_group(b2b_server=1, b2b_customer_group=None), self.untouched_group()
		)

	def test_a_web_order_is_left_to_erpnext(self):
		self.assertEqual(self.sales_order_group(b2b_server=0), self.untouched_group())


class TestB2BPriceListRate(IntegrationTestCase):
	"""
	The B2B portal sends list prices and gives the margin as a fee line, so a B2B line carries its
	price as the Price List Rate for an ERPNext Pricing Rule to discount. Web order prices are final.
	"""

	def line(self, b2b_server):
		server = frappe._dict(
			warehouse="Stores", is_b2b_portal_server=b2b_server, order_line_item_field_map=[]
		)
		order = frappe._dict(
			woocommerce_server="price-list-test-server",
			created_via="admin",
			prices_include_tax=0,
			line_items=json.dumps([{"product_id": 0, "quantity": 1, "total": "1499.00", "price": 1499}]),
		)
		sales_order = frappe.new_doc("Sales Order")
		sales_order.woocommerce_server = order.woocommerce_server
		sync = SynchroniseSalesOrder()
		sync.woocommerce_order = None
		with (
			patch("woocommerce_fusion.tasks.sync_sales_orders.frappe.get_cached_doc", return_value=server),
			patch(
				"woocommerce_fusion.tasks.sync_sales_orders.create_placeholder_item",
				return_value=frappe._dict(name="Placeholder", item_name="Placeholder", has_variants=0),
			),
		):
			sync.set_items_in_sales_order(sales_order, order)
		return sales_order.items[0]

	def test_a_b2b_line_carries_its_price_as_the_price_list_rate(self):
		line = self.line(b2b_server=1)
		self.assertEqual((line.price_list_rate, line.rate), (1499, 1499))

	def test_a_web_line_leaves_the_price_list_rate_to_erpnext(self):
		self.assertFalse(self.line(b2b_server=0).price_list_rate)


class TestB2BPrices(IntegrationTestCase):
	"""What a B2B portal order's prices mean: GST Inclusive per the portal, list prices in WooCommerce"""

	def setUp(self):
		self.server = frappe._dict(is_b2b_portal_server=1)
		patcher = patch(
			"woocommerce_fusion.tasks.sync_sales_orders.frappe.get_cached_doc", return_value=self.server
		)
		patcher.start()
		self.addCleanup(patcher.stop)

	def order(self, gst_inclusive="yes", prices_include_tax=0):
		return frappe._dict(
			woocommerce_server="b2b-prices-test-server",
			created_via="admin",
			prices_include_tax=prices_include_tax,
			meta_data=json.dumps([{"key": "_pc_b2b_gst_inclusive", "value": gst_inclusive}]),
		)

	def test_the_portal_gst_inclusive_choice_makes_prices_tax_inclusive(self):
		self.assertTrue(prices_include_tax(self.order()))
		self.assertFalse(prices_include_tax(self.order(gst_inclusive="no")))

	def test_a_web_order_follows_woocommerce_alone(self):
		self.server.is_b2b_portal_server = 0
		self.assertFalse(prices_include_tax(self.order()))
		self.assertTrue(prices_include_tax(self.order(prices_include_tax=1)))

	def test_woocommerce_keeps_the_list_price_of_a_b2b_line(self):
		line = frappe._dict(price_list_rate=1499, rate=1035.66)
		self.assertEqual(get_woocommerce_line_price(line, b2b_portal_order=True), 1499)
		self.assertEqual(get_woocommerce_line_price(line, b2b_portal_order=False), 1035.66)


class TestOrderLineItemFieldMap(IntegrationTestCase):
	"""
	The order line mapper matched nothing on a meta key WooCommerce had not written, then raised
	IndexError on `matches[0]` for a product that had no name to raise the proper error against.
	"""

	def setUp(self):
		self.sync = SynchroniseSalesOrder()
		self.sync.sales_order = frappe._dict(name="SO-0001")
		self.sync.woocommerce_order = frappe._dict(
			name="site1.example.com~1", woocommerce_server="site1.example.com"
		)
		self.so_item = frappe._dict(item_code="TEST-ITEM", warehouse="Stores - SC")
		self.server = frappe._dict(order_line_item_field_map=[])

	def map_field(self, jsonpath: str):
		self.server.order_line_item_field_map = [
			frappe._dict(erpnext_field_name="warehouse | Warehouse", woocommerce_field_name=jsonpath)
		]

	def set_fields(self, line_item):
		with patch(
			"woocommerce_fusion.tasks.sync_sales_orders.frappe.get_cached_doc", return_value=self.server
		):
			return self.sync.set_wc_order_line_items_mapped_fields(line_item, self.so_item)

	def test_a_meta_row_that_woocommerce_has_not_written_is_created(self):
		self.map_field("$.meta_data[?key='_warehouse'].value")
		line_item = {"product_id": 1, "meta_data": [{"key": "_other", "value": "x"}]}

		dirty, line_item = self.set_fields(line_item)

		self.assertTrue(dirty)
		self.assertEqual(line_item["meta_data"][-1], {"key": "_warehouse", "value": "Stores - SC"})

	def test_an_existing_meta_row_is_updated(self):
		self.map_field("$.meta_data[?key='_warehouse'].value")
		line_item = {"product_id": 1, "meta_data": [{"key": "_warehouse", "value": "Stale"}]}

		dirty, line_item = self.set_fields(line_item)

		self.assertTrue(dirty)
		self.assertEqual(line_item["meta_data"][0]["value"], "Stores - SC")

	def test_a_matching_value_is_not_dirty(self):
		self.map_field("$.meta_data[?key='_warehouse'].value")
		line_item = {"product_id": 1, "meta_data": [{"key": "_warehouse", "value": "Stores - SC"}]}

		dirty, _line_item = self.set_fields(line_item)

		self.assertFalse(dirty)

	def test_a_target_that_cannot_be_created_raises(self):
		"""
		Previously this fell through to `matches[0]` and raised IndexError instead
		"""
		self.map_field("$.meta_data[7].value")

		with self.assertRaises(ValueError):
			self.set_fields({"product_id": 1, "meta_data": []})

	def test_a_target_that_cannot_be_created_is_skipped_for_a_new_order(self):
		self.map_field("$.meta_data[7].value")
		self.sync.woocommerce_order.name = None

		dirty, _line_item = self.set_fields({"product_id": 1, "meta_data": []})

		self.assertFalse(dirty)


class TestLineItemMetaDisplayValues(IntegrationTestCase):
	"""
	WooCommerce declares a line item's meta `display_value` as a string and 400s the whole PUT when an
	object is sent for it. Line items are carried over from the order as fetched, so structured meta
	written by a plugin - Shipping Label Wizard's `_slw_data` - used to go straight back out and the
	order could never be updated again.
	"""

	def test_an_object_display_value_is_encoded(self):
		encoded = encode_line_item_meta_display_values(
			[{"key": "_slw_data", "value": "x", "display_value": {"box": 1, "labels": ["a"]}}]
		)

		self.assertEqual(encoded[0]["display_value"], json.dumps({"box": 1, "labels": ["a"]}))
		# `value` is mixed in WooCommerce's schema, so it has to survive untouched
		self.assertEqual(encoded[0]["value"], "x")

	def test_a_list_display_value_is_encoded(self):
		encoded = encode_line_item_meta_display_values([{"key": "_k", "display_value": ["a", "b"]}])

		self.assertEqual(encoded[0]["display_value"], json.dumps(["a", "b"]))

	def test_values_that_woocommerce_accepts_are_left_alone(self):
		meta_data = [
			{"key": "_a", "display_value": "Plain text"},
			{"key": "_b", "display_value": 7},
			{"key": "_c", "display_value": None},
			{"key": "_d", "value": {"not": "touched"}},
			{"key": "_e"},
		]

		self.assertEqual(encode_line_item_meta_display_values(meta_data), meta_data)

	def test_the_source_line_items_are_not_mutated(self):
		"""
		The caller compares against the line items it fetched, so encoding may not reach back into them
		"""
		meta_data = [{"key": "_slw_data", "display_value": {"box": 1}}]

		encode_line_item_meta_display_values(meta_data)

		self.assertEqual(meta_data[0]["display_value"], {"box": 1})

	def test_no_meta_data(self):
		self.assertEqual(encode_line_item_meta_display_values(None), [])
		self.assertEqual(encode_line_item_meta_display_values([]), [])

	def test_the_order_push_sends_an_encoded_display_value(self):
		"""
		End to end over `update_woocommerce_order`: the rewritten line items are what gets PUT
		"""
		sync = SynchroniseSalesOrder()

		wc_order = frappe.get_doc({"doctype": "WooCommerce Order"})
		wc_order.woocommerce_server = "site1.example.com"
		wc_order.id = 1
		wc_order.name = generate_woocommerce_record_name_from_domain_and_id("site1.example.com", 1)
		wc_order.line_items = json.dumps(
			[
				{
					"id": 11,
					"product_id": 101,
					"quantity": 1,
					"meta_data": [{"key": "_slw_data", "display_value": {"box": 1}}],
				},
				{"id": 12, "product_id": 102, "quantity": 1, "meta_data": []},
			]
		)
		wc_order.save = Mock()
		sync.woocommerce_order = wc_order

		# A real document, because `frappe._dict.items` resolves to the dict method
		sales_order = frappe.get_doc({"doctype": "Sales Order"})
		sales_order.name = "SO-0001"
		sales_order.append("items", {"item_code": "TEST-ITEM", "qty": 2, "rate": 100})
		sync.sales_order = sales_order

		wc_server = frappe._dict(
			{
				"name": "site1.example.com",
				"enable_so_status_sync": 0,
				"sync_so_items_to_wc": 1,
				"order_line_item_field_map": [],
			}
		)

		with (
			patch("woocommerce_fusion.tasks.sync_sales_orders.frappe.get_cached_doc", return_value=wc_server),
			patch("woocommerce_fusion.tasks.sync_sales_orders.frappe.get_value", return_value="101"),
		):
			sync.update_woocommerce_order(wc_order, sales_order)

		wc_order.save.assert_called_once()
		# The cleared originals come first, then the rebuilt lines
		new_line_item = json.loads(wc_order.line_items)[-1]
		self.assertEqual(
			new_line_item["meta_data"], [{"key": "_slw_data", "display_value": json.dumps({"box": 1})}]
		)


class TestSetGstState(IntegrationTestCase):
	"""India Compliance is optional: the GST fields it adds to Address are only set when it is installed"""

	@classmethod
	def setUpClass(cls):
		if "india_compliance" not in frappe.get_installed_apps():
			raise unittest.SkipTest("India Compliance is not installed")
		super().setUpClass()

	def test_indian_address_gets_gst_state_and_number(self):
		address = frappe._dict(country="India", state="Maharashtra", gst_state_number=None)
		SynchroniseSalesOrder._set_gst_state(address)
		self.assertEqual(address.gst_state, "Maharashtra")
		self.assertEqual(address.gst_state_number, "27")

	def test_unknown_state_leaves_gst_state_empty(self):
		address = frappe._dict(country="India", state="Not A State", gst_state_number=None)
		SynchroniseSalesOrder._set_gst_state(address)
		self.assertIsNone(address.gst_state)
		self.assertIsNone(address.gst_state_number)

	def test_overseas_address_clears_gst_state(self):
		address = frappe._dict(
			country="United States", state="Texas", gst_state="Texas", gst_state_number="27"
		)
		SynchroniseSalesOrder._set_gst_state(address)
		self.assertIsNone(address.gst_state)
		self.assertIsNone(address.gst_state_number)


def create_price_list(name: str, currency: str) -> str:
	if frappe.db.exists("Price List", name):
		return name

	return (
		frappe.get_doc(
			{
				"doctype": "Price List",
				"price_list_name": name,
				"currency": currency,
				"selling": 1,
				"enabled": 1,
			}
		)
		.insert(ignore_permissions=True)
		.name
	)


def create_customer():
	customer = frappe.get_doc(
		{
			"doctype": "Customer",
			"customer_name": "Test Customer for Contacts",
			"customer_type": "Individual",
		}
	).insert(ignore_permissions=True)
	return customer.name


def create_contact(customer_doc_name):
	contact = frappe.get_doc(
		{
			"doctype": "Contact",
			"first_name": "Test",
			"last_name": "Customer",
		}
	)
	contact.append("links", {"link_doctype": "Customer", "link_name": customer_doc_name})
	contact.append("email_ids", {"email_id": "test@test.test", "is_primary": 1})
	contact.append("phone_nos", {"phone": "0123456789", "is_primary_phone": 1})
	contact.insert(ignore_permissions=True)


def create_bank_account(bank_name=default_bank, account_name="_Test Bank", company=default_company):
	try:
		gl_account = frappe.get_doc(
			{
				"doctype": "Account",
				"company": company,
				"account_name": account_name,
				"parent_account": "Bank Accounts - SC",
				"account_number": "1",
			}
		).insert(ignore_if_duplicate=True)
	except frappe.DuplicateEntryError:
		pass

	try:
		frappe.get_doc(
			{
				"doctype": "Bank",
				"bank_name": bank_name,
			}
		).insert(ignore_if_duplicate=True)
	except frappe.DuplicateEntryError:
		pass

	try:
		bank_account_doc = frappe.get_doc(
			{
				"doctype": "Bank Account",
				"account_name": default_bank_account,
				"bank": bank_name,
				"account": gl_account.name,
				"is_company_account": 1,
				"company": company,
			}
		).insert(ignore_if_duplicate=True)
	except frappe.DuplicateEntryError:
		pass

	return bank_account_doc


def create_gl_account_for_bank(account_name="_Test Bank"):
	try:
		frappe.get_doc(
			{
				"doctype": "Account",
				"company": get_default_company(),
				"account_name": account_name,
				"parent_account": "Bank Accounts - SC",
				"type": "Bank",
			}
		).insert(ignore_if_duplicate=True)
	except frappe.DuplicateEntryError:
		pass

	return frappe.get_doc("Account", {"account_name": account_name, "company": get_default_company()})


class TestBackgroundOrderSync(IntegrationTestCase):
	"""
	The "Sync this Order to ERPNext" button runs the sync in a background job, so an order with many
	lines is not cut off by the web request's timeout, and the user is told how it went
	"""

	MODULE = "woocommerce_fusion.tasks.sync_sales_orders"

	def outcome_of(self, **run_sales_order_sync):
		with (
			patch(f"{self.MODULE}.run_sales_order_sync", **run_sales_order_sync),
			patch(f"{self.MODULE}.frappe.publish_realtime") as publish_realtime,
		):
			try:
				sync_woocommerce_order_and_notify("b2b.example.com~5297")
			except Exception as err:
				self.raised = err
		publish_realtime.assert_called_once()
		event, outcome = publish_realtime.call_args.args
		self.assertEqual(event, "woocommerce_order_sync_done")
		return outcome

	def test_the_button_enqueues_the_sync_on_the_long_queue(self):
		with patch(f"{self.MODULE}.frappe.enqueue") as enqueue:
			enqueue_woocommerce_order_sync("b2b.example.com~5297")
		enqueue.assert_called_once_with(
			sync_woocommerce_order_and_notify,
			queue="long",
			job_id="woocommerce_order_sync::b2b.example.com~5297",
			deduplicate=True,
			woocommerce_order_name="b2b.example.com~5297",
		)

	def test_the_user_is_told_which_sales_order_was_synced(self):
		outcome = self.outcome_of(return_value=(frappe._dict(name="SO-0001"), None))
		self.assertEqual((outcome["sales_order"], outcome["error"]), ("SO-0001", None))

	def test_an_order_left_unsynced_is_reported_without_a_sales_order(self):
		outcome = self.outcome_of(return_value=(None, None))
		self.assertEqual((outcome["sales_order"], outcome["error"]), (None, None))

	def test_a_failure_is_reported_and_still_fails_the_job(self):
		outcome = self.outcome_of(side_effect=frappe.ValidationError("No Customer found"))
		self.assertEqual(outcome["error"], "No Customer found")
		self.assertIsInstance(self.raised, frappe.ValidationError)
