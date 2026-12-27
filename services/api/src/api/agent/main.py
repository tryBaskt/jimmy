"""Jimmy, the agent. It's a service of its own, from the same image as the API. It gets its work from a queue, and only
answers /health. The API starts it, and it stops itself when nobody has asked anything for a while."""

from api.agent import worker
from jimmy_common.service import create_app

app = create_app("agent", migrations=None, on_start=worker.start)
