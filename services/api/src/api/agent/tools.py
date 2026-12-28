"""The tools Jimmy can use for one question: search, opening an item, what it knows about the user, the features' lookups,
and the user's plug-ins.

What each gives back is numbered as a source, so that the answer can name it, and its quotes can be checked.
"""

import json
import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import partial
from uuid import UUID

from api import titan
from api.chats.chats import Source
from api.learning import profile
from api.plugins import llm_access
from api.research_papers.quotes import letters
from api.search.features import FEATURES
from api.search.search import search
from jimmy_common import plugins
from jimmy_common.plugins.tools import Call, Tool, parameters

log = logging.getLogger(__name__)

# The most the model gets from one lookup. Everything it gets is on the user's key.
MAX_CHARACTERS = 200_000

# What the model is told when a lookup fails
ERRORS = {
    plugins.KeyRejected: "The provider rejected the user's saved key. They can add it again under Plug-ins.",
    plugins.NotInPlan: "The user's plan with the provider doesn't include this.",
    plugins.OutOfCredit: "The user's account with the provider is out of credit.",
    plugins.RateLimited: "The user's account with the provider reached its rate limit.",
    plugins.ProviderUnavailable: "The provider didn't give an answer.",
    titan.TitanUnavailable: "Search isn't working right now. The other tools are.",
}


@dataclass(frozen=True)
class _Piece:
    source: Source
    data: dict  # what the model sees


