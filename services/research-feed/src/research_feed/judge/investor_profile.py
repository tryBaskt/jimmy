"""The investor profile (from services/investor-profile) plus current holdings, as a judge context block."""

import hashlib
import json

from .. import repository
from ..models import ContextBlock
from .base import register


@register
class InvestorProfileProvider:
    name = "investor_profile"
    version = "1"

    def build(self, user_id: str) -> ContextBlock | None:
        profile = repository.latest_profile(user_id)
        if not profile:
            return None
        data = profile["data"]
        holdings = repository.current_holdings(user_id)
        traded = [s for s in repository.recently_traded(user_id) if s not in holdings]

        def claims(section: str) -> str:
            return "\n".join(f"- {c['text']}" for c in data.get(section) or [])

        interests = data.get("research_interests") or {}
        text = "\n".join(
            [
                f"Summary: {data.get('summary', '')}",
                f"Style:\n{claims('style')}",
                f"Risk:\n{claims('risk')}",
                f"Behavior:\n{claims('behavior')}",
                "Research interests:",
                *(f"- {k.capitalize()}: {', '.join(v)}" for k, v in interests.items() if v),
                f"Current holdings: {', '.join(holdings) or 'none'}",
                f"Also traded in the last 90 days: {', '.join(traded) or 'none'}",
            ]
        )
        digest = hashlib.sha256(
            json.dumps([self.version, profile["version"], holdings, traded], sort_keys=True).encode()
        ).hexdigest()[:24]
        return ContextBlock(
            name=self.name, title="Investor profile", text=text, fingerprint=digest, holdings=holdings + traded
        )
