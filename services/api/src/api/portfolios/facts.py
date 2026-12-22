"""Everything a model may point to as evidence. Each fact has an ID, so that code can check that it's real."""

from dataclasses import dataclass, field

from api.portfolios.calculate import Trade
from api.portfolios.profiles import Decision, Evidence


@dataclass
class Facts:
    items: dict[str, Evidence] = field(default_factory=dict)

    def add(self, letter: str, text: str, month: str, page: int | None = None) -> str:
        id = f"{letter}{len(self.items) + 1}"
        self.items[id] = Evidence(text=text, month=month, page=page)
        return id

    def find(self, ids: list[str]) -> list[Evidence]:
        return [self.items[id] for id in dict.fromkeys(ids) if id in self.items]

    # These add facts, and return them the way models get them

    def numbers(self, numbers: dict[str, str], month: str) -> list[dict]:
        return [{"id": self.add("N", f"{name}: {value}", month), name: value} for name, value in numbers.items()]

    def trades(self, trades: list[Trade], month: str) -> list[dict]:
        return [
            {
                "id": self.add("T", f"{t.action} {t.name or t.symbol}, {t.weight_pct:.1f}%", month, t.page),
                "date": t.date,
                "what": f"{t.action} {t.symbol}",
                "price": t.price,
                "share_of_portfolio": f"{t.weight_pct:.1f}%",
            }
            for t in trades
        ]

    def decision(self, decision: Decision, month: str) -> dict:
        data = {"id": self.add("D", decision.title, month), "month": month}
        return data | decision.model_dump(exclude={"sources"})
