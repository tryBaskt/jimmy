import type { Statement } from '../api'
import { monthAndYear } from './months'

export function Statements({ statements }: { statements: Statement[] }) {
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
              {statement.status === 'PENDING' ? (
                <span className="muted">Reading…</span>
              ) : statement.problem ? (
                <span className="error">{statement.problem}</span>
              ) : (
                'Done'
              )}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}
