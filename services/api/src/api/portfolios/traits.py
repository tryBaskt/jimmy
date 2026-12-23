"""The traits in every profile."""

# Every profile has all of these, in this order. The user's own reasons are never in it: statements
# come without comments.
TRAITS = {
    # What you believe
    "key_beliefs": "What they seem to believe about the economy, markets, or how to invest.",
    "macro_views": "The interest rates, inflation, growth, and currencies they are positioned for.",
    "changing_views": "Beliefs that have shifted over the months.",
    "hidden_bets": "Holdings that look different but are driven by the same thing.",
    "catalysts": "The kinds of events they act on or around, such as central bank meetings or earnings.",
    # How you invest
    "objective": "What the portfolio seems to be for, such as growth, income, or keeping up with prices.",
    "style": "Value, growth, momentum, quality, income, or a mix.",
    "style_drift": "Whether their style has stayed the same over the months.",
    "approach": "Top-down or bottom-up, funds or single stocks, active or passive.",
    "themes": "The long-running ideas the portfolio is built around.",
    "favored_companies": "The type of company they choose, directly or through funds.",
    "avoided": "What they leave out.",
    # What you own
    "asset_mix": "How the portfolio is split between stocks, bonds, commodities, cash, and other assets.",
    "regions": "Where in the world the stocks are.",
    "sectors": "Which industries the stocks are in.",
    "company_size": "Large, mid-sized, or small companies.",
    "currency": "The currencies the holdings really depend on, and whether that is hedged.",
    "concentration": "How many holdings there are, and how much is in the largest.",
    # How you trade
    "turnover": "How much of the portfolio is replaced.",
    "holding_period": "How long they keep a position.",
    "trading_behavior": "How they trade, such as buying after falls, adding steadily, or trading in bursts.",
    "performance_drivers": "What made and lost the most money.",
    "risk": "How much risk they take, and how they limit it.",
    "stress_behavior": "What they do when markets fall sharply.",
}
