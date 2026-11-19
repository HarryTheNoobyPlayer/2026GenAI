import { useState } from 'react'

export default function TripInput({ onSubmit, onBack, loading }) {
  const [text, setText] = useState('')

  function handleSubmit(e) {
    e.preventDefault()
    if (text.trim()) onSubmit(text.trim())
  }

  return (
    <div className="page">
      <button className="btn-back" type="button" onClick={onBack} disabled={loading}>
        ← Back
      </button>
      <h1 className="title">Swipe to Discover</h1>
      <p className="subtitle">
        Tell us about your trip and we'll find places to explore — from the
        obvious to the unexpected.
      </p>
      <form onSubmit={handleSubmit} className="input-form">
        <textarea
          className="trip-textarea"
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="e.g. 3 days in Amsterdam, budget €50/day, interested in street art and local food"
          rows={4}
          disabled={loading}
        />
        <button className="btn-primary" type="submit" disabled={loading || !text.trim()}>
          {loading ? 'Interpreting…' : 'Find places'}
        </button>
      </form>
    </div>
  )
}
