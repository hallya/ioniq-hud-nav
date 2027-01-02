//! Fast chargers, and which of them a route passes by.

use crate::geo::LatLon;
use sha2::{Digest, Sha256};
use std::collections::HashMap;

#[derive(Debug, Clone, PartialEq)]
pub struct Charger {
    pub name: String,
    pub at: LatLon,
    /// Highest DC power this car can get from one plug.
    pub power_kw: f64,
    pub access: Access,
}

/// How a car enters the station.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Access {
    /// From streets, so from a motorway through an exit.
    Streets,
    /// From a motorway area. `side` is the one people drive on there, where the
    /// traffic that enters directly sees the area.
    Area { side: Side, one_way: bool },
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Side {
    Left,
    Right,
}

impl Access {
    pub const fn area(side: Side, one_way: bool) -> Self {
        Self::Area { side, one_way }
    }
}

/// The file `scripts/build-chargers.py` makes.
#[derive(Debug, Clone, PartialEq)]
pub struct Database {
    /// Day it was built, `YYYY-MM-DD`.
    pub built: String,
    /// The sources' licences ask for this to be visible in the app.
    pub credit: String,
    pub chargers: Vec<Charger>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum LoadError {
    /// Another file, or a version this core does not know.
    NotChargers,
    /// Cut or altered on the way.
    Damaged,
    Empty,
    /// Line of the file, from 1.
    BadLine(usize),
}

impl LoadError {
    /// Short code for the Diagnostic screen.
    pub fn code(&self) -> String {
        match self {
            LoadError::NotChargers => "chargers-format".into(),
            LoadError::Damaged => "chargers-damaged".into(),
            LoadError::Empty => "chargers-empty".into(),
            LoadError::BadLine(line) => format!("chargers-line{line}"),
        }
    }
}

const FIRST_LINE: &[u8] = b"hudnav-chargers 1\n";

/// Checks the whole file first: it travels from CI to the phone.
pub fn load(file: &[u8]) -> Result<Database, LoadError> {
    let rest = file
        .strip_prefix(FIRST_LINE)
        .ok_or(LoadError::NotChargers)?;
    let rest = std::str::from_utf8(rest).map_err(|_| LoadError::Damaged)?;
    let (head, sealed) = rest.split_once("\nsha256 ").ok_or(LoadError::Damaged)?;
    let (sum, body) = sealed.split_once('\n').ok_or(LoadError::Damaged)?;
    if sha256_hex(body.as_bytes()) != sum {
        return Err(LoadError::Damaged);
    }
    let field = |key: &str| {
        head.lines()
            .find_map(|l| l.strip_prefix(key)?.strip_prefix(' '))
            .map(str::to_owned)
            .ok_or(LoadError::Damaged)
    };
    let first = 3 + head.lines().count();
    let chargers: Vec<Charger> = body
        .lines()
        .enumerate()
        .map(|(i, line)| read_line(line).ok_or(LoadError::BadLine(first + i)))
        .collect::<Result<_, _>>()?;
    if chargers.is_empty() {
        return Err(LoadError::Empty);
    }
    Ok(Database {
        built: field("built")?,
        credit: field("credit")?,
        chargers,
    })
}

fn read_line(line: &str) -> Option<Charger> {
    let mut fields = line.split('\t');
    let mut degrees = || Some(f64::from(fields.next()?.parse::<i32>().ok()?) / 1e5);
    let at = LatLon::new(degrees()?, degrees()?);
    let power_kw = f64::from(fields.next()?.parse::<u16>().ok()?);
    let access = match fields.next()? {
        "" => Access::Streets,
        "R" => Access::area(Side::Right, true),
        "L" => Access::area(Side::Left, true),
        "r" => Access::area(Side::Right, false),
        "l" => Access::area(Side::Left, false),
        _ => return None,
    };
    let name = fields.next()?.to_owned();
    (at.is_valid() && power_kw > 0.0 && fields.next().is_none()).then_some(Charger {
        name,
        at,
        power_kw,
        access,
    })
}

fn sha256_hex(bytes: &[u8]) -> String {
    Sha256::digest(bytes)
        .iter()
        .map(|b| format!("{b:02x}"))
        .collect()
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
    /// To drive from the route to the charger, and again on the way back.
    pub way_m: f64,
}

const CELL_DEG: f64 = 0.05;
/// A motorway area is not deeper than this; further, the route is on another road.
const AREA_DEPTH_M: f64 = 500.0;
/// Closer than this the route drives through the station, on either side.
const THROUGH_M: f64 = 20.0;
/// Streets are longer than the straight line.
const STREET_FACTOR: f64 = 1.3;
/// Way to the exit and its ramps, on top of the streets; also to cross to an
/// area on the other side. Mean of 861 chargers beside 12 motorway trips, see
/// docs/reference/chargers.md.
const EXIT_M: f64 = 1400.0;
const METRES_PER_DEG: f64 = 111_195.08;

/// Chargers within `max_off_m` of the route that it can enter, in driving order.
/// A road that comes back to the same place counts the charger once, at its
/// closest point.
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
            let (off_m, along_m, left) = cells
                .get(&(cell(c.at.lat), cell(c.at.lon)))?
                .iter()
                .map(|&i| {
                    let (off, share, left) = to_segment(&c.at, &line[i], &line[i + 1]);
                    (off, driven[i] + share * (driven[i + 1] - driven[i]), left)
                })
                .min_by(|a, b| a.0.total_cmp(&b.0))?;
            let (enters, exit) = match c.access {
                Access::Streets => (true, true),
                Access::Area { side, one_way } => {
                    let own = off_m <= THROUGH_M || left == (side == Side::Left);
                    (!one_way || own && off_m <= AREA_DEPTH_M, !own)
                }
            };
            (off_m <= max_off_m && enters).then_some(Near {
                charger,
                along_m: (along_m * scale).min(length_m),
                off_m,
                way_m: off_m * STREET_FACTOR + if exit { EXIT_M } else { 0.0 },
            })
        })
        .collect();
    found.sort_by(|a, b| a.along_m.total_cmp(&b.along_m));
    found
}

