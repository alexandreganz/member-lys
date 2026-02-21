import { Link } from 'react-router-dom'

export default function BoardMemberList({ members, selectedPersonId, onSelect }) {
  if (!members || members.length === 0) return null

  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="text-muted text-xs font-mono uppercase tracking-wider border-b border-border">
            <th className="text-left py-2 pr-4">Name</th>
            <th className="text-left py-2 pr-4 hidden sm:table-cell">Position</th>
            <th className="text-left py-2 pr-4 hidden md:table-cell">Since</th>
            <th className="text-left py-2 pr-4 hidden lg:table-cell">Age</th>
            <th className="text-left py-2 pr-4">Independence</th>
            <th className="text-right py-2 w-8"></th>
          </tr>
        </thead>
        <tbody>
          {members.map((member, i) => {
            const displayName = (member.name_original || member.name_normalized || 'Unknown')
            const isIndep = member.is_independent
            const isSelected = member.person_id === selectedPersonId

            return (
              <tr
                key={member.id || i}
                onClick={() => onSelect?.(member)}
                className={`border-b border-border last:border-0 cursor-pointer transition-colors
                  ${isSelected
                    ? 'bg-accent/10 border-l-2 border-l-accent'
                    : 'hover:bg-border/30'
                  }`}
              >
                <td className="py-3 pr-4">
                  <span className={`font-medium ${isSelected ? 'text-accent' : 'text-text'}`}>
                    {displayName}
                  </span>
                </td>
                <td className="py-3 pr-4 text-muted text-xs hidden sm:table-cell max-w-[200px] truncate">
                  {member.position || '—'}
                </td>
                <td className="py-3 pr-4 font-mono text-xs text-muted hidden md:table-cell">
                  {member.first_elected
                    ? String(member.first_elected).match(/\d{4}/)?.[0] || '—'
                    : '—'}
                </td>
                <td className="py-3 pr-4 font-mono text-xs text-muted hidden lg:table-cell">
                  {member.age || '—'}
                </td>
                <td className="py-3 pr-4">
                  {isIndep !== null && isIndep !== undefined ? (
                    <span className={`text-xs px-2 py-0.5 rounded border ${
                      isIndep
                        ? 'text-green border-green/30 bg-green/10'
                        : 'text-muted border-border'
                    }`}>
                      {isIndep ? 'Independent' : 'Non-Indep.'}
                    </span>
                  ) : '—'}
                </td>
                <td className="py-3 text-right">
                  {/* Navigate to full director profile */}
                  <Link
                    to={`/director/${member.person_id}`}
                    onClick={e => e.stopPropagation()}
                    className="text-muted hover:text-accent transition-colors"
                    title="Full director profile"
                  >
                    <svg className="w-3.5 h-3.5 inline" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5}
                        d="M10 6H6a2 2 0 00-2 2v10a2 2 0 002 2h10a2 2 0 002-2v-4M14 4h6m0 0v6m0-6L10 14" />
                    </svg>
                  </Link>
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
      <p className="text-muted text-xs mt-3">
        Click a row to overlay this director's other board seats on the chart. ↗ icon opens full profile.
      </p>
    </div>
  )
}