class Toolbox:
    def __init__(self, user_id: str):
        self.user_id = user_id
        self.sources: list[_Piece] = []  # source 1 is the first
        self.calls: list[dict] = []  # everything it was asked for, with the results
        self._run_by_name = {"search": self._search, "open_item": self._open, "get_user_profile": self._get_profile}
        self.tools = [
            Tool(
                "search",
                "Finds the passages in the user's items that best match a question, by meaning and by exact words. Gives up "
                "to 10, newest first. Search for one thing at a time, and use several searches at once for several things, or "
                "to get up to 10 from each of several types.",
                parameters(
                    question={"type": "string", "description": "What to look for, in a few words or a sentence"},
                    types={
                        "type": ["array", "null"],
                        "items": {"type": "string", "enum": list(FEATURES)},
                        "description": "Only search items of these types. Null for all of them.",
                    },
                ),
                self._search,
                "Searching everything you've saved",
            ),
            Tool(
                "open_item",
                "Gives the whole text of one item. It's slower, and costs the user more than search.",
                parameters(
                    type={"type": "string", "enum": list(FEATURES)},
                    id={"type": "string", "description": "The item's ID, from search or a lookup"},
                ),
                self._open,
                "Reading one of your items",
            ),
            Tool(
                "get_user_profile",
                "Gives what you have learned about the user: their interests, how they think and decide, and how they like "
                "their answers. Use it whenever the answer should fit them, which is most questions that aren't a plain "
                "lookup. A finding with LOW confidence was seen about once, so treat it as a guess.",
                parameters(),
                self._get_profile,
                "Recalling what I know about you",
            ),
        ]
        for feature in FEATURES.values():
            for tool in feature.lookups:
                self._add(tool, partial(self._look_up, tool, user_id, "Your records in Jimmy"))
        names = {"bigdata": "Bigdata.com", "finnhub": "Finnhub"}
        for plugin_id, api_key in llm_access.tool_keys(user_id).items():
            for tool in plugins.PLUGINS[plugin_id].TOOLS:
                self._add(tool, partial(self._look_up, tool, api_key, names.get(plugin_id, plugin_id)))

    def _add(self, tool: Tool, run) -> None:
        self.tools.append(tool)
        self._run_by_name[tool.name] = run

    def doing(self, call: Call) -> str | None:
        """What the user sees while a lookup runs. None if there's no such tool."""
        called = {type: feature.called for type, feature in FEATURES.items()}
        if call.name == "search" and (
            names := [f"{called[t]}s" for t in call.arguments.get("types") or [] if t in called]
        ):
            *others, last = names
            joined = f"{', '.join(others)}{',' if len(others) > 1 else ''} and {last}" if others else last
            return f"Searching your {joined}"
        if call.name == "open_item" and (name := called.get(call.arguments.get("type"))):
            return f"Reading a {name}"
        return next((tool.doing for tool in self.tools if tool.name == call.name), None)

    def run(self, calls: list[Call]) -> list[str]:
        """Makes the lookups at once, and gives each one's result for the model."""
        with ThreadPoolExecutor() as pool:
            found = list(pool.map(self._try, calls))
        results = []
        for call, pieces in zip(calls, found):
            if isinstance(pieces, str):
                result = pieces
            else:
                numbered = []
                for piece in pieces:
                    self.sources.append(piece)
                    numbered.append({"source": len(self.sources)} | piece.data)
                result = json.dumps(numbered, ensure_ascii=False, default=str) if numbered else "Nothing was found."
            if len(result) > MAX_CHARACTERS:
                result = result[:MAX_CHARACTERS] + "\n[The rest is left out, because it's too long.]"
            self.calls.append({"name": call.name, "arguments": call.arguments, "result": result})
            results.append(result)
        return results

    def cite(self, number: int, quote: str) -> Source | None:
        """The source with this number. None if there's no such source, or the quote isn't in it."""
        if not 1 <= number <= len(self.sources):
            return None
        piece, quote = self.sources[number - 1], " ".join(quote.split())
        if quote and (not letters(quote) or letters(quote) not in letters(" ".join(_texts(piece.data)))):
            return None
        return piece.source.model_copy(update={"quote": quote or None})

    def _try(self, call: Call) -> list[_Piece] | str:
        """What it found, or what went wrong."""
        if call.name not in self._run_by_name:
            return "There's no such tool."
        try:
            return self._run_by_name[call.name](**{k: v for k, v in call.arguments.items() if v is not None})
        except tuple(ERRORS) as error:
            return ERRORS[type(error)]
        except (TypeError, ValueError) as error:
            return f"That didn't work: {error}"
        except Exception:
            log.exception("The tool %s failed", call.name)
            return "Something went wrong with this tool."

    def _search(self, question: str, types: list[str] | None = None) -> list[_Piece]:
        if not set(types or []) <= set(FEATURES):
            raise ValueError("There's no such type")
        return [
            _Piece(
                Source(type=found.type, item_id=found.source_id, name=found.name, place=found.place),
                {
                    "type": found.type,
                    "id": found.source_id,
                    "name": found.name,
                    "place": found.place,
                    "date": found.item_date,
                    "written_by": found.written_by,
                    "text": found.text,
                },
            )
            for found in search(self.user_id, question, types)
        ]

    def _open(self, type: str, id: str) -> list[_Piece]:
        if type not in FEATURES:
            raise ValueError("There's no such type")
        item = FEATURES[type].open(self.user_id, UUID(id))
        if not item:
            return []
        return [_Piece(Source(type=type, item_id=id, name=item.name), {"name": item.name, "text": item.text})]

    def _get_profile(self) -> list[_Piece]:
        return [
            _Piece(
                Source(type="USER_PROFILE", item_id=finding.id, name=finding.finding),
                {"finding": finding.finding, "confidence": finding.confidence(), "seen_in": finding.seen_in()},
            )
            for finding in profile.load(self.user_id).current()
        ]

    def _look_up(self, tool: Tool, who: str, name: str, /, **arguments) -> list[_Piece]:
        """`who` is the user's ID, or their key for the plug-in."""
        found = tool.call(who, **arguments)
        if not found:
            return []
        if isinstance(found, list) and "headline" in found[0]:  # articles are each a source of their own
            return [_Piece(Source(name=row["headline"], url=row.get("url")), row) for row in found]
        return [_Piece(Source(name=name), {"result": found})]


def _texts(data: object) -> list[str]:
    """Every piece of text and number in the data. JSON would add characters of its own."""
    if isinstance(data, dict):
        return [text for value in data.values() for text in _texts(value)]
    if isinstance(data, list):
        return [text for value in data for text in _texts(value)]
    return [] if data is None else [str(data)]
