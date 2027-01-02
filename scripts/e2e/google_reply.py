"""Synthetic answers of Google's computeRoutes, in the shape its public types
give them. Used by scripts/gen-google-fixtures.py and by the mock server.

Google's own results may not be stored: nothing here comes from them.
"""

EARTH_M_PER_DEG = 111_195.08


def encode(points):
    """Google's polyline algorithm, on points in 1/100,000 of a degree."""
    out, last = [], (0, 0)
    for point in points:
        for now, before in zip(point, last):
            value = now - before
            value = ~(value << 1) if value < 0 else value << 1
            while value >= 0x20:
                out.append(chr((0x20 | (value & 0x1F)) + 63))
                value >>= 5
            out.append(chr(value + 63))
        last = point
    return "".join(out)


def north(km):
    """A road going north from 46 N, 2 E, one point every kilometre."""
    return [(round((46 + i * 1000 / EARTH_M_PER_DEG) * 1e5), 200_000) for i in range(km + 1)]


def route(name, points, steps, duration_s, intervals=None, warnings=()):
    """`steps`: (metres, seconds without traffic). `intervals`: (end index, speed),
    each starting where the one before ends."""
    # As in every proto3 JSON, a zero is left out, like the metres of the last step.
    step = lambda m, s: {**({"distanceMeters": m} if m else {}), "staticDuration": f"{s}s"}  # noqa: E731
    out = {
        "legs": [{"steps": [step(m, s) for m, s in steps]}],
        "distanceMeters": sum(m for m, _ in steps),
        "duration": f"{duration_s}s",
        "staticDuration": f"{sum(s for _, s in steps)}s",
        "polyline": {"encodedPolyline": encode(points)},
        "description": name,
    }
    if warnings:
        out["warnings"] = list(warnings)
    if intervals:
        listed, start = [], 0
        for end, speed in intervals:
            # Google's own sample leaves the first index out.
            listed.append({**({"startPolylinePointIndex": start} if start else {}),
                           "endPolylinePointIndex": end, "speed": speed})
            start = end
        out["travelAdvisory"] = {"speedReadingIntervals": listed}
    return out


def places(destination_guessed=False):
    def place(name, guessed):
        found = {"geocoderStatus": {}, "type": ["locality", "political"], "placeId": name}
        return {**found, "partialMatch": True} if guessed else found
    return {"origin": place("place-from", False), "destination": place("place-to", destination_guessed)}


def refusal(code, status, reason):
    """Google's error model: google.rpc.Status with an ErrorInfo."""
    info = {"@type": "type.googleapis.com/google.rpc.ErrorInfo", "reason": reason, "domain": "googleapis.com"}
    return {"error": {"code": code, "message": "synthetic", "status": status, "details": [info]}}
