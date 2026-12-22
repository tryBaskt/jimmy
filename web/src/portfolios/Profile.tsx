import { useState } from 'react'
import type { PortfolioDetails, Trait } from '../api'
import { shortMonth } from './months'

// The API sends these names. services/api/src/api/portfolios/prompts.py says what each one means.
const GROUPS: Record<string, Record<string, string>> = {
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

export function Profile({ profile }: { profile: NonNullable<PortfolioDetails['profile']> }) {
  const { traits, month } = profile
  const needsMore = Object.values(GROUPS)
    .flatMap(Object.entries<string>)
    .filter(([id]) => traits[id]?.status === 'NEEDS_MORE')
    .map(([, name]) => name.toLowerCase())

  return (
    <>
      <p className="lead">{profile.summary}</p>
      {Object.entries(GROUPS).map(([title, names]) => {
        const found = Object.entries(names).filter(([id]) => ['SHOWN', 'INFERRED'].includes(traits[id]?.status))
        if (!found.length) return null
        return (
          <section key={title} className="trait-group">
            <h2>{title}</h2>
            {found.map(([id, name]) => (
              <TraitRow key={id} name={name} trait={traits[id]} month={month} />
            ))}
          </section>
        )
      })}
      {needsMore.length > 0 && (
        <p className="needs-more">Needs more months: {new Intl.ListFormat('en-US').format(needsMore)}</p>
      )}
    </>
  )
}

function TraitRow({ name, trait, month }: { name: string; trait: Trait; month: string }) {
  const [open, setOpen] = useState(false)
  return (
    <div className="trait">
      <div>
        <h3>{name}</h3>
        {trait.status === 'INFERRED' && (
          <small>{trait.confidence === 'LOW' ? 'Inferred, low confidence' : 'Inferred'}</small>
        )}
      </div>
      <div className="trait-finding">
        <p>{trait.finding}</p>
        {trait.change && (
          <p className="trait-change">
            <b>Changed in {shortMonth(month, month)}.</b> {trait.change}
          </p>
        )}
        {open && (
          <ul className="trait-evidence">
            {trait.evidence.map((item, i) => (
              <li key={i}>
                {item.text}
                <span>
                  {shortMonth(item.month, month)}
                  {item.page && `, page ${item.page}`}
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>
      <button className="link" aria-expanded={open} aria-label={`Evidence for ${name}`} onClick={() => setOpen(!open)}>
        {open ? 'Hide evidence' : 'Evidence'}
      </button>
    </div>
  )
}
