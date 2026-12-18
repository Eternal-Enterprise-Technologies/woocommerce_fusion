// Copyright (c) 2023, Dirk van der Laarse and contributors
// For license information, please see license.txt

frappe.ui.form.on("WooCommerce Order", {
  refresh: function (frm) {
    // Add a custom button to sync this WooCommerce order to a Sales Order
    frm.add_custom_button(
      __("Sync this Order to ERPNext"),
      function () {
        frm.trigger("sync_sales_order");
      },
      __("Actions"),
    );

    // Set intro text
    const intro_txt = __(
      "Note: This is a Virtual Document. Saving changes on this document will update this resource on WooCommerce.",
    );
    frm.set_intro(intro_txt, "orange");

    // The sync runs in a background job, which reports back when it is done
    frappe.realtime.off("woocommerce_order_sync_done");
    frappe.realtime.on("woocommerce_order_sync_done", (outcome) =>
      frm.events.show_sync_outcome(frm, outcome),
    );
  },
  sync_sales_order: function (frm) {
    // Sync this WooCommerce Order in the background: an order with many lines takes longer than a
    // web request is given
    frappe.call({
      method:
        "woocommerce_fusion.tasks.sync_sales_orders.enqueue_woocommerce_order_sync",
      args: {
        woocommerce_order_name: frm.doc.name,
      },
      freeze: true,
      freeze_message: __("Starting the sync..."),
      callback: function () {
        frappe.show_alert(
          {
            message: __(
              "Sync started in the background. You will be told here when it is done.",
            ),
            indicator: "blue",
          },
          7,
        );
      },
    });
  },
  show_sync_outcome: function (frm, outcome) {
    if (outcome.woocommerce_order !== frm.doc.name) {
      return;
    }
    if (outcome.error) {
      frappe.msgprint({
        title: __("Sync failed"),
        message: __("{0}<br><br>The details are in the Error Log.", [
          frappe.utils.escape_html(outcome.error),
        ]),
        indicator: "red",
      });
      return;
    }
    frappe.show_alert(
      {
        message: outcome.sales_order
          ? __("Sync completed: Sales Order {0}", [
              frappe.utils.get_form_link(
                "Sales Order",
                outcome.sales_order,
                true,
              ),
            ])
          : __(
              "Sync completed. No Sales Order was created; see the Error Log.",
            ),
        indicator: outcome.sales_order ? "green" : "orange",
      },
      10,
    );
    frm.reload_doc();
  },
});
