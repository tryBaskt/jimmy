import Markdown from 'react-markdown'
import { Link } from 'react-router-dom'
import remarkGfm from 'remark-gfm'
import type { ChatQuestion, ChatSource } from '../api'

/** What each type of source is called, and where it opens */
const TYPES = {
  RESEARCH_PAPER: { label: 'Research paper', path: (id: string) => `/research-papers?open=${id}` },
  NOTE: { label: 'Note', path: (id: string) => `/notes/${id}` },
  WATCHLIST: { label: 'Watchlist', path: (id: string) => `/watchlist#${id}` },
  PORTFOLIO: { label: 'Portfolio', path: (id: string) => `/portfolios/${id}` },
  CHAT: { label: 'Chat', path: (id: string) => `/chats/${id}` },
  USER_PROFILE: { label: 'What Jimmy knows', path: () => '/what-jimmy-knows' },
}

export function Answer({ question }: { question: ChatQuestion }) {
  if (question.status === 'PENDING')
    return (
      <p className="answering" role="status">
        <span className="visually-hidden">Jimmy is answering</span>
      </p>
    )
  if (question.status === 'FAILED')
    return (
      <p className="error" role="alert">
        {question.problem}
      </p>
    )
  return (
    <>
      <div className="answer">
        {/* No links or pictures: text in a paper could trick the model into writing one that sends the user's data somewhere */}
        <Markdown remarkPlugins={[remarkGfm]} disallowedElements={['a', 'img']} unwrapDisallowed>
          {question.answer}
        </Markdown>
      </div>
      {question.sources.length > 0 && (
        <ul className="answer-sources" aria-label="Sources">
          {withoutRepeats(question.sources).map((source) => (
            <li key={describe(source)}>
              <Source source={source} />
            </li>
          ))}
        </ul>
      )}
    </>
  )
}

function Source({ source }: { source: ChatSource }) {
  const type = source.type && TYPES[source.type]
  const content = (
    <>
      <span>{source.place ? `${source.name}, ${source.place}` : source.name}</span>
      {type && <span className="muted">{type.label}</span>}
    </>
  )
  if (type && source.item_id) return <Link to={type.path(source.item_id)}>{content}</Link>
  if (source.url && /^https?:/.test(source.url))
    return (
      <a href={source.url} target="_blank" rel="noreferrer">
        {content}
      </a>
    )
  return <div>{content}</div>
}

const describe = ({ item_id, name, place, url }: ChatSource) => JSON.stringify([item_id, name, place, url])

/** Several quotes can come from the same place. */
const withoutRepeats = (sources: ChatSource[]) => [
  ...new Map(sources.map((source) => [describe(source), source])).values(),
]
