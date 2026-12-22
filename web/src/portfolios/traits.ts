// The API sends these names. services/api/src/api/portfolios/prompts.py says what each one means.
export const TRAIT_GROUPS: Record<string, Record<string, string>> = {
  'What you believe': {
    key_beliefs: 'Key beliefs',
    macro_views: 'Macro views',
    changing_views: 'Changing views',
    hidden_bets: 'Hidden bets',
    catalysts: 'Catalysts',
  },
  'How you invest': {
    objective: 'Objective',
    style: 'Style',
    style_drift: 'Style drift',
    approach: 'Approach',
    themes: 'Themes',
    favored_companies: 'Companies you favor',
    avoided: 'What you avoid',
  },
  'What you own': {
    asset_mix: 'Asset mix',
    regions: 'Regions',
    sectors: 'Sectors',
    company_size: 'Company size',
    currency: 'Currency',
    concentration: 'Concentration',
  },
  'How you trade': {
    turnover: 'Turnover',
    holding_period: 'Holding period',
    trading_behavior: 'Trading behavior',
    performance_drivers: 'Performance drivers',
    risk: 'Risk',
    stress_behavior: 'Behavior under stress',
  },
}

export const TRAIT_NAMES: Record<string, string> = Object.assign({}, ...Object.values(TRAIT_GROUPS))
