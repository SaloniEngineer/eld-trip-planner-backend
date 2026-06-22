from django.shortcuts import render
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
    
    try:
        current_cycle_used = float(data.get('current_cycle_used', 0))
    except (ValueError, TypeError):
        current_cycle_used = 0.0

    trip = Trip.objects.create(
        current_location=current_location,
        pickup_location=pickup_location,
        dropoff_location=dropoff_location,
        current_cycle_used=current_cycle_used,
    )

    def geocode(place):
        url = "https://nominatim.openstreetmap.org/search"
        params = {"q": place, "format": "json", "limit": 1}
        headers = {"User-Agent": "eld-trip-planner-app"}
        try:
            resp = requests.get(url, params=params, headers=headers).json()
            if resp:
                display_name = resp[0].get("display_name", place)
                short_name = display_name.split(",")[0].strip()
                return float(resp[0]["lat"]), float(resp[0]["lon"]), short_name
        except Exception:
            pass
        return None

    current_data = geocode(current_location)
    pickup_data = geocode(pickup_location)
    dropoff_data = geocode(dropoff_location)

    if not all([current_data, pickup_data, dropoff_data]):
        return Response({"error": "Could not find one of the locations. Try being more specific."}, status=400)

    current_coords = (current_data[0], current_data[1])
    pickup_coords = (pickup_data[0], pickup_data[1])
    dropoff_coords = (dropoff_data[0], dropoff_data[1])

    current_name = current_data[2]
    pickup_name = pickup_data[2]
    dropoff_name = dropoff_data[2]

    def get_route(coords_list):
        coord_str = ";".join([f"{lon},{lat}" for lat, lon in coords_list])
        url = f"https://router.project-osrm.org/route/v1/driving/{coord_str}"
        params = {"overview": "full", "geometries": "geojson"}
        return requests.get(url, params=params).json()

    route_data = get_route([current_coords, pickup_coords, dropoff_coords])

    if route_data.get("code") != "Ok":
        return Response({"error": "Could not calculate route between these locations."}, status=400)

    route = route_data["routes"][0]
    distance_miles = route["distance"] / 1609.34
    duration_hours = route["duration"] / 3600
    geometry = route["geometry"]

    driving_hours_needed = duration_hours
    fuel_stops = int(distance_miles // 1000)
    
    remaining_cycle_hours = 70.0 - (current_cycle_used + driving_hours_needed)

    schedule = []
    rest_stops = []
    hours_left = driving_hours_needed
    day = 1
    hours_driven_so_far = 0
    total_coords = geometry["coordinates"]

    while hours_left > 0:
        drive_today = min(hours_left, 11)
        is_last_day = (hours_left - drive_today) <= 0

        schedule.append({
            "day": day,
            "driving_hours": round(drive_today, 1),
            "off_duty_hours": 2.0 if not is_last_day else 14.1,
            "sleeper_berth_hours": 8.0 if not is_last_day else 0.0,
            "on_duty_hours": 2.0 if day == 1 else (1.0 if is_last_day else 0.0),
            "off_duty_rest": "10 hours (8hr Sleeper / 2hr Off-Duty)" if not is_last_day else "N/A",
        })

        if not is_last_day:
            fraction = min((hours_driven_so_far + drive_today) / driving_hours_needed, 1.0)
            coord_index = int(fraction * (len(total_coords) - 1))
            rest_coord = total_coords[coord_index]
            rest_stops.append({
                "lat": rest_coord[1],
                "lon": rest_coord[0],
                "label": f"Rest Stop - Day {day} (10hr break)",
                "day": day
            })

        hours_driven_so_far += drive_today
        hours_left -= drive_today
        day += 1

    fuel_stop_locations = []
    for i in range(1, fuel_stops + 1):
        fraction = min((i * 1000) / distance_miles, 1.0)
        coord_index = int(fraction * (len(total_coords) - 1))
        coord = total_coords[coord_index]
        fuel_stop_locations.append({
            "lat": coord[1],
            "lon": coord[0],
            "label": f"Fuel Stop {i} (~{i * 1000} miles)"
        })

    result = {
        "trip_id": trip.id,
        "distance_miles": round(distance_miles, 1),
        "estimated_driving_hours": round(duration_hours, 1),
        "fuel_stops_needed": fuel_stops,
        "total_days_needed": len(schedule),
        
        "miles": round(distance_miles, 1),
        "drive_hours": round(duration_hours, 1),
        "fuel_stops": fuel_stops,
        "days_needed": len(schedule),
        
        "remaining_cycle_hours": round(remaining_cycle_hours, 1),
        "daily_schedule": schedule,
        "route_geometry": geometry,
        "rest_stops": rest_stops,
        "fuel_stop_locations": fuel_stop_locations,
        "waypoints": {
            "current": {"lat": current_coords[0], "lon": current_coords[1], "label": current_name},
            "pickup": {"lat": pickup_coords[0], "lon": pickup_coords[1], "label": pickup_name},
            "dropoff": {"lat": dropoff_coords[0], "lon": dropoff_coords[1], "label": dropoff_name},
        }
    }

    return Response(result)