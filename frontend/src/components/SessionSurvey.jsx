import { useState } from 'react'
import { recordSurvey } from '../api/client'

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

export default function SessionSurvey({ sessionId, onDone }) {
  const [serendipity, setSerendipity] = useState(null)
  const [novelty, setNovelty] = useState(null)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState(null)

  async function handleSubmit() {
    setSaving(true)
    setError(null)
    try {
      await recordSurvey(sessionId, serendipity, novelty)
      onDone()
    } catch (e) {
      setError('Could not save your responses. Please try again.')
      setSaving(false)
    }
  }

  return (
    <div className="page">
      <h2 className="title">One last thing</h2>
      <p className="subtitle">Two quick questions about the overall experience.</p>

      <div className="place-card rating-card">
        <Scale
          question="Overall, how serendipitous were these recommendations?"
          low="Not at all" high="Very serendipitous"
          value={serendipity} onChange={setSerendipity}
        />
        <Scale
          question="Overall, how off-the-beaten-path were these suggestions?"
          low="Very typical" high="Very unusual"
          value={novelty} onChange={setNovelty}
        />
      </div>

      {error && <p className="rating-error">{error}</p>}
      <button
        type="button"
        className="btn-primary"
        disabled={serendipity === null || novelty === null || saving}
        onClick={handleSubmit}
      >
        {saving ? 'Saving…' : 'Continue'}
      </button>
    </div>
  )
}
