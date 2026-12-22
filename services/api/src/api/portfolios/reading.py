"""The LangGraph graph that reads one statement: read -> read_again (only if it doesn't add up).

The model first checks that the file is a monthly report. If it isn't, nothing is copied out of it.
"""

from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from api import pdf
from api.plugins import llm_access
from api.portfolios import prompts, statement
from api.portfolios.answers import Reading, ask

# A statement can have hundreds of rows, and each one is copied out
OPTIONS = {"max_tokens": 40_000, "timeout": 420, "retries": 0}


class State(TypedDict, total=False):
    model: llm_access.ResearchModel
    file: bytes
    statement: statement.Statement


def run(model: llm_access.ResearchModel, file: bytes) -> statement.Statement | None:
    """None if the file isn't a monthly report. Raises any of the errors in jimmy_common/plugins/errors.py."""
    found = GRAPH.invoke({"model": model, "file": pdf.copy_to_send(file)})["statement"]
    return found if found.accounts and statement.month_of(found) else None


def read(state: State) -> State:
    found = ask(state["model"], prompts.READ, {}, Reading, pdf=state["file"], **OPTIONS)
    return {"statement": statement.Statement(accounts=found.accounts if found.is_monthly_report else [])}


def read_again(state: State) -> State:
    first = state["statement"]
    problems = statement.find_problems(first)
    data = {"first_reading": first.model_dump(), "problems": problems}
    found = ask(state["model"], prompts.READ_AGAIN, data, Reading, pdf=state["file"], **OPTIONS)
    second = statement.Statement(accounts=found.accounts)
    if not second.accounts or len(statement.find_problems(second)) > len(problems):
        return {}
    return {"statement": second}


def after_read(state: State) -> str:
    return "read_again" if statement.find_problems(state["statement"]) else END


def _build():
    graph = StateGraph(State)
    graph.add_node("read", read)
    graph.add_node("read_again", read_again)
    graph.add_edge(START, "read")
    graph.add_conditional_edges("read", after_read, ["read_again", END])
    graph.add_edge("read_again", END)
    return graph.compile()


GRAPH = _build()
