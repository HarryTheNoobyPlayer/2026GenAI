"""
Pool filter: applies hard constraints and returns the candidate pool.
Delegates to the active data source (see services/data/__init__.py).
"""
from app.models.schemas import TripProfile
from app.services.data import get_candidate_pool


def filter_pool(profile: TripProfile) -> list[dict]:
    return get_candidate_pool(profile)
