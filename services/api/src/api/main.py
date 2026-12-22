from pathlib import Path

from api.email_accounts import routes as email_accounts
from api.plugins import routes as plugins
from api.research_papers import routes as research_papers
from api.users import routes as users
from api.watchlist import routes as watchlist
from api.watchlist_checks import worker
from jimmy_common.service import create_app

app = create_app("api", Path(__file__).parent / "migrations", on_start=worker.send_waiting)
app.include_router(users.router)
app.include_router(plugins.router)
app.include_router(watchlist.router)
app.include_router(research_papers.router)
app.include_router(email_accounts.router)
