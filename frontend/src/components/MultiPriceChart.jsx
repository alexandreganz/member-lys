import {
  ResponsiveContainer,
  LineChart,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Legend,
  ReferenceArea,
  ReferenceLine,
} from 'recharts'

const COLORS = [
  '#00d4ff', // accent cyan  — primary ticker
  '#ff6b6b', // red
  '#ffd93d', // yellow
  '#6bcb77', // green
  '#4d96ff', // blue
  '#ff922b', // orange
  '#cc5de8', // purple
  '#20c997', // teal
]

const CustomTooltip = ({ active, payload, label }) => {
  if (!active || !payload?.length) return null
  return (
    <div className="bg-card border border-border rounded-lg px-3 py-2 shadow-xl">
      <p className="text-muted text-xs mb-2">{label}</p>
      {payload.map(p => (
        <div key={p.dataKey} className="flex items-center gap-2 mb-1">
          <span style={{ color: p.color }} className="font-mono text-xs w-14 shrink-0">{p.dataKey}</span>
          <span className="font-mono text-sm" style={{ color: p.color }}>
            ${Number(p.value).toFixed(2)}
          </span>
        </div>
      ))}
    </div>
  )
}

/**
 * pricesByTicker:  { AAPL: [[date, price], ...], MSFT: [...] }
 * primaryTicker:   string — always rendered first in accent cyan
 * tenureByTicker:  { AAPL: '2001', MSFT: '2011-06', JPM: '2018' }
 *                  first_elected strings per ticker (may be year-only or full date)
 */
export default function MultiPriceChart({ pricesByTicker, primaryTicker, tenureByTicker = {} }) {
  // Put primary ticker first so it always gets COLORS[0] (cyan)
  const otherTickers = Object.keys(pricesByTicker).filter(t => t !== primaryTicker)
  const tickers = primaryTicker
    ? [primaryTicker, ...otherTickers]
    : Object.keys(pricesByTicker)

  if (tickers.length === 0) return null

  // Unified date-indexed dataset, downsampled to ~300 pts per ticker
  const dateMap = new Map()
  for (const ticker of tickers) {
    const arr = pricesByTicker[ticker] || []
    const step = Math.max(1, Math.floor(arr.length / 300))
    arr.filter((_, i) => i % step === 0).forEach(([date, price]) => {
      if (!dateMap.has(date)) dateMap.set(date, { date })
      dateMap.get(date)[ticker] = price
    })
  }
  const chartData = Array.from(dateMap.values()).sort((a, b) => a.date.localeCompare(b.date))
  const chartDates = chartData.map(d => d.date)
  const chartStart = chartDates[0] ?? ''
  const chartEnd   = chartDates[chartDates.length - 1] ?? ''

  // Snap a raw date string to the first chartDate >= target
  function snapToNext(target) {
    for (const d of chartDates) if (d >= target) return d
    return null
  }

  // Build per-ticker tenure snap info
  const tenureSnaps = {} // { ticker: { snappedX1: str|null, joinedBeforeData: bool, year: str } }
  for (const [t, firstElected] of Object.entries(tenureByTicker)) {
    if (!firstElected) continue
    const m = String(firstElected).match(/\d{4}/)
    if (!m) continue
    const x1raw = `${m[0]}-01-01`
    const joinedBeforeData = x1raw < chartStart
    tenureSnaps[t] = {
      snappedX1: joinedBeforeData ? null : snapToNext(x1raw),
      joinedBeforeData,
      year: m[0],
    }
  }

  const hasTenure = Object.keys(tenureSnaps).length > 0

  return (
    <div style={{ width: '100%', height: 340 }}>
      <ResponsiveContainer>
        <LineChart data={chartData} margin={{ top: 5, right: 10, bottom: 5, left: 10 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="#2a2a2a" />
          <XAxis
            dataKey="date"
            tick={{ fill: '#888', fontSize: 10, fontFamily: 'JetBrains Mono' }}
            tickLine={false}
            axisLine={false}
            tickFormatter={v => v.slice(0, 7)}
            interval={Math.floor(chartData.length / 8)}
          />
          <YAxis
            tick={{ fill: '#888', fontSize: 10, fontFamily: 'JetBrains Mono' }}
            tickLine={false}
            axisLine={false}
            tickFormatter={v => `$${v.toFixed(0)}`}
            width={55}
          />
          <Tooltip content={<CustomTooltip />} />
          <Legend
            formatter={value => (
              <span style={{ fontFamily: 'JetBrains Mono', fontSize: 11, color: '#f5f5f5' }}>{value}</span>
            )}
          />

          {/* Per-ticker tenure shading — one ReferenceArea per company */}
          {tickers.map((t, i) => {
            const snap = tenureSnaps[t]
            if (!snap?.snappedX1 || !chartEnd) return null
            return (
              <ReferenceArea
                key={`area-${t}`}
                x1={snap.snappedX1}
                x2={chartEnd}
                fill={COLORS[i % COLORS.length]}
                fillOpacity={0.06}
                stroke={COLORS[i % COLORS.length]}
                strokeOpacity={0.15}
                strokeDasharray="3 3"
              />
            )
          })}

          {/* Vertical join-date lines (only for tickers that joined within chart range) */}
          {tickers.map((t, i) => {
            const snap = tenureSnaps[t]
            if (!snap?.snappedX1) return null
            return (
              <ReferenceLine
                key={`line-${t}`}
                x={snap.snappedX1}
                stroke={COLORS[i % COLORS.length]}
                strokeWidth={1}
                strokeDasharray="4 3"
                strokeOpacity={0.7}
              />
            )
          })}

          {tickers.map((ticker, i) => (
            <Line
              key={ticker}
              type="monotone"
              dataKey={ticker}
              stroke={COLORS[i % COLORS.length]}
              strokeWidth={ticker === primaryTicker ? 2 : 1.5}
              dot={false}
              activeDot={{ r: 3 }}
              connectNulls
            />
          ))}
        </LineChart>
      </ResponsiveContainer>

      {/* Tenure caption */}
      {hasTenure && (
        <div className="flex flex-wrap gap-x-4 gap-y-0.5 mt-2 justify-center">
          {tickers.filter(t => tenureSnaps[t]).map((t, i) => {
            const snap = tenureSnaps[t]
            return (
              <span key={t} className="text-xs font-mono" style={{ color: COLORS[tickers.indexOf(t) % COLORS.length] }}>
                {t}: since {snap.year}{snap.joinedBeforeData ? ' (pre-chart)' : ''}
              </span>
            )
          })}
        </div>
      )}
    </div>
  )
}
