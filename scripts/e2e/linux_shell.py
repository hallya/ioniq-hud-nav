#!/usr/bin/env python3
"""End-to-end run of the Rust core against the mock Bluelink server, on Linux.

Plays the Swift shell's part (ios/App/BluelinkClient.swift) through the
UniFFI Python bindings: sends each request as given, one cookie store per
run, follows redirects only when asked, encrypts the password with RSA
PKCS#1 v1.5 under the key the core hands over. Python 3.9+ stdlib only.

Runs these scenarios and exits non-zero on any mismatch:
  check        connection check: auth, vehicle and charge ok, nothing sent
  send         test destination: all ok
  follow-all   self-test: following the sign-in 302 must fail as http200
  no-cookies   self-test: dropping cookies must be caught by the mock
  plan         built-in route, from the charge of `check`, on four chargers
  google       two ways from Google, asked and compared on the same chargers:
               the exact text the Diagnostic screen shows
  google-key   self-test: a refused key has its code on the status line
  google-real  the two ways on this week's charger file, the one the app bundles
  no-chargers  self-test: a cut or missing charger file is refused

    python3 scripts/e2e/linux_shell.py --bindings build/e2e/py \
        --constants build/e2e/constants.json --mock http://127.0.0.1:8765 \
        --chargers build/e2e/chargers.txt
"""

import argparse
import hashlib
import http.client
import json
import os
import re
import secrets
import sys
import time
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from mock_bluelink import BUNDLE_ID, EMAIL, GOOGLE_KEY, PASSWORD, PIN, TRIP  # noqa: E402

REDIRECTS = {301, 302, 303, 307, 308}


def der_integers(der):
    """The INTEGERs of a DER SEQUENCE, as the core encodes an RSA key."""
    def length(i):
        n = der[i]
        if n < 0x80:
            return n, i + 1
        k = n & 0x7F
        return int.from_bytes(der[i + 1:i + 1 + k], "big"), i + 1 + k

    assert der[0] == 0x30, "not a SEQUENCE"
    _, i = length(1)
    out = []
    while i < len(der):
        assert der[i] == 0x02, "not an INTEGER"
        n, i = length(i + 1)
        out.append(int.from_bytes(der[i:i + n], "big"))
        i += n
    return out


def rsa_pkcs1_encrypt(message, der):
    n, e = der_integers(der)
    k = (n.bit_length() + 7) // 8
    m = message.encode()
    pad = bytes(secrets.randbelow(255) + 1 for _ in range(k - 3 - len(m)))
    em = b"\x00\x02" + pad + b"\x00" + m
    return pow(int.from_bytes(em, "big"), e, n).to_bytes(k, "big")


class Shell:
    def __init__(self, ffi, follow_all=False, cookies=True):
        self.ffi = ffi
        self.follow_all = follow_all
        self.use_cookies = cookies
        self.jar = {}

    def perform(self, req):
        url, method, body = req.url, req.method, req.body
        for _ in range(5):
            u = urllib.parse.urlsplit(url)
            conn = http.client.HTTPConnection(u.hostname, u.port, timeout=10)
            target = u.path + (f"?{u.query}" if u.query else "")
            conn.putrequest(method, target, skip_accept_encoding=True)
            for h in req.headers:
                conn.putheader(h.name, h.value)
            if self.use_cookies and self.jar:
                conn.putheader("Cookie", "; ".join(f"{k}={v}" for k, v in self.jar.items()))
            data = body.encode() if body is not None else None
            if data is not None:
                conn.putheader("Content-Length", str(len(data)))
            conn.endheaders(data)
            resp = conn.getresponse()
            text = resp.read().decode("utf-8", "replace")
            headers = resp.getheaders()
            for name, value in headers:
                if name.lower() == "set-cookie":
                    k, _, v = value.split(";", 1)[0].partition("=")
                    self.jar[k.strip()] = v.strip()
            conn.close()
            follow = req.follow_redirects or self.follow_all
            location = resp.getheader("Location")
            if follow and resp.status in REDIRECTS and location:
                url, method, body = urllib.parse.urljoin(url, location), "GET", None
                continue
            return self.ffi.HttpResponse(
                status=resp.status,
                headers=[self.ffi.Header(name=k, value=v) for k, v in headers],
                url=url,
                body=text,
            )
        return None

    def run(self, constants, destination):
        ffi = self.ffi
        run = ffi.BluelinkRun(
            constants, None, EMAIL, len(PASSWORD), PIN, "fr", "+01:00",
            os.urandom(ffi.bluelink_entropy_len()), destination,
        )
        now = lambda: int(time.time() * 1000)  # noqa: E731
        step = run.start(now())
        while True:
            if step.is_send():
                try:
                    response = self.perform(step.request)
                except OSError:
                    response = None
                given = ffi.RunInput.RECEIVED(response) if response else ffi.RunInput.FAILED(0)
                step = run.resume(given, now())
            elif step.is_encrypt_password():
                ciphertext = rsa_pkcs1_encrypt(PASSWORD, step.public_key_der)
                step = run.resume(ffi.RunInput.ENCRYPTED(ciphertext), now())
            else:
                return step


