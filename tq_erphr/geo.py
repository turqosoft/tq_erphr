import math
import requests
import frappe
from frappe.utils.password import get_decrypted_password


def get_google_map_key():
    """Return the decrypted Google Maps API key from TQ ERPHRHR Settings or site config."""
    try:
        key = get_decrypted_password(
            "TQ ERPHRHR Settings", "TQ ERPHRHR Settings", "map_key", raise_exception=False
        )
        if key:
            return str(key).strip()
        raw = frappe.db.get_single_value("TQ ERPHRHR Settings", "map_key") or ""
        raw = str(raw).strip()
        if raw and set(raw) != {"*"}:
            return raw
    except Exception:
        pass
    return str(frappe.conf.get("google_map_key") or "").strip()


def get_routing_settings():
    """Retrieve routing configuration from TQ ERPHRHR Settings."""
    provider = "OpenRouteService"
    ors_key = ""
    google_key = ""

    try:
        provider = frappe.db.get_single_value("TQ ERPHRHR Settings", "routing_provider") or "OpenRouteService"
        ors_key = frappe.db.get_single_value("TQ ERPHRHR Settings", "ors_api_key") or ""
        google_key = get_google_map_key()
    except Exception:
        pass

    if not ors_key:
        ors_key = frappe.conf.get("ors_api_key") or ""
    if not google_key:
        google_key = frappe.conf.get("google_map_key") or ""

    return {
        "provider": str(provider).strip(),
        "ors_key": str(ors_key).strip(),
        "google_key": str(google_key).strip()
    }


def _get_google_travel_mode(vehicle_type):
    """Map EEM vehicle_type to Google Routes API v2 travelMode."""
    if (vehicle_type or "").strip().lower() == "two wheeler":
        return "TWO_WHEELER"
    return "DRIVE"


def _compute_google_route_matrix_distance(lat1, lon1, lat2, lon2, api_key, travel_mode):
    """Call Google Routes API v2 computeRouteMatrix for a single origin-destination pair."""
    url = "https://routes.googleapis.com/distanceMatrix/v2:computeRouteMatrix"
    headers = {
        "Content-Type": "application/json",
        "X-Goog-Api-Key": api_key,
        "X-Goog-FieldMask": "originIndex,destinationIndex,status,condition,distanceMeters",
    }
    payload = {
        "origins": [
            {
                "waypoint": {
                    "location": {
                        "latLng": {
                            "latitude": lat1,
                            "longitude": lon1,
                        }
                    }
                }
            }
        ],
        "destinations": [
            {
                "waypoint": {
                    "location": {
                        "latLng": {
                            "latitude": lat2,
                            "longitude": lon2,
                        }
                    }
                }
            }
        ],
        "travelMode": travel_mode,
        "routingPreference": "TRAFFIC_UNAWARE",
    }

    res = requests.post(url, headers=headers, json=payload, timeout=10)
    data = res.json() if res.content else {}

    if res.status_code == 200 and isinstance(data, list) and data:
        route = data[0]
        route_status = route.get("status") or {}
        if route_status.get("code", 0) == 0 and route.get("condition") == "ROUTE_EXISTS":
            distance_meters = route.get("distanceMeters")
            if distance_meters is not None:
                return distance_meters / 1000.0

        return None, route_status.get("message") or route.get("condition") or data

    error_info = data.get("error", {}).get("message") if isinstance(data, dict) else data
    return None, f"Status {res.status_code}: {error_info or res.text}"


def get_google_maps_distance(lat1, lon1, lat2, lon2, api_key, vehicle_type=None):
    """Calculate driving/two-wheeler distance via Google Routes API v2."""
    if not api_key:
        return None

    primary_mode = _get_google_travel_mode(vehicle_type)
    modes_to_try = [primary_mode] if primary_mode == "DRIVE" else ["TWO_WHEELER", "DRIVE"]

    last_error = None
    try:
        for mode in modes_to_try:
            result = _compute_google_route_matrix_distance(
                lat1, lon1, lat2, lon2, api_key, mode
            )
            if isinstance(result, float):
                return result
            _, last_error = result

        frappe.log_error(
            title="Google Maps Distance Error (Falling back)",
            message=f"Travel mode(s) {modes_to_try} failed: {last_error}"
        )
        return None
    except Exception as e:
        frappe.log_error(
            title="Google Maps Distance Exception (Falling back)",
            message=str(e)
        )
        return None


