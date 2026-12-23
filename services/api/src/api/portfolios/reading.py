"""The LangGraph graph that reads one statement: read -> read_again (only if it doesn't add up).

The model first checks that the file is a monthly report. If it isn't, nothing is copied out of it.
"""

from dataclasses import dataclass
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from api import pdf
from api.plugins import llm_access
from api.portfolios import statement
from api.portfolios.answers import Reading, ask
from api.prompts import store

# A statement can have hundreds of rows, and each one is copied out
OPTIONS = {"max_tokens": 40_000, "timeout": 420, "retries": 0}


@dataclass
class Result:
    statement: statement.Statement | None  # None if the file isn't a monthly report
    prompt_versions: store.Versions


class State(TypedDict, total=False):
    model: llm_access.ResearchModel
    file: bytes
    prompts: dict[str, store.Prompt]
    used: list[str]  # the prompts
    statement: statement.Statement


def run(model: llm_access.ResearchModel, file: bytes) -> Result:
    """Raises any of the errors in llm_access.ERRORS."""
    # Loaded together, so that a prompt published in the middle isn't mixed in
    prompts = {id: store.load(id) for id in ("read_monthly_statement", "reread_monthly_statement")}
    state = GRAPH.invoke({"model": model, "file": pdf.copy_to_send(file), "prompts": prompts})
    found = state["statement"]
    is_report = found.accounts and statement.month_of(found)
    return Result(found if is_report else None, store.versions(*(prompts[id] for id in state["used"])))


def read(state: State) -> State:
    found = ask(
        state["model"], state["prompts"]["read_monthly_statement"].text, {}, Reading, pdf=state["file"], **OPTIONS
    )
    return {
        "statement": statement.Statement(accounts=found.accounts if found.is_monthly_report else []),
        "used": ["read_monthly_statement"],
    }


def read_again(state: State) -> State:
    first = state["statement"]
    problems = statement.find_problems(first)
    data = {"first_reading": first.model_dump(), "problems": problems}
    instructions = state["prompts"]["reread_monthly_statement"].fill(
        read_monthly_statement=state["prompts"]["read_monthly_statement"].text
    )
    found = ask(state["model"], instructions, data, Reading, pdf=state["file"], **OPTIONS)
    second = statement.Statement(accounts=found.accounts)
    if not second.accounts or len(statement.find_problems(second)) > len(problems):
        return {"used": ["read_monthly_statement", "reread_monthly_statement"]}
    return {"statement": second, "used": ["read_monthly_statement", "reread_monthly_statement"]}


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
