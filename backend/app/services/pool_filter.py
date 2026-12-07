"""
Pool filter: the candidate pool the novelty strategy deals from.

  1. The data source applies the hard constraints and returns up to
     CANDIDATE_CAP places, most relevant first (services/data/).
  2. Google Places drops places that are missing, closed, poorly rated or over
     budget (places_verifier.py).
  3. The rest is trimmed to POOL_CAP: most relevant first, no place type over
     MAX_TYPE_SHARE of the pool.

Verifying before the trim means a dropped place is replaced, and the type cap
holds for the pool the deck is actually dealt from.
"""
from app.models.schemas import TripProfile
from app.services.data import activity_types, get_candidate_pool
from app.services.data.osm_pool import CANDIDATE_CAP, POOL_CAP, _trim_pool
from app.services.places_verifier import verify_pool


def filter_pool(profile: TripProfile) -> list[dict]:
    candidates = get_candidate_pool(profile, CANDIDATE_CAP)
    verified = verify_pool(candidates, profile)
    types = activity_types.types_for_activity(profile.activity_type)  # cached by the data source's call
    return _trim_pool(verified, profile, POOL_CAP, types)
