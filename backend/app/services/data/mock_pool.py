"""
Mock place pool — hardcoded places for Amsterdam used during development.
Kept permanently so the app works without any external API keys.
"""
from app.models.schemas import TripProfile

MOCK_POOL: list[dict] = [
    {"id": "p001", "name": "The Rijksmuseum", "category": "museum", "description": "World-class Dutch art and history museum.", "address": "Museumstraat 1, Amsterdam", "tags": ["art", "history", "indoor"], "lat": 52.3600, "lon": 4.8852},
    {"id": "p002", "name": "NDSM Wharf", "category": "street art", "description": "Sprawling creative wharf with large-scale murals.", "address": "NDSM-plein 1, Amsterdam", "tags": ["street art", "outdoor", "alternative"], "lat": 52.4001, "lon": 4.8980},
    {"id": "p003", "name": "Foodhallen", "category": "food", "description": "Indoor food market with international street food.", "address": "Bellamyplein 51, Amsterdam", "tags": ["food", "indoor"], "lat": 52.3614, "lon": 4.8703},
    {"id": "p004", "name": "Noordermarkt", "category": "market", "description": "Saturday organic farmers market.", "address": "Noordermarkt, Amsterdam", "tags": ["food", "outdoor", "local"], "lat": 52.3752, "lon": 4.8846},
    {"id": "p005", "name": "EYE Film Museum", "category": "museum", "description": "Striking film museum with free permanent exhibition.", "address": "IJpromenade 1, Amsterdam", "tags": ["film", "art", "indoor"], "lat": 52.3842, "lon": 4.9009},
    {"id": "p006", "name": "De Hallen", "category": "cultural", "description": "Repurposed tram depot with cinema, library, and boutiques.", "address": "Hannie Dankbaarpassage 33, Amsterdam", "tags": ["culture", "indoor", "alternative"], "lat": 52.3620, "lon": 4.8690},
    {"id": "p007", "name": "Vondelpark open-air theatre", "category": "outdoor", "description": "Free outdoor performances in summer.", "address": "Vondelpark, Amsterdam", "tags": ["outdoor", "music", "free"], "lat": 52.3585, "lon": 4.8706},
    {"id": "p008", "name": "Foam Photography Museum", "category": "museum", "description": "Intimate photography museum in a canal house.", "address": "Keizersgracht 609, Amsterdam", "tags": ["photography", "art", "indoor"], "lat": 52.3607, "lon": 4.8949},
    {"id": "p009", "name": "Brouwerij 't IJ", "category": "bar", "description": "Craft brewery inside a windmill.", "address": "Funenkade 7, Amsterdam", "tags": ["beer", "quirky", "indoor"], "lat": 52.3661, "lon": 4.9262},
    {"id": "p010", "name": "Stedelijk Museum", "category": "museum", "description": "Modern and contemporary art and design.", "address": "Museumplein 10, Amsterdam", "tags": ["art", "design", "indoor"], "lat": 52.3580, "lon": 4.8795},
    {"id": "p011", "name": "Tolhuistuin", "category": "outdoor", "description": "Hidden garden and cultural venue across the IJ.", "address": "IJpromenade 2, Amsterdam", "tags": ["outdoor", "music", "alternative", "local"], "lat": 52.3842, "lon": 4.9029},
    {"id": "p012", "name": "Albert Cuyp Market", "category": "market", "description": "Largest street market in the Netherlands.", "address": "Albert Cuypstraat, Amsterdam", "tags": ["food", "outdoor", "local"], "lat": 52.3537, "lon": 4.8984},
    {"id": "p013", "name": "Moco Museum", "category": "museum", "description": "Banksy and contemporary art in a 19th century villa.", "address": "Honthorststraat 20, Amsterdam", "tags": ["street art", "art", "indoor"], "lat": 52.3573, "lon": 4.8822},
    {"id": "p014", "name": "Het Scheepvaartmuseum", "category": "museum", "description": "Maritime history museum with a replica sailing ship.", "address": "Kattenburgerplein 1, Amsterdam", "tags": ["history", "maritime", "indoor"], "lat": 52.3738, "lon": 4.9170},
    {"id": "p015", "name": "Westergasfabriek", "category": "cultural", "description": "Former gas works turned cultural park and event space.", "address": "Haarlemmerweg 8-10, Amsterdam", "tags": ["culture", "outdoor", "alternative", "local"], "lat": 52.3861, "lon": 4.8706},
]


def get_candidate_pool(profile: TripProfile, cap: int = 40) -> list[dict]:
    pool = list(MOCK_POOL)
    if profile.activity_type:
        keyword = profile.activity_type.lower()
        filtered = [p for p in pool if any(keyword in t for t in p["tags"]) or keyword in p["category"].lower()]
        pool = filtered if filtered else pool
    return pool
