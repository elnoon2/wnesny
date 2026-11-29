"""Look up the public pickup/drop-off points of the Cairo and Giza zone catalog with the app's own geocoder.

    venv-analysis\\Scripts\\python -m simulation.build_zones

Reads POINT_QUERIES below, asks OpenStreetMap Nominatim through app.services.geo_service.geocode (the app's existing
integration: 1 request per second, identifying User-Agent, cached), and writes simulation/zones_cairo_giza.json
with each point's coordinates, the query and the returned OSM label as its source. Run it rarely: Nominatim is for
light use only. The JSON is the configurable catalog; edit it (or this list) to add or move points.
"""

import json
from datetime import date

from app import create_app
from app.exceptions import BusinessRuleError
from app.services import geo_service
from simulation import paths

# zone slug -> (English name, Arabic name, governorate, expected centre, [(point name, Nominatim query), ...])
# Every point is a PUBLIC place (square, metro station, mall, university gate), never a home address.
POINT_QUERIES = {
    "downtown": ("Downtown Cairo", "وسط البلد", "Cairo", (30.050, 31.240), [
        ("Tahrir Square", "Tahrir Square, Cairo"),
        ("Ramses Station", "Ramses Railway Station, Cairo"),
    ]),
    "zamalek": ("Zamalek", "الزمالك", "Cairo", (30.060, 31.222), [("Cairo Opera House", "Cairo Opera House")]),
    "dokki": ("Dokki", "الدقي", "Giza", (30.038, 31.212), [("Dokki Square", "Dokki Square")]),
    "mohandessin": ("Mohandessin", "المهندسين", "Giza", (30.055, 31.200), [
        ("Mostafa Mahmoud Square", "Mostafa Mahmoud Square"),
    ]),
    "giza_square": ("Giza and Cairo University", "الجيزة", "Giza", (30.020, 31.205), [
        ("Cairo University", "Cairo University, Giza"),
    ]),
    "haram": ("Haram", "الهرم", "Giza", (29.990, 31.140), [
        ("Great Pyramid of Giza", "Great Pyramid of Giza"),
        ("Grand Egyptian Museum", "Grand Egyptian Museum"),
    ]),
    "maadi": ("Maadi", "المعادي", "Cairo", (29.962, 31.260), [
        ("Maadi Metro Station", "Maadi metro station"),
        ("Maadi Grand Mall", "Maadi Grand Mall"),
    ]),
    "nasr_city": ("Nasr City", "مدينة نصر", "Cairo", (30.060, 31.330), [
        ("City Stars", "City Stars Mall, Nasr City"),
        ("Al-Azhar University (Nasr City)", "Al-Azhar University, Nasr City"),
    ]),
    "heliopolis": ("Heliopolis", "مصر الجديدة", "Cairo", (30.090, 31.325), [
        ("Baron Empain Palace", "Baron Empain Palace"),
        ("Korba", "Korba Heliopolis"),
    ]),
    "abbassia": ("Abbassia", "العباسية", "Cairo", (30.072, 31.285), [("Ain Shams University", "Ain Shams University")]),
    "mokattam": ("Mokattam", "المقطم", "Cairo", (30.010, 31.295), [("Middle Plateau", "Hadaba El Wosta")]),
    "new_cairo": ("New Cairo", "القاهرة الجديدة", "Cairo", (30.025, 31.470), [
        ("American University in Cairo (New Cairo)", "American University in Cairo New Cairo"),
        ("Point 90 Mall", "Point 90 Mall"),
        ("Cairo Festival City Mall", "Cairo Festival City Mall"),
    ]),
    "sixth_october": ("6th of October", "السادس من أكتوبر", "Giza", (29.975, 30.960), [
        ("Mall of Arabia", "Mall of Arabia, 6th of October"),
        ("El Hosary Square", "El Hosary Square"),
        ("Mall of Egypt", "Mall of Egypt"),
    ]),
    "sheikh_zayed": ("Sheikh Zayed", "الشيخ زايد", "Giza", (30.030, 30.990), [
        ("Arkan Plaza", "Arkan Plaza, Sheikh Zayed"),
        ("Zayed Mall area", "Zayed Mall Sheikh Zayed"),
    ]),
}
# A result must be this close to the zone's expected centre (hand-entered, approximate), or it is treated as a
# wrong match (for example a compound called "Pyramids ..." far from the pyramids) and skipped.
MAX_FROM_EXPECTED_KM = 6.0
# Cairo and Giza governorates (rough bounding box): a result outside it is treated as a wrong match.
BBOX = {"lat": (29.75, 30.25), "lng": (30.80, 31.70)}


def lookup(query: str, expected: tuple[float, float]) -> dict | None:
    from app.services.fare_service import haversine_m
    try:
        results = geo_service.geocode(query, limit=3)
    except BusinessRuleError as error:
        print(f"  failed: {query}: {error.message}")
        return None
    for result in results:
        inside = BBOX["lat"][0] <= result["lat"] <= BBOX["lat"][1] and BBOX["lng"][0] <= result["lng"] <= BBOX["lng"][1]
        if inside and haversine_m(expected, (result["lat"], result["lng"])) <= MAX_FROM_EXPECTED_KM * 1000:
            return result
    print(f"  no plausible result for: {query}")
    return None


def main() -> None:
    app = create_app("development")
    zones = []
    with app.app_context():
        app.config["GEOCODER_COUNTRY_CODES"] = "eg"
        for slug, (name_en, name_ar, governorate, expected, points) in POINT_QUERIES.items():
            found = []
            for point_name, query in points:
                result = lookup(query, expected)
                if result is None:
                    continue
                found.append({"name": point_name, "lat": result["lat"], "lng": result["lng"],
                              "source": {"provider": "OpenStreetMap Nominatim", "query": query,
                                         "osm_label": result["label"], "retrieved": date.today().isoformat()}})
                print(f"{slug:14} {point_name:40} {result['lat']:.5f},{result['lng']:.5f}")
            if found:
                zones.append({"slug": slug, "name_en": name_en, "name_ar": name_ar, "governorate": governorate,
                              "points": found})
    catalog = {
        "description": "Public pickup and drop-off points in Cairo and Giza for the synthetic Wnesny dataset and "
                       "the zone graph. Coordinates come from OpenStreetMap (Nominatim); data (c) OpenStreetMap "
                       "contributors, ODbL. A zone's centre is the mean of its points.",
        "zones": zones,
    }
    paths.ZONES.write_text(json.dumps(catalog, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote {sum(len(z['points']) for z in zones)} points in {len(zones)} zones to {paths.ZONES}")


if __name__ == "__main__":
    main()
