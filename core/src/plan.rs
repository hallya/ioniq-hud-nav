//! Where to charge, and for how long, to arrive as early as possible.
//!
//! Exact search on a grid of half percents: for every charger along the route
//! and every charge on arrival, the earliest time the car can be there. Each
//! arrival is rounded down, so the plan never counts on charge it may not have.

use crate::bluelink::spa::Charge;
use crate::car::{battery_limit_kw, charge_minutes, Car, USABLE_KWH};
use crate::charger::{along, Charger, Near};
use crate::route::{Alternative, Route, RouteError, Section};

/// What the driver wants to keep.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Wishes {
    /// Lowest charge anywhere before the destination, in percent.
    pub reserve_soc: f64,
    /// Lowest charge at the destination.
    pub arrival_soc: f64,
    /// Chargers weaker than this are ignored.
    pub min_power_kw: f64,
    /// Leaving the road, plugging in, paying, and back: lost at every stop.
    pub stop_overhead_s: f64,
}

impl Default for Wishes {
    fn default() -> Self {
        Self {
            reserve_soc: 10.0,
            arrival_soc: 10.0,
            min_power_kw: 50.0,
            stop_overhead_s: 300.0,
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Stop {
    /// Index in the charger list.
    pub charger: usize,
    pub along_m: f64,
    pub arrival_soc: f64,
    pub departure_soc: f64,
    /// Plugged in, without the overhead.
    pub charge_s: f64,
    /// The car can have warmed its battery on the way.
    pub warm: bool,
}

#[derive(Debug, Clone, PartialEq)]
pub struct Plan {
    pub stops: Vec<Stop>,
    pub arrival_soc: f64,
    /// Detours to the chargers included.
    pub drive_s: f64,
    /// Charging and overheads.
    pub stopped_s: f64,
    /// When the car reported the charge the plan starts from.
    pub soc_read_at_s: Option<u64>,
}

impl Plan {
    pub fn total_s(&self) -> f64 {
        self.drive_s + self.stopped_s
    }
}

#[derive(Debug, Clone, Copy, PartialEq)]
pub enum PlanError {
    Route(RouteError),
    /// No chain of chargers reaches the destination with these wishes; the
    /// car gets this far.
    OutOfReach {
        reached_m: f64,
    },
}

/// One alternative, planned.
#[derive(Debug, Clone, PartialEq)]
pub struct Choice {
    /// Index in the list it came from.
    pub alternative: usize,
    pub found: Result<Plan, PlanError>,
}

/// Plans every alternative: the earliest arrival first, charging included,
/// then those the car cannot drive.
pub fn compare(
    alternatives: &[Alternative],
    charge: Charge,
    car: Car,
    chargers: &[Charger],
    wishes: Wishes,
) -> Vec<Choice> {
    let mut choices: Vec<Choice> = alternatives
        .iter()
        .enumerate()
        .map(|(alternative, a)| Choice {
            alternative,
            found: plan(&a.route, charge, car, chargers, wishes),
        })
        .collect();
    let total_s = |c: &Choice| c.found.as_ref().map_or(f64::INFINITY, Plan::total_s);
    choices.sort_by(|a, b| total_s(a).total_cmp(&total_s(b)));
    choices
}

/// How far from the road a charger may be.
const MAX_OFF_M: f64 = 3000.0;
/// Ramps, roundabouts and lights on the way to a charger. With the lengths of
/// `charger.rs` it gives the 6.4 min measured on average for an exit.
const DETOUR_KMH: f64 = 35.0;
/// The car heats its battery on the way to a fast charger when it leaves with
/// at least this charge (Kia's figure for the same platform), and needs about
/// this long. Hyundai publishes no time; the press reports about 20 min, and a
/// remote start stops after 30. The longer one is kept until the car test.
const WARMING_SOC: f64 = 24.0;
const WARMING_S: f64 = 1800.0;
/// Energy it takes near freezing (assumed); proportionally less up to 20 C,
/// above which Hyundai's bulletin 23-01-017H says the battery is not heated.
const WARMING_WH: f64 = 2500.0;

pub fn plan(
    route: &Route,
    charge: Charge,
    car: Car,
    chargers: &[Charger],
    wishes: Wishes,
) -> Result<Plan, PlanError> {
    route.check().map_err(PlanError::Route)?;
    let road = Road::new(route, car);
    let near: Vec<Near> = along(&route.geometry, route.length_m(), chargers, MAX_OFF_M)
        .into_iter()
        .filter(|n| chargers[n.charger].power_kw >= wishes.min_power_kw)
        .collect();

    // Places in driving order: departure, chargers, destination.
    let mut places = vec![road.place(route, car, 0.0, 0.0)];
    places.extend(
        near.iter()
            .map(|n| road.place(route, car, n.along_m, n.way_m)),
    );
    places.push(road.place(route, car, route.length_m(), 0.0));
    let last = places.len() - 1;
    let reserve = (wishes.reserve_soc * UNITS).ceil() as usize;
    let goal = (wishes.arrival_soc * UNITS).ceil() as usize;

    let mut arrivals = vec![[States::NONE; 2]; places.len()];
    let mut departures = vec![States::NONE; places.len()];
    departures[0].time_s[usize::from(charge.soc.min(100)) * UNITS as usize] = 0.0;
    let mut tables = Tables::default();
    for i in 0..last {
        if i > 0 {
            let power_kw = chargers[near[i - 1].charger].power_kw;
            departures[i] = charged(&arrivals[i], wishes.stop_overhead_s, |warm| {
                tables.seconds(power_kw.min(battery_limit_kw(warm, places[i].temp_c)))
            });
        }
        let leaving = &departures[i];
        if leaving.is_empty() {
            continue;
        }
        road.each_leg(&places, i, |j, leg| {
            let warming = (WARMING_SOC * UNITS) as usize;
            let warms = j < last && leg.time_s >= WARMING_S;
            let split = if warms { warming } else { GRID };
            let worst = (leg.worst_pct * UNITS).ceil().max(0.0) as usize;
            let heating = road.heating_pct(&places[j]);
            for (warm, range, extra_pct) in [(0, 0..split, 0.0), (1, split..GRID, heating)] {
                // Rounding the charge left down is taking a whole number of
                // steps off; it may be negative, down a long slope.
                let net = ((leg.net_pct + extra_pct) * UNITS).ceil() as isize;
                let lowest = (reserve + worst).max((reserve as isize + net).max(0) as usize);
                let arriving = &mut arrivals[j][warm];
                let first = lowest.max(range.start);
                let charges = leaving.time_s.iter().enumerate();
                for (soc, left_at_s) in charges.take(range.end).skip(first) {
                    let left = ((soc as isize - net) as usize).min(GRID - 1);
                    let time_s = left_at_s + leg.time_s;
                    if time_s < arriving.time_s[left] {
                        arriving.time_s[left] = time_s;
                        arriving.from[left] = (i * GRID + soc) as u32;
                    }
                }
            }
        });
    }

    let finish = &arrivals[last][0];
    let end = (goal..GRID)
        .filter(|&soc| finish.time_s[soc].is_finite())
        .min_by(|&a, &b| finish.time_s[a].total_cmp(&finish.time_s[b]));
    let Some(end) = end else {
        return Err(PlanError::OutOfReach {
            reached_m: road.furthest(&places, &departures, reserve),
        });
    };

    // Walk back from the destination.
    let mut stops = Vec::new();
    let total_s = finish.time_s[end];
    let split = |from: u32| (from as usize / GRID, from as usize % GRID);
    let (mut place, mut left) = split(finish.from[end]);
    while place > 0 {
        let (warm, soc) = split(departures[place].from[left]);
        let arrival = &arrivals[place][warm];
        let n = near[place - 1];
        stops.push(Stop {
            charger: n.charger,
            along_m: n.along_m,
            arrival_soc: soc as f64 / UNITS,
            departure_soc: left as f64 / UNITS,
            charge_s: departures[place].time_s[left] - arrival.time_s[soc] - wishes.stop_overhead_s,
            warm: warm == 1,
        });
        (place, left) = split(arrival.from[soc]);
    }
    stops.reverse();
    let stopped_s: f64 = stops
        .iter()
        .map(|s| s.charge_s + wishes.stop_overhead_s)
        .sum();
    Ok(Plan {
        stops,
        arrival_soc: end as f64 / UNITS,
        drive_s: total_s - stopped_s,
        stopped_s,
        soc_read_at_s: charge.read_at_s,
    })
}

/// Steps per percent, and the number of charges from 0 to 100 %.
const UNITS: f64 = 2.0;
const GRID: usize = 201;

/// The earliest time each charge is reached at a place, and where from: for an
/// arrival, `place * GRID + charge` at departure; for a departure,
/// `warm * GRID + charge` on arrival.
#[derive(Clone, Copy)]
struct States {
    time_s: [f64; GRID],
    from: [u32; GRID],
}

impl States {
    const NONE: States = States {
        time_s: [f64::INFINITY; GRID],
        from: [0; GRID],
    };

    fn is_empty(&self) -> bool {
        self.time_s.iter().all(|t| t.is_infinite())
    }
}

/// Earliest departure with each charge: the best arrival below it, plus the
/// time on the curve between the two. One pass is enough, as the time between
/// two charges is a difference of one table.
fn charged(
    arrivals: &[States; 2],
    overhead_s: f64,
    mut table: impl FnMut(bool) -> Vec<f64>,
) -> States {
    let mut out = States::NONE;
    for (warm, arrivals) in arrivals.iter().enumerate() {
        if arrivals.is_empty() {
            continue;
        }
        let seconds = table(warm == 1);
        let (mut best, mut best_soc) = (f64::INFINITY, 0);
        for to in 1..GRID {
            let start = arrivals.time_s[to - 1] - seconds[to - 1];
            if start < best {
                (best, best_soc) = (start, to - 1);
            }
            let time_s = best + seconds[to] + overhead_s;
            if time_s < out.time_s[to] {
                out.time_s[to] = time_s;
                out.from[to] = (warm * GRID + best_soc) as u32;
            }
        }
    }
    out
}

/// Seconds from empty to each charge, by power limit.
#[derive(Default)]
struct Tables(std::collections::HashMap<u64, Vec<f64>>);

impl Tables {
    fn seconds(&mut self, limit_kw: f64) -> Vec<f64> {
        self.0
            .entry(limit_kw.to_bits())
            .or_insert_with(|| {
                let mut sum = 0.0;
                let step = |i: usize| {
                    let to = (i + 1) as f64 / UNITS;
                    sum += charge_minutes(i as f64 / UNITS, to, limit_kw) * 60.0;
                    sum
                };
                std::iter::once(0.0)
                    .chain((0..GRID - 1).map(step))
                    .collect()
            })
            .clone()
    }
}

/// A point of the route where the car may stop, with the way to it.
struct Place {
    along_m: f64,
    section: usize,
    used_pct: f64,
    time_s: f64,
    detour_pct: f64,
    detour_s: f64,
    temp_c: f64,
}

struct Leg {
    net_pct: f64,
    /// Highest need at any point of the leg.
    worst_pct: f64,
    time_s: f64,
}

/// Distance, energy and time since departure, at the end of every section.
struct Road {
    driven_m: Vec<f64>,
    used_pct: Vec<f64>,
    time_s: Vec<f64>,
}

impl Road {
    fn new(route: &Route, car: Car) -> Self {
        let sum = |value: &dyn Fn(&Section) -> f64| {
            let mut total = 0.0;
            route
                .sections
                .iter()
                .map(|s| {
                    total += value(s);
                    total
                })
                .collect::<Vec<f64>>()
        };
        Self {
            driven_m: sum(&|s| s.length_m),
            used_pct: sum(&|s| percent(car.section_wh(s))),
            time_s: sum(&|s| s.duration_s),
        }
    }

    /// Value of a cumulated quantity inside a section.
    fn at(&self, values: &[f64], section: usize, along_m: f64) -> f64 {
        let before = |v: &[f64]| section.checked_sub(1).map_or(0.0, |i| v[i]);
        let start = before(&self.driven_m);
        let share = ((along_m - start) / (self.driven_m[section] - start)).clamp(0.0, 1.0);
        before(values) + share * (values[section] - before(values))
    }

    fn place(&self, route: &Route, car: Car, along_m: f64, length_m: f64) -> Place {
        let section = self
            .driven_m
            .partition_point(|&d| d < along_m)
            .min(self.driven_m.len() - 1);
        let (mut detour_pct, mut detour_s) = (0.0, 0.0);
        if length_m >= 1.0 {
            detour_s = length_m / (DETOUR_KMH / 3.6);
            detour_pct = percent(car.section_wh(&Section {
                length_m,
                duration_s: detour_s,
                climb_m: 0.0,
                drop_m: 0.0,
                ..route.sections[section]
            }));
        }
        Place {
            along_m,
            section,
            used_pct: self.at(&self.used_pct, section, along_m),
            time_s: self.at(&self.time_s, section, along_m),
            detour_pct,
            detour_s,
            temp_c: route.sections[section].temp_c,
        }
    }

    fn heating_pct(&self, to: &Place) -> f64 {
        percent(WARMING_WH * ((20.0 - to.temp_c) / 20.0).clamp(0.0, 1.0))
    }

    /// Every leg leaving `places[i]` that a full battery can drive, nearest
    /// first.
    fn each_leg(&self, places: &[Place], i: usize, mut visit: impl FnMut(usize, Leg)) {
        let from = &places[i];
        let (mut section, mut highest) = (from.section, from.used_pct);
        for (j, to) in places.iter().enumerate().skip(i + 1) {
            while section < to.section {
                highest = highest.max(self.used_pct[section]);
                section += 1;
            }
            if highest - from.used_pct + from.detour_pct > 100.0 {
                return;
            }
            let net_pct = to.used_pct - from.used_pct + from.detour_pct + to.detour_pct;
            let leg = Leg {
                net_pct,
                worst_pct: net_pct.max(highest - from.used_pct + from.detour_pct),
                time_s: to.time_s - from.time_s + from.detour_s + to.detour_s,
            };
            visit(j, leg);
        }
    }

    /// Furthest point of the route any reached state can drive to.
    fn furthest(&self, places: &[Place], departures: &[States], reserve: usize) -> f64 {
        let reach = |(p, d): (&Place, &States)| {
            let soc = d.time_s.iter().rposition(|t| t.is_finite())?;
            let spare = (soc as f64 - reserve as f64) / UNITS - p.detour_pct;
            if spare <= 0.0 {
                return Some(p.along_m);
            }
            let limit = p.used_pct + spare;
            let (mut at_m, mut used) = (p.along_m, p.used_pct);
            for s in p.section..self.driven_m.len() {
                let (end_m, end) = (self.driven_m[s], self.used_pct[s]);
                if end > limit {
                    return Some(at_m + (end_m - at_m) * (limit - used) / (end - used));
                }
                (at_m, used) = (end_m, end);
            }
            Some(at_m)
        };
        places
            .iter()
            .zip(departures)
            .filter_map(reach)
            .fold(0.0, f64::max)
    }
}

fn percent(wh: f64) -> f64 {
    wh / (USABLE_KWH * 10.0)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::charger::{tests::charger, Access};
    use crate::route::tests::road;

    fn soc(soc: u8) -> Charge {
        Charge {
            soc,
            read_at_s: Some(1_793_739_280),
        }
    }

    fn go(r: &Route, from: u8, list: &[Charger]) -> Result<Plan, PlanError> {
        plan(r, soc(from), Car::default(), list, Wishes::default())
    }

    fn every(km: usize, to: usize, kw: f64) -> Vec<Charger> {
        (km..to)
            .step_by(km)
            .map(|k| charger(k as f64, 100.0, kw))
            .collect()
    }

    #[test]
    fn a_short_trip_needs_no_stop() {
        let p = go(&road(&[(150.0, 110.0)]), 80, &every(20, 150, 300.0)).expect("plan");
        assert!(p.stops.is_empty());
        // About 155 Wh/km: 31 % of 74 kWh.
        assert!((45.0..52.0).contains(&p.arrival_soc), "{}", p.arrival_soc);
        assert!((p.total_s() - 150.0 / 110.0 * 3600.0).abs() < 1.0);
        assert_eq!(p.soc_read_at_s, Some(1_793_739_280));
    }

    /// Paris to Lyon at motorway pace, leaving with 90 %: the whole trip takes
    /// about 112 % of the battery (178 Wh/km at 20 C), so one stop adds some
    /// 32 %, or 24 kWh, in the fast part of the curve: 7 min near 215 kW.
    #[test]
    fn a_long_trip_takes_one_short_stop() {
        let p = go(&road(&[(465.0, 120.0)]), 90, &every(25, 465, 300.0)).expect("plan");
        assert_eq!(p.stops.len(), 1, "{p:?}");
        let s = p.stops[0];
        assert!((10.0..20.0).contains(&s.arrival_soc), "{s:?}");
        assert!((45.0..70.0).contains(&s.departure_soc), "{s:?}");
        assert!((6.0..9.0).contains(&(s.charge_s / 60.0)), "{s:?}");
        assert!((10.0..11.0).contains(&p.arrival_soc), "{p:?}");
        assert!(s.warm);
    }

    #[test]
    fn a_motorway_area_beats_the_same_charger_behind_an_exit() {
        let r = road(&[(450.0, 120.0)]);
        let exit = Charger {
            access: Access::Streets,
            ..charger(250.0, 200.0, 300.0)
        };
        let p = go(&r, 90, &[exit.clone(), charger(247.0, 200.0, 300.0)]).expect("plan");
        assert_eq!(p.stops.len(), 1);
        assert_eq!(p.stops[0].charger, 1);
        let only_exit = go(&r, 90, &[exit]).expect("plan");
        let lost = only_exit.total_s() - p.total_s();
        assert!((180.0..420.0).contains(&lost), "{lost}");
    }

    #[test]
    fn a_strong_charger_beats_a_weak_one() {
        let r = road(&[(450.0, 120.0)]);
        let mut list = every(50, 450, 50.0);
        let strong = list.len();
        list.push(charger(310.0, 1500.0, 300.0));
        let p = go(&r, 90, &list).expect("plan");
        assert_eq!(p.stops.len(), 1);
        assert_eq!(p.stops[0].charger, strong, "{p:?}");
    }

    #[test]
    fn weak_chargers_below_the_limit_are_not_used() {
        let r = road(&[(450.0, 120.0)]);
        let e = go(&r, 90, &every(50, 450, 22.0)).expect_err("no fast charger");
        let PlanError::OutOfReach { reached_m } = e else {
            panic!("{e:?}")
        };
        // 80 % of 74 kWh at about 185 Wh/km.
        assert!((290e3..350e3).contains(&reached_m), "{reached_m}");
    }

    /// The valley behind the pass gives the energy back, too late for a car
    /// that stops before the top.
    #[test]
    fn the_top_of_a_pass_must_be_reached_too() {
        let mut r = road(&[(40.0, 70.0), (40.0, 70.0)]);
        r.sections[0].climb_m = 2000.0;
        r.sections[1].drop_m = 2000.0;
        assert!(go(&r, 50, &[]).is_ok());
        let e = go(&r, 25, &[]).expect_err("stops before the top");
        let PlanError::OutOfReach { reached_m } = e else {
            panic!("{e:?}")
        };
        assert!(reached_m < 40e3, "{reached_m}");
        // At the same charge, without the pass, it gets there.
        assert!(go(&road(&[(80.0, 70.0)]), 30, &[]).is_ok());
    }

    /// In the cold, a charger reached too early finds a cold battery.
    #[test]
    fn a_cold_first_leg_counts_a_slow_charge() {
        let mut r = road(&[(20.0, 80.0), (250.0, 120.0)]);
        r.sections.iter_mut().for_each(|s| s.temp_c = 0.0);
        let near = [charger(19.0, 0.0, 300.0)];
        let p = go(&r, 30, &near).expect("plan");
        assert!(!p.stops[0].warm);
        r.sections.iter_mut().for_each(|s| s.temp_c = 22.0);
        let mild = go(&r, 30, &near).expect("plan");
        assert!(p.stops[0].charge_s > mild.stops[0].charge_s * 1.3);
    }

    #[test]
    fn a_bad_route_is_refused() {
        let mut r = road(&[(10.0, 100.0)]);
        r.sections[0].duration_s = -1.0;
        assert_eq!(
            go(&r, 80, &[]),
            Err(PlanError::Route(RouteError::BadSection(0)))
        );
    }

    fn alternative(route: Route) -> Alternative {
        Alternative {
            name: String::new(),
            warnings: Vec::new(),
            delay_s: 0.0,
            route,
        }
    }

    /// The fastest road loses when it costs a longer charge; a road out of
    /// reach comes last, whatever its time.
    #[test]
    fn alternatives_are_ranked_by_arrival_charging_included() {
        let fast = road(&[(440.0, 130.0)]);
        let calm = road(&[(400.0, 115.0)]);
        // Same place, faster still, but through a pass no charge can climb.
        let mut steep = road(&[(300.0, 130.0)]);
        steep.sections[0].climb_m = 15_000.0;
        assert!(fast.duration_s() < calm.duration_s());
        let list = [steep, fast, calm].map(alternative);
        let chargers = [charger(150.0, 100.0, 50.0), charger(200.0, 100.0, 50.0)];
        let wishes = Wishes::default();
        let got = compare(&list, soc(90), Car::default(), &chargers, wishes);
        let order: Vec<usize> = got.iter().map(|c| c.alternative).collect();
        assert_eq!(order, [2, 1, 0], "{got:?}");
        assert!(matches!(got[2].found, Err(PlanError::OutOfReach { .. })));
        for c in &got {
            let alone = go(&list[c.alternative].route, 90, &chargers);
            assert_eq!(c.found, alone);
        }
        assert!(compare(&[], soc(90), Car::default(), &chargers, wishes).is_empty());
    }

    // ---- Independent check: a plain simulation and an exhaustive search.

    /// Energy in percent, highest need on the way, and seconds between two
    /// points, by driving 100 m at a time.
    fn drive(r: &Route, from_m: f64, to_m: f64) -> (f64, f64, f64) {
        let (mut used, mut worst, mut time, mut start) = (0.0_f64, 0.0_f64, 0.0, 0.0);
        for s in &r.sections {
            let (a, b) = (from_m.max(start), to_m.min(start + s.length_m));
            start += s.length_m;
            if b <= a {
                continue;
            }
            let steps = ((b - a) / 100.0).ceil();
            for _ in 0..steps as usize {
                let share = (b - a) / steps / s.length_m;
                used += Car::default().section_wh(s) * share / (USABLE_KWH * 10.0);
                time += s.duration_s * share;
                worst = worst.max(used);
            }
        }
        (used, worst, time)
    }

    fn detour(r: &Route, n: &Near) -> (f64, f64) {
        let length_m = n.way_m;
        if length_m < 1.0 {
            return (0.0, 0.0);
        }
        let s = Section {
            length_m,
            duration_s: length_m / (35.0 / 3.6),
            climb_m: 0.0,
            drop_m: 0.0,
            ..r.sections[0]
        };
        (
            Car::default().section_wh(&s) / (USABLE_KWH * 10.0),
            s.duration_s,
        )
    }

    /// Percent needed (net, and at worst), seconds, and whether the battery
    /// is warm on arrival, from stop `a` to stop `b`.
    fn leg(r: &Route, a: Option<&Near>, b: Option<&Near>, soc: f64) -> (f64, f64, f64, bool) {
        let from = a.map_or((0.0, (0.0, 0.0)), |n| (n.along_m, detour(r, n)));
        let to = b.map_or((r.length_m(), (0.0, 0.0)), |n| (n.along_m, detour(r, n)));
        let (used, worst, time) = drive(r, from.0, to.0);
        let time = time + from.1 .1 + to.1 .1;
        let temp_c = r.sections[0].temp_c; // the same everywhere in these tests
        let warm = b.is_some() && time >= 1800.0 && soc >= 24.0;
        let heating = if warm {
            2500.0 * ((20.0 - temp_c) / 20.0).clamp(0.0, 1.0) / (USABLE_KWH * 10.0)
        } else {
            0.0
        };
        let net = used + from.1 .0 + to.1 .0 + heating;
        (net, net.max(worst + from.1 .0), time, warm)
    }

    /// Earliest arrival over every subset of chargers and every departure
    /// charge in steps of 5 %.
    fn exhaustive(r: &Route, near: &[Near], list: &[Charger], from: f64) -> Option<f64> {
        fn rec(
            r: &Route,
            near: &[Near],
            list: &[Charger],
            at: Option<usize>,
            soc: f64,
            time: f64,
            best: &mut Option<f64>,
        ) {
            let here = at.map(|i| &near[i]);
            let (net, worst, t, _) = leg(r, here, None, soc);
            if soc - worst >= 10.0 && ((soc - net) * 2.0).floor() / 2.0 >= 10.0 {
                let total = time + t;
                *best = Some(best.map_or(total, |b: f64| b.min(total)));
            }
            for j in at.map_or(0, |i| i + 1)..near.len() {
                let (net, worst, t, warm) = leg(r, here, Some(&near[j]), soc);
                let arrival = (((soc - net) * 2.0).floor() / 2.0).min(100.0);
                if soc - worst < 10.0 || arrival < 10.0 {
                    continue;
                }
                let limit = list[near[j].charger]
                    .power_kw
                    .min(battery_limit_kw(warm, r.sections[0].temp_c));
                for to in (1..=20).map(|k| k as f64 * 5.0).filter(|to| *to > arrival) {
                    let charging = charge_minutes(arrival, to, limit) * 60.0 + 300.0;
                    rec(r, near, list, Some(j), to, time + t + charging, best);
                }
            }
        }
        let mut best = None;
        rec(r, near, list, None, from, 0.0, &mut best);
        best
    }

    #[test]
    fn never_worse_than_an_exhaustive_search_and_true_to_its_word() {
        let mut seed = 2027_u64;
        let mut random = move || {
            seed = seed.wrapping_mul(6_364_136_223_846_793_005).wrapping_add(1);
            (seed >> 33) as f64 / (1_u64 << 31) as f64
        };
        let (mut solved, mut impossible, mut with_stops) = (0, 0, 0);
        for case in 0..120 {
            let parts: Vec<(f64, f64)> = (0..5)
                .map(|_| (20.0 + random() * 90.0, 60.0 + random() * 70.0))
                .collect();
            let mut r = road(&parts);
            let temp_c = -10.0 + random() * 35.0;
            for s in &mut r.sections {
                s.temp_c = temp_c;
                s.climb_m = random() * 0.015 * s.length_m;
                s.drop_m = random() * 0.015 * s.length_m;
            }
            let total = r.length_m() / 1000.0;
            let list: Vec<Charger> = (0..3)
                .map(|_| charger(random() * total, random() * 2000.0, 50.0 + random() * 300.0))
                .collect();
            let near = along(&r.geometry, r.length_m(), &list, MAX_OFF_M);
            let from = (30.0 + random() * 65.0).floor();
            let want = exhaustive(&r, &near, &list, from);
            let got = go(&r, from as u8, &list);
            let Ok(p) = got else {
                assert!(want.is_none(), "case {case}: {got:?}, possible in {want:?}");
                impossible += 1;
                continue;
            };
            if let Some(want) = want {
                assert!(
                    p.total_s() <= want + 1.0,
                    "case {case}: {} s, {want} possible",
                    p.total_s()
                );
            }
            // Drive the plan: same times, and never below the reserve.
            let (mut at, mut soc, mut time) = (None, from, 0.0);
            for s in &p.stops {
                let here = near.iter().find(|n| n.charger == s.charger).expect("near");
                let (net, worst, t, warm) = leg(&r, at, Some(here), soc);
                assert!(soc - worst >= 9.99, "case {case}: below the reserve");
                assert!((0.0..=0.51).contains(&((soc - net).min(100.0) - s.arrival_soc)));
                assert_eq!(warm, s.warm, "case {case}");
                let limit = list[s.charger].power_kw.min(battery_limit_kw(warm, temp_c));
                let charging = charge_minutes(s.arrival_soc, s.departure_soc, limit) * 60.0;
                assert!((charging - s.charge_s).abs() < 1.0, "case {case}");
                time += t + charging + 300.0;
                (at, soc) = (Some(here), s.departure_soc);
            }
            let (net, worst, t, _) = leg(&r, at, None, soc);
            assert!(soc - worst >= 9.99, "case {case}");
            assert!((0.0..=0.51).contains(&((soc - net).min(100.0) - p.arrival_soc)));
            assert!((time + t - p.total_s()).abs() < 2.0, "case {case}");
            solved += 1;
            with_stops += usize::from(!p.stops.is_empty());
        }
        assert!(
            solved > 40 && impossible > 5 && with_stops > 20,
            "{solved} {impossible} {with_stops}"
        );
    }
}
