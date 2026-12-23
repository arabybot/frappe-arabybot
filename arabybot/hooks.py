app_name = "arabybot"
app_title = "ArabyBot"
app_publisher = "ArabyBot"
app_description = "Send approved WhatsApp templates from ERPNext and Frappe documents through ArabyBot"
app_email = "support@arabybot.com"
app_license = "mit"
app_logo_url = "/assets/arabybot/images/logo.svg"

add_to_apps_screen = [
	{
		"name": "arabybot",
		"logo": "/assets/arabybot/images/logo.svg",
		"title": "ArabyBot",
		"route": "/app/arabybot-rule",
		"has_permission": "arabybot.permission.has_app_permission",
	}
]

doc_events = {
	"*": {
		"after_insert": "arabybot.rules.on_event",
		"on_submit": "arabybot.rules.on_event",
		"on_cancel": "arabybot.rules.on_event",
		"on_change": "arabybot.rules.on_event",
	}
}

scheduler_events = {
	"cron": {
		"*/5 * * * *": ["arabybot.sending.send_waiting"],
	},
	"hourly": [
		"arabybot.rules.send_reminders",
		"arabybot.sending.refresh_statuses",
	],
	"daily": ["arabybot.arabybot.doctype.arabybot_settings.arabybot_settings.refresh_templates"],
}

default_log_clearing_doctypes = {"ArabyBot Message": 90}

# The log keeps the name of the document it was sent for, and must not stop anyone from deleting it.
ignore_links_on_delete = ["ArabyBot Message"]
