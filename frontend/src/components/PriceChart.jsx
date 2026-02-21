import {
  ResponsiveContainer,
  LineChart,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ReferenceLine,
} from 'recharts'

const CustomTooltip = ({ active, payload, label }) => {
  if (!active || !payload?.length) return null
  return (
    <div className="bg-card border border-border rounded-lg px-3 py-2 shadow-xl">
      <p className="text-muted text-xs mb-1">{label}</p>
      <p className="font-mono text-accent text-sm">
        ${payload[0].value.toFixed(2)}
      </p>
    </div>
  )
}

export default function PriceChart({ data, ticker }) {
  if (!data || data.length === 0) return null

  // Downsample to ~500 points for performance
  const step = Math.max(1, Math.floor(data.length / 500))
  const chartData = data
    .filter((_, i) => i % step === 0)
    .map(([date, price]) => ({ date, price }))

  const prices = chartData.map(d => d.price)
  const minPrice = Math.min(...prices) * 0.95
  const maxPrice = Math.max(...prices) * 1.05

  return (
    <div style={{ width: '100%', height: 300 }}>
      <ResponsiveContainer>
        <LineChart data={chartData} margin={{ top: 5, right: 10, bottom: 5, left: 10 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="#2a2a2a" />
          <XAxis
            dataKey="date"
            tick={{ fill: '#888', fontSize: 11, fontFamily: 'JetBrains Mono' }}
            tickLine={false}
            axisLine={false}
            tickFormatter={v => v.slice(0, 7)}
            interval={Math.floor(chartData.length / 8)}
          />
          <YAxis
            domain={[minPrice, maxPrice]}
            tick={{ fill: '#888', fontSize: 11, fontFamily: 'JetBrains Mono' }}
            tickLine={false}
            axisLine={false}
            tickFormatter={v => `$${v.toFixed(0)}`}
            width={55}
          />
          <Tooltip content={<CustomTooltip />} />
          <Line
            type="monotone"
            dataKey="price"
            stroke="#00d4ff"
            strokeWidth={1.5}
            dot={false}
            activeDot={{ r: 4, fill: '#00d4ff' }}
          />
        </LineChart>
      </ResponsiveContainer>
    </div>
  )
}
