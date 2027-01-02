//! Google Routes: alternatives with live traffic, as a neutral [`Answer`].
//!
//! Its results are used and shown, never stored (Google's terms), so the
//! fixtures of this module are synthetic.

use crate::geo::LatLon;
use crate::http::{network_code, Method, Request, Response};
use crate::route::{Alternative, Answer, Route, Section};
use serde::Deserialize;
use serde_json::{json, Value};

const HOST: &str = "https://routes.googleapis.com";
/// Google's own wording for its credit; not to be translated.
const PROVIDER: &str = "Google Maps";
/// Only what is read below: Google asks for it, and bills by the fields.
/// Traffic along the road makes it an "Enterprise" request, 1,000 a month free.
const FIELDS: &str = "routes.description,routes.warnings,routes.distanceMeters,\
    routes.duration,routes.staticDuration,routes.polyline.encodedPolyline,\
    routes.legs.steps.distanceMeters,routes.legs.steps.staticDuration,\
    routes.travelAdvisory.speedReadingIntervals,fallbackInfo,geocodingResults";

/// Shorter steps are joined: Google gives whole seconds, so 60 m may come
/// with 1 s.
const SHORTEST_M: f64 = 500.0;
/// Google says where the road is slow or jammed, not how much. Assumed: a jam
/// costs three times what slow traffic does, per second of free road.
const SLOW: f64 = 1.0;
const JAM: f64 = 3.0;
/// Most time lost per second of free road and per unit above, so a jam moves
/// at a tenth of the usual speed at worst; what is left is lost everywhere.
const MOST_LOST: f64 = 3.0;

#[derive(Debug, Clone, PartialEq)]
pub enum Place {
    /// As typed; Google finds it.
    Address(String),
    At(LatLon),
}

/// What Google asks of a key restricted to one iPhone app.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Key {
    pub key: String,
    pub bundle_id: String,
}

/// Why there is no route. [`Error::code`] fits the Diagnostic line.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Error {
    /// The request could not be sent or answered: the shell's error code.
    Network(i32),
    Http(u16),
    /// Google does not know the key.
    Key,
    /// The key is restricted to another app.
    KeyApp,
    /// Routes API is not turned on for the project, or not allowed for the key.
    Service,
    /// The project has no billing account.
    Billing,
    Quota,
    NoRoute,
    Format,
}

impl Error {
    pub fn code(&self) -> String {
        match self {
            Error::Network(code) => network_code(*code),
            Error::Http(status) => format!("http{status}"),
            Error::Key => "key".into(),
            Error::KeyApp => "keyapp".into(),
            Error::Service => "service".into(),
            Error::Billing => "billing".into(),
            Error::Quota => "quota".into(),
            Error::NoRoute => "noroute".into(),
            Error::Format => "format".into(),
        }
    }
}

/// What to do about a refusal, from its [`Error::code`].
pub fn advice(code: &str) -> &'static str {
    match code {
        "key" => "Google does not know this key: copy it again.",
        "keyapp" => "The key's restriction does not allow this app: add com.hallya.ioniqhudnav.",
        "service" => "Turn on Routes API in the Google project, and allow it for the key.",
        "billing" => "The Google project has no billing account.",
        "quota" => "The Google quota is used up for now.",
        "noroute" => "Google found no road between these places.",
        code if code.starts_with("net") => "Google could not be reached.",
        _ => "Unexpected answer from Google.",
    }
}

/// Google's address, unless the constants bundled for a test name a server.
pub fn host(constants_json: &str) -> String {
    serde_json::from_str::<Value>(constants_json)
        .ok()
        .and_then(|v| Some(v.get("google_host")?.as_str()?.to_owned()))
        .unwrap_or_else(|| HOST.into())
}

