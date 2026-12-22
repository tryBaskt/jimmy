from pathlib import Path

from api import plugins
from jimmy_common.service import create_app

app = create_app("api", Path(__file__).parent / "migrations")
app.include_router(plugins.router)
