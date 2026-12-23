ALTER TABLE email_accounts DROP CONSTRAINT email_accounts_provider_check;
ALTER TABLE email_accounts ADD CONSTRAINT email_accounts_provider_check CHECK (provider IN ('GMAIL', 'OUTLOOK'));

INSERT INTO plugins (id, name, description, logo_file, background_color, key_url) VALUES
    ('outlook', 'Outlook', 'Research papers from email', 'outlook.svg', '#e5f1fb', NULL);
