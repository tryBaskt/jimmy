import type { Statement } from '../api'
import { monthAndYear } from './months'

export function Statements({ statements }: { statements: Statement[] }) {
  const stillReading = new Set(statements.filter((s) => s.status === 'PENDING').map((s) => s.upload_id))
  return (
    <table className="statements">
      <thead>
        <tr>
          <th>Month</th>
          <th>File</th>
          <th>Status</th>
        </tr>
      </thead>
      <tbody>
        {statements.map((statement) => (
          <tr key={statement.id}>
            <td>{statement.report_month && monthAndYear(statement.report_month)}</td>
            <td>
              <a href={statement.url} target="_blank" rel="noreferrer">
                {statement.file_name}
              </a>
            </td>
            <td>
              <Status statement={statement} isAllRead={!stillReading.has(statement.upload_id)} />
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function Status({ statement, isAllRead }: { statement: Statement; isAllRead: boolean }) {
  const { status, problem, upload_status, upload_problem } = statement
  if (status === 'PENDING') return <span className="muted">Reading…</span>
  if (problem) return <span className="error">{problem}</span>
  if (upload_status === 'PENDING') return <span className="muted">{isAllRead ? 'Writing profile…' : 'Read'}</span>
  if (upload_status === 'FAILED') return <span className="error">The profile wasn't written. {upload_problem}</span>
  return 'Done'
}
