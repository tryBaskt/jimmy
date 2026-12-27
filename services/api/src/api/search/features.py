"""Every feature that Jimmy can use. To add one, write its `searchable.py`, and list it here."""

from api.chats import searchable as chats
from api.notes import searchable as notes
from api.portfolios import searchable as portfolios
from api.research_papers import searchable as research_papers
from api.search.feature import Feature
from api.watchlist import searchable as watchlist

FEATURES: dict[str, Feature] = {
    feature.type: feature
    for feature in (research_papers.FEATURE, notes.FEATURE, watchlist.FEATURE, portfolios.FEATURE, chats.FEATURE)
}