/// Leaving now. `language` as in `fr`, `region` as in `FR`, empty if unknown:
/// the country where an address is looked for first.
pub fn request(
    host: &str,
    key: &Key,
    from: &Place,
    to: &Place,
    language: &str,
    region: &str,
) -> Request {
    let waypoint = |place: &Place| match place {
        Place::Address(text) => json!({ "address": text }),
        Place::At(p) => json!({
            "location": { "latLng": { "latitude": p.lat, "longitude": p.lon } }
        }),
    };
    let mut body = json!({
        "origin": waypoint(from),
        "destination": waypoint(to),
        "travelMode": "DRIVE",
        "routingPreference": "TRAFFIC_AWARE_OPTIMAL",
        "computeAlternativeRoutes": true,
        "extraComputations": ["TRAFFIC_ON_POLYLINE"],
        "polylineQuality": "HIGH_QUALITY",
        "languageCode": language,
    });
    if !region.is_empty() {
        body["regionCode"] = region.to_ascii_lowercase().into();
    }
    Request::new(Method::Post, format!("{host}/directions/v2:computeRoutes"))
        .header("Content-Type", "application/json")
        .header("X-Goog-Api-Key", key.key.trim())
        .header("X-Ios-Bundle-Identifier", &key.bundle_id)
        .header("X-Goog-FieldMask", FIELDS)
        .body(body.to_string())
}

// Google leaves out whatever is zero, empty or false.

#[derive(Deserialize, Default)]
#[serde(rename_all = "camelCase", default)]
struct Reply {
    routes: Vec<GoogleRoute>,
    fallback_info: Fallback,
    geocoding_results: Geocoding,
}

#[derive(Deserialize, Default)]
#[serde(rename_all = "camelCase", default)]
struct Fallback {
    routing_mode: String,
}

#[derive(Deserialize, Default)]
#[serde(rename_all = "camelCase", default)]
struct Geocoding {
    origin: Geocoded,
    destination: Geocoded,
}

#[derive(Deserialize, Default)]
#[serde(rename_all = "camelCase", default)]
struct Geocoded {
    partial_match: bool,
}

#[derive(Deserialize, Default)]
#[serde(rename_all = "camelCase", default)]
struct GoogleRoute {
    description: String,
    warnings: Vec<String>,
    distance_meters: f64,
    duration: String,
    static_duration: String,
    polyline: Polyline,
    legs: Vec<Leg>,
    travel_advisory: Advisory,
}

#[derive(Deserialize, Default)]
#[serde(rename_all = "camelCase", default)]
struct Polyline {
    encoded_polyline: String,
}

#[derive(Deserialize, Default)]
#[serde(default)]
struct Leg {
    steps: Vec<Step>,
}

#[derive(Deserialize, Default)]
#[serde(rename_all = "camelCase", default)]
struct Step {
    distance_meters: f64,
    static_duration: String,
}

#[derive(Deserialize, Default)]
#[serde(rename_all = "camelCase", default)]
struct Advisory {
    speed_reading_intervals: Vec<Interval>,
}

#[derive(Deserialize, Default)]
#[serde(rename_all = "camelCase", default)]
struct Interval {
    start_polyline_point_index: usize,
    end_polyline_point_index: usize,
    speed: String,
}

/// `temp_c`: outside temperature, the same all along until a weather source
/// gives better. Slopes are not known either.
pub fn read(r: &Response, temp_c: f64) -> Result<Answer, Error> {
    if !r.is_success() {
        return Err(refusal(r));
    }
    let reply: Reply = serde_json::from_str(&r.body).map_err(|_| Error::Format)?;
    if reply.routes.is_empty() {
        return Err(Error::NoRoute);
    }
    let alternatives: Vec<Alternative> = reply
        .routes
        .into_iter()
        .filter_map(|r| alternative(r, temp_c))
        .collect();
    if alternatives.is_empty() {
        return Err(Error::Format);
    }
    let places = &reply.geocoding_results;
    Ok(Answer {
        alternatives,
        live: reply.fallback_info.routing_mode != "FALLBACK_TRAFFIC_UNAWARE",
        guessed_place: places.origin.partial_match || places.destination.partial_match,
    })
}

fn refusal(r: &Response) -> Error {
    let body: Value = serde_json::from_str(&r.body).unwrap_or_default();
    let details = body["error"]["details"].as_array();
    let reason = details
        .into_iter()
        .flatten()
        .find_map(|d| d["reason"].as_str());
    match reason {
        Some("API_KEY_INVALID") => Error::Key,
        Some("API_KEY_IOS_APP_BLOCKED") => Error::KeyApp,
        Some("API_KEY_SERVICE_BLOCKED" | "SERVICE_DISABLED") => Error::Service,
        Some("BILLING_DISABLED") => Error::Billing,
        _ if r.status == 429 => Error::Quota,
        _ => Error::Http(r.status),
    }
}