def _decode_google_polyline(encoded):
    """Decode a Google encoded polyline string into GeoJSON [lon, lat] coordinates."""
    if not encoded:
        return []

    coords = []
    index = 0
    lat = 0
    lng = 0
    length = len(encoded)

    while index < length:
        for is_lng in (False, True):
            shift = 0
            result = 0
            while index < length:
                b = ord(encoded[index]) - 63
                index += 1
                result |= (b & 0x1F) << shift
                shift += 5
                if b < 0x20:
                    break
            delta = ~(result >> 1) if (result & 1) else (result >> 1)
            if is_lng:
                lng += delta
            else:
                lat += delta
        coords.append([lng / 1e5, lat / 1e5])

    return coords


def _fetch_google_route_legs_chunk(waypoints, api_key, travel_mode):
    """Fetch encoded polylines for a chunk of <= 27 waypoints via Google Routes API v2."""
    url = "https://routes.googleapis.com/directions/v2:computeRoutes"
    headers = {
        "Content-Type": "application/json",
        "X-Goog-Api-Key": api_key,
        "X-Goog-FieldMask": "routes.legs.polyline.encodedPolyline",
    }

    def _wp(lat, lon):
        return {"location": {"latLng": {"latitude": lat, "longitude": lon}}}

    payload = {
        "origin": _wp(waypoints[0][0], waypoints[0][1]),
        "destination": _wp(waypoints[-1][0], waypoints[-1][1]),
        "travelMode": travel_mode,
        "routingPreference": "TRAFFIC_UNAWARE",
    }
    if len(waypoints) > 2:
        payload["intermediates"] = [_wp(lat, lon) for lat, lon in waypoints[1:-1]]

    res = requests.post(url, headers=headers, json=payload, timeout=12)
    data = res.json() if res.content else {}

    if res.status_code == 200 and isinstance(data, dict) and data.get("routes"):
        legs = data["routes"][0].get("legs") or []
        if len(legs) == len(waypoints) - 1:
            decoded_legs = []
            for leg in legs:
                encoded = (leg.get("polyline") or {}).get("encodedPolyline")
                decoded_legs.append(_decode_google_polyline(encoded))
            return decoded_legs, None

    error_info = data.get("error", {}).get("message") if isinstance(data, dict) else data
    return None, f"Status {res.status_code}: {error_info or res.text}"


def get_google_route_legs(waypoints, vehicle_type=None):
    """
    Return road-following GeoJSON [lon, lat] coordinate lists for each leg
    between consecutive waypoints when Google Maps is configured.
    """
    if not waypoints or len(waypoints) < 2:
        return None

    settings = get_routing_settings()
    if settings["provider"] != "Google Maps" or not settings["google_key"]:
        return None

    api_key = settings["google_key"]
    primary_mode = _get_google_travel_mode(vehicle_type)
    modes_to_try = [primary_mode] if primary_mode == "DRIVE" else ["TWO_WHEELER", "DRIVE"]

    # Google Routes API v2 supports up to 25 intermediates (27 total waypoints) per request.
    chunk_size = 27
    all_legs = []

    try:
        idx = 0
        while idx < len(waypoints) - 1:
            chunk = waypoints[idx: idx + chunk_size]
            chunk_legs = None
            last_error = None

            for mode in modes_to_try:
                chunk_legs, last_error = _fetch_google_route_legs_chunk(chunk, api_key, mode)
                if chunk_legs is not None:
                    break

            if chunk_legs is None:
                frappe.log_error(
                    title="Google Routes Polyline Error (Falling back)",
                    message=f"Travel mode(s) {modes_to_try} failed: {last_error}"
                )
                return None

            all_legs.extend(chunk_legs)
            idx += chunk_size - 1

        return all_legs
    except Exception as e:
        frappe.log_error(
            title="Google Routes Polyline Exception (Falling back)",
            message=str(e)
        )
        return None


def get_ors_distance(lat1, lon1, lat2, lon2, api_key):
    """Calculate driving distance via OpenRouteService API."""
    if not api_key:
        return None

    url = "https://api.openrouteservice.org/v2/directions/driving-car"
    payload = {
        "coordinates": [
            [lon1, lat1],
            [lon2, lat2]
        ]
    }
    headers = {
        "Authorization": api_key,
        "Content-Type": "application/json"
    }

    try:
        res = requests.post(url, json=payload, headers=headers, timeout=12)
        data = res.json() if res.content else {}

        if res.status_code == 200 and "routes" in data and len(data["routes"]) > 0:
            distance_meters = data["routes"][0]["summary"]["distance"]
            return distance_meters / 1000  # convert to KM

        # If quota exceeded or error, log and return None for fallback
        error_info = data.get("error", "") if isinstance(data, dict) else str(data)
        frappe.log_error(
            title="ORS Routing Warning (Falling back)",
            message=f"Status: {res.status_code}\nInput: {payload}\nResponse: {error_info}"
        )
        return None
    except Exception as e:
        frappe.log_error(
            title="ORS Distance Exception (Falling back)",
            message=str(e)
        )
        return None


