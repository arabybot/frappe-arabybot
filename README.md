# ArabyBot for ERPNext and Frappe

[![Tests](https://github.com/arabybot/frappe-arabybot/actions/workflows/tests.yml/badge.svg)](https://github.com/arabybot/frappe-arabybot/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](license.txt)

Send approved WhatsApp templates from any document in ERPNext: an invoice that was submitted, an order that shipped, a payment that arrived, or a reminder three days before the due date. The messages leave from your own WhatsApp number on [ArabyBot](https://arabybot.com), over Meta's official Business API.

- **No code.** You pick the document, the moment and the template, then write each value in your own words: `Invoice {name} for {grand_total}`.
- **Any document**, the ones you made yourself included. Works with ERPNext, HRMS, or Frappe alone.
- **The PDF comes along.** Put `{pdf_link}` in the header of a template that carries a document.
- **Nothing goes twice.** Every message has its own reference, so a retry after a cut connection never reaches the customer a second time.
- **You see what happened** to each message: accepted, delivered, read, or the reason it failed.
- Numbers saved as `01001234567` are completed with your country's code.
- The app's own texts are in English, Arabic and French.

## What you need

- Frappe or ERPNext version 15 or 16.
- An ArabyBot account with a connected WhatsApp number and a plan that includes Developer tools.
- WhatsApp templates approved by Meta. You write them in the ArabyBot dashboard.

## Install

```bash
bench get-app https://github.com/arabybot/frappe-arabybot
bench --site your-site.example install-app arabybot
```

## Set it up

1. In the ArabyBot dashboard, open **Developer tools** and create an API key. It starts with `abk_`.
2. In ERPNext, open **ArabyBot Settings**, paste the key and choose the country of your local numbers.
3. Press **Test and read templates**. Your numbers and templates appear.
4. Open **ArabyBot Rule** and add the first rule:

| Field | Example |
| --- | --- |
| Document | Sales Invoice |
| Send when | Submit |
| Phone number in | `contact_mobile`, and when it is empty `customer.mobile_no` |
| WhatsApp template | `invoice_ready (ar)` |
| Values | 1: `{customer_name}`, 2: `{name}`, 3: `{grand_total}` |

5. Save, press **Try it on a document**, and send the message to your own number first.

## Rules people use

| What the customer gets | Document | Send when | Only when |
| --- | --- | --- | --- |
| Your order is confirmed | Sales Order | Submit | |
| Your order has left | Delivery Note | Submit | `is_return` = 0 |
| Your invoice, with the PDF | Sales Invoice | Submit | `is_return` = 0 |
| Your payment arrived | Payment Entry | Submit | `payment_type` = Receive |
| Your invoice is due in 3 days | Sales Invoice | 3 days before `due_date` | `outstanding_amount` > 0 |
| Your invoice is a week late | Sales Invoice | 7 days after `due_date` | `outstanding_amount` > 0 |
| Your request was solved | Issue | `status` changes | `status` = Resolved |

Meta puts notices like these in its **Utility** category. A message that sells something needs a **Marketing** template and a customer who agreed to receive it.

## Good to know

- **Values are fields, not code.** `{field}` is a field of the document. `{customer.customer_group}` is a field of the document it links to. Password fields cannot be used.
- **`{pdf_link}` is Frappe's own share link.** Anyone who has the message can open that PDF until the link expires. The number of days is **Document Share Key Expiry** in System Settings. Meta fetches the file from your site, so the site must be reachable from the internet.
- **Reminders** go out once a day, at the hour you choose, for submitted documents only.
- **Importing data sends nothing.** Neither do migrations.
- **When something fails**, the message waits and is tried again up to five times within about three hours. A message that WhatsApp may already have delivered is marked *Uncertain* and waits for you to decide.
- **A rule that breaks never stops the document** from being saved. It is written in the Error Log.
- **Privacy.** Only a System Manager sees the rules and the messages. The messages are deleted after 90 days; change that in **Log Settings**. The app sends to ArabyBot only what is in the template: the number and the values.

## Development

```bash
bench --site test_site set-config allow_tests true
bench --site test_site run-tests --app arabybot
```

The tests run against a small copy of the API on your own machine and send nothing. On GitHub they run on Frappe 15 and 16, and on ERPNext with a real invoice and a real payment.

## Links

- [What the integration does](https://arabybot.com/integrations/erpnext)
- [ArabyBot's API](https://arabybot.com/developers)
- [Report a security problem](https://github.com/arabybot/.github/blob/main/SECURITY.md), or write to support@arabybot.com

MIT license. ArabyBot is not affiliated with Frappe Technologies. ERPNext and Frappe are its trademarks.