def mock_call(base, path, method="GET"):
    u = urllib.parse.urlsplit(base)
    conn = http.client.HTTPConnection(u.hostname, u.port, timeout=5)
    conn.request(method, path)
    resp = conn.getresponse()
    text = resp.read().decode()
    conn.close()
    return json.loads(text) if text else None


CHAIN = [
    "POST /api/v1/spa/notifications/register",
    "GET /auth/api/v2/user/oauth2/authorize",
    "GET /auth/api/v1/accounts/certs",
    "POST /auth/account/signin",
    "POST /auth/v1/token",
    "POST /auth/v1/token-exchange",
    "GET /api/v1/spa/vehicles",
    "GET /api/v1/spa/vehicles/veh-0001/ccs2/carstatus/latest",
]
SEND = ["PUT /api/v1/user/pin", "POST /api/v2/spa/vehicles/veh-0001/location/routes"]


def scenario(name, shell, constants, mock, destination, want_line, want_calls, want_failure=None):
    mock_call(mock, "/__reset", "POST")
    done = shell.run(constants, destination)
    checks = mock_call(mock, "/__checks")
    problems = []
    line = shell.ffi.diagnostic_line(done.report)
    if want_line not in line:
        problems.append(f"line {line!r} lacks {want_line!r}")
    if want_calls is not None and checks["calls"] != want_calls:
        problems.append(f"calls {checks['calls']}")
    if want_failure is None and checks["failures"]:
        problems.append(f"mock failures {checks['failures']}")
    if want_failure is not None and not any(want_failure in f for f in checks["failures"]):
        problems.append(f"mock did not report {want_failure!r}: {checks['failures']}")
    return verdict(name, problems, line), done.charge


def verdict(name, problems, shown):
    print(f"e2e {name:<11} {'ok' if not problems else 'FAILED'}  {shown}")
    for p in problems:
        print(f"    {p}")
    return not problems


# Beside the A6 and the A7; the strongest is on the other carriageway.
CHARGERS = """\
4515471\t488751\t400\tR\tAire du Bornaron
4710525\t471413\t300\tR\tAire de La Forêt
4710525\t471413\t400\tL\tOther side
4750326\t403486\t50\tR\tToo weak
"""
PLAN = """\
Leave at 80 % (read 12 min ago)
Assumed: 10 °C, no wind, no slope
No live traffic in these times

1. Paris to Marseille
Arrive ARRIVAL with 10 %
775 km · 8 h 13 min driving + 29 min stopped
km 294 · Aire de La Forêt
\u200320 → 65 % in 10 min, 300 kW
km 537 · Aire du Bornaron
\u200316 → 57 % in 9 min, 400 kW"""
# The jam makes Google's first choice the second; slower, it also needs less.
GOOGLE = """\
Leave at 80 % (read 12 min ago)
Assumed: 10 °C, no wind, no slope

1. A77 et A7
Cet itinéraire comporte des péages.
Arrive ARRIVAL with 10 %
775 km · 8 h 27 min driving + 27 min stopped
km 294 · Aire de La Forêt
\u200322 → 63 % in 10 min, 300 kW
km 537 · Aire du Bornaron
\u200316 → 55 % in 9 min, 400 kW

2. A6 et A7
Arrive ARRIVAL with 10 %, 27 min later
775 km · 8 h 53 min driving (40 min of traffic) + 28 min stopped
km 294 · Aire de La Forêt
\u200320 → 64 % in 10 min, 300 kW
km 537 · Aire du Bornaron
\u200316 → 57 % in 9 min, 400 kW"""


def charger_file(body):
    seal = hashlib.sha256(body.encode()).hexdigest()
    return f"hudnav-chargers 1\nbuilt 2027-01-02\ncredit e2e\nsha256 {seal}\n{body}".encode()


def clock(text, now, offset_s):
    """Checks each arrival against the durations shown next to it, and puts
    ARRIVAL in its place."""
    problems = []
    found = re.findall(r"^Arrive (?:tomorrow )?at (\d\d):(\d\d) .*\n.* · (\d+) h (\d+) min driving.* \+ (\d+) min stopped$",
                       text, re.M)
    for h, m, dh, dm, stopped in found:
        want = (now + offset_s) / 60 + int(dh) * 60 + int(dm) + int(stopped)
        off = (int(h) * 60 + int(m) - want) % 1440
        if min(off, 1440 - off) > 2:
            problems.append(f"{h}:{m} is not {dh} h {dm} + {stopped} min from now")
    if not found:
        problems.append("no arrival shown")
    return re.sub(r"Arrive (tomorrow )?at \d\d:\d\d", "Arrive ARRIVAL", text), problems


