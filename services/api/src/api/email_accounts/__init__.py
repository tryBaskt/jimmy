"""The email accounts users connect. Each provider has its own file, with the same functions and `Mailbox`."""

from api.email_accounts import google, microsoft

# By the provider column of email_accounts
PROVIDERS = {"GMAIL": google, "OUTLOOK": microsoft}
