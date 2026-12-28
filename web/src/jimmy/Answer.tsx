import Markdown from 'react-markdown'
import { Link } from 'react-router-dom'
import remarkGfm from 'remark-gfm'
import type { ChatQuestion, ChatSource, LiveAnswer } from '../api'

/** What each type of source is called, and where it opens */
const TYPES = {
  RESEARCH_PAPER: { label: 'Research paper', path: (id: string) => `/research-papers?open=${id}` },
  NOTE: { label: 'Note', path: (id: string) => `/notes/${id}` },
  WATCHLIST: { label: 'Watchlist', path: (id: string) => `/watchlist#${id}` },
  PORTFOLIO: { label: 'Portfolio', path: (id: string) => `/portfolios/${id}` },
  CHAT: { label: 'Chat', path: (id: string) => `/chats/${id}` },
  USER_PROFILE: { label: 'What Jimmy knows', path: () => '/what-jimmy-knows' },
}

interface Props {
  question: ChatQuestion
  /** What there is of the answer while it's being written */
  live: LiveAnswer | null
}

export function Answer({ question, live }: Props) {
  if (question.status === 'FAILED')
    return (
      <p className="error" role="alert">
        {question.problem}
      </p>
    )
  const { steps, seconds, answer } = question.status === 'PENDING' && live ? live : question
  return (
    <>
      <div>
        <Steps steps={steps} seconds={seconds} working={!answer} />
        {answer && <Text className="answer" text={answer} />}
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

/** One line that says what Jimmy is doing, and then how long he took. Pressing it lists his steps. */
function Steps({ steps, seconds, working }: { steps: string[]; seconds: number | null; working: boolean }) {
  if (!working && seconds === null) return null
  const line = (
    <span className={working ? 'working' : undefined} role="status">
      {working ? (steps.at(-1) ?? 'Thinking') : `Thought for ${describeTime(seconds!)}`}
    </span>
  )
  if (!steps.length) return <p className="steps">{line}</p>
  return (
    <details className="steps">
      <summary>{line}</summary>
      <ol>
        {steps.map((step, i) => (
          <li key={i}>{step}</li>
        ))}
      </ol>
    </details>
  )
}

const describeTime = (seconds: number) =>
  seconds < 60 ? `${Math.max(seconds, 1)}s` : `${Math.floor(seconds / 60)}m ${seconds % 60}s`

/** No links or pictures: text in a paper could trick the model into writing one that sends the user's data somewhere */
const Text = ({ className, text }: { className: string; text: string }) => (
  <div className={className}>
    <Markdown remarkPlugins={[remarkGfm]} disallowedElements={['a', 'img']} unwrapDisallowed>
      {text}
    </Markdown>
  </div>
)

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
