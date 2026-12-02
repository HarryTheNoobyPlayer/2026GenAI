const BASE = '/api'

async function post(path, body, timeoutMs = 30000) {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), timeoutMs)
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

// Admin panel. The token (if the server asks for one) is kept for this browser tab only.
export async function adminFetch(path, { method = 'GET', body, raw = false } = {}) {
  const headers = {}
  const token = sessionStorage.getItem('adminToken')
  if (token) headers['X-Admin-Token'] = token
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  const res = await fetch(`${BASE}/admin${path}`, {
    method, headers, body: body === undefined ? undefined : JSON.stringify(body),
  })
  if (!res.ok) {
    let detail = await res.text()
    try { detail = JSON.parse(detail).detail || detail } catch { /* plain text */ }
    const err = new Error(typeof detail === 'string' ? detail : JSON.stringify(detail))
    err.status = res.status
    throw err
  }
  return raw ? res : res.json()
}

export const interpretRequest = (text) => post('/interpret', { text })

// Longer timeout: the first request for a new city fetches its places (~15-60 s), then it's cached.
// The novelty level is not sent: the server deals a balanced low/medium/high deck.
export const fetchCards = (profile, count = 9) =>
  post('/cards', { profile, count }, 120000)

export const buildItinerary = (profile, keptPlaces) =>
  post('/itinerary', { profile, kept_places: keptPlaces })

export async function recordSwipe(sessionId, placeId, direction, noveltyLevel) {
  await fetch(`${BASE}/swipe`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ session_id: sessionId, place_id: placeId, direction, novelty_level: noveltyLevel }),
  })
}

// Unlike swipes, a lost rating is lost study data, so this one throws on failure.
export const recordRating = (sessionId, placeId, noveltyLevel, appeal, surprise, alreadyKnew) =>
  post('/swipe/rate', {
    session_id: sessionId, place_id: placeId, novelty_level: noveltyLevel,
    appeal, surprise, already_knew: alreadyKnew,
  })

export const recordSurvey = (sessionId, overallSerendipity, overallNovelty) =>
  post('/swipe/survey', {
    session_id: sessionId,
    overall_serendipity: overallSerendipity,
    overall_novelty: overallNovelty,
  })