def plan_scenarios(ffi, charge, real, constants, mock):
    """What DiagnosticModel.plan() does, with the charge the run gave."""
    offset_s = 3600
    # A whole minute, 12 min after the car reported its charge: a difference
    # between two arrivals then never depends on the second of the test.
    now = (charge.read_at_s + 12 * 60 + 59) // 60 * 60

    def compared(planner, routes, want):
        start = time.perf_counter()
        report = planner.compare(routes, charge, now * 1000, offset_s)
        took = f"{(time.perf_counter() - start) * 1000:.0f} ms (not optimized)"
        text, problems = clock(report.text, now, offset_s)
        if want is not None and text != want:
            problems.append(f"text:\n{text}")
        return report, problems, took

    def google(key):
        query = ffi.GoogleQuery(_from=TRIP[0], to=TRIP[1], key=key, bundle_id=BUNDLE_ID,
                                language="fr", region="FR")
        return ffi.Routes.from_google(ffi.RunInput.RECEIVED(
            Shell(ffi).perform(ffi.google_request(constants, query))))

    def refused(make):
        try:
            make()
        except ffi.BridgeError.Invalid as e:
            return e.code
        return "accepted"

    planner = ffi.Planner(charger_file(CHARGERS))
    built_in = ffi.Routes.built_in()
    report, problems, took = compared(planner, built_in, PLAN)
    stops = report.choices[0].plan.stops if report.choices[0].plan else []
    if [(s.name, s.lat, s.lon) for s in stops] != [
        ("Aire de La Forêt", 47.10525, 4.71413), ("Aire du Bornaron", 45.15471, 4.88751)]:
        problems.append(f"stops {stops}")
    if "OpenStreetMap" not in built_in.provider():
        problems.append("the route has no credit")
    results = [verdict("plan", problems, took)]

    mock_call(mock, "/__reset", "POST")
    routes = google(GOOGLE_KEY)
    report, problems, took = compared(planner, routes, GOOGLE)
    checks = mock_call(mock, "/__checks")
    problems += checks["failures"]
    if checks["calls"] != ["POST /directions/v2:computeRoutes"]:
        problems.append(f"calls {checks['calls']}")
    for c in report.choices:
        ends = [(round(p.lat, 2), round(p.lon, 2)) for p in (c.line[0], c.line[-1])]
        if ends != [(48.86, 2.35), (43.3, 5.37)]:
            problems.append(f"the line of {c.name} goes {ends}")
    if "app" not in ffi.google_advice("keyapp"):
        problems.append("no advice on a refused key")
    if routes.provider() != "Google Maps":
        problems.append(f"credit {routes.provider()!r}")
    results.append(verdict("google", problems, took))

    code = refused(lambda: google("another key"))
    line = ffi.empty_report()
    line.route = ffi.CheckState.KO(code)
    shown = ffi.diagnostic_line(line)
    results.append(verdict("google-key", [] if "· route ko:keyapp ·" in shown else [code], shown))

    planner = ffi.Planner(real)
    report, problems, took = compared(planner, routes, None)
    if not re.fullmatch(r"\d{4}-\d\d-\d\d", planner.chargers_built()):
        problems.append(f"built {planner.chargers_built()!r}")
    if "© OpenStreetMap contributors" not in planner.chargers_credit():
        problems.append(f"credit {planner.chargers_credit()!r}")
    # The chargers change every week; 80 % and 775 km take one stop at least.
    if len(report.choices) != 2 or not all(c.plan and c.plan.stops for c in report.choices):
        problems.append(f"text {report.text!r}")
    results.append(verdict("google-real", problems, f"{planner.chargers_built()}, {took}"))
    print("\n".join("    " + line for line in report.text.split("\n")))

    codes = [refused(lambda: ffi.Planner(f)) for f in (b"", real[:len(real) // 2])]
    problems = [] if codes == ["chargers-format", "chargers-damaged"] else [f"codes {codes}"]
    results.append(verdict("no-chargers", problems, " · ".join(codes)))
    return results


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--bindings", required=True, type=Path)
    ap.add_argument("--constants", required=True, type=Path)
    ap.add_argument("--mock", default="http://127.0.0.1:8765")
    ap.add_argument("--chargers", required=True, type=Path)
    args = ap.parse_args()

    sys.path.insert(0, str(args.bindings))
    import hudnav_ffi as ffi  # noqa: E402

    constants = args.constants.read_text()
    eiffel = [ffi.test_destination()]
    checked, charge = scenario("check", Shell(ffi), constants, args.mock, [],
                               "auth ok · veh ok · soc 80 (12 min) · send -", CHAIN)
    runs = [
        scenario("send", Shell(ffi), constants, args.mock, eiffel,
                 "auth ok · veh ok · soc 80 (12 min) · send ok", CHAIN + SEND),
        scenario("follow-all", Shell(ffi, follow_all=True), constants, args.mock, eiffel,
                 "auth ko:http200", None, "the 302 was followed"),
        scenario("no-cookies", Shell(ffi, cookies=False), constants, args.mock, eiffel,
                 "send ok", None, "IDP cookie missing"),
    ]
    results = [checked, *(ok for ok, _ in runs)]
    if charge is None:
        print("e2e plan        FAILED  no charge to plan from")
        sys.exit(1)
    results += plan_scenarios(ffi, charge, args.chargers.read_bytes(), constants, args.mock)
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
