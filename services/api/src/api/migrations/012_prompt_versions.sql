-- Which version of each prompt the row's AI-written parts came from, such as {"check_is_research_paper": 2}. Empty for older rows.
ALTER TABLE research_watchlist ADD COLUMN prompt_versions jsonb;
ALTER TABLE research_papers ADD COLUMN prompt_versions jsonb;
ALTER TABLE email_papers ADD COLUMN prompt_versions jsonb;
ALTER TABLE watchlist_check ADD COLUMN prompt_versions jsonb;
ALTER TABLE portfolio_checks ADD COLUMN prompt_versions jsonb;
ALTER TABLE portfolio_reports ADD COLUMN prompt_versions jsonb;
