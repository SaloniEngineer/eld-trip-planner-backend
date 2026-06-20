from django.shortcuts import render

# Create your views here.
from rest_framework.decorators import api_view
from rest_framework.response import Response
from .models import Trip
from .serializers import TripSerializer
import requests


@api_view(['POST'])
def plan_trip(request):
    data = request.data
    current_location = data.get('current_location')
    pickup_location = data.get('pickup_location')
    dropoff_location = data.get('dropoff_location')
    current_cycle_used = float(data.get('current_cycle_used', 0))

    # Save trip to database
    trip = Trip.objects.create(
        current_location=current_location,
        pickup_location=pickup_location,
        dropoff_location=dropoff_location,
        current_cycle_used=current_cycle_used,
    )

    # Get coordinates for each location using free geocoding API
    def geocode(place):
        url = "https://nominatim.openstreetmap.org/search"
        params = {"q": place, "format": "json", "limit": 1}
        headers = {"User-Agent": "eld-trip-planner-app"}
        resp = requests.get(url, params=params, headers=headers).json()
        if resp:
            return float(resp[0]["lat"]), float(resp[0]["lon"])
        return None

    current_coords = geocode(current_location)
    pickup_coords = geocode(pickup_location)
    dropoff_coords = geocode(dropoff_location)

    if not all([current_coords, pickup_coords, dropoff_coords]):
        return Response({"error": "Could not find one of the locations. Try being more specific (e.g. add city, state)."}, status=400)

    # Get route from OSRM (free routing API) - current -> pickup -> dropoff
    def get_route(coords_list):
        coord_str = ";".join([f"{lon},{lat}" for lat, lon in coords_list])
        url = f"https://router.project-osrm.org/route/v1/driving/{coord_str}"
        params = {"overview": "full", "geometries": "geojson"}
        resp = requests.get(url, params=params).json()
        return resp

    route_data = get_route([current_coords, pickup_coords, dropoff_coords])

    if route_data.get("code") != "Ok":
        return Response({"error": "Could not calculate route between these locations."}, status=400)

    route = route_data["routes"][0]
    distance_miles = route["distance"] / 1609.34  # meters to miles
    duration_hours = route["duration"] / 3600  # seconds to hours
    geometry = route["geometry"]  # GeoJSON line for map

    # --- HOS (Hours of Service) Calculation ---
    # Assumptions: 70hrs/8days, fueling every 1000 miles, 1hr pickup, 1hr dropoff
    driving_hours_needed = duration_hours
    pickup_dropoff_hours = 2  # 1hr pickup + 1hr dropoff
    fuel_stops = int(distance_miles // 1000)

    total_hours_needed = driving_hours_needed + pickup_dropoff_hours
    remaining_cycle_hours = 70 - current_cycle_used

    # Build a simple day-by-day schedule (max 11 driving hrs/day, 14hr on-duty window)
    schedule = []
    hours_left = driving_hours_needed
    day = 1
    while hours_left > 0:
        drive_today = min(hours_left, 11)
        schedule.append({
            "day": day,
            "driving_hours": round(drive_today, 1),
            "off_duty_rest": "10 hours" if hours_left - drive_today > 0 else "N/A"
        })
        hours_left -= drive_today
        day += 1

    result = {
        "trip_id": trip.id,
        "distance_miles": round(distance_miles, 1),
        "estimated_driving_hours": round(duration_hours, 1),
        "fuel_stops_needed": fuel_stops,
        "total_days_needed": len(schedule),
        "remaining_cycle_hours_before_trip": round(remaining_cycle_hours, 1),
        "daily_schedule": schedule,
        "route_geometry": geometry,
        "waypoints": {
            "current": {"lat": current_coords[0], "lon": current_coords[1], "label": current_location},
            "pickup": {"lat": pickup_coords[0], "lon": pickup_coords[1], "label": pickup_location},
            "dropoff": {"lat": dropoff_coords[0], "lon": dropoff_coords[1], "label": dropoff_location},
        }
    }

    return Response(result)
