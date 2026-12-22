import type { Plugin } from '../api'

export function Logo({ plugin }: { plugin: Plugin }) {
  return (
    <span className="logo" style={{ background: plugin.background_color }}>
      <img src={`/logos/${plugin.logo_file}`} alt="" />
    </span>
  )
}
