//! A route as the planner sees it, whoever computed it. Provider formats stop
//! at the module that parses them.

use crate::geo::LatLon;

/// A stretch of road driven at one average speed.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Section {
    pub length_m: f64,
    /// Traffic included.
    pub duration_s: f64,
    /// Metres climbed and metres descended, both positive; 0 when unknown.
    pub climb_m: f64,
    pub drop_m: f64,
    /// Outside temperature.
    pub temp_c: f64,
    /// Wind against the car; negative when it pushes.
    pub headwind_kmh: f64,
}

#[derive(Debug, Clone, PartialEq)]
pub struct Route {
    /// Shown next to the route, as providers require.
    pub provider: String,
    pub geometry: Vec<LatLon>,
    /// In driving order, covering the whole geometry.
    pub sections: Vec<Section>,
}

/// One way to go, among those a provider proposes.
#[derive(Debug, Clone, PartialEq)]
pub struct Alternative {
    /// The main roads, e.g. `A6 and A7`; may be empty.
    pub name: String,
    /// To show with the route, as providers require.
    pub warnings: Vec<String>,
    /// Time lost to traffic now, 0 when it runs better than usual.
    pub delay_s: f64,
    pub route: Route,
}

/// What a provider answers.
#[derive(Debug, Clone, PartialEq)]
pub struct Answer {
    /// At least one.
    pub alternatives: Vec<Alternative>,
    /// False without live traffic.
    pub live: bool,
    /// Only a part of an address was understood.
    pub guessed_place: bool,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum RouteError {
    Empty,
    /// A length, time, slope or temperature that no road has.
    BadSection(usize),
    BadPoint(usize),
    /// Sections and geometry do not describe the same road.
    LengthMismatch,
}

impl Route {
    pub fn length_m(&self) -> f64 {
        self.sections.iter().map(|s| s.length_m).sum()
    }

    pub fn duration_s(&self) -> f64 {
        self.sections.iter().map(|s| s.duration_s).sum()
    }

    /// Refuses what a parser may let through, so the planner can trust it.
    pub fn check(&self) -> Result<(), RouteError> {
        if self.sections.is_empty() || self.geometry.len() < 2 {
            return Err(RouteError::Empty);
        }
        if let Some(i) = self.geometry.iter().position(|p| !p.is_valid()) {
            return Err(RouteError::BadPoint(i));
        }
        let sane = |s: &Section| {
            let speed_kmh = s.length_m / s.duration_s * 3.6;
            s.length_m > 0.0
                && s.duration_s > 0.0
                && speed_kmh <= 200.0
                && (0.0..=s.length_m).contains(&s.climb_m)
                && (0.0..=s.length_m).contains(&s.drop_m)
                && (-50.0..=60.0).contains(&s.temp_c)
                && (-200.0..=200.0).contains(&s.headwind_kmh)
        };
        if let Some(i) = self.sections.iter().position(|s| !sane(s)) {
            return Err(RouteError::BadSection(i));
        }
        let drawn: f64 = self
            .geometry
            .windows(2)
            .map(|w| w[0].distance_m(&w[1]))
            .sum();
        // Providers simplify their geometry, so it may be a little short.
        if (drawn - self.length_m()).abs() > 200.0 + 0.05 * self.length_m() {
            return Err(RouteError::LengthMismatch);
        }
        Ok(())
    }
}

#[cfg(test)]
pub mod tests {
    use super::*;

    /// A flat road going north from 46 N, 2 E, one section per `(km, km/h)`.
    pub fn road(parts: &[(f64, f64)]) -> Route {
        let sections: Vec<Section> = parts
            .iter()
            .map(|&(km, kmh)| Section {
                length_m: km * 1000.0,
                duration_s: km / kmh * 3600.0,
                climb_m: 0.0,
                drop_m: 0.0,
                temp_c: 20.0,
                headwind_kmh: 0.0,
            })
            .collect();
        let total: f64 = parts.iter().map(|p| p.0).sum();
        let steps = (total / 2.0).ceil() as usize;
        Route {
            provider: "test".into(),
            geometry: (0..=steps)
                .map(|i| at_km(total * i as f64 / steps as f64))
                .collect(),
            sections,
        }
    }

    /// The point of [`road`] at a distance from its start.
    pub fn at_km(km: f64) -> LatLon {
        LatLon::new(46.0 + km * 1000.0 / 111_195.08, 2.0)
    }

    #[test]
    fn totals_and_a_sane_route() {
        let r = road(&[(100.0, 100.0), (60.0, 120.0)]);
        assert_eq!(r.check(), Ok(()));
        assert!((r.length_m() - 160_000.0).abs() < 1e-6);
        assert!((r.duration_s() - 5400.0).abs() < 1e-6);
    }

    #[test]
    fn nonsense_is_refused() {
        let good = road(&[(10.0, 100.0), (10.0, 100.0)]);
        let with = |change: fn(&mut Route)| {
            let mut r = good.clone();
            change(&mut r);
            r.check()
        };
        assert_eq!(with(|r| r.sections.clear()), Err(RouteError::Empty));
        assert_eq!(with(|r| r.geometry.truncate(1)), Err(RouteError::Empty));
        let bad = Err(RouteError::BadSection(1));
        assert_eq!(with(|r| r.sections[1].duration_s = 0.0), bad);
        assert_eq!(with(|r| r.sections[1].duration_s = 1.0), bad);
        assert_eq!(with(|r| r.sections[1].length_m = f64::NAN), bad);
        assert_eq!(with(|r| r.sections[1].climb_m = -5.0), bad);
        assert_eq!(with(|r| r.sections[1].temp_c = 300.0), bad);
        assert_eq!(
            with(|r| r.geometry[3].lat = f64::NAN),
            Err(RouteError::BadPoint(3))
        );
        assert_eq!(
            with(|r| r.sections.truncate(1)),
            Err(RouteError::LengthMismatch)
        );
    }
}
