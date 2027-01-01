//! The IONIQ 6 Long Range, 77.4 kWh, rear-wheel drive, 18" wheels:
//! energy used on a section, and time spent at a DC charger.
//!
//! Every constant is fitted to published road tests of this version, listed in
//! the tests below, or marked as an assumption. Step 5 of the roadmap corrects
//! them with the user's own trips through [`Car::factor`].

use crate::route::Section;

/// 77.4 kWh nominal; ev-database.org estimates 74 usable.
pub const USABLE_KWH: f64 = 74.0;

/// Unladen EU weight (driver included) plus 100 kg.
const MASS_KG: f64 = 2085.0;
const G: f64 = 9.81;
/// Fitted, not measured: on the road they also carry wind, traffic and wet
/// tarmac, so the drag area is above the wind tunnel's.
const ROLLING: f64 = 0.0060;
const DRAG_AREA_M2: f64 = 0.66;
/// Battery to wheel, and wheel to battery when the car slows itself. Assumed.
const DRIVE_EFFICIENCY: f64 = 0.90;
const REGEN_EFFICIENCY: f64 = 0.80;
/// Electronics, then heating below 15 C (fitted on the -10 C figure) and
/// cooling above 24 C (assumed).
const BASE_KW: f64 = 0.4;
const HEATING_KW_PER_C: f64 = 0.12;
const COOLING_KW_PER_C: f64 = 0.06;

/// Charger power by state of charge on a warm battery: curve published by
/// evkx.net for the all-wheel-drive version, same pack, model years 2023-2025.
const CURVE: [(f64, f64); 17] = [
    (0.0, 60.0),
    (5.0, 91.0),
    (10.0, 117.0),
    (20.0, 195.0),
    (30.0, 228.0),
    (40.0, 232.0),
    (50.0, 235.0),
    (55.0, 170.0),
    (60.0, 178.0),
    (65.0, 164.0),
    (70.0, 152.0),
    (75.0, 155.0),
    (80.0, 118.0),
    (85.0, 76.0),
    (90.0, 48.0),
    (95.0, 31.0),
    (100.0, 5.0),
];
/// Share of the charger's energy that ends up usable. Fitted on the 10 to
/// 80 % times at 350, 150 and 50 kW, which all agree with it.
const CHARGE_EFFICIENCY: f64 = 0.95;
/// Above any point of the curve: no limit.
const NO_LIMIT_KW: f64 = 240.0;
/// What a battery that spent the trip near freezing accepts.
const COLD_LIMIT_KW: f64 = 110.0;
/// Ambient temperature from which the battery needs no help. Assumed.
const WARM_ENOUGH_C: f64 = 20.0;

#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Car {
    /// Measured over modelled consumption: 1.0 until the user's trips say more.
    pub factor: f64,
}

impl Default for Car {
    fn default() -> Self {
        Self { factor: 1.0 }
    }
}

impl Car {
    /// Energy drawn from the battery, in Wh; negative down a long slope.
    pub fn section_wh(&self, s: &Section) -> f64 {
        let speed = s.length_m / s.duration_s;
        let air = (speed + s.headwind_kmh / 3.6).max(0.0);
        let air_density = 353.0 / (s.temp_c + 273.15);
        let force = MASS_KG * G * ROLLING + 0.5 * air_density * DRAG_AREA_M2 * air * air;
        // Work at the wheels in joules, split between the part that goes down
        // and the rest: only what the slope gives beyond rolling and air is
        // recovered, and at a loss.
        let down = s.drop_m / (s.climb_m + s.drop_m).max(1e-9);
        let pull = force * s.length_m * (1.0 - down) + MASS_KG * G * s.climb_m;
        let descent = force * s.length_m * down - MASS_KG * G * s.drop_m;
        let battery = |work: f64| {
            if work > 0.0 {
                work / DRIVE_EFFICIENCY
            } else {
                work * REGEN_EFFICIENCY
            }
        };
        let comfort_kw = BASE_KW
            + HEATING_KW_PER_C * (15.0 - s.temp_c).max(0.0)
            + COOLING_KW_PER_C * (s.temp_c - 24.0).max(0.0);
        let wh = (battery(pull) + battery(descent)) / 3600.0
            + comfort_kw * 1000.0 * s.duration_s / 3600.0;
        // A thirstier car uses more, it does not recover more.
        if wh > 0.0 {
            wh * self.factor
        } else {
            wh / self.factor
        }
    }
}

/// Minutes at a charger. `limit_kw` is the lower of the charger's power and
/// what the battery accepts at its temperature ([`battery_limit_kw`]).
pub fn charge_minutes(from: f64, to: f64, limit_kw: f64) -> f64 {
    const STEP: f64 = 0.25;
    let minutes = |soc: f64, width: f64| {
        let kw = accepted_kw(soc + width / 2.0).min(limit_kw);
        USABLE_KWH * width / 100.0 / (kw * CHARGE_EFFICIENCY) * 60.0
    };
    let whole = ((to - from) / STEP).floor().max(0.0);
    let last = (to - from - whole * STEP).max(0.0);
    (0..whole as usize)
        .map(|i| minutes(from + i as f64 * STEP, STEP))
        .sum::<f64>()
        + minutes(from + whole * STEP, last)
}

/// The curve between its points.
fn accepted_kw(soc: f64) -> f64 {
    let soc = soc.clamp(0.0, 100.0);
    let i = CURVE.iter().position(|p| p.0 >= soc).unwrap_or(1).max(1);
    let ((x0, y0), (x1, y1)) = (CURVE[i - 1], CURVE[i]);
    y0 + (y1 - y0) * (soc - x0) / (x1 - x0)
}

