import { useState } from 'react'
import { recordRating } from '../api/client'

const POINTS = [1, 2, 3, 4, 5]

function Scale({ question, low, high, value, onChange }) {
  return (
    <div className="rating-question">
      <span className="rating-label">{question}</span>
      <div className="rating-scale" role="radiogroup" aria-label={question}>
        {POINTS.map((n) => (
          <button
            key={n}
            type="button"
            role="radio"
            aria-checked={value === n}
            className={`rating-point ${value === n ? 'selected' : ''}`}
            onClick={() => onChange(n)}
          >
            {n}
          </button>
        ))}
      </div>
      <div className="rating-anchors"><span>{low}</span><span>{high}</span></div>
    </div>
  )
}

// Every card that was shown is rated, kept or skipped, in the order it was shown.
export default function RateCards({ sessionId, cards, onDone }) {
  const [index, setIndex] = useState(0)
  const [appeal, setAppeal] = useState(null)
  const [surprise, setSurprise] = useState(null)
  const [alreadyKnew, setAlreadyKnew] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState(null)

  const current = cards[index]
  if (!current) return <div className="page center"><p className="muted">Building your itinerary…</p></div>

  async function handleNext() {
    setSaving(true)
    setError(null)
    try {
      await recordRating(sessionId, current.id, current.novelty_level, appeal, surprise, alreadyKnew)
    } catch (e) {
      setError('Could not save this rating. Please try again.')
      setSaving(false)
      return
    }
    setSaving(false)
    setAppeal(null)
    setSurprise(null)
    setAlreadyKnew(false)
    const next = index + 1
    setIndex(next)
    if (next >= cards.length) onDone()
  }

  return (
    <div className="page">
      <h2 className="title">A quick look back</h2>
      <p className="subtitle">Tell us what you thought of each place — {cards.length - index} to go.</p>

      <div className="place-card rating-card">
        <h2 className="card-name">{current.name}</h2>
        <p className="card-category">{current.category}</p>
        <p className="card-description">{current.description}</p>

        <Scale
          question="How appealing is this place to you?"
          low="Not at all" high="Very appealing"
          value={appeal} onChange={setAppeal}
        />
        <Scale
          question="How surprising was this suggestion?"
          low="Not at all" high="Very surprising"
          value={surprise} onChange={setSurprise}
        />
        <label className="rating-check">
          <input type="checkbox" checked={alreadyKnew} onChange={(e) => setAlreadyKnew(e.target.checked)} />
          <span>I already knew this place</span>
        </label>
      </div>

      {error && <p className="rating-error">{error}</p>}
      <button
        type="button"
        className="btn-primary"
        disabled={appeal === null || surprise === null || saving}
        onClick={handleNext}
      >
        {saving ? 'Saving…' : index + 1 >= cards.length ? 'Finish' : 'Next place'}
      </button>
    </div>
  )
}
