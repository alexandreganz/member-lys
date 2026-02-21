import { useState, useEffect, useRef } from 'react'
import { useNavigate } from 'react-router-dom'

export default function Home() {
  const [query, setQuery] = useState('')
  const [companies, setCompanies] = useState([])
  const [filtered, setFiltered] = useState([])
  const [showDropdown, setShowDropdown] = useState(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const inputRef = useRef(null)
  const navigate = useNavigate()

  // Load all companies at startup (cached on backend)
  useEffect(() => {
    fetch('/api/companies')
      .then(r => r.json())
      .then(data => {
        setCompanies(data)
        setLoading(false)
      })
      .catch(e => {
        setError('Could not connect to API. Is the backend running?')
        setLoading(false)
      })
  }, [])

  // Filter locally
  useEffect(() => {
    if (!query.trim()) {
      setFiltered([])
      setShowDropdown(false)
      return
    }
    const q = query.toLowerCase()
    const results = companies.filter(c =>
      (c.ticker || '').toLowerCase().includes(q) ||
      (c.name || '').toLowerCase().includes(q)
    ).slice(0, 12)
    setFiltered(results)
    setShowDropdown(results.length > 0)
  }, [query, companies])

  const handleSelect = (company) => {
    setQuery('')
    setShowDropdown(false)
    navigate(`/company/${company.ticker}`)
  }

  const handleKeyDown = (e) => {
    if (e.key === 'Escape') setShowDropdown(false)
    if (e.key === 'Enter' && filtered.length === 1) handleSelect(filtered[0])
  }

  return (
    <div className="min-h-screen bg-bg flex flex-col items-center justify-center px-4">
      {/* Header */}
      <div className="mb-12 text-center">
        <div className="text-accent font-mono text-sm tracking-widest uppercase mb-3">
          S&amp;P 500 · Corporate Governance
        </div>
        <h1 className="text-5xl font-light text-text mb-4 tracking-tight">
          Board Intelligence
        </h1>
        <p className="text-muted text-lg max-w-lg">
          Explore board compositions, director cross-memberships, insider trading,
          and stock performance across the S&amp;P 500.
        </p>
      </div>

      {/* Search */}
      <div className="w-full max-w-xl relative">
        <div className="relative">
          <input
            ref={inputRef}
            type="text"
            value={query}
            onChange={e => setQuery(e.target.value)}
            onKeyDown={handleKeyDown}
            onFocus={() => filtered.length > 0 && setShowDropdown(true)}
            placeholder={loading ? 'Loading companies...' : 'Search ticker or company name...'}
            disabled={loading}
            className="w-full bg-card border border-border rounded-lg px-5 py-4 text-text text-lg
                       placeholder-muted focus:outline-none focus:border-accent transition-colors
                       font-sans disabled:opacity-50"
            autoFocus
          />
          <div className="absolute right-4 top-1/2 -translate-y-1/2 text-muted">
            {loading ? (
              <svg className="animate-spin h-5 w-5" viewBox="0 0 24 24" fill="none">
                <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4"/>
                <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z"/>
              </svg>
            ) : (
              <svg className="h-5 w-5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5}
                  d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z"/>
              </svg>
            )}
          </div>
        </div>

        {/* Dropdown */}
        {showDropdown && (
          <div className="absolute top-full left-0 right-0 mt-2 bg-card border border-border rounded-lg
                          shadow-2xl overflow-hidden z-50">
            {filtered.map(company => (
              <button
                key={company.cik}
                onClick={() => handleSelect(company)}
                className="w-full text-left px-5 py-3 hover:bg-border transition-colors flex items-center gap-4"
              >
                <span className="font-mono text-accent text-sm w-16 shrink-0">{company.ticker}</span>
                <span className="text-text flex-1 truncate">{company.name}</span>
                {company.sector && (
                  <span className="text-muted text-xs shrink-0">{company.sector}</span>
                )}
              </button>
            ))}
          </div>
        )}
      </div>

      {error && (
        <p className="mt-4 text-red-500 text-sm">{error}</p>
      )}

      {/* Stats strip */}
      {!loading && !error && (
        <div className="mt-16 flex gap-12 text-center">
          {[
            { label: 'Companies', value: companies.length.toLocaleString() },
            { label: 'Data Range', value: '2009–2025' },
            { label: 'Insider Trades', value: '2.1M+' },
            { label: 'Price Records', value: '2M+' },
          ].map(stat => (
            <div key={stat.label}>
              <div className="font-mono text-accent text-2xl">{stat.value}</div>
              <div className="text-muted text-xs mt-1 uppercase tracking-wider">{stat.label}</div>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
