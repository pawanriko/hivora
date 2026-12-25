import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { CSSProperties, PointerEvent as ReactPointerEvent } from 'react'
import { Icon } from './Icon'
import { getNode, nodeStep } from './graph'
import type { Agent, NodeInfo, RunDetail } from './types'
import './canvas.css'

type Props = {
  agents: Agent[]
  run: RunDetail | null
  goal: string
  selected: string
  onSelect: (id: string) => void
  replayStep: number | null
  fitKey: number
}

type Point = { x: number; y: number }
type Positions = Record<string, Point>
type Camera = Point & { zoom: number }
type Press = { from: Point; origin: Point; node?: string; dragged: boolean }

const W = 200, H = 116, DX = 274, DY = 174
const STORE = 'hivora.canvas.positions.v1'
const clip = (z: number) => Math.max(.25, Math.min(2.5, z))
const distance = (a: Point, b: Point) => Math.hypot(a.x - b.x, a.y - b.y)
const midpoint = (a: Point, b: Point) => ({ x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 })

function loadPositions(): Positions {
  try {
    const saved = JSON.parse(localStorage.getItem(STORE) ?? '{}')
    return Object.fromEntries(Object.entries(saved as Positions).filter(([, p]) =>
      p && Number.isFinite(p.x) && Number.isFinite(p.y) &&
      Math.abs(p.x) <= 10000 && Math.abs(p.y) <= 10000
    ))
  } catch { return {} }
}

function layout(specialists: string[], portrait: boolean): Positions {
  if (portrait) {
    return Object.fromEntries([
      ['goal', { x: 0, y: 0 }],
      ['orchestrator', { x: DX, y: 0 }],
      ...specialists.map((slug, i) => [slug, {
        x: i % 2 * DX, y: 158 + Math.floor(i / 2) * 144,
      }]),
      ['final', { x: DX / 2, y: 172 + Math.ceil(specialists.length / 2) * 144 }],
    ])
  }
  const center = Math.max(DY, (specialists.length - 1) * DY / 4)
  return Object.fromEntries([
    ['goal', { x: 0, y: center - DY }],
    ['orchestrator', { x: 0, y: center }],
    ...specialists.map((slug, i) => [slug, { x: DX * (1 + i % 2), y: i * DY / 2 }]),
    ['final', { x: 3 * DX, y: center }],
  ])
}

// In portrait the input branches run down the middle, returns around the outside.
function phoneWires(source: Point, target: Point, output: Point, right: boolean) {
  const x = source.x + W / 2, y = source.y + H
  const inner = target.x + (right ? 0 : W), outer = target.x + (right ? W : 0)
  const v = target.y + H / 2, lane = source.x - (DX - W) / 2
  const side = outer + (right ? 34 : -34), end = output.x + (right ? W : 0)
  const bottom = output.y + H / 2
  return {
    incoming: `M${x} ${y} C${x} ${y+34} ${lane} ${y+4} ${lane} ${y+44} V${v-28} Q${lane} ${v} ${inner} ${v}`,
    outgoing: `M${outer} ${v} C${side} ${v} ${side} ${bottom} ${end} ${bottom}`,
  }
}

function bounds(points: Positions) {
  const xs = Object.values(points).map(p => p.x)
  const ys = Object.values(points).map(p => p.y)
  const x = Math.min(...xs), y = Math.min(...ys)
  return { x, y, width: Math.max(...xs) + W - x, height: Math.max(...ys) + H - y }
}

// Staggering the two columns leaves open lanes through the opposite column.
// Bend near the hub to keep long connections clear of the intervening cards.
function wire(source: Point, target: Point, inbound: boolean) {
  const x = source.x + W, y = source.y + H / 2
  const u = target.x, v = target.y + H / 2
  const reach = Math.min(Math.max(u - x, 0), DX - W)
  const start = inbound ? x : u - reach
  const end = inbound ? x + reach : u
  const bend = Math.max(36, reach * .58)
  if (u < x) return `M${x} ${y} C${x + 90} ${y} ${u - 90} ${v} ${u} ${v}`
  return `M${x} ${y} H${start} C${start + bend} ${y} ${end - bend} ${v} ${end} ${v} H${u}`
}

