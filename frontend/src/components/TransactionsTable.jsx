import { useState, useEffect } from 'react'
import { Link } from 'react-router-dom'

// Transaction code colors and labels
const TX_CODE = {
  P: { label: 'Purchase', cls: 'text-green bg-green/10 border-green/30' },
  S: { label: 'Sale', cls: 'text-red bg-red/10 border-red/30' },
  A: { label: 'Grant', cls: 'text-blue-400 bg-blue-400/10 border-blue-400/30' },
  D: { label: 'Disposition', cls: 'text-orange-400 bg-orange-400/10 border-orange-400/30' },
  M: { label: 'Exercise', cls: 'text-purple-400 bg-purple-400/10 border-purple-400/30' },
  C: { label: 'Conversion', cls: 'text-muted bg-border border-border' },
  X: { label: 'Expire', cls: 'text-muted bg-border border-border' },
  G: { label: 'Gift', cls: 'text-yellow-400 bg-yellow-400/10 border-yellow-400/30' },
}

function fmtNumber(n) {
  if (!n) return '—'
  return Number(n).toLocaleString('en-US', { maximumFractionDigits: 0 })
}

function fmtMoney(n) {
  if (!n) return '—'
  return '$' + Number(n).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

function fmtValue(shares, price) {
  if (!shares || !price) return '—'
  const val = Math.abs(Number(shares)) * Number(price)
  if (val >= 1_000_000) return `$${(val / 1_000_000).toFixed(1)}M`
  if (val >= 1_000) return `$${(val / 1_000).toFixed(0)}K`
  return `$${val.toFixed(0)}`
}

export default function TransactionsTable({ personId }) {
  const [data, setData] = useState(null)
  const [page, setPage] = useState(0)
  const [loading, setLoading] = useState(false)
  const PAGE_SIZE = 50

  const fetchPage = (p) => {
    setLoading(true)
    fetch(`/api/directors/${personId}/transactions?page=${p}&page_size=${PAGE_SIZE}`)
      .then(r => r.json())
      .then(d => {
        setData(d)
        setPage(p)
        setLoading(false)
      })
      .catch(() => setLoading(false))
  }

  useEffect(() => {
    fetchPage(0)
  }, [personId])

  if (!data) return <Spinner />
  if (data.total === 0) {
    return <p className="text-muted text-sm py-4">No insider transactions found.</p>
  }

  const totalPages = Math.ceil(data.total / PAGE_SIZE)

  return (
    <div>
      <div className="flex items-center justify-between mb-4">
        <p className="text-muted text-xs font-mono">
          {data.total.toLocaleString()} transactions · Page {page + 1} of {totalPages}
        </p>
        <div className="flex gap-2">
          <button
            onClick={() => fetchPage(page - 1)}
            disabled={page === 0 || loading}
            className="px-3 py-1 text-xs border border-border rounded text-muted hover:border-accent
                       hover:text-accent disabled:opacity-30 transition-colors"
          >
            ← Prev
          </button>
          <button
            onClick={() => fetchPage(page + 1)}
            disabled={page >= totalPages - 1 || loading}
            className="px-3 py-1 text-xs border border-border rounded text-muted hover:border-accent
                       hover:text-accent disabled:opacity-30 transition-colors"
          >
            Next →
          </button>
        </div>
      </div>

      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-muted text-xs font-mono uppercase tracking-wider border-b border-border">
              <th className="text-left py-2 pr-4">Date</th>
              <th className="text-left py-2 pr-4">Company</th>
              <th className="text-left py-2 pr-4">Type</th>
              <th className="text-left py-2 pr-4 hidden sm:table-cell">Security</th>
              <th className="text-right py-2 pr-4">Shares</th>
              <th className="text-right py-2 pr-4 hidden md:table-cell">Price</th>
              <th className="text-right py-2">Value</th>
            </tr>
          </thead>
          <tbody>
            {data.transactions.map((tx, i) => {
              const code = tx.transaction_code?.trim()
              const codeInfo = TX_CODE[code] || { label: code || '?', cls: 'text-muted bg-border border-border' }
              const isDisposed = tx.acquired_disposed === 'D'

              return (
                <tr key={tx.id || i} className="border-b border-border last:border-0 hover:bg-border/20 transition-colors">
                  <td className="py-2.5 pr-4 font-mono text-xs text-muted whitespace-nowrap">
                    {(tx.transaction_date || '').slice(0, 10) || '—'}
                  </td>
                  <td className="py-2.5 pr-4">
                    {tx.issuer_ticker ? (
                      <Link
                        to={`/company/${tx.issuer_ticker}`}
                        className="font-mono text-accent text-xs hover:underline"
                      >
                        {tx.issuer_ticker}
                      </Link>
                    ) : '—'}
                  </td>
                  <td className="py-2.5 pr-4">
                    <span className={`text-xs px-2 py-0.5 rounded border font-mono ${codeInfo.cls}`}>
                      {codeInfo.label}
                    </span>
                  </td>
                  <td className="py-2.5 pr-4 text-muted text-xs hidden sm:table-cell max-w-[160px] truncate">
                    {tx.security_title || '—'}
                  </td>
                  <td className={`py-2.5 pr-4 font-mono text-xs text-right ${isDisposed ? 'text-red' : 'text-green'}`}>
                    {tx.shares ? `${isDisposed ? '-' : '+'}${fmtNumber(Math.abs(tx.shares))}` : '—'}
                  </td>
                  <td className="py-2.5 pr-4 font-mono text-xs text-right text-muted hidden md:table-cell">
                    {fmtMoney(tx.price_per_share)}
                  </td>
                  <td className={`py-2.5 font-mono text-xs text-right ${isDisposed ? 'text-red' : 'text-green'}`}>
                    {fmtValue(tx.shares, tx.price_per_share)}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>

      {totalPages > 1 && (
        <div className="flex justify-center mt-4 gap-2">
          <button
            onClick={() => fetchPage(page - 1)}
            disabled={page === 0 || loading}
            className="px-4 py-1.5 text-xs border border-border rounded text-muted hover:border-accent
                       hover:text-accent disabled:opacity-30 transition-colors"
          >
            ← Previous
          </button>
          <span className="text-muted text-xs flex items-center px-2">
            {page + 1} / {totalPages}
          </span>
          <button
            onClick={() => fetchPage(page + 1)}
            disabled={page >= totalPages - 1 || loading}
            className="px-4 py-1.5 text-xs border border-border rounded text-muted hover:border-accent
                       hover:text-accent disabled:opacity-30 transition-colors"
          >
            Next →
          </button>
        </div>
      )}
    </div>
  )
}

function Spinner() {
  return (
    <div className="flex justify-center py-8">
      <svg className="animate-spin h-8 w-8 text-accent" viewBox="0 0 24 24" fill="none">
        <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4"/>
        <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z"/>
      </svg>
    </div>
  )
}
