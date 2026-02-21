import { useState, useEffect, useMemo } from 'react'
import { useParams, Link } from 'react-router-dom'
import PriceChart from '../components/PriceChart.jsx'
import MultiPriceChart from '../components/MultiPriceChart.jsx'
import BoardMemberList from '../components/BoardMemberList.jsx'
import NetworkGraph from '../components/NetworkGraph.jsx'

const EXCHANGE_COLORS = {
  NASDAQ: 'text-blue-400',
  NYSE: 'text-orange-400',
}

const CHANGE_TYPE_LABEL = {
  departure: { label: 'Departure', cls: 'text-red-400' },
  appointment: { label: 'Appointment', cls: 'text-green-400' },
}

function titleCase(str) {
  return (str || '').split(' ').map(w => w.charAt(0).toUpperCase() + w.slice(1).toLowerCase()).join(' ')
}

export default function CompanyDashboard() {
  const { ticker } = useParams()
  const [company, setCompany]           = useState(null)
  const [prices, setPrices]             = useState([])
  const [loading, setLoading]           = useState(true)
  const [pricesLoading, setPricesLoading] = useState(true)
  const [error, setError]               = useState(null)

  // Director overlay
  const [selectedDirector, setSelectedDirector]         = useState(null)
  const [directorPrices, setDirectorPrices]             = useState(null)
  const [directorPricesLoading, setDirectorPricesLoading] = useState(false)

  // Network graph
  const [networkData, setNetworkData]   = useState(null)
  const [networkLoading, setNetworkLoading] = useState(true)

  // Reset when ticker changes
  useEffect(() => {
    setLoading(true)
    setError(null)
    setSelectedDirector(null)
    setDirectorPrices(null)
    setPricesLoading(true)
    setNetworkLoading(true)

    fetch(`/api/companies/${ticker}`)
      .then(r => { if (!r.ok) throw new Error(`${ticker} not found`); return r.json() })
      .then(data => { setCompany(data); setLoading(false) })
      .catch(e => { setError(e.message); setLoading(false) })

    fetch(`/api/companies/${ticker}/prices`)
      .then(r => r.json())
      .then(data => { setPrices(data); setPricesLoading(false) })
      .catch(() => setPricesLoading(false))

    fetch(`/api/companies/${ticker}/network`)
      .then(r => r.json())
      .then(data => { setNetworkData(data); setNetworkLoading(false) })
      .catch(() => setNetworkLoading(false))
  }, [ticker])

  // Fetch director prices + tenure dates when a director is selected
  useEffect(() => {
    if (!selectedDirector) { setDirectorPrices(null); return }
    setDirectorPricesLoading(true)
    fetch(`/api/directors/${selectedDirector.person_id}/prices`)
      .then(r => r.json())
      // API now returns { prices: {...}, tenures: {...} }
      .then(data => { setDirectorPrices(data); setDirectorPricesLoading(false) })
      .catch(() => setDirectorPricesLoading(false))
  }, [selectedDirector])

  // Merge company's own prices into the overlay so the primary line always shows
  const overlayPrices = useMemo(() => {
    if (!directorPrices) return null
    const merged = { ...(directorPrices.prices ?? directorPrices) }
    if (prices.length > 0) merged[ticker] = prices
    return merged
  }, [directorPrices, prices, ticker])

  // Per-ticker join dates: API tenures + current company from the clicked board member
  const tenureByTicker = useMemo(() => {
    const tenures = { ...(directorPrices?.tenures ?? {}) }
    if (selectedDirector?.first_elected) {
      tenures[ticker] = selectedDirector.first_elected
    }
    return tenures
  }, [directorPrices, selectedDirector, ticker])

  if (loading) return <LoadingScreen />
  if (error)   return <ErrorScreen message={error} />

  const exchangeColor = EXCHANGE_COLORS[company.exchange] || 'text-muted'
  const directorName  = selectedDirector
    ? titleCase(selectedDirector.name_original || selectedDirector.name_normalized || '')
    : null
  const otherSeats = overlayPrices ? Object.keys(overlayPrices).filter(t => t !== ticker) : []

  return (
    <div className="min-h-screen bg-bg text-text">
      {/* Nav */}
      <nav className="border-b border-border px-6 py-4 flex items-center gap-4">
        <Link to="/" className="text-muted hover:text-accent transition-colors text-sm">
          ← Back
        </Link>
        <span className="text-border">|</span>
        <span className="font-mono text-accent text-sm">{company.ticker}</span>
      </nav>

      <div className="max-w-7xl mx-auto px-6 py-8">
        {/* Header */}
        <div className="mb-8">
          <div className="flex items-baseline gap-4 flex-wrap">
            <h1 className="text-3xl font-light">{company.name}</h1>
            <span className={`font-mono text-sm ${exchangeColor}`}>{company.exchange}</span>
          </div>
          <div className="flex flex-wrap gap-3 mt-3">
            {company.sector   && <Badge label={company.sector} />}
            {company.industry && <Badge label={company.industry} variant="dim" />}
            {company.location && <Badge label={company.location} variant="dim" />}
          </div>
        </div>

        {/* Price / Overlay Chart */}
        <Section
          title={selectedDirector ? `Price Overlay — ${directorName}` : 'Stock Price History'}
          action={selectedDirector && (
            <button
              onClick={() => setSelectedDirector(null)}
              className="text-xs text-muted hover:text-text border border-border rounded px-2 py-0.5 transition-colors"
            >
              × Dismiss overlay
            </button>
          )}
        >
          {/* Director info strip */}
          {selectedDirector && (
            <div className="flex items-start justify-between gap-4 mb-4 pb-4 border-b border-border">
              <div className="space-y-0.5">
                <p className="text-sm text-text font-medium">
                  {directorName}
                  {selectedDirector.position && (
                    <span className="text-muted font-normal ml-2">· {selectedDirector.position}</span>
                  )}
                </p>
                {tenureByTicker[ticker] && (
                  <p className="text-xs text-muted">
                    On {ticker} board since {String(tenureByTicker[ticker]).match(/\d{4}/)?.[0]}
                  </p>
                )}
                {!directorPricesLoading && otherSeats.length > 0 && (
                  <p className="text-xs text-muted">
                    Other current seats:{' '}
                    <span className="font-mono text-accent">{otherSeats.join(', ')}</span>
                  </p>
                )}
                {!directorPricesLoading && otherSeats.length === 0 && (
                  <p className="text-xs text-muted">No other current board seats with price data.</p>
                )}
              </div>
              <Link
                to={`/director/${selectedDirector.person_id}`}
                className="text-xs text-accent hover:underline shrink-0 mt-0.5"
              >
                Full profile →
              </Link>
            </div>
          )}

          {/* Chart */}
          {pricesLoading ? (
            <Spinner />
          ) : selectedDirector ? (
            directorPricesLoading ? (
              <Spinner />
            ) : overlayPrices && Object.keys(overlayPrices).length > 0 ? (
              <MultiPriceChart
                pricesByTicker={overlayPrices}
                primaryTicker={ticker}
                tenureByTicker={tenureByTicker}
              />
            ) : (
              <EmptyState message="No price data for this director's board seats." />
            )
          ) : prices.length > 0 ? (
            <PriceChart data={prices} ticker={ticker} />
          ) : (
            <EmptyState message="No price data available." />
          )}
        </Section>

        {/* Board members */}
        <Section title={`Current Board (${company.board?.length ?? 0} members)`}>
          {company.board?.length > 0 ? (
            <BoardMemberList
              members={company.board}
              selectedPersonId={selectedDirector?.person_id}
              onSelect={member =>
                setSelectedDirector(
                  member.person_id === selectedDirector?.person_id ? null : member
                )
              }
            />
          ) : (
            <EmptyState message="No current board data available." />
          )}
        </Section>

        {/* Board network graph */}
        <Section title="Board Network">
          {networkLoading ? (
            <Spinner />
          ) : (
            <NetworkGraph data={networkData} focalTicker={ticker} highlightPersonId={selectedDirector?.person_id} />
          )}
        </Section>

        {/* Personnel changes */}
        {company.personnel_changes?.length > 0 && (
          <Section title="Recent Personnel Changes">
            <div className="space-y-2">
              {company.personnel_changes.map((change, i) => {
                const ct = CHANGE_TYPE_LABEL[change.change_type] || { label: change.change_type, cls: 'text-muted' }
                let positions = []
                try { positions = JSON.parse(change.positions || '[]') } catch {}
                return (
                  <div key={i} className="flex items-start gap-4 py-3 border-b border-border last:border-0">
                    <div className="w-28 shrink-0">
                      <span className={`text-xs font-mono uppercase ${ct.cls}`}>{ct.label}</span>
                    </div>
                    <div className="flex-1">
                      <span className="text-text">{change.person_name}</span>
                      {positions.length > 0 && (
                        <span className="text-muted text-sm ml-2">· {positions.join(', ')}</span>
                      )}
                      {change.departure_type && (
                        <span className="text-muted text-xs ml-2">({change.departure_type})</span>
                      )}
                    </div>
                    <div className="text-muted text-xs font-mono shrink-0">
                      {(change.effective_date || change.filed_at || '').slice(0, 10)}
                    </div>
                  </div>
                )
              })}
            </div>
          </Section>
        )}
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Sub-components
// ---------------------------------------------------------------------------

function Badge({ label, variant = 'accent' }) {
  const cls = variant === 'accent'
    ? 'bg-accent/10 text-accent border-accent/20'
    : 'bg-border/50 text-muted border-border'
  return <span className={`px-3 py-1 rounded-full text-xs border ${cls}`}>{label}</span>
}

function Section({ title, children, action }) {
  return (
    <div className="mb-10">
      <div className="flex items-center justify-between mb-4">
        <h2 className="text-sm font-mono text-muted uppercase tracking-widest">{title}</h2>
        {action}
      </div>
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
