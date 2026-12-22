import math

def haversine_km(lat1, lng1, lat2, lng2):
    R = 6371
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi, dl = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dphi/2)**2 + math.cos(p1)*math.cos(p2)*math.sin(dl/2)**2
    return 2 * R * math.asin(math.sqrt(a))

MIN_PER_KM = 3   # about 20 km/h city traffic. Tune it.

def travel_minutes(user_lat, user_lng, r_lat, r_lng):
    return round(haversine_km(user_lat, user_lng, r_lat, r_lng) * MIN_PER_KM)