import { useState } from 'react'
import type { PortfolioDetails, Trait } from '../api'
import { shortMonth } from './months'
import { TRAIT_GROUPS } from './traits'

export function Profile({ profile }: { profile: NonNullable<PortfolioDetails['profile']> }) {
  const { traits, month } = profile
  const needsMore = Object.values(TRAIT_GROUPS)
    .flatMap(Object.entries<string>)
    .filter(([id]) => traits[id]?.status === 'NEEDS_MORE')
    .map(([, name]) => name.toLowerCase())

  return (
    <>
      <p className="lead">{profile.summary}</p>
      {Object.entries(TRAIT_GROUPS).map(([title, names]) => {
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
      </div>
      <div>
        <button className="link" aria-expanded={open} aria-label={`Evidence for ${name}`} onClick={() => setOpen(!open)}>
          {open ? 'Hide evidence' : 'Evidence'}
        </button>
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
    </div>
  )
}