def get_osrm_distance(lat1, lon1, lat2, lon2):
    """Calculate driving distance via public OSRM routing service (Fallback 1)."""
    url = f"https://router.project-osrm.org/route/v1/driving/{lon1},{lat1};{lon2},{lat2}?overview=false"
    headers = {
        "User-Agent": "Frappe-Expense-Tracker/1.0"
    }

    try:
        res = requests.get(url, headers=headers, timeout=8)
        data = res.json() if res.content else {}

        if res.status_code == 200 and data.get("code") == "Ok" and "routes" in data and len(data["routes"]) > 0:
            distance_meters = data["routes"][0]["distance"]
            return distance_meters / 1000  # convert to KM

        return None
    except Exception as e:
        frappe.log_error(
            title="OSRM Distance Exception",
            message=str(e)
        )
        return None


def haversine_distance(lat1, lon1, lat2, lon2):
    """Calculate straight-line distance in KM using Haversine formula (Fallback 2)."""
    try:
        r = 6371.0  # Earth radius in kilometers
        d_lat = math.radians(lat2 - lat1)
        d_lon = math.radians(lon2 - lon1)
        a = (math.sin(d_lat / 2) ** 2 +
             math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) *
             math.sin(d_lon / 2) ** 2)
        c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
        straight_line = r * c
        # Apply 1.25x road circuity factor to approximate real-world driving distance
        return straight_line * 1.25
    except Exception:
        return 0.0


def street_distance(lat1, lon1, lat2, lon2, vehicle_type=None):
    """
    Calculate road distance between two points in KM based on the selected provider in settings:
    - Google Maps
    - OpenRouteService
    - OSRM (OpenStreetMap)
    With automatic multi-tier fallback so distance calculation is always resilient.
    """
    if not (lat1 and lon1 and lat2 and lon2):
        return 0

    try:
        lat1, lon1, lat2, lon2 = float(lat1), float(lon1), float(lat2), float(lon2)
    except (ValueError, TypeError):
        return 0

    if lat1 == lat2 and lon1 == lon2:
        return 0

    settings = get_routing_settings()
    provider = settings["provider"]
    ors_key = settings["ors_key"]
    google_key = settings["google_key"]

    # 1. Primary: Google Maps
    if provider == "Google Maps":
        if google_key:
            distance = get_google_maps_distance(
                lat1, lon1, lat2, lon2, google_key, vehicle_type=vehicle_type
            )
            if distance is not None:
                return round(distance, 3)
        # Fallback to ORS if available
        if ors_key:
            distance = get_ors_distance(lat1, lon1, lat2, lon2, ors_key)
            if distance is not None:
                return round(distance, 3)

    # 2. Primary: OpenRouteService (Default)
    elif provider == "OpenRouteService":
        if ors_key:
            distance = get_ors_distance(lat1, lon1, lat2, lon2, ors_key)
            if distance is not None:
                return round(distance, 3)
        # Fallback to Google Maps if available
        if google_key:
            distance = get_google_maps_distance(
                lat1, lon1, lat2, lon2, google_key, vehicle_type=vehicle_type
            )
            if distance is not None:
                return round(distance, 3)

    # 3. Primary: OSRM (or fallback when primary/secondary services fail)
    distance = get_osrm_distance(lat1, lon1, lat2, lon2)
    if distance is not None:
        return round(distance, 3)

    # 4. Final Mathematical Fallback: Haversine
    distance = haversine_distance(lat1, lon1, lat2, lon2)
    return round(distance, 3)






def reverse_geocode(lat, lon):
    try:
        url = "https://nominatim.openstreetmap.org/reverse"
        params = {
            "format": "jsonv2",
            "lat": lat,
            "lon": lon,
            "zoom": 18,
            "addressdetails": 1
        }

        headers = {
            "User-Agent": "Frappe-Expense-Tracker"
        }

        res = requests.get(url, params=params, headers=headers, timeout=8)
        data = res.json()

        return data.get("display_name", "")
    except Exception as e:
        frappe.log_error("Reverse Geocode Error", str(e))
        return ""