/// Power a battery accepts, whatever its charge. `warm`: preconditioned on the
/// way; otherwise it follows the outside temperature.
pub fn battery_limit_kw(warm: bool, temp_c: f64) -> f64 {
    if warm {
        return NO_LIMIT_KW;
    }
    let share = (temp_c / WARM_ENOUGH_C).clamp(0.0, 1.0);
    COLD_LIMIT_KW + share * (NO_LIMIT_KW - COLD_LIMIT_KW)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn steady(kmh: f64, temp_c: f64) -> Section {
        Section {
            length_m: 100_000.0,
            duration_s: 100.0 / kmh * 3600.0,
            climb_m: 0.0,
            drop_m: 0.0,
            temp_c,
            headwind_kmh: 0.0,
        }
    }

    fn wh_per_km(s: Section) -> f64 {
        Car::default().section_wh(&s) / (s.length_m / 1000.0)
    }

    fn near(got: f64, want: f64, percent: f64) {
        assert!(
            (got / want - 1.0).abs() * 100.0 <= percent,
            "got {got:.1}, want {want} within {percent} %"
        );
    }

    /// Constant speed, flat road, this exact version: fdrive.cz, 13 March
    /// 2023, 9 C; ev-database.org, 110 km/h at 23 C and at -10 C with heating;
    /// largus.fr, 130 km/h at 15 C.
    #[test]
    fn consumption_matches_published_tests() {
        for (kmh, temp_c, want) in [
            (90.0, 9.0, 125.0),
            (110.0, 9.0, 155.5),
            (130.0, 9.0, 208.5),
            (110.0, 23.0, 157.0),
            (110.0, -10.0, 208.0),
            (130.0, 15.0, 216.0),
        ] {
            near(wh_per_km(steady(kmh, temp_c)), want, 8.0);
        }
    }

    #[test]
    fn slope_wind_and_heat_cost_energy() {
        let flat = wh_per_km(steady(110.0, 20.0));
        let with = |change: fn(&mut Section)| {
            let mut s = steady(110.0, 20.0);
            change(&mut s);
            wh_per_km(s)
        };
        assert!(with(|s| s.headwind_kmh = 30.0) > flat * 1.2);
        assert!(with(|s| s.headwind_kmh = -30.0) < flat);
        assert!(with(|s| s.temp_c = -5.0) > flat * 1.1);
        assert!(with(|s| s.temp_c = 35.0) > flat);
        // Potential energy of 1000 m: 2085 kg x 9.81 / 3600 = 5.68 kWh.
        let climb = with(|s| s.climb_m = 1000.0) - flat;
        near(climb * 100.0, 5682.0 / 0.9, 1.0);
    }

    /// Back at the same height, a steep pass costs part of its climb, while
    /// gentle hills cost nothing: the car just rolls.
    #[test]
    fn only_a_steep_pass_loses_energy() {
        let hills = |height_m: f64| {
            let mut s = steady(80.0, 20.0);
            (s.length_m, s.duration_s) = (30_000.0, 1350.0);
            (s.climb_m, s.drop_m) = (height_m, height_m);
            Car::default().section_wh(&s)
        };
        near(hills(100.0), hills(0.0), 0.01);
        let lost = hills(1000.0) - hills(0.0);
        assert!((300.0..3000.0).contains(&lost), "{lost}");
    }

    #[test]
    fn a_steep_descent_gives_energy_back() {
        let mut s = steady(60.0, 20.0);
        s.length_m = 10_000.0;
        s.duration_s = 600.0;
        s.drop_m = 700.0;
        let wh = Car::default().section_wh(&s);
        // Less than the 3.98 kWh of height, as rolling and air take their share.
        assert!((-3200.0..-1000.0).contains(&wh), "{wh}");
    }

    #[test]
    fn the_factor_scales_what_is_used() {
        let s = steady(110.0, 20.0);
        let car = Car { factor: 1.1 };
        near(
            car.section_wh(&s),
            Car::default().section_wh(&s) * 1.1,
            0.01,
        );
    }

    /// 10 to 80 %: 18 min announced by Hyundai on a 350 kW charger, 17 on
    /// ev-database.org, which gives 22 at 150 kW and 65 at 50 kW.
    #[test]
    fn charging_time_matches_published_tests() {
        near(charge_minutes(10.0, 80.0, 350.0), 17.5, 4.0);
        near(charge_minutes(10.0, 80.0, 150.0), 22.0, 4.0);
        near(charge_minutes(10.0, 80.0, 50.0), 65.0, 4.0);
    }

    #[test]
    fn charging_time_adds_up_and_slows_at_the_end() {
        let whole = charge_minutes(5.0, 95.0, 300.0);
        let parts = charge_minutes(5.0, 42.5, 300.0) + charge_minutes(42.5, 95.0, 300.0);
        near(whole, parts, 0.1);
        assert_eq!(charge_minutes(50.0, 50.0, 300.0), 0.0);
        assert!(charge_minutes(80.0, 100.0, 300.0) > charge_minutes(10.0, 80.0, 300.0));
    }

    /// insideevs.com, April 2022: three IONIQ 5 sessions between -5 and 0 C
    /// without preconditioning, 30 min each from 10 to 80 %.
    #[test]
    fn a_cold_battery_charges_slower() {
        let cold = battery_limit_kw(false, -2.0);
        near(charge_minutes(10.0, 80.0, cold), 30.0, 4.0);
        let mild = battery_limit_kw(false, 10.0);
        assert!(mild > cold && mild < battery_limit_kw(false, 25.0));
        assert_eq!(battery_limit_kw(true, -10.0), battery_limit_kw(false, 25.0));
    }
}
