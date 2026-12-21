import type { CSSProperties } from 'react'

const paths: Record<string, string[]> = {
  circle: ['M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18Z'],
  workflow: ['M3 4h6v5H3zM15 15h6v5h-6zM15 4h6v5h-6z','M9 6.5h6M6 9v8h9'],
  'code-xml': ['m8 6-6 6 6 6m8-12 6 6-6 6m-3-15-2 18'],
  'clipboard-check': ['M9 5H6a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7a2 2 0 0 0-2-2h-3','M9 3h6v4H9zM8 14l3 3 5-6'],
  search: ['M10.5 3a7.5 7.5 0 1 0 0 15 7.5 7.5 0 0 0 0-15ZM16 16l5 5'],
  'panels-top-left': ['M3 4h18v16H3zM3 9h18M9 9v11'],
  'graduation-cap': ['m2 9 10-5 10 5-10 5-10-5ZM6 12v5c3 3 9 3 12 0v-5M22 9v7'],
  'gamepad-2': ['M7 7h10c3 0 4 2 5 8s-3 6-6 2H8c-3 4-7 4-6-2s2-8 5-8ZM6 11v4m-2-2h4m8-1h.01m3 2h.01'],
  'chart-no-axes-combined': ['M3 19h18M5 16l5-6 4 3 7-9m-5 0h5v5'],
  zap: ['m13 2-9 12h7l-1 8 10-13h-7l0-7Z'],
  flag: ['M5 21V3m0 1c5-4 9 4 15 0v11c-6 4-10-4-15 0'],
  'panel-left': ['M3 4h18v16H3zM9 4v16'],
  'panel-right': ['M3 4h18v16H3zM15 4v16'],
  history: ['M3 12a9 9 0 1 0 3-7L3 8m0-5v5h5m4-2v6l4 2'],
  'refresh-cw': ['M20 7v5h-5M4 17v-5h5M5 9a7 7 0 0 1 12-3l3 3M4 15l3 3a7 7 0 0 0 12-3'],
  'rotate-ccw': ['M3 12a9 9 0 1 0 3-7L3 8m0-5v5h5'],
  'chevron-right': ['m9 5 7 7-7 7'],
  'chevron-down': ['m5 9 7 7 7-7'],
  'chevrons-left': ['m12 6-6 6 6 6m6-12-6 6 6 6'],
  'chevrons-right': ['m6 6 6 6-6 6m6-12 6 6-6 6'],
  copy: ['M8 8h12v13H8zM16 8V3H3v13h5'],
  check: ['m4 12 5 5L20 6'],
  plus: ['M12 4v16M4 12h16'],
  minus: ['M4 12h16'],
  scan: ['M8 3H3v5m13-5h5v5M3 16v5h5m13-5v5h-5'],
  'maximize-2': ['M14 3h7v7m0-7-7 7M10 21H3v-7m0 7 7-7'],
  clock: ['M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18ZM12 7v5l4 2'],
  play: ['m7 4 14 8-14 8z'],
  sun: ['M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8ZM12 2v3m0 14v3M2 12h3m14 0h3M5 5l2 2m10 10 2 2M19 5l-2 2M7 17l-2 2'],
  moon: ['M20 15A9 9 0 0 1 9 4a9 9 0 1 0 11 11Z'],
  palette: ['M12 3a9 9 0 1 0 0 18c2 0 3-2 2-4s0-4 3-4h1c2 0 3-2 3-4 0-4-4-6-9-6ZM7 10h.01m4-3h.01m5 2h.01m-9 6h.01'],
  'file-text': ['M5 3h10l5 5v13H5zM14 3v6h6M8 13h9m-9 4h7'],
  download: ['M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5'],
  'check-circle': ['M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18Zm-5 9 4 4 6-8'],
  'list-checks': ['m3 6 2 2 3-4m-5 9 2 2 3-4M11 6h10m-10 7h10m-10 6h10'],
  layers: ['m12 3 10 5-10 5L2 8l10-5ZM2 12l10 5 10-5M2 16l10 5 10-5'],
  activity: ['M2 12h5l3-8 4 16 3-8h5'],
  'circle-dollar-sign': ['M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18ZM15 8h-4a2 2 0 0 0 0 4h2a2 2 0 0 1 0 4H9m3-10v12'],
  'dollar-sign': ['M15 6H10a3 3 0 0 0 0 6h4a3 3 0 0 1 0 6H8m4-15v18'],
  x: ['m5 5 14 14M19 5 5 19'],
  'alert-circle': ['M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18ZM12 7v6m0 4h.01'],
  'mouse-pointer-2': ['m4 3 16 10-8 2-3 7L4 3Z'],
  'move': ['M12 2v20M2 12h20M9 5l3-3 3 3m-6 14 3 3 3-3M5 9l-3 3 3 3m14-6 3 3-3 3'],
  'layout-grid': ['M3 3h8v8H3zM14 3h7v8h-7zM3 14h8v7H3zM14 14h7v7h-7z'],
  'git-branch': ['M6 3a3 3 0 1 0 0 6 3 3 0 0 0 0-6Zm0 12a3 3 0 1 0 0 6 3 3 0 0 0 0-6Zm12-12a3 3 0 1 0 0 6 3 3 0 0 0 0-6ZM6 9v6m12-6c0 5-12 3-12 6'],
  'circle-help': ['M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18ZM9 9a3 3 0 0 1 6 0c0 2-3 3-3 5m0 3h.01'],
  'braces': ['M8 3H6v6l-3 3 3 3v6h2m8-18h2v6l3 3-3 3v6h-2'],
  'send': ['m3 3 19 9-19 9 3-9-3-9Zm3 9h16'],
  'message-circle': ['M21 11.5a8.5 8.5 0 0 1-12.4 7.5L3 21l2-5.6A8.5 8.5 0 1 1 21 11.5Z'],
  'network': ['M9 2h6v6H9zM2 16h6v6H2zM16 16h6v6h-6zM12 8v4H5v4m7-4h7v4'],
}
const aliases: Record<string, string> = {
  'code': 'code-xml', 'bot': 'workflow', 'rotate-cw': 'refresh-cw', 'play-circle': 'play',
  'fit': 'scan', 'user': 'circle', 'bar-chart': 'chart-no-axes-combined',
}

export function Icon({ name, size = 18, className, style }: {
  name: string; size?: number; className?: string; style?: CSSProperties
}) {
  const direct = Object.hasOwn(paths, name) ? paths[name] : undefined
  const alias = Object.hasOwn(aliases, name) ? aliases[name] : undefined
  const data = direct ?? (alias && Object.hasOwn(paths, alias) ? paths[alias] : undefined) ?? paths.circle
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" className={className} style={style} aria-hidden="true">
    {data.map((d, i) => <path key={i} d={d} />)}
  </svg>
}

export function BrandMark() {
  return <svg className="brand-mark" width="34" height="34" viewBox="0 0 40 40" aria-hidden="true">
    <rect x="1" y="1" width="38" height="38" rx="10" fill="#101315" stroke="#465052" />
    <path d="M11 10h5v8h8v-8h5v20h-5v-8h-8v8h-5z" fill="#fff" />
  </svg>
}
