import math
from .config import MIN_PER_KM
from .constants import CITY_CENTRES


def haversine_km(lat1, lng1, lat2, lng2) -> float:
    R = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi, dl = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.asin(math.sqrt(a))


def travel_minutes(user_lat, user_lng, r_lat, r_lng) -> int:
    """Distance-based travel time. Minimum 2 minutes, capped at 120 for out-of-city oddities."""
    km = haversine_km(user_lat, user_lng, r_lat, r_lng)
    return int(min(max(round(km * MIN_PER_KM), 2), 120))


def user_location(user) -> tuple[float, float]:
    if user["lat"] is not None and user["lng"] is not None:
        return float(user["lat"]), float(user["lng"])
    return CITY_CENTRES[user["city"]]