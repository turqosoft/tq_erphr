export function getCurrentLocation() {
	return new Promise((resolve) => {
		if (!navigator.geolocation) return resolve(null)
		navigator.geolocation.getCurrentPosition(
			(p) => resolve({ latitude: p.coords.latitude, longitude: p.coords.longitude }),
			() => resolve(null),
			{ enableHighAccuracy: true, timeout: 6000, maximumAge: 5000 }
		)
	})
}

/**
 * Straight-line distance in meters between two GPS coordinates using Haversine formula.
 */
export function haversineMeters(lat1, lon1, lat2, lon2) {
	const toRad = (deg) => (deg * Math.PI) / 180
	const R = 6371000
	const dLat = toRad(lat2 - lat1)
	const dLon = toRad(lon2 - lon1)
	const a =
		Math.sin(dLat / 2) ** 2 +
		Math.cos(toRad(lat1)) * Math.cos(toRad(lat2)) * Math.sin(dLon / 2) ** 2
	const c = 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a))
	return R * c
}

/**
 * Evaluate whether GPS coordinates fall inside any enabled employee/group geofence.
 */
export function evaluateGeofence(coords, geofencing) {
	if (!geofencing?.has_geofencing) {
		return { allowed: true, hasGeofencing: false }
	}
	const fences = geofencing.enabled_geofences || []
	if (!fences.length) {
		return { allowed: true, hasGeofencing: false }
	}
	if (!coords || (!coords.latitude && !coords.longitude)) {
		return {
			allowed: false,
			hasGeofencing: true,
			distanceMeters: null,
			allowedRadiusMeters: null,
			message: "GPS coordinates required to verify geofence.",
		}
	}

	let closest = null
	for (const fence of fences) {
		const fLat = Number(fence.latitude || 0)
		const fLon = Number(fence.longitude || 0)
		const radius = Number(fence.radius_meters || fence.radius || 0)
		if (radius <= 0 || (!fLat && !fLon)) continue

		const dist = haversineMeters(coords.latitude, coords.longitude, fLat, fLon)
		const label = fence.employee_group || "Assigned Location"
		if (dist <= radius) {
			return {
				allowed: true,
				hasGeofencing: true,
				distanceMeters: Math.round(dist),
				allowedRadiusMeters: radius,
				zoneLabel: label,
				message: `Inside geofence (${Math.round(dist)} m / ${radius} m)`,
			}
		}
		if (!closest || dist < closest.dist) {
			closest = { dist, radius, label }
		}
	}

	if (!closest) {
		return { allowed: true, hasGeofencing: false }
	}

	return {
		allowed: false,
		hasGeofencing: true,
		distanceMeters: Math.round(closest.dist),
		allowedRadiusMeters: closest.radius,
		zoneLabel: closest.label,
		message: `Outside ${closest.label} (${Math.round(closest.dist)} m away; allowed ${closest.radius} m)`,
	}
}