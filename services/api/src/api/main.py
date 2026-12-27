from api import events, migrate, sockets
from api.chats import requests as jimmy_requests
from api.chats import routes as chats
from api.email_accounts import routes as email_accounts
from api.learning import routes as learning
from api.notes import routes as notes
from api.plugins import routes as plugins
from api.portfolios import routes as portfolios
from api.portfolios import worker as portfolio_reports
from api.research_papers import routes as research_papers
from api.search import worker as search
from api.users import routes as users
from api.watchlist import routes as watchlist
from api.watchlist_checks import worker as watchlist_checks
from jimmy_common.service import create_app


def send_waiting() -> None:
    watchlist_checks.send_waiting()
    portfolio_reports.send_waiting()
    search.send_waiting()
    jimmy_requests.send_waiting()


app = create_app("api", migrate.FOLDER, on_start=send_waiting)
app.include_router(users.router)
app.include_router(plugins.router)
app.include_router(events.router)
app.include_router(chats.router)
app.include_router(learning.router)
app.include_router(watchlist.router)
app.include_router(research_papers.router)
app.include_router(email_accounts.router)
app.include_router(portfolios.router)
# Before the notes, so that socket-pass isn't taken for a note's ID
app.include_router(sockets.router)
app.include_router(sockets.gateway_router)
app.include_router(notes.router)
