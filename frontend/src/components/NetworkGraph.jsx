import { useState, useEffect, useMemo } from 'react'
import { useNavigate } from 'react-router-dom'

const SECTOR_COLORS = {
  'Information Technology':   '#00d4ff',
  'Health Care':              '#6bcb77',
  'Financials':               '#ffd93d',
  'Consumer Discretionary':   '#ff6b6b',
  'Communication Services':   '#cc5de8',
  'Industrials':              '#ff922b',
  'Consumer Staples':         '#74c0fc',
  'Energy':                   '#f08c00',
  'Utilities':                '#20c997',
  'Real Estate':              '#a9e34b',
  'Materials':                '#94d82d',
}

function sectorColor(sector) {
  return SECTOR_COLORS[sector] || '#555555'
}

// Simple force-directed layout (pure JS, no d3)
function runForceLayout(nodes, links, W, H) {
  if (!nodes.length) return {}

  const rng = mulberry32(42) // deterministic seed
  const pos = {}
  nodes.forEach((node, i) => {
    const angle = (2 * Math.PI * i) / nodes.length
    const r = Math.min(W, H) * 0.28
    pos[node.id] = {
      x: W / 2 + Math.cos(angle) * r + (rng() - 0.5) * 20,
      y: H / 2 + Math.sin(angle) * r + (rng() - 0.5) * 20,
      vx: 0, vy: 0,
    }
  })

  const REPULSION   = 3500
  const SPRING_LEN  = 130
  const SPRING_K    = 0.12
  const GRAVITY     = 0.015
  const DAMPING     = 0.82
  const ITERS       = 200

  for (let iter = 0; iter < ITERS; iter++) {
    const alpha = 1 - iter / ITERS

    // Repulsion
    for (let i = 0; i < nodes.length; i++) {
      for (let j = i + 1; j < nodes.length; j++) {
        const a = pos[nodes[i].id], b = pos[nodes[j].id]
        const dx = a.x - b.x, dy = a.y - b.y
        const dist = Math.sqrt(dx * dx + dy * dy) || 0.01
        const f = (REPULSION * alpha) / (dist * dist)
        const fx = (dx / dist) * f, fy = (dy / dist) * f
        a.vx += fx; a.vy += fy
        b.vx -= fx; b.vy -= fy
      }
    }

    // Springs
    links.forEach(({ source, target }) => {
      const s = pos[source], t = pos[target]
      if (!s || !t) return
      const dx = t.x - s.x, dy = t.y - s.y
      const dist = Math.sqrt(dx * dx + dy * dy) || 0.01
      const f = SPRING_K * alpha * (dist - SPRING_LEN)
      const fx = (dx / dist) * f, fy = (dy / dist) * f
      s.vx += fx; s.vy += fy
      t.vx -= fx; t.vy -= fy
    })

    // Gravity + integrate + dampen + clamp
    nodes.forEach(({ id }) => {
      const p = pos[id]
      p.vx += (W / 2 - p.x) * GRAVITY * alpha
      p.vy += (H / 2 - p.y) * GRAVITY * alpha
      p.vx *= DAMPING; p.vy *= DAMPING
      p.x += p.vx; p.y += p.vy
      p.x = Math.max(52, Math.min(W - 52, p.x))
      p.y = Math.max(28, Math.min(H - 28, p.y))
    })
  }

  return pos
}

// Seeded PRNG so layout is deterministic across renders
function mulberry32(seed) {
  return function () {
    seed |= 0; seed = seed + 0x6D2B79F5 | 0
    let t = Math.imul(seed ^ seed >>> 15, 1 | seed)
    t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t
    return ((t ^ t >>> 14) >>> 0) / 4294967296
  }
}

