import { useState, useEffect } from 'react'
import { useParams, Link } from 'react-router-dom'
import MultiPriceChart from '../components/MultiPriceChart.jsx'
import TransactionsTable from '../components/TransactionsTable.jsx'

export default function DirectorProfile() {
  const { personId } = useParams()
  const [director, setDirector]     = useState(null)
  const [prices, setPrices]         = useState({})     // { ticker: [[date, price]] }
  const [tenures, setTenures]       = useState({})     // { ticker: first_elected }
  const [loading, setLoading]       = useState(true)
  const [pricesLoading, setPricesLoading] = useState(true)
  const [error, setError]           = useState(null)

  useEffect(() => {
    setLoading(true)
    setError(null)
    fetch(`/api/directors/${personId}`)
      .then(r => {
        if (!r.ok) throw new Error(`Director ${personId} not found`)
        return r.json()
      })
      .then(data => { setDirector(data); setLoading(false) })
      .catch(e => { setError(e.message); setLoading(false) })

    // API now returns { prices: {...}, tenures: {...} }
    fetch(`/api/directors/${personId}/prices`)
      .then(r => r.json())
      .then(data => {
        setPrices(data.prices ?? data)
        setTenures(data.tenures ?? {})
        setPricesLoading(false)
      })
      .catch(() => setPricesLoading(false))
  }, [personId])

  if (loading) return <LoadingScreen />
  if (error)   return <ErrorScreen message={error} />

  // Display name: prefer name_original from first appearance, fallback to normalized
  const displayName    = (director.appearances?.[0]?.name_original || director.name_normalized || '').trim()
  const currentSeats   = director.appearances?.filter(a => a.is_current) || []
  const historicalSeats = director.appearances?.filter(a => !a.is_current) || []

  return (
    <div className="min-h-screen bg-bg text-text">
      {/* Nav */}
      <nav className="border-b border-border px-6 py-4 flex items-center gap-4">
        <button onClick={() => window.history.back()} className="text-muted hover:text-accent transition-colors text-sm">
          ← Back
        </button>
      </nav>

      <div className="max-w-7xl mx-auto px-6 py-8">
        {/* Header */}
        <div className="mb-8">
          <h1 className="text-3xl font-light capitalize mb-2">{displayName}</h1>
          <div className="flex flex-wrap gap-3 items-center">
            {director.match_confidence && (
              <span className={`text-xs font-mono px-2 py-1 rounded border ${
                director.match_confidence === 'exact' ? 'text-green border-green/30 bg-green/10' :
                director.match_confidence === 'fuzzy' ? 'text-blue-400 border-blue-400/30 bg-blue-400/10' :
                'text-muted border-border'
              }`}>
                SEC CIK: {director.match_confidence}
              </span>
            )}
            {currentSeats.length > 0 && (
              <span className="text-xs text-accent border border-accent/30 bg-accent/10 px-2 py-1 rounded">
                {currentSeats.length} active seat{currentSeats.length !== 1 ? 's' : ''}
              </span>
            )}
          </div>
        </div>

        {/* Board Seats */}
        <Section title="Board Seats">
          {director.appearances?.length > 0 ? (
            <div className="space-y-1">
              {[...currentSeats, ...historicalSeats].map((a, i) => (
                <div key={i} className="flex items-center gap-4 py-2.5 border-b border-border last:border-0">
                  <Link
                    to={`/company/${a.ticker}`}
                    className="font-mono text-accent text-sm w-20 shrink-0 hover:underline"
                  >
                    {a.ticker}
                  </Link>
                  <span className="text-text flex-1 truncate">{a.company_name || a.ticker}</span>
                  {a.position && (
                    <span className="text-muted text-sm hidden md:block">{a.position}</span>
                  )}
                  {a.first_elected && (
                    <span className="text-muted text-xs font-mono hidden lg:block">
                      Since {String(a.first_elected).slice(0, 4)}
                    </span>
                  )}
                  {a.is_independent !== null && a.is_independent !== undefined && (
                    <span className={`text-xs px-2 py-0.5 rounded border ${
                      a.is_independent
                        ? 'text-green border-green/30 bg-green/10'
                        : 'text-muted border-border'
                    }`}>
                      {a.is_independent ? 'Independent' : 'Non-Indep.'}
                    </span>
                  )}
                  {a.is_current ? (
                    <span className="text-xs text-accent border border-accent/30 px-2 py-0.5 rounded">Active</span>
                  ) : (
                    <span className="text-xs text-muted border border-border px-2 py-0.5 rounded">Historical</span>
                  )}
                </div>
              ))}
            </div>
          ) : (
            <EmptyState message="No board appearances found." />
          )}
        </Section>

        {/* Multi-company price overlay */}
        {!pricesLoading && Object.keys(prices).length > 0 && (
          <Section title="Stock Performance (All Current Seats)">
            <MultiPriceChart
              pricesByTicker={prices}
              tenureByTicker={tenures}
            />
          </Section>
        )}
        {pricesLoading && (
          <Section title="Stock Performance (All Current Seats)"><Spinner /></Section>
        )}

        {/* Insider Transactions — always show; backend does dynamic CIK lookup */}
        <Section title="Insider Transactions">
          <TransactionsTable personId={personId} />
        </Section>
      </div>
    </div>
  )
}

function Section({ title, children }) {
  return (
    <div className="mb-10">
      <h2 className="text-sm font-mono text-muted uppercase tracking-widest mb-4">{title}</h2>
      <div className="bg-card rounded-xl border border-border p-6">{children}</div>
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

function EmptyState({ message }) {
  return <p className="text-muted text-sm py-4">{message}</p>
}

function LoadingScreen() {
  return (
    <div className="min-h-screen bg-bg flex items-center justify-center">
      <Spinner />
    </div>
  )
}

function ErrorScreen({ message }) {
  return (
    <div className="min-h-screen bg-bg flex flex-col items-center justify-center gap-4">
      <p className="text-red-400 text-lg">{message}</p>
      <Link to="/" className="text-accent hover:underline">← Return home</Link>
    </div>
  )
}
