/** Months come from the API as 2026-10. */
const date = (month: string) => new Date(`${month}-01T00:00:00`)

/** October 2026 */
export const monthAndYear = (month: string) =>
  date(month).toLocaleDateString(undefined, { month: 'long', year: 'numeric' })

/** October, or October 2025 if it isn't in the same year as `latest` */
export const shortMonth = (month: string, latest: string) =>
  month.slice(0, 4) === latest.slice(0, 4)
    ? date(month).toLocaleDateString(undefined, { month: 'long' })
    : monthAndYear(month)
