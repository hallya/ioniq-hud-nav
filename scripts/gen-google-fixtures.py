#!/usr/bin/env python3
"""Write fixtures/google_routes/routes.json, used by the tests of core/src/google.rs.

Google's results may not be stored, so everything is synthetic: straight roads
going north from 46 N, 2 E, with round figures the tests work out by hand.
The shapes follow Google's public types. To check them against Google's own
Python types, in a throwaway environment (needs the network, not run by CI):

    pip install google-maps-routing
    python3 scripts/gen-google-fixtures.py --check

Run from the repo root and commit the output:
    python3 scripts/gen-google-fixtures.py
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "e2e"))
from google_reply import north, places, refusal, route  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "fixtures" / "google_routes" / "routes.json"

# What the core must send for "Lyon" to a point, in French, from France.
REQUEST = {
    "method": "POST",
    "url": "https://routes.googleapis.com/directions/v2:computeRoutes",
    "headers": [
        ["Content-Type", "application/json"],
        ["X-Goog-Api-Key", "synthetic-key"],
        ["X-Ios-Bundle-Identifier", "com.example.test"],
        ["X-Goog-FieldMask", ",".join([
            "routes.description",
            "routes.warnings",
            "routes.distanceMeters",
            "routes.duration",
            "routes.staticDuration",
            "routes.polyline.encodedPolyline",
            "routes.legs.steps.distanceMeters",
            "routes.legs.steps.staticDuration",
            "routes.travelAdvisory.speedReadingIntervals",
            "fallbackInfo",
            "geocodingResults",
        ])],
    ],
    "body": {
        "origin": {"address": "Lyon"},
        "destination": {"location": {"latLng": {"latitude": 48.85826, "longitude": 2.2945}}},
        "travelMode": "DRIVE",
        "routingPreference": "TRAFFIC_AWARE_OPTIMAL",
        "computeAlternativeRoutes": True,
        "extraComputations": ["TRAFFIC_ON_POLYLINE"],
        "polylineQuality": "HIGH_QUALITY",
        "languageCode": "fr",
        "regionCode": "fr",
    },
}

# 100 km: 500 m of streets, a motorway, a slower road, then an arrival step
# without a length. 15 minutes of traffic between km 60 and km 75.
JAM = route(
    "A1", north(100), [(500, 60), (89_500, 2700), (10_000, 600), (0, 0)], 4260,
    [(60, "NORMAL"), (70, "SLOW"), (75, "TRAFFIC_JAM"), (100, "NORMAL")],
)
# 110 km, a minute faster than usual, and no word on where.
CLEAR = route("D2 et D3", north(110), [(110_000, 3900)], 3840, warnings=["Route à péage."])
# Short steps, as at a junction, whose whole seconds give absurd speeds.
JUNCTION = route("A4", north(20), [(60, 1), (40, 0), (30, 1), (19_800, 660), (70, 1)], 663)

CASES = [
    ("two alternatives", 200, {"routes": [JAM, CLEAR], "geocodingResults": places()}),
    ("short steps", 200, {"routes": [JUNCTION]}),
    ("no live traffic", 200, {
        "routes": [{**CLEAR, "duration": CLEAR["staticDuration"]}],
        "fallbackInfo": {"routingMode": "FALLBACK_TRAFFIC_UNAWARE", "reason": "SERVER_ERROR"},
    }),
    ("faster live traffic", 200, {
        "routes": [CLEAR],
        "fallbackInfo": {"routingMode": "FALLBACK_TRAFFIC_AWARE", "reason": "LATENCY_EXCEEDED"},
    }),
    ("guessed place", 200, {"routes": [CLEAR], "geocodingResults": places(destination_guessed=True)}),
    ("no route", 200, {}),
    ("one broken route", 200, {"routes": [{**JAM, "polyline": {"encodedPolyline": "_p~iF"}}, CLEAR]}),
    ("only a broken route", 200, {"routes": [{**JAM, "polyline": {}}]}),
    ("wrong key", 400, refusal(400, "INVALID_ARGUMENT", "API_KEY_INVALID")),
    ("another app's key", 403, refusal(403, "PERMISSION_DENIED", "API_KEY_IOS_APP_BLOCKED")),
    ("key for another service", 403, refusal(403, "PERMISSION_DENIED", "API_KEY_SERVICE_BLOCKED")),
    ("service off", 403, refusal(403, "PERMISSION_DENIED", "SERVICE_DISABLED")),
    ("no billing", 403, refusal(403, "PERMISSION_DENIED", "BILLING_DISABLED")),
    ("quota used up", 429, refusal(429, "RESOURCE_EXHAUSTED", "RATE_LIMIT_EXCEEDED")),
    ("unknown refusal", 403, {"error": {"code": 403, "message": "synthetic", "status": "PERMISSION_DENIED"}}),
]


def check():
    """Every field exists in Google's types, with the right kind of value."""
    from google.api import error_reason_pb2
    from google.maps import routing_v2
    from google.protobuf import json_format
    json_format.ParseDict(REQUEST["body"], routing_v2.ComputeRoutesRequest.pb()())
    reply = routing_v2.ComputeRoutesResponse.pb()
    for name, status, body in CASES:
        if status == 200:
            json_format.ParseDict(body, reply())
        else:
            for info in body["error"].get("details", []):
                error_reason_pb2.ErrorReason.Value(info["reason"])
        print("ok", name)
    for path in REQUEST["headers"][3][1].split(","):
        message = reply.DESCRIPTOR
        for part in path.split("."):
            field = message.fields_by_camelcase_name[part]
            message = field.message_type
    print("ok field mask")


def main():
    if "--check" in sys.argv[1:]:
        return check()
    dump = lambda body: json.dumps(body, ensure_ascii=False, separators=(",", ":"))  # noqa: E731
    cases = [{"name": n, "response": {"status": s, "headers": [], "url": "", "body": dump(b)}} for n, s, b in CASES]
    # A page of an intermediate server, not one of Google's answers.
    cases.append({"name": "not json", "response": {"status": 503, "headers": [], "url": "", "body": "<html>"}})
    OUT.parent.mkdir(parents=True, exist_ok=True)
    fixture = {"request": {**REQUEST, "body": dump(REQUEST["body"])}, "responses": cases}
    OUT.write_text(json.dumps(fixture, ensure_ascii=False, indent=1) + "\n")


if __name__ == "__main__":
    main()