function elapsed(node: NodeInfo, run: RunDetail | null) {
  const start = node.kind === 'final' ? run?.created_at : node.task?.started_at
  const end = node.kind === 'final' ? run?.finished_at : node.task?.finished_at
  if (!start || !end || !['done', 'failed'].includes(node.status)) return '—'
  const ms = Math.max(0, Date.parse(end) - Date.parse(start))
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`
}

export function Canvas({ agents, run, goal, selected, onSelect, replayStep, fitKey }: Props) {
  const surface = useRef<HTMLDivElement>(null)
  const [size, setSize] = useState({ width: 0, height: 0 })
  const [saved, setSaved] = useState(loadPositions)
  const [camera, setCamera] = useState<Camera>({ x: 0, y: 0, zoom: 1 })
  const [dragging, setDragging] = useState('')
  const pointers = useRef(new Map<number, Point>())
  const press = useRef<Press | null>(null)
  const specialists = agents.map(a => a.slug).filter(id => id !== 'orchestrator')
  const portrait = size.width < 620 && size.height > size.width
  const keyFor = (id: string) => portrait ? 'portrait:' + id : id
  const defaults = layout(specialists, portrait)
  const ids = Object.keys(defaults)
  const points: Positions = Object.fromEntries(ids.map(id => [id, saved[keyFor(id)] ?? defaults[id]]))
  const box = bounds(points)
  const nodes = ids.map(id => getNode(id, agents, run, replayStep)).filter((n): n is NodeInfo => !!n)
  const byId = new Map(nodes.map(n => [n.id, n]))

  useEffect(() => {
    if (dragging) return
    try {
      if (Object.keys(saved).length) localStorage.setItem(STORE, JSON.stringify(saved))
      else localStorage.removeItem(STORE)
    } catch { /* Storage may be blocked. The in-memory layout still works. */ }
  }, [saved, dragging])

  function fit(positions: Positions) {
    const el = surface.current
    if (!el?.clientWidth || !el.clientHeight) return
    const width = el.clientWidth, height = el.clientHeight
    const b = bounds(positions)
    const pad = width < 520 ? 14 : 24
    const available = height - (height > 320 ? 56 : 0)
    const zoom = clip(Math.min(1.15, (width - 2 * pad) / (b.width + (portrait ? 60 : 0)), (available - 2 * pad) / b.height))
    setSize({ width, height })
    setCamera({
      x: width / 2 - (b.x + b.width / 2) * zoom,
      y: available / 2 - (b.y + b.height / 2) * zoom,
      zoom,
    })
  }

  const latest = useRef(points)
  useLayoutEffect(() => { latest.current = points })
  const layoutKey = ids.join('|')
  useLayoutEffect(() => {
    const resize = () => fit(latest.current)
    resize()
    const observer = new ResizeObserver(resize)
    observer.observe(surface.current!)
    return () => observer.disconnect()
  }, [fitKey, layoutKey, portrait])

  // Scale around the world point under the cursor (or between two fingers).
  function zoomAt(factor: number, from: Point, to: Point = from) {
    setCamera(c => {
      const zoom = clip(c.zoom * factor)
      const ratio = zoom / c.zoom
      return { x: to.x - (from.x - c.x) * ratio, y: to.y - (from.y - c.y) * ratio, zoom }
    })
  }
  function zoomCenter(factor: number) {
    zoomAt(factor, { x: size.width / 2, y: size.height / 2 })
  }
  useEffect(() => {
    const el = surface.current!
    function wheel(e: WheelEvent) {
      if (!e.ctrlKey && !e.metaKey) return
      e.preventDefault()
      const rect = el.getBoundingClientRect()
      const delta = e.deltaY * (e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? rect.height : 1)
      zoomAt(Math.exp(-delta * .002), { x: e.clientX - rect.left, y: e.clientY - rect.top })
    }
    el.addEventListener('wheel', wheel, { passive: false })
    return () => el.removeEventListener('wheel', wheel)
  }, [])

  function local(e: ReactPointerEvent) {
    const rect = e.currentTarget.getBoundingClientRect()
    return { x: e.clientX - rect.left, y: e.clientY - rect.top }
  }
  function down(e: ReactPointerEvent<HTMLDivElement>) {
    if (e.button !== 0 || pointers.current.size >= 2) return
    e.currentTarget.setPointerCapture(e.pointerId)
    const from = local(e)
    pointers.current.set(e.pointerId, from)
    if (pointers.current.size === 2) {
      press.current = null
      setDragging('pan')
      return
    }
    const node = (e.target as Element).closest<HTMLElement>('[data-node]')?.dataset.node
    press.current = { node, from, origin: node ? points[node] : camera, dragged: false }
  }
  function move(e: ReactPointerEvent<HTMLDivElement>) {
    const active = pointers.current
    const previous = active.get(e.pointerId)
    if (!previous) return
    const to = local(e)
    active.set(e.pointerId, to)
    if (active.size === 2) {
      const other = [...active.entries()].find(([id]) => id !== e.pointerId)![1]
      const ratio = Math.max(1, distance(other, to)) / Math.max(1, distance(other, previous))
      zoomAt(ratio, midpoint(other, previous), midpoint(other, to))
      return
    }
    const p = press.current
    if (!p || (!p.dragged && distance(p.from, to) < 5)) return
    p.dragged = true
    setDragging(p.node ?? 'pan')
    const divisor = p.node ? camera.zoom : 1
    const x = p.origin.x + (to.x - p.from.x) / divisor
    const y = p.origin.y + (to.y - p.from.y) / divisor
    if (p.node) setSaved(s => ({ ...s, [keyFor(p.node!)]: { x, y } }))
    else setCamera(c => ({ ...c, x, y }))
  }
  function end(e: ReactPointerEvent<HTMLDivElement>) {
    if (!pointers.current.delete(e.pointerId)) return
    const p = press.current
    if (pointers.current.size === 1) {
      const [from] = pointers.current.values()
      press.current = { from, origin: camera, dragged: true }
      return
    }
    press.current = null
    setDragging('')
    if (e.type === 'pointerup' && p?.node && !p.dragged && distance(p.from, local(e)) < 5) {
      onSelect(p.node)
    }
  }

  const goalPoint = points.goal, boss = points.orchestrator
  const mid = (goalPoint.y + H + boss.y) / 2
  const paths = [{
    from: 'goal', to: 'orchestrator',
    d: portrait ? wire(goalPoint, boss, true) :
      `M${goalPoint.x + W / 2} ${goalPoint.y + H} C${goalPoint.x + W / 2} ${mid} ${boss.x + W / 2} ${mid} ${boss.x + W / 2} ${boss.y}`,
  }, ...specialists.flatMap((id, i) => {
    const phone = portrait && phoneWires(boss, points[id], points.final, i % 2 === 1)
    return [
      { from: 'orchestrator', to: id, d: phone ? phone.incoming : wire(boss, points[id], true) },
      { from: id, to: 'final', d: phone ? phone.outgoing : wire(points[id], points.final, false) },
    ]
  })]
  const spacing = camera.zoom * (camera.zoom < .5 ? 48 : 24)
  const mapWidth = box.width + 96, mapHeight = box.height + 96

  return <div className="hv-canvas" data-portrait={portrait} data-compact={camera.zoom < .75}>
    <div ref={surface} className="hv-plane" role="group" aria-label="Workflow canvas"
      data-dragging={!!dragging}
      onPointerDown={down} onPointerMove={move} onPointerUp={end} onPointerCancel={end}
      onLostPointerCapture={end}
      style={{ backgroundSize: `${spacing}px ${spacing}px`, backgroundPosition: `${camera.x}px ${camera.y}px` }}>
      <div className="hv-world" style={{ transform: `translate(${camera.x}px, ${camera.y}px) scale(${camera.zoom})` }}>
        <svg className="hv-wires" width="1" height="1" aria-hidden="true">
          {paths.map(({ from, to, d }) => {
            const a = byId.get(from)?.status, b = byId.get(to)?.status
            if (!a || !b) return null
            const state = a === 'done' && ['working', 'done', 'failed'].includes(b) ? b : 'idle'
            return <path key={from + '/' + to} d={d} data-status={state}
              data-focus={selected === from || selected === to} />
          })}
        </svg>
        {nodes.map(n => {
          const p = points[n.id]
          const tint = n.kind === 'goal' ? '#c89655' : n.id === 'orchestrator' || n.kind === 'final'
            ? 'var(--accent)' : 'var(--muted)' 
          const role = n.kind === 'goal' ? (run?.goal || goal || n.role) : n.role
          return <button type="button" className="hv-node" key={n.id}
            data-node={n.id} data-status={n.status} data-moving={dragging === n.id}
            aria-pressed={selected === n.id} title={`${n.title} · ${role}`}
            onClick={e => { if (e.detail === 0) onSelect(n.id) }}
            onKeyDown={e => {
              const direction: Record<string, number[]> = {
                ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1],
              }
              const dir = direction[e.key]
              if (!dir) return
              e.preventDefault()
              const step = e.shiftKey ? 1 : 12
              setSaved(s => ({ ...s, [keyFor(n.id)]: { x: p.x + dir[0] * step, y: p.y + dir[1] * step } }))
            }}
            style={{ left: p.x, top: p.y, width: W, height: H, '--node-color': tint } as CSSProperties}>
            {n.kind !== 'goal' && <span className="hv-port hv-in" />}
            <span className="hv-head">
              <span className="hv-chip"><Icon name={n.icon} size={22} /></span>
              <span className="hv-label"><strong>{n.title}</strong><span>{role}</span></span>
            </span>
            <span className="hv-step" title={nodeStep(n)}>{nodeStep(n)}</span>
            <span className="hv-foot">
              <span className="hv-state">{n.status.replace('-', ' ')}</span>
              <span className="hv-time"><Icon name="clock" size={13} />{elapsed(n, run)}</span>
            </span>
            {(n.kind !== 'final' || portrait) && <span className="hv-port hv-out" />}
          </button>
        })}
      </div>
    </div>
    <button type="button" className="hv-map" title="Click the minimap to recenter" aria-label="Recenter canvas with minimap"
      onClick={e => {
        if (!e.detail) return fit(points)
        const rect = e.currentTarget.getBoundingClientRect()
        const x = box.x - 48 + (e.clientX - rect.left) * mapWidth / rect.width
        const y = box.y - 48 + (e.clientY - rect.top) * mapHeight / rect.height
        setCamera(c => ({ ...c, x: size.width / 2 - x * c.zoom, y: size.height / 2 - y * c.zoom }))
      }}>
      <svg viewBox={`${box.x - 48} ${box.y - 48} ${mapWidth} ${mapHeight}`} preserveAspectRatio="none" aria-hidden="true">
        {nodes.map(n => <rect key={n.id} {...points[n.id]} width={W} height={H} rx="15"
          fill={n.id === selected || n.status === 'done' ? 'var(--accent)' : 'var(--subtle)'} />)}
        <rect className="hv-viewport" x={-camera.x / camera.zoom} y={-camera.y / camera.zoom}
          width={size.width / camera.zoom} height={size.height / camera.zoom} />
      </svg>
    </button>
    <div className="hv-tools" role="group" aria-label="Canvas controls">
      <button type="button" title="Zoom out" aria-label="Zoom out" disabled={camera.zoom <= .25}
        onClick={() => zoomCenter(1 / 1.35)}><Icon name="minus" size={14} /></button>
      <button type="button" title="Zoom to 100%" aria-label="Zoom to 100%"
        onClick={() => zoomCenter(1 / camera.zoom)}>{Math.round(camera.zoom * 100)}%</button>
      <button type="button" title="Zoom in" aria-label="Zoom in" disabled={camera.zoom >= 2.5}
        onClick={() => zoomCenter(1.35)}><Icon name="plus" size={14} /></button>
      <span />
      <button type="button" title="Fit view" aria-label="Fit view"
        onClick={() => fit(points)}><Icon name="scan" size={14} /></button>
      <button type="button" title="Reset layout" aria-label="Reset layout"
        onClick={() => {
          setSaved(s => Object.fromEntries(Object.entries(s).filter(([id]) => id.startsWith('portrait:') !== portrait)))
          fit(defaults)
        }}><Icon name="rotate-ccw" size={14} /></button>
    </div>
  </div>
}
