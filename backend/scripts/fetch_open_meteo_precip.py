import os, requests 
from datetime import datetime , timezone 
from math import ceil

BASE = os.getenv("OPEN_METEO_BASE_URL", "https://api.open-meteo.com/v1/forecast")
SPACING = float(os.getenv("OPEN_METEO_SPACING","1.0"))
VAR = "precipitation"
FORECAST_DAYS = 1

def grid_points():
    north, west, south, east = map(float, BBOX.split(","))
    lat = south
    while lat <= north:
        lon = west 
        while lon <= east:
            yield lat, lon
            lon += SPACING
        lat += SPACING

def fetch_point(lat , lon):
    url = f"{BASE}?latitude={lat}&longitude={lon}&hourly={VAR}&{FORECAST_DAYS}"
    r = request.get(url, timeout=30)
    r.raise_for_status()
    return r.json()

def main():
    import psycopg
    db = psycopg.connect(os.getenv("DATABASE_URL"))
    now = datetime.now(timezone.utc)

    with db.cursor() as cur:
        cur.execute("DELETE FROM open_meteto_precip_points;")

    for lat, lon in grid_points():
        data = fetch_point(lat, lon)
        times =  data["hourly"]["time"]
        vals = data["hourly"][VAR]


        value = vals[0]
        time = times[0] + ":00z"

        with db.cursor() as cur:
            cur.execute(
                "INSERT INTO open_meteo_precip_points (time, value, geom) VALUES (%s, %s , ST_SetSRID(ST_Point(%s,%s),4326))"
                (time, value, lon, lat),
            )
        db.commit()

    print("Inserted percipitation points")

if __name__ == "__main__":
    main()