fn cell(degrees: f64) -> i32 {
    (degrees / CELL_DEG).floor() as i32
}

/// Distance to a short segment, how far along it the closest point is, and
/// whether `p` is on its left.
fn to_segment(p: &LatLon, a: &LatLon, b: &LatLon) -> (f64, f64, bool) {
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
    let off = (ax + share * dx).hypot(ay + share * dy);
    (off, share, dy * ax > dx * ay)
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
            access: Access::area(Side::Right, false),
        }
    }

    const SAMPLE: &[u8] = include_bytes!("../../fixtures/chargers/chargers.txt");

    /// The sample with its body changed and a matching checksum.
    fn with_body(change: impl Fn(&str) -> String) -> Vec<u8> {
        let text = std::str::from_utf8(SAMPLE).expect("text");
        let (head, rest) = text.split_once("sha256 ").expect("checksum");
        let body = change(rest.split_once('\n').expect("body").1);
        format!("{head}sha256 {}\n{body}", sha256_hex(body.as_bytes())).into_bytes()
    }

    #[test]
    fn loads_what_the_build_script_writes() {
        let db = load(SAMPLE).expect("sample");
        assert_eq!(db.built, "2027-01-02");
        assert!(db.credit.contains("OpenStreetMap contributors"));
        assert_eq!(db.chargers.len(), 25);
        let find = |name: &str| db.chargers.iter().find(|c| c.name == name).expect("name");
        assert_eq!(
            *find("Fastned Aire de Vémars Est"),
            Charger {
                name: "Fastned Aire de Vémars Est".into(),
                at: LatLon::new(49.07175, 2.55298),
                power_kw: 300.0,
                access: Access::area(Side::Right, true),
            }
        );
        assert_eq!(
            find("Applegreen Electric - Warwick South").access,
            Access::area(Side::Left, true)
        );
        assert_eq!(find("IONITY Vrigny").access, Access::Streets);
        assert!(find("edp Charge - ALM-00097/98").at.lon < 0.0);
    }

    #[test]
    fn refuses_a_damaged_or_empty_file() {
        assert_eq!(load(b""), Err(LoadError::NotChargers));
        assert_eq!(load(b"<html>404</html>"), Err(LoadError::NotChargers));
        let next = [b"hudnav-chargers 2", &SAMPLE[17..]].concat();
        assert_eq!(load(&next), Err(LoadError::NotChargers));
        // Cut anywhere, or one byte changed anywhere after the header.
        for end in [30, 200, 400, SAMPLE.len() / 2, SAMPLE.len() - 1] {
            assert_eq!(load(&SAMPLE[..end]), Err(LoadError::Damaged), "{end}");
        }
        let mut altered = SAMPLE.to_vec();
        *altered.last_mut().expect("byte") = b'x';
        assert_eq!(load(&altered), Err(LoadError::Damaged));
        assert_eq!(load(&with_body(|_| String::new())), Err(LoadError::Empty));
    }

    #[test]
    fn refuses_a_line_it_does_not_understand() {
        assert_eq!(load(&with_body(str::to_owned)), load(SAMPLE));
        for bad in [
            "4907175\t255298\t300\tR\n",
            "49.07175\t2.55298\t300\tR\tname\n",
            "9907175\t255298\t300\tR\tname\n",
            "4907175\t255298\t0\tR\tname\n",
            "4907175\t255298\t300\tB\tname\n",
            "4907175\t255298\t300\tR\tname\tmore\n",
        ] {
            let file = with_body(|body| bad.to_owned() + body);
            assert_eq!(load(&file), Err(LoadError::BadLine(7)), "{bad}");
        }
    }

    #[test]
    fn a_refused_file_has_a_short_code() {
        let code = |file: &[u8]| load(file).expect_err("refused").code();
        assert_eq!(code(b""), "chargers-format");
        assert_eq!(code(&SAMPLE[..200]), "chargers-damaged");
        assert_eq!(code(&with_body(|_| String::new())), "chargers-empty");
        assert_eq!(code(&with_body(|b| format!("x\n{b}"))), "chargers-line7");
    }

    #[test]
    fn a_motorway_area_serves_only_its_side() {
        let r = road(&[(100.0, 120.0)]);
        let on = |access, east_m| Charger {
            access,
            ..charger(50.0, east_m, 300.0)
        };
        // The road goes north, so its right is east.
        for (c, near) in [
            (on(Access::area(Side::Right, true), 150.0), true),
            (on(Access::area(Side::Right, true), -150.0), false),
            (on(Access::area(Side::Left, true), -150.0), true),
            (on(Access::area(Side::Left, true), 150.0), false),
            (on(Access::area(Side::Right, false), -150.0), true),
            // The route drives through the station.
            (on(Access::area(Side::Right, true), -10.0), true),
            // Another road, next to the motorway.
            (on(Access::area(Side::Right, true), 900.0), false),
            (on(Access::area(Side::Right, false), 900.0), true),
        ] {
            let got = along(&r.geometry, r.length_m(), std::slice::from_ref(&c), 3000.0);
            assert_eq!(got.len(), usize::from(near), "{c:?}");
        }
        // The other way, the other one.
        let back: Vec<LatLon> = r.geometry.iter().rev().copied().collect();
        let both = [
            on(Access::area(Side::Right, true), 150.0),
            on(Access::area(Side::Right, true), -150.0),
        ];
        let got = along(&back, r.length_m(), &both, 3000.0);
        assert_eq!(got.iter().map(|n| n.charger).collect::<Vec<_>>(), vec![1]);
    }

    /// Measured on real roads: an exit and the way back are 3.6 km on average
    /// for chargers 350 m away, an area next to nothing.
    #[test]
    fn an_exit_is_longer_than_the_straight_line() {
        let r = road(&[(100.0, 120.0)]);
        let way = |access| {
            let c = Charger {
                access,
                ..charger(50.0, 350.0, 300.0)
            };
            along(&r.geometry, r.length_m(), &[c], 3000.0)[0].way_m * 2.0
        };
        assert!((way(Access::Streets) - 3600.0).abs() < 200.0);
        for one_way in [false, true] {
            let way = way(Access::area(Side::Right, one_way));
            assert!((way - 900.0).abs() < 100.0);
        }
        // Open to both directions, but on the other side: a bridge or an exit.
        assert!((way(Access::area(Side::Left, false)) - 3600.0).abs() < 200.0);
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
                access: Access::Streets,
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
