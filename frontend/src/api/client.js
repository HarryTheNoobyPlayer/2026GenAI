const BASE = '/api'

async function post(path, body) {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), 30000)
  try {
    const res = await fetch(`${BASE}${path}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal: controller.signal,
    })
    if (!res.ok) throw new Error(await res.text())
    return res.json()
  } catch (e) {
    if (e.name === 'AbortError') throw new Error('Request timed out. Is the backend running?')
    throw e
  } finally {
    clearTimeout(timer)
  }
}

export const interpretRequest = (text) => post('/interpret', { text })

export const fetchCards = (profile, noveltyLevel = 'medium', count = 5) =>
  post('/cards', { profile, novelty_level: noveltyLevel, count })

export const buildItinerary = (profile, keptPlaces) =>
  post('/itinerary', { profile, kept_places: keptPlaces })

export async function recordSwipe(sessionId, placeId, direction, noveltyLevel) {
  await fetch(`${BASE}/swipe`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ session_id: sessionId, place_id: placeId, direction, novelty_level: noveltyLevel }),
  })
}

export async function recordRating(sessionId, placeId, noveltyLevel, appeal, surprise, alreadyKnew) {
  await fetch(`${BASE}/swipe/rate`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      session_id: sessionId, place_id: placeId, novelty_level: noveltyLevel,
      appeal, surprise, already_knew: alreadyKnew,
    }),
  })
}
