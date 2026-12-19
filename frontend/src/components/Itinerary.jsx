export default function Itinerary({ itinerary, onRestart }) {
  if (!itinerary) return null

  return (
    <div className="page">
      <h2 className="title">Your itinerary</h2>
      <p className="subtitle">{itinerary.destination} — {itinerary.summary}</p>

      {itinerary.days.length === 0 && (
        <p className="muted">No places were kept. Try again and swipe right on a few!</p>
      )}

      {itinerary.days.map((day) => (
        <div key={day.day} className="itinerary-day">
          <div className="day-header">
            <span className="day-number">Day {day.day}</span>
            <span className="day-theme">{day.theme}</span>
          </div>

          <div className="day-schedule">
            {day.places.map((slot, i) => (
              <div key={i} className="schedule-row">
                <div className="schedule-time">
                  <span className="time-start">{slot.start_time}</span>
                  <div className="time-line" />
                  <span className="time-end">{slot.end_time}</span>
                </div>
                <div className="schedule-place">
                  <p className="schedule-name">{slot.name}</p>
                  {slot.notes && <p className="schedule-notes">{slot.notes}</p>}
                </div>
              </div>
            ))}
          </div>

          <p className="day-tips">💡 {day.tips}</p>
        </div>
      ))}

      <button className="btn-primary" onClick={onRestart}>
        Plan another trip
      </button>

      <p className="osm-attribution">
        Place data ©{' '}
        <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener noreferrer">
          OpenStreetMap contributors
        </a>
      </p>
    </div>
  )
}