/// `None` when it does not describe a road.
fn alternative(r: GoogleRoute, temp_c: f64) -> Option<Alternative> {
    let geometry = polyline(&r.polyline.encoded_polyline)?;
    let (duration_s, usual_s) = (seconds(&r.duration)?, seconds(&r.static_duration)?);
    // `sections` divides by these.
    if r.distance_meters <= 0.0 || duration_s <= 0.0 || usual_s <= 0.0 {
        return None;
    }
    let route = Route {
        provider: PROVIDER.into(),
        sections: sections(&r, &geometry, duration_s, usual_s, temp_c),
        geometry,
    };
    route.check().ok()?;
    Some(Alternative {
        name: r.description,
        warnings: r.warnings,
        delay_s: (duration_s - usual_s).max(0.0),
        route,
    })
}

/// A piece of road: metres, seconds when it is free, and those seconds times
/// the weight of the traffic on it.
#[derive(Default, Clone, Copy)]
struct Piece {
    length_m: f64,
    free_s: f64,
    weighted_s: f64,
}

/// Steps say how fast each road is when free, intervals where the traffic is,
/// the route how long it all takes now: the sections add up to that.
fn sections(
    r: &GoogleRoute,
    line: &[LatLon],
    duration_s: f64,
    usual_s: f64,
    temp_c: f64,
) -> Vec<Section> {
    let mut steps: Vec<(f64, f64)> = r
        .legs
        .iter()
        .flat_map(|leg| &leg.steps)
        .map(|s| {
            let free_s = seconds(&s.static_duration).unwrap_or(0.0);
            (s.distance_meters, free_s)
        })
        .collect();
    let sum = |steps: &[(f64, f64)]| {
        let add = |a: (f64, f64), b: &(f64, f64)| (a.0 + b.0, a.1 + b.1);
        steps.iter().fold((0.0, 0.0), add)
    };
    let (mut length_m, mut free_s) = sum(&steps);
    if length_m <= 0.0 || free_s <= 0.0 {
        steps = vec![(r.distance_meters, usual_s)];
        (length_m, free_s) = steps[0];
    }

    // Everything on the length and the usual time of the whole route.
    let (stretch, slowdown) = (r.distance_meters / length_m, usual_s / free_s);
    let marks = traffic(
        &r.travel_advisory.speed_reading_intervals,
        line,
        r.distance_meters,
    );
    let mut marks = marks.into_iter().peekable();
    let mut pieces: Vec<Piece> = Vec::new();
    let mut open = Piece::default();
    let mut at_m = 0.0;
    for (step_m, step_s) in steps {
        let (step_m, step_s) = (step_m * stretch, step_s * slowdown);
        let end_m = at_m + step_m;
        loop {
            while marks.next_if(|m| m.0 <= at_m).is_some() {}
            let (until_m, weight) = match marks.peek() {
                Some(&(mark_m, weight)) => (mark_m.min(end_m), weight),
                None => (end_m, 0.0),
            };
            let share = if step_m > 0.0 {
                (until_m - at_m) / step_m
            } else {
                1.0
            };
            open.length_m += until_m - at_m;
            open.free_s += share * step_s;
            open.weighted_s += share * step_s * weight;
            at_m = until_m;
            if open.length_m >= SHORTEST_M {
                pieces.push(std::mem::take(&mut open));
            }
            if at_m >= end_m {
                break;
            }
        }
    }
    match pieces.last_mut() {
        Some(last) => {
            last.length_m += open.length_m;
            last.free_s += open.free_s;
            last.weighted_s += open.weighted_s;
        }
        None => pieces.push(open),
    }

    let lost_s = duration_s - usual_s;
    let weighted_s: f64 = pieces.iter().map(|p| p.weighted_s).sum();
    let in_traffic = if lost_s > 0.0 && weighted_s > 0.0 {
        (lost_s / weighted_s).min(MOST_LOST)
    } else {
        0.0
    };
    let everywhere = (lost_s - in_traffic * weighted_s) / usual_s;
    pieces
        .iter()
        .map(|p| Section {
            length_m: p.length_m,
            duration_s: p.free_s * (1.0 + everywhere) + p.weighted_s * in_traffic,
            climb_m: 0.0,
            drop_m: 0.0,
            temp_c,
            headwind_kmh: 0.0,
        })
        .collect()
}