export default function NetworkGraph({ data, focalTicker, highlightPersonId }) {
  const navigate = useNavigate()
  const [hovered, setHovered] = useState(null)
  const [tooltip, setTooltip] = useState(null)

  const W = 860, H = 480

  const positions = useMemo(
    () => runForceLayout(data?.nodes || [], data?.links || [], W, H),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [data?.nodes?.length, data?.links?.length]
  )

  if (!data?.nodes?.length) {
    return <p className="text-muted text-sm py-4">No network data available.</p>
  }

  // Mouse hover takes priority; fall back to prop-based selection from board list
  const selectedNodeId = highlightPersonId ? `p_${highlightPersonId}` : null
  const activeNodeId   = hovered || selectedNodeId

  const hoveredLinks = activeNodeId
    ? new Set(
        data.links
          .filter(l => l.source === activeNodeId || l.target === activeNodeId)
          .flatMap(l => [l.source, l.target])
      )
    : null

  const isDimmed = id => hoveredLinks && !hoveredLinks.has(id)

  const sectors = [...new Set(
    data.nodes.filter(n => n.type === 'company' && n.sector).map(n => n.sector)
  )]

  return (
    <div>
      <svg
        width={W}
        height={H}
        className="w-full"
        style={{ maxWidth: W }}
        onMouseLeave={() => { setHovered(null); setTooltip(null) }}
      >
        {/* Edges */}
        {data.links.map((link, i) => {
          const s = positions[link.source], t = positions[link.target]
          if (!s || !t) return null
          const active = activeNodeId && (link.source === activeNodeId || link.target === activeNodeId)
          return (
            <line
              key={i}
              x1={s.x} y1={s.y} x2={t.x} y2={t.y}
              stroke={active ? '#00d4ff' : '#333'}
              strokeWidth={active ? 2 : 1}
              opacity={hoveredLinks && !active ? 0.1 : active ? 0.9 : 0.5}
            />
          )
        })}

        {/* Company nodes */}
        {data.nodes.filter(n => n.type === 'company').map(node => {
          const p = positions[node.id]
          if (!p) return null
          const isFocal = node.ticker === focalTicker
          const color   = isFocal ? '#00d4ff' : sectorColor(node.sector)
          const r       = isFocal ? 18 : activeNodeId === node.id ? 15 : 13
          const dim     = isDimmed(node.id)

          return (
            <g
              key={node.id}
              style={{ cursor: node.ticker ? 'pointer' : 'default' }}
              opacity={dim ? 0.15 : 1}
              onMouseEnter={e => {
                setHovered(node.id)
                setTooltip({ x: p.x, y: p.y - r - 6, text: node.label, sub: node.sector })
              }}
              onMouseLeave={() => { setHovered(null); setTooltip(null) }}
              onClick={() => node.ticker && !isFocal && navigate(`/company/${node.ticker}`)}
            >
              <circle
                cx={p.x} cy={p.y} r={r}
                fill={color}
                fillOpacity={isFocal ? 1 : 0.8}
                stroke={activeNodeId === node.id ? '#fff' : 'transparent'}
                strokeWidth={2}
              />
              <text
                x={p.x} y={p.y}
                textAnchor="middle"
                dominantBaseline="middle"
                fill={isFocal ? '#000' : '#fff'}
                fontSize={isFocal ? 10 : 9}
                fontWeight="600"
                fontFamily="JetBrains Mono, monospace"
                style={{ pointerEvents: 'none' }}
              >
                {node.ticker || ''}
              </text>
            </g>
          )
        })}

        {/* Director nodes */}
        {data.nodes.filter(n => n.type === 'director').map(node => {
          const p = positions[node.id]
          if (!p) return null
          const dim        = isDimmed(node.id)
          const isSelected = node.id === selectedNodeId   // prop-based selection
          const isHovered  = node.id === hovered          // mouse hover
          const isActive   = isSelected || isHovered
          const lastName   = node.label.split(' ').slice(-1)[0]

          return (
            <g
              key={node.id}
              style={{ cursor: 'pointer' }}
              opacity={dim ? 0.12 : 1}
              onMouseEnter={() => {
                setHovered(node.id)
                setTooltip({ x: p.x, y: p.y - 16, text: node.label })
              }}
              onMouseLeave={() => { setHovered(null); setTooltip(null) }}
              onClick={() => navigate(`/director/${node.person_id}`)}
            >
              {/* Selection ring for prop-highlighted director */}
              {isSelected && !isHovered && (
                <circle cx={p.x} cy={p.y} r={11} fill="none" stroke="#00d4ff" strokeWidth={1.5} strokeDasharray="3 2" />
              )}
              <circle
                cx={p.x} cy={p.y} r={isActive ? 8 : 6}
                fill={isActive ? '#bbb' : '#666'}
                stroke={isActive ? '#fff' : '#444'}
                strokeWidth={1.5}
              />
              <text
                x={p.x} y={p.y - 11}
                textAnchor="middle"
                fill={isActive ? '#f5f5f5' : '#888'}
                fontSize={9}
                fontFamily="JetBrains Mono, monospace"
                style={{ pointerEvents: 'none' }}
              >
                {lastName}
              </text>
            </g>
          )
        })}

        {/* Hover tooltip */}
        {tooltip && (
          <g style={{ pointerEvents: 'none' }}>
            <rect
              x={tooltip.x - 70} y={tooltip.y - 26}
              width={140} height={tooltip.sub ? 36 : 20}
              rx={4} fill="#1a1a1a" stroke="#2a2a2a"
            />
            <text
              x={tooltip.x} y={tooltip.y - 14}
              textAnchor="middle"
              fill="#f5f5f5" fontSize={11}
              fontFamily="Inter, sans-serif"
            >
              {tooltip.text.length > 22 ? tooltip.text.slice(0, 20) + '…' : tooltip.text}
            </text>
            {tooltip.sub && (
              <text
                x={tooltip.x} y={tooltip.y - 2}
                textAnchor="middle"
                fill="#888" fontSize={9}
                fontFamily="Inter, sans-serif"
              >
                {tooltip.sub}
              </text>
            )}
          </g>
        )}
      </svg>

      {/* Legend */}
      <div className="flex flex-wrap gap-x-5 gap-y-2 mt-3 px-1">
        {sectors.map(s => (
          <div key={s} className="flex items-center gap-1.5">
            <div className="w-3 h-3 rounded-full shrink-0" style={{ background: sectorColor(s) }} />
            <span className="text-muted text-xs">{s}</span>
          </div>
        ))}
        <div className="flex items-center gap-1.5">
          <div className="w-3 h-3 rounded-full bg-[#666] shrink-0" />
          <span className="text-muted text-xs">Director</span>
        </div>
      </div>
      <p className="text-muted text-xs mt-2">
        Select a board member above to highlight their connections · hover to explore · click to navigate
      </p>
    </div>
  )
}
