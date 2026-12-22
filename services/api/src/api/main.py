from pathlib import Path

from api.plugins import routes as plugins
from api.research_papers import routes as research_papers
from api.watchlist import routes as watchlist
from api.watchlist_checks import worker
from jimmy_common.service import create_app

app = create_app("api", Path(__file__).parent / "migrations", on_start=worker.wake)
app.include_router(plugins.router)
app.include_router(watchlist.router)
app.include_router(research_papers.router)
