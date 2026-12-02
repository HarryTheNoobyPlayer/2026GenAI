import { useCallback, useEffect, useRef, useState } from 'react'
import { adminFetch, interpretRequest } from '../api/client'

const LEVELS = ['low', 'medium', 'high']
const TABS = [['overview', 'Overview'], ['sessions', 'Sessions'], ['preview', 'Novelty preview']]

const pct = (v) => (v == null ? '–' : `${Math.round(v * 100)}%`)
const num = (v) => (v == null ? '–' : v)
const shortId = (id) => id.slice(0, 8)

function Table({ columns, rows, onRowClick, empty = 'Nothing yet.' }) {
  if (!rows.length) return <p className="muted">{empty}</p>
  return (
    <div className="admin-table-wrap">
      <table className="admin-table">
        <thead>
          <tr>{columns.map((c) => <th key={c.label} className={c.numeric ? 'num' : ''}>{c.label}</th>)}</tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={row.key ?? i} className={onRowClick ? 'clickable' : ''} onClick={onRowClick && (() => onRowClick(row))}>
              {columns.map((c) => <td key={c.label} className={c.numeric ? 'num' : ''}>{c.cell(row)}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

const KPI_COLUMNS = [
  { label: 'Shown', numeric: true, cell: (r) => r.shown },
  { label: 'Swiped', numeric: true, cell: (r) => r.swiped },
  { label: 'Keep rate (A1)', numeric: true, cell: (r) => pct(r.keep_rate) },
  { label: 'Rated', numeric: true, cell: (r) => r.rated },
  { label: 'Appeal', numeric: true, cell: (r) => num(r.mean_appeal) },
  { label: 'Surprise', numeric: true, cell: (r) => num(r.mean_surprise) },
  { label: 'Serendipity (A4)', numeric: true, cell: (r) => pct(r.serendipity_rate) },
  { label: 'Already knew', numeric: true, cell: (r) => pct(r.already_knew_rate) },
  { label: 'Novelty score', numeric: true, cell: (r) => num(r.mean_novelty_score) },
]

function Config({ config }) {
  const items = [
    ['Banding', config.novelty_banding],
    ['LLM', `${config.llm_provider} · ${config.llm_model}`],
    ['Data source', config.data_source],
  ]
  return (
    <dl className="admin-config">
      {items.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}
    </dl>
  )
}

// Switches the algorithm that deals new decks. Sessions already dealt keep the strategy they logged.
function StrategySwitch({ config, onChanged }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const strategies = config.novelty_strategies
  const active = strategies.find((s) => s.name === config.novelty_strategy)

  async function handleSwitch(strategy) {
    setBusy(true)
    setError(null)
    try {
      await adminFetch('/strategy', { method: 'PUT', body: { strategy } })
      await onChanged()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="admin-strategy">
      <div className="admin-strategy-selector">
        <span className="admin-strategy-label">Algorithm for new decks</span>
        <div className="btn-group">
          {strategies.map((s) => (
            <button
              key={s.name}
              type="button"
              className={`btn-group-item ${config.novelty_strategy === s.name ? 'selected' : ''}`}
              onClick={() => handleSwitch(s.name)}
              disabled={busy || config.novelty_strategy === s.name}
            >
              {s.name.replace(/_/g, ' ')}
            </button>
          ))}
        </div>
      </div>
      {!active && (
        <p className="rating-error">"{config.novelty_strategy}" is not a registered algorithm. Pick one above.</p>
      )}
      {active?.summary && <p className="muted">{active.summary}</p>}
      {config.novelty_strategy !== config.novelty_strategy_default && (
        <p className="admin-note">
          Switched from the .env default ({config.novelty_strategy_default}). A server restart switches back.
        </p>
      )}
      {error && <p className="rating-error">{error}</p>}
    </div>
  )
}

function Overview({ data, onExport, onReload }) {
  const { totals, by_level: byLevel, by_strategy: byStrategy = [], novelty_check: b2, config } = data
  return (
    <>
      <section className="admin-section">
        <h3>Running configuration</h3>
        <Config config={config} />
        <StrategySwitch config={config} onChanged={onReload} />
        {!config.token_required && (
          <p className="admin-note">No ADMIN_TOKEN is set, so this panel is open to anyone who can reach the server.</p>
        )}
      </section>

      <section className="admin-section">
        <h3>Totals</h3>
        <div className="admin-tiles">
          <div className="admin-tile"><span>{totals.sessions}</span>sessions</div>
          <div className="admin-tile"><span>{totals.complete_sessions}</span>fully rated</div>
          <div className="admin-tile"><span>{totals.shown}</span>cards shown</div>
          <div className="admin-tile"><span>{pct(totals.keep_rate)}</span>keep rate</div>
          <div className="admin-tile"><span>{pct(totals.serendipity_rate)}</span>serendipity</div>
        </div>
      </section>

      <section className="admin-section">
        <h3>By algorithm (A5)</h3>
        <Table
          columns={[
            { label: 'Algorithm', cell: (r) => r.strategy },
            { label: 'Sessions', numeric: true, cell: (r) => r.sessions },
            ...KPI_COLUMNS.filter((c) => !['Shown', 'Already knew'].includes(c.label)),
            { label: 'B2 ρ', numeric: true, cell: (r) => r.novelty_check?.rho ?? '–' },
          ]}
          rows={byStrategy.map((r) => ({ key: r.strategy, ...r }))}
          empty="No sessions yet."
        />
      </section>

      <section className="admin-section">
        <h3>By novelty level</h3>
        <Table
          columns={[{ label: 'Level', cell: (r) => r.level }, ...KPI_COLUMNS]}
          rows={LEVELS.map((level) => ({ key: level, level, ...byLevel[level] }))}
        />
      </section>

      <section className="admin-section">
        <h3>Novelty check (B2)</h3>
        <p>
          Spearman correlation between the logged novelty score and the surprise rating:{' '}
          <strong>{b2.rho == null ? 'not available' : `ρ = ${b2.rho}`}</strong>
          {b2.rho != null && ` (p = ${b2.p}, n = ${b2.n})`}
          {b2.note && ` — ${b2.note} (n = ${b2.n})`}
        </p>
        <p className="muted">The target is a clearly positive correlation.</p>
      </section>

      <button className="btn-secondary" onClick={onExport}>Download all cards as CSV</button>
    </>
  )
}

function SessionDetail({ id, onBack, onDeleted }) {
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)

  useEffect(() => {
    adminFetch(`/sessions/${id}`).then(setData).catch((e) => setError(e.message))
  }, [id])

  async function handleDelete() {
    if (!window.confirm('Delete this session with its cards, swipes and ratings? This cannot be undone.')) return
    try {
      await adminFetch(`/sessions/${id}`, { method: 'DELETE' })
      onDeleted()
    } catch (e) {
      setError(e.message)
    }
  }

  if (error) return <p className="rating-error">{error}</p>
  if (!data) return <p className="muted">Loading…</p>
  const { session, cards, survey } = data
  const profile = Object.entries(session.profile).filter(([, v]) => v != null && v !== '' && !(Array.isArray(v) && !v.length))

  return (
    <>
      <button className="btn-back" onClick={onBack}>← All sessions</button>
      <section className="admin-section">
        <h3>Session {shortId(id)} · {session.created_at}</h3>
        <dl className="admin-config">
          {profile.map(([k, v]) => <div key={k}><dt>{k.replaceAll('_', ' ')}</dt><dd>{Array.isArray(v) ? v.join(', ') : String(v)}</dd></div>)}
          <div><dt>pool size</dt><dd>{num(session.pool_size)}</dd></div>
          <div><dt>strategy</dt><dd>{num(session.novelty_strategy)}</dd></div>
          <div><dt>model</dt><dd>{num(session.llm_model)}</dd></div>
        </dl>
      </section>
      {survey && (
        <section className="admin-section">
          <h3>Session survey</h3>
          <dl className="admin-config">
            <div><dt>Overall serendipity</dt><dd>{survey.overall_serendipity} / 5</dd></div>
            <div><dt>Overall novelty</dt><dd>{survey.overall_novelty} / 5</dd></div>
          </dl>
        </section>
      )}
      <section className="admin-section">
        <h3>Cards, in the order shown</h3>
        <Table
          columns={[
            { label: '#', numeric: true, cell: (r) => r.position },
            { label: 'Place', cell: (r) => r.name },
            { label: 'Level', cell: (r) => r.novelty_level },
            { label: 'Novelty score', numeric: true, cell: (r) => r.novelty_score },
            { label: 'Swipe', cell: (r) => (r.direction === 'right' ? 'Kept' : r.direction === 'left' ? 'Skipped' : '–') },
            { label: 'Appeal', numeric: true, cell: (r) => num(r.appeal) },
            { label: 'Surprise', numeric: true, cell: (r) => num(r.surprise) },
            { label: 'Already knew', cell: (r) => (r.already_knew == null ? '–' : r.already_knew ? 'Yes' : 'No') },
          ]}
          rows={cards.map((c, i) => ({ key: c.place_id, position: i + 1, ...c }))}
        />
      </section>
      <button className="btn-secondary admin-danger" onClick={handleDelete}>Delete this session</button>
    </>
  )
}

function Sessions({ sessions, onOpen }) {
  return (
    <Table
      empty="No sessions yet. Run through the app once and they appear here."
      onRowClick={(r) => onOpen(r.session_id)}
      columns={[
        { label: 'Started (UTC)', cell: (r) => r.created_at },
        { label: 'Session', cell: (r) => shortId(r.session_id) },
        { label: 'Destination', cell: (r) => r.destination },
        { label: 'Constraints', numeric: true, cell: (r) => num(r.constraint_count) },
        { label: 'Strategy', cell: (r) => num(r.novelty_strategy) },
        { label: 'Pool', numeric: true, cell: (r) => num(r.pool_size) },
        { label: 'Cards', numeric: true, cell: (r) => r.cards },
        { label: 'Kept', numeric: true, cell: (r) => `${r.kept}/${r.swiped}` },
        { label: 'Rated', numeric: true, cell: (r) => `${r.rated}/${r.cards}` },
        { label: 'Status', cell: (r) => (r.complete ? 'Complete' : 'Partial') },
      ]}
      rows={sessions.map((s) => ({ key: s.session_id, ...s }))}
    />
  )
}

function Preview({ config }) {
  const [text, setText] = useState('')
  const [strategy, setStrategy] = useState('') // '' = whichever strategy is active
  const interpreted = useRef(null) // { text, profile }: a re-score with another strategy reuses the profile
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [result, setResult] = useState(null)

  async function handleSubmit(e) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    setResult(null)
    try {
      if (interpreted.current?.text !== text) {
        interpreted.current = { text, profile: (await interpretRequest(text)).profile }
      }
      const { profile } = interpreted.current
      const query = strategy ? `?strategy=${encodeURIComponent(strategy)}` : ''
      const scored = await adminFetch(`/preview${query}`, { method: 'POST', body: profile })
      setResult({ profile, ...scored })
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <p className="muted">
        Scores the whole candidate pool for a request and shows which band every place lands in.
        Nothing is saved. A new city takes up to a minute the first time. Pick a strategy to compare
        algorithms on the same request without switching the one that deals new decks.
      </p>
      <form onSubmit={handleSubmit} className="admin-preview-form">
        <input
          className="field-input"
          placeholder="e.g. 3 days in Lisbon with my partner, street food and quiet viewpoints"
          value={text}
          onChange={(e) => setText(e.target.value)}
          required
        />
        <select className="field-input" aria-label="Strategy to score with" value={strategy}
          onChange={(e) => setStrategy(e.target.value)}>
          <option value="">Active strategy{config ? ` (${config.novelty_strategy})` : ''}</option>
          {(config?.novelty_strategies ?? []).map((s) => (
            <option key={s.name} value={s.name} disabled={!s.measures_score}>
              {s.name}{s.measures_score ? '' : ' (no score)'}
            </option>
          ))}
        </select>
        <button className="btn-primary" disabled={busy}>{busy ? 'Scoring…' : 'Score pool'}</button>
      </form>
      {error && <p className="rating-error">{error}</p>}
      {result && (
        <section className="admin-section">
          <h3>
            {result.strategy} · {result.profile.destination}: {result.scored} of {result.pool_size} places scored ·{' '}
            {LEVELS.map((l) => `${result.band_sizes[l]} ${l}`).join(' · ')}
          </h3>
          <Table
            columns={[
              { label: 'Novelty score', numeric: true, cell: (r) => r.novelty_score },
              { label: 'Level', cell: (r) => r.novelty_level },
              { label: 'Place', cell: (r) => r.name },
              { label: 'Category', cell: (r) => r.category },
              { label: 'Description', cell: (r) => r.description },
            ]}
            rows={result.places.map((p) => ({ key: p.id, ...p }))}
          />
        </section>
      )}
    </>
  )
}

export default function Admin() {
  const [tab, setTab] = useState('overview')
  const [overview, setOverview] = useState(null)
  const [sessions, setSessions] = useState([])
  const [openSession, setOpenSession] = useState(null)
  const [needsToken, setNeedsToken] = useState(false)
  const [tokenInput, setTokenInput] = useState('')
  const [error, setError] = useState(null)

  const load = useCallback(async () => {
    setError(null)
    try {
      const [o, s] = await Promise.all([adminFetch('/overview'), adminFetch('/sessions')])
      setOverview(o)
      setSessions(s)
      setNeedsToken(false)
    } catch (e) {
      if (e.status === 401) setNeedsToken(true)
      else setError(e.message)
    }
  }, [])

  useEffect(() => { load() }, [load])

  async function handleExport() {
    try {
      const res = await adminFetch('/export.csv', { raw: true })
      const url = URL.createObjectURL(await res.blob())
      const link = Object.assign(document.createElement('a'), { href: url, download: 'swipe_to_discover_cards.csv' })
      link.click()
      URL.revokeObjectURL(url)
    } catch (e) {
      setError(e.message)
    }
  }

  function handleToken(e) {
    e.preventDefault()
    sessionStorage.setItem('adminToken', tokenInput)
    load()
  }

  if (needsToken) {
    return (
      <div className="admin">
        <h2 className="title">Admin</h2>
        <form onSubmit={handleToken} className="admin-preview-form">
          <input className="field-input" type="password" placeholder="Admin token" value={tokenInput}
            onChange={(e) => setTokenInput(e.target.value)} autoFocus required />
          <button className="btn-primary">Unlock</button>
        </form>
        {sessionStorage.getItem('adminToken') && <p className="rating-error">That token was not accepted.</p>}
      </div>
    )
  }

  return (
    <div className="admin">
      <div className="admin-header">
        <h2 className="title">Admin</h2>
        <div className="admin-actions">
          <button className="btn-secondary" onClick={load}>Refresh</button>
          <a className="btn-secondary" href="#">Open the app</a>
        </div>
      </div>

      <div className="btn-group admin-tabs">
        {TABS.map(([key, label]) => (
          <button key={key} type="button" className={`btn-group-item ${tab === key ? 'selected' : ''}`}
            onClick={() => { setTab(key); setOpenSession(null) }}>
            {label}
          </button>
        ))}
      </div>

      {error && <p className="rating-error">{error}</p>}
      {tab === 'overview' && (overview ? <Overview data={overview} onExport={handleExport} onReload={load} /> : <p className="muted">Loading…</p>)}
      {tab === 'sessions' && (openSession
        ? <SessionDetail id={openSession} onBack={() => setOpenSession(null)} onDeleted={() => { setOpenSession(null); load() }} />
        : <Sessions sessions={sessions} onOpen={setOpenSession} />)}
      {tab === 'preview' && <Preview config={overview?.config} />}
    </div>
  )
}
