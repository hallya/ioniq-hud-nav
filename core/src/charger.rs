//! Fast chargers, and which of them a route passes by.

use crate::geo::LatLon;
use std::collections::HashMap;

#[derive(Debug, Clone, PartialEq)]
pub struct Charger {
    pub name: String,
    pub at: LatLon,
    /// Highest DC power of one plug.
    pub power_kw: f64,
}

/// A charger next to the route.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Near {
    /// Index in the list it came from.
    pub charger: usize,
    /// Distance driven when the car passes closest to it.
    pub along_m: f64,
    /// Straight distance from the route.
    pub off_m: f64,
}

const CELL_DEG: f64 = 0.05;
const METRES_PER_DEG: f64 = 111_195.08;

/// Chargers within `max_off_m` of the route, in driving order. A road that
/// comes back to the same place counts the charger once, at its closest point.
/// `length_m` is the length the sections give, which geometry only approaches.
pub fn along(line: &[LatLon], length_m: f64, chargers: &[Charger], max_off_m: f64) -> Vec<Near> {
    // Each piece of road is listed in every cell it may serve, so a charger
    // only looks at its own cell.
    let mut cells: HashMap<(i32, i32), Vec<usize>> = HashMap::new();
    let mut driven = vec![0.0];
    for (i, w) in line.windows(2).enumerate() {
        driven.push(driven[i] + w[0].distance_m(&w[1]));
        let margin_lat = max_off_m / METRES_PER_DEG;
        let highest = w[0].lat.abs().max(w[1].lat.abs()).to_radians();
        let margin_lon = margin_lat / highest.cos().max(0.01);
        let (lat, lon) = ([w[0].lat, w[1].lat], [w[0].lon, w[1].lon]);
        for y in cell(lat[0].min(lat[1]) - margin_lat)..=cell(lat[0].max(lat[1]) + margin_lat) {
            for x in cell(lon[0].min(lon[1]) - margin_lon)..=cell(lon[0].max(lon[1]) + margin_lon) {
                cells.entry((y, x)).or_default().push(i);
            }
        }
    }
    let scale = length_m / driven[driven.len() - 1].max(1.0);
    let mut found: Vec<Near> = chargers
        .iter()
        .enumerate()
        .filter_map(|(charger, c)| {
            let (off_m, along_m) = cells
                .get(&(cell(c.at.lat), cell(c.at.lon)))?
                .iter()
                .map(|&i| {
                    let (off, share) = to_segment(&c.at, &line[i], &line[i + 1]);
                    (off, driven[i] + share * (driven[i + 1] - driven[i]))
                })
                .min_by(|a, b| a.0.total_cmp(&b.0))?;
            (off_m <= max_off_m).then_some(Near {
                charger,
                along_m: (along_m * scale).min(length_m),
                off_m,
            })
        })
        .collect();
    found.sort_by(|a, b| a.along_m.total_cmp(&b.along_m));
    found
}

fn cell(degrees: f64) -> i32 {
    (degrees / CELL_DEG).floor() as i32
}

/// Distance to a short segment, and how far along it the closest point is.
fn to_segment(p: &LatLon, a: &LatLon, b: &LatLon) -> (f64, f64) {
    let east = METRES_PER_DEG * p.lat.to_radians().cos();
    let flat = |q: &LatLon| ((q.lon - p.lon) * east, (q.lat - p.lat) * METRES_PER_DEG);
    let ((ax, ay), (bx, by)) = (flat(a), flat(b));
    let (dx, dy) = (bx - ax, by - ay);
    let square = dx * dx + dy * dy;
    let share = if square > 0.0 {
        (-(ax * dx + ay * dy) / square).clamp(0.0, 1.0)
    } else {
        0.0
    };
    ((ax + share * dx).hypot(ay + share * dy), share)
}

#[cfg(test)]
pub mod tests {
    use super::*;
    use crate::route::tests::{at_km, road};

    /// `east_m` metres to the right of the test road.
    pub fn charger(km: f64, east_m: f64, power_kw: f64) -> Charger {
        let mut at = at_km(km);
        at.lon += east_m / (METRES_PER_DEG * at.lat.to_radians().cos());
        Charger {
            name: format!("km {km}"),
            at,
            power_kw,
        }
    }

    #[test]
    fn finds_what_is_near_in_driving_order() {
        let r = road(&[(300.0, 120.0)]);
        let list = [
            charger(250.0, -1500.0, 300.0),
            charger(40.0, 200.0, 150.0),
            charger(120.0, 5000.0, 300.0),
            charger(300.0, 0.0, 300.0),
            charger(-10.0, 0.0, 300.0),
        ];
        let got = along(&r.geometry, r.length_m(), &list, 3000.0);
        assert_eq!(
            got.iter().map(|n| n.charger).collect::<Vec<_>>(),
            vec![1, 0, 3]
        );
        for (n, km, off) in [(got[0], 40.0, 200.0), (got[1], 250.0, 1500.0)] {
            assert!((n.along_m - km * 1000.0).abs() < 200.0, "{n:?}");
            assert!((n.off_m - off).abs() < 10.0, "{n:?}");
        }
    }

    /// The grid is an index, not a filter: it must agree with a plain scan.
    #[test]
    fn the_grid_misses_nothing() {
        let mut seed = 7_u64;
        let mut random = move || {
            seed = seed.wrapping_mul(6_364_136_223_846_793_005).wrapping_add(1);
            (seed >> 33) as f64 / (1_u64 << 31) as f64
        };
        let line: Vec<LatLon> = (0..60)
            .scan(LatLon::new(44.0, 1.0), |p, _| {
                p.lat += (random() - 0.3) * 0.2;
                p.lon += (random() - 0.3) * 0.3;
                Some(*p)
            })
            .collect();
        let list: Vec<Charger> = (0..3000)
            .map(|_| Charger {
                name: String::new(),
                at: LatLon::new(43.5 + random() * 4.0, 0.5 + random() * 5.0),
                power_kw: 300.0,
            })
            .collect();
        let close = |c: &Charger| {
            line.windows(2)
                .flat_map(|w| (0..=400).map(move |i| (w, i as f64 / 400.0)))
                .map(|(w, t)| {
                    LatLon::new(
                        w[0].lat + (w[1].lat - w[0].lat) * t,
                        w[0].lon + (w[1].lon - w[0].lon) * t,
                    )
                    .distance_m(&c.at)
                })
                .fold(f64::MAX, f64::min)
        };
        let got: Vec<usize> = along(&line, 1.0, &list, 3000.0)
            .iter()
            .map(|n| n.charger)
            .collect();
        let mut found = 0;
        for (i, c) in list.iter().enumerate() {
            let d = close(c);
            if (d - 3000.0).abs() > 60.0 {
                assert_eq!(got.contains(&i), d < 3000.0, "{i}: {d}");
                found += usize::from(d < 3000.0);
            }
        }
        assert!(found > 20, "the test must see some chargers, got {found}");
    }

    #[test]
    fn no_road_no_charger() {
        assert!(along(&[], 0.0, &[charger(1.0, 0.0, 50.0)], 3000.0).is_empty());
    }
}