/// Where each kind of traffic ends, in metres from departure, and its weight.
fn traffic(intervals: &[Interval], line: &[LatLon], length_m: f64) -> Vec<(f64, f64)> {
    let mut driven = vec![0.0];
    for w in line.windows(2) {
        driven.push(driven[driven.len() - 1] + w[0].distance_m(&w[1]));
    }
    let last = driven.len() - 1;
    let along = |i: usize| driven[i.min(last)] * length_m / driven[last].max(1.0);
    let mut marks = Vec::new();
    for i in intervals {
        let weight = match i.speed.as_str() {
            "SLOW" => SLOW,
            "TRAFFIC_JAM" => JAM,
            _ => 0.0,
        };
        // Nothing is said of a gap: free road.
        marks.push((along(i.start_polyline_point_index), 0.0));
        marks.push((along(i.end_polyline_point_index), weight));
    }
    marks
}

/// `3.5s`, as Google writes a duration.
fn seconds(text: &str) -> Option<f64> {
    let s: f64 = text.strip_suffix('s')?.parse().ok()?;
    s.is_finite().then_some(s)
}

/// Google's encoded polyline; `None` if cut or damaged.
fn polyline(text: &str) -> Option<Vec<LatLon>> {
    let mut bytes = text.bytes();
    let mut difference = move || -> Option<Option<i64>> {
        let (mut value, mut shift) = (0_i64, 0);
        loop {
            let Some(byte) = bytes.next() else {
                // Between two numbers it is the end, inside one a cut.
                return if shift == 0 { Some(None) } else { None };
            };
            let bits = i64::from(byte.checked_sub(63)?);
            if bits > 63 || shift > 30 {
                return None;
            }
            value |= (bits & 0x1F) << shift;
            shift += 5;
            if bits < 0x20 {
                return Some(Some(if value & 1 == 1 {
                    !(value >> 1)
                } else {
                    value >> 1
                }));
            }
        }
    };
    let (mut lat, mut lon) = (0, 0);
    let mut points = Vec::new();
    while let Some(north) = difference()? {
        lat += north;
        lon += difference()??;
        points.push(LatLon::new(lat as f64 / 1e5, lon as f64 / 1e5));
    }
    Some(points)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::http::Method;
    use serde_json::Value;

    const TEMP_C: f64 = 7.0;

    fn fixture() -> Value {
        serde_json::from_str(include_str!("../../fixtures/google_routes/routes.json"))
            .expect("fixture")
    }

    fn reply(name: &str) -> Response {
        let fixture = fixture();
        let cases = fixture["responses"].as_array().expect("responses");
        let case = cases
            .iter()
            .find(|c| c["name"] == name)
            .unwrap_or_else(|| panic!("no case {name}"));
        let status = case["response"]["status"].as_u64().expect("status");
        let body = case["response"]["body"].as_str().expect("body");
        Response::new(status as u16, body)
    }

    fn answer(name: &str) -> Answer {
        read(&reply(name), TEMP_C).unwrap_or_else(|e| panic!("{name}: {e:?}"))
    }

    fn near(got: f64, want: f64, off: f64) {
        assert!((got - want).abs() <= off, "{got}, not {want}");
    }

    #[test]
    fn asks_for_alternatives_with_traffic_along_the_road() {
        let key = Key {
            key: "synthetic-key".into(),
            bundle_id: "com.example.test".into(),
        };
        let eiffel = Place::At(LatLon::new(48.85826, 2.2945));
        let got = request(
            HOST,
            &key,
            &Place::Address("Lyon".into()),
            &eiffel,
            "fr",
            "FR",
        );
        let want = &fixture()["request"];
        assert_eq!(got.method, Method::Post);
        assert_eq!(got.url, want["url"]);
        let headers = serde_json::to_value(&got.headers).expect("headers");
        assert_eq!(headers, want["headers"]);
        let json = |text: &str| serde_json::from_str::<Value>(text).expect("json");
        assert_eq!(
            json(&got.body.expect("body")),
            json(want["body"].as_str().expect("body"))
        );
    }

    /// An address may hold anything a user types.
    #[test]
    fn an_address_is_sent_as_typed() {
        let key = Key {
            key: "k".into(),
            bundle_id: "b".into(),
        };
        let typed = Place::Address("12 \"bis\" rue d'Été\n".into());
        let got = request(HOST, &key, &typed, &typed, "fr", "");
        let body: Value = serde_json::from_str(&got.body.expect("body")).expect("json");
        assert_eq!(body["origin"]["address"], "12 \"bis\" rue d'Été\n");
        // Not known: Google then uses the places themselves.
        assert!(body.get("regionCode").is_none());
    }

    #[test]
    fn every_alternative_becomes_a_sound_route() {
        let a = answer("two alternatives");
        assert!(a.live && !a.guessed_place);
        assert_eq!(a.alternatives.len(), 2);
        for (alt, (name, km, s, delay_s)) in a.alternatives.iter().zip([
            ("A1", 100.0, 4260.0, 900.0),
            ("D2 et D3", 110.0, 3840.0, 0.0),
        ]) {
            assert_eq!(alt.name, name);
            assert_eq!(alt.route.check(), Ok(()));
            assert_eq!(alt.route.provider, "Google Maps");
            near(alt.route.length_m(), km * 1000.0, 1e-6);
            // To the second what Google announces, traffic included.
            near(alt.route.duration_s(), s, 1e-6);
            near(alt.delay_s, delay_s, 1e-9);
            assert!(alt.route.sections.iter().all(|s| s.temp_c == TEMP_C));
        }
        assert_eq!(a.alternatives[1].warnings, ["Route à péage."]);
        let line = &a.alternatives[0].route.geometry;
        assert_eq!(line.len(), 101);
        assert_eq!(line[0], LatLon::new(46.0, 2.0));
        near(line[100].lat, 46.0 + 100_000.0 / 111_195.08, 1e-5);
    }

    /// 900 s of traffic on 10 slow km (301.7 s when empty) and 5 jammed km
    /// (150.8 s), where a jam costs three times more: 360 s and 540 s.
    #[test]
    fn the_time_lost_goes_where_the_traffic_is() {
        let a = answer("two alternatives");
        let sections = &a.alternatives[0].route.sections;
        let shown: Vec<(f64, f64)> = sections
            .iter()
            .map(|s| (s.length_m.round(), s.duration_s.round()))
            .collect();
        assert_eq!(
            shown,
            [
                (500.0, 60.0),
                (59_500.0, 1795.0),
                (10_000.0, 662.0),
                (5_000.0, 691.0),
                (15_000.0, 453.0),
                (10_000.0, 600.0),
            ]
        );
    }

    /// Two slow kilometres cannot hold half an hour: the rest is everywhere.
    #[test]
    fn a_jam_stays_possible() {
        let body = reply("two alternatives")
            .body
            .replace("\"4260s\"", "\"12000s\"");
        let a = read(&Response::new(200, body), TEMP_C).expect("answer");
        let route = &a.alternatives[0].route;
        assert_eq!(route.check(), Ok(()));
        near(route.duration_s(), 12_000.0, 1e-6);
        let kmh = |i: usize| {
            let s = route.sections[i];
            s.length_m / s.duration_s * 3.6
        };
        // Slowest to fastest: jam, slow, free road.
        assert!(kmh(3) > 5.0 && kmh(3) < kmh(2) && kmh(2) < kmh(1));
        // 2,263 s in the traffic, 6,377 s over the 3,360 s of the whole road.
        near(
            kmh(1),
            59.5 / 1795.0 * 3600.0 / (1.0 + 6377.0 / 3360.0),
            0.1,
        );
    }

    /// Google rounds to the second: 60 m in 1 s is 216 km/h.
    #[test]
    fn short_steps_are_joined() {
        let a = answer("short steps");
        let route = &a.alternatives[0].route;
        assert_eq!(route.check(), Ok(()));
        near(route.length_m(), 20_000.0, 1e-6);
        near(route.duration_s(), 663.0, 1e-6);
        assert!(route.sections.iter().all(|s| s.length_m >= 500.0));
    }

    #[test]
    fn says_when_the_traffic_or_a_place_is_not_sure() {
        let a = answer("no live traffic");
        assert!(!a.live);
        assert!(answer("faster live traffic").live);
        let a = answer("guessed place");
        assert!(a.live && a.guessed_place);
    }

    #[test]
    fn a_broken_alternative_does_not_hide_the_other() {
        let a = answer("one broken route");
        assert_eq!(a.alternatives.len(), 1);
        assert_eq!(a.alternatives[0].name, "D2 et D3");
    }

    /// Google leaves a zero out, so any figure may be missing.
    #[test]
    fn a_route_without_its_length_or_time_is_broken() {
        let whole = reply("faster live traffic").body;
        for (from, to) in [
            ("\"distanceMeters\":110000", "\"distanceMeters\":0"),
            ("\"staticDuration\":\"3900s\"", "\"staticDuration\":\"0s\""),
            ("\"duration\":\"3840s\"", "\"duration\":\"0s\""),
            ("\"duration\":\"3840s\"", "\"duration\":\"-3840s\""),
            ("\"duration\":\"3840s\"", "\"unknown\":\"3840s\""),
        ] {
            let body = whole.replace(from, to);
            assert_ne!(body, whole);
            assert_eq!(read(&Response::new(200, body), TEMP_C), Err(Error::Format));
        }
        // Steps are a detail: without them the speed is the same all along.
        let body = whole.replace(
            "[{\"distanceMeters\":110000,\"staticDuration\":\"3900s\"}]",
            "[]",
        );
        assert_ne!(body, whole);
        let a = read(&Response::new(200, body), TEMP_C).expect("answer");
        assert_eq!(a.alternatives[0].route.sections.len(), 1);
        near(a.alternatives[0].route.duration_s(), 3840.0, 1e-6);
    }

    /// Pasted, a key often brings a space or a new line.
    #[test]
    fn a_pasted_key_is_trimmed() {
        let key = Key {
            key: " k1\n".into(),
            bundle_id: "b".into(),
        };
        let place = Place::Address("Lyon".into());
        let got = request(HOST, &key, &place, &place, "fr", "FR");
        assert_eq!(got.header_value("X-Goog-Api-Key"), Some("k1"));
    }

    #[test]
    fn refusals_have_their_own_code() {
        for (name, code) in [
            ("no route", "noroute"),
            ("only a broken route", "format"),
            ("wrong key", "key"),
            ("another app's key", "keyapp"),
            ("key for another service", "service"),
            ("service off", "service"),
            ("no billing", "billing"),
            ("quota used up", "quota"),
            ("unknown refusal", "http403"),
            ("not json", "http503"),
        ] {
            let e = read(&reply(name), TEMP_C).expect_err(name);
            assert_eq!(e.code(), code, "{name}");
        }
        let html = Response::new(200, "<html>a hotel's sign-in page</html>");
        assert_eq!(read(&html, TEMP_C), Err(Error::Format));
        assert_eq!(Error::Network(-1009).code(), "net1009");
    }

    #[test]
    fn every_refusal_the_user_can_fix_says_how() {
        use Error::*;
        let fixable = [
            Key,
            KeyApp,
            Service,
            Billing,
            Quota,
            NoRoute,
            Network(-1009),
        ];
        let other = advice(&Http(500).code());
        for e in fixable {
            assert_ne!(advice(&e.code()), other, "{e:?}");
        }
        assert_eq!(advice(&Format.code()), other);
    }

    /// The example of Google's documentation of the algorithm.
    #[test]
    fn reads_a_polyline() {
        assert_eq!(
            polyline("_p~iF~ps|U_ulLnnqC_mqNvxq`@"),
            Some(vec![
                LatLon::new(38.5, -120.2),
                LatLon::new(40.7, -120.95),
                LatLon::new(43.252, -126.453),
            ])
        );
        assert_eq!(polyline(""), Some(vec![]));
        // Cut in a number, cut between the two, not the alphabet, endless.
        for bad in ["_p~iF~ps|U_ulL", "_p~", "_p~iF é", &"~".repeat(40)] {
            assert_eq!(polyline(bad), None, "{bad}");
        }
    }

    #[test]
    fn the_host_changes_only_for_the_test_server() {
        assert_eq!(host("{\"idp_host\":\"x\"}"), HOST);
        assert_eq!(host(""), HOST);
        assert_eq!(
            host("{\"google_host\":\"http://127.0.0.1:8765\"}"),
            "http://127.0.0.1:8765"
        );
    }
}
