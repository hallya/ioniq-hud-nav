//! Recorded trips: real roads between two city centres, without traffic, in the
//! format of `fixtures/trips/`. One is built in, until a provider gives routes.

use crate::geo::LatLon;
use crate::route::{Alternative, Answer, Route, Section};
use serde::Deserialize;

/// A mild winter day: neither recorded here nor known for a route of Google's,
/// until a weather source is chosen.
pub const TEMP_C: f64 = 10.0;

#[derive(Deserialize)]
struct Trip {
    provider: String,
    /// Latitude and longitude in 1/100,000 of a degree.
    points: Vec<(i32, i32)>,
    /// Metres and seconds.
    sections: Vec<(f64, f64)>,
}

/// The route of a trip file, flat and without wind; `None` for another file.
pub fn parse(text: &str) -> Option<Route> {
    let trip: Trip = serde_json::from_str(text).ok()?;
    Some(Route {
        provider: trip.provider,
        geometry: trip
            .points
            .iter()
            .map(|p| LatLon::new(f64::from(p.0) / 1e5, f64::from(p.1) / 1e5))
            .collect(),
        sections: trip
            .sections
            .iter()
            .map(|&(length_m, duration_s)| Section {
                length_m,
                duration_s,
                climb_m: 0.0,
                drop_m: 0.0,
                temp_c: TEMP_C,
                headwind_kmh: 0.0,
            })
            .collect(),
    })
}

/// Paris to Marseille, to plan something before the user has a Google key.
pub fn built_in() -> Answer {
    let route = parse(include_str!("../../fixtures/trips/paris-marseille.json"))
        .expect("checked by a test of this module");
    Answer {
        alternatives: vec![Alternative {
            name: "Paris to Marseille".into(),
            warnings: Vec::new(),
            delay_s: 0.0,
            route,
        }],
        live: false,
        guessed_place: false,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_built_in_trip_is_a_sound_route() {
        let answer = built_in();
        assert!(!answer.live);
        let r = &answer.alternatives[0].route;
        assert_eq!(r.check(), Ok(()));
        assert!((r.length_m() - 775e3).abs() < 2e3, "{}", r.length_m());
        assert!((r.duration_s() / 3600.0 - 8.2).abs() < 0.2);
        // Paris, then Marseille.
        let (from, to) = (r.geometry[0], r.geometry[r.geometry.len() - 1]);
        assert!(from.distance_m(&LatLon::new(48.857, 2.352)) < 2e3);
        assert!(to.distance_m(&LatLon::new(43.296, 5.370)) < 2e3);
        // Its licence asks for it.
        assert!(r.provider.contains("OpenStreetMap contributors"));
    }

    #[test]
    fn another_file_is_refused() {
        assert_eq!(parse(""), None);
        assert_eq!(parse("{\"provider\":\"x\",\"points\":[]}"), None);
    }
}
