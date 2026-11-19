import { useState } from 'react'

const NOVELTY_LABELS = { low: 'Safe picks', medium: 'Mixed', high: 'Adventurous' }

const COMPANION_OPTIONS = [
  { value: 'solo', label: 'Solo' },
  { value: 'couple', label: 'Couple' },
  { value: 'family', label: 'Family' },
  { value: 'group', label: 'Group' },
]

const INDOOR_OUTDOOR_OPTIONS = [
  { value: 'indoor', label: 'Indoors' },
  { value: 'outdoor', label: 'Outdoors' },
]

const TIME_OPTIONS = [
  { value: 'morning', label: 'Morning' },
  { value: 'afternoon', label: 'Afternoon' },
  { value: 'evening', label: 'Evening' },
]

function ButtonGroup({ options, value, onChange, multi = false }) {
  function handleClick(opt) {
    if (multi) {
      const current = value || []
      const next = current.includes(opt)
        ? current.filter((v) => v !== opt)
        : [...current, opt]
      onChange(next)
    } else {
      onChange(value === opt ? null : opt)
    }
  }

  function isSelected(opt) {
    if (multi) return (value || []).includes(opt)
    return value === opt
  }

  return (
    <div className="btn-group">
      {options.map((opt) => (
        <button
          key={opt.value}
          type="button"
          className={`btn-group-item ${isSelected(opt.value) ? 'selected' : ''}`}
          onClick={() => handleClick(opt.value)}
        >
          {opt.label}
        </button>
      ))}
    </div>
  )
}

export default function ProfileConfirm({ profile, onConfirm, onBack, loading }) {
  const [edited, setEdited] = useState({
    ...profile,
    indoor_outdoor: profile.indoor_outdoor || [],
    time_of_day: profile.time_of_day || [],
  })
  const [noveltyLevel, setNoveltyLevel] = useState('medium')

  function update(field, value) {
    // Don't coerce arrays to null — only coerce empty strings
    const coerced = Array.isArray(value) ? value : (value || null)
    setEdited((p) => ({ ...p, [field]: coerced }))
  }

  function handleSubmit(e) {
    e.preventDefault()
    onConfirm(edited, noveltyLevel)
  }

  const textFields = [
    { key: 'destination', label: 'Destination', required: true },
    { key: 'dates', label: 'Dates / duration', required: true },
    { key: 'budget_per_day', label: 'Budget per day (€)', type: 'number' },
    { key: 'distance_km', label: 'Max distance from centre (km)', type: 'number' },
    { key: 'activity_type', label: 'Activity type' },
    { key: 'travel_style', label: 'Travel style' },
    { key: 'extra_wishes', label: 'Any specific wishes' },
  ]

  return (
    <div className="page">
      <h2 className="title">Confirm your trip</h2>
      <p className="subtitle">Check the details we picked up — edit anything that's wrong.</p>
      <form onSubmit={handleSubmit} className="input-form">

        {textFields.map(({ key, label, required, type }) => (
          <label key={key} className="field-label">
            <span>{label}{required ? ' *' : ''}</span>
            <input
              className="field-input"
              type={type || 'text'}
              value={edited[key] ?? ''}
              onChange={(e) => update(key, e.target.value)}
              required={required}
            />
          </label>
        ))}

        <label className="field-label">
          <span>Travelling as</span>
          <ButtonGroup
            options={COMPANION_OPTIONS}
            value={edited.companion_type}
            onChange={(v) => update('companion_type', v)}
          />
        </label>

        <label className="field-label">
          <span>Indoor or outdoor</span>
          <ButtonGroup
            options={INDOOR_OUTDOOR_OPTIONS}
            value={edited.indoor_outdoor}
            onChange={(v) => setEdited((p) => ({ ...p, indoor_outdoor: v }))}
            multi
          />
        </label>

        <label className="field-label">
          <span>Time of day</span>
          <ButtonGroup
            options={TIME_OPTIONS}
            value={edited.time_of_day}
            onChange={(v) => setEdited((p) => ({ ...p, time_of_day: v }))}
            multi
          />
        </label>

        <fieldset className="novelty-fieldset">
          <legend>How adventurous should the picks be?</legend>
          <div className="novelty-options">
            {Object.entries(NOVELTY_LABELS).map(([level, label]) => (
              <label key={level} className={`novelty-option ${noveltyLevel === level ? 'selected' : ''}`}>
                <input
                  type="radio"
                  name="novelty"
                  value={level}
                  checked={noveltyLevel === level}
                  onChange={() => setNoveltyLevel(level)}
                />
                <span>{label}</span>
              </label>
            ))}
          </div>
        </fieldset>

        <div className="row-buttons">
          <button type="button" className="btn-secondary" onClick={onBack} disabled={loading}>
            Back
          </button>
          <button type="submit" className="btn-primary" disabled={loading}>
            {loading ? 'Loading places…' : 'Start swiping'}
          </button>
        </div>
      </form>
    </div>
  )
}
