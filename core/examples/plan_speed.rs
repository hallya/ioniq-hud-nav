//! Plans a heavy trip and fails above 50 ms, the exit criterion of step 2.
//! Run in release mode: `cargo run --release --example plan_speed`.

use hudnav_core::bluelink::spa::Charge;
use hudnav_core::car::Car;
use hudnav_core::charger::{Access, Charger};
use hudnav_core::geo::LatLon;
use hudnav_core::plan::{plan, Wishes};
use hudnav_core::route::{Route, Section};
use std::time::Instant;

fn main() {
    // 1,300 km, a point every 100 m, a section every 400 m.
    const POINTS: usize = 13_000;
    let geometry: Vec<LatLon> = (0..=POINTS)
        .map(|i| LatLon::new(40.0 + i as f64 * 100.0 / 111_195.08, 2.0))
        .collect();
    let sections: Vec<Section> = (0..POINTS / 4)
        .map(|i| Section {
            length_m: 400.0,
            duration_s: 400.0 / (25.0 + (i % 11) as f64),
            climb_m: (i % 5) as f64,
            drop_m: ((i + 2) % 5) as f64,
            temp_c: 5.0 + (i % 7) as f64,
            headwind_kmh: 0.0,
        })
        .collect();
    // 40,000 chargers spread over western Europe, 400 of them by the road.
    let chargers: Vec<Charger> = (0..40_000)
        .map(|i| Charger {
            name: String::new(),
            at: if i % 100 == 0 {
                LatLon::new(
                    40.0 + (i / 100) as f64 * 0.029,
                    2.0 + (i % 700) as f64 * 3e-5,
                )
            } else {
                LatLon::new(
                    38.0 + (i * 37 % 16_000) as f64 * 1e-3,
                    -5.0 + (i * 91 % 20_000) as f64 * 1e-3,
                )
            },
            power_kw: [50.0, 150.0, 300.0][i % 3],
            access: Access::Streets,
        })
        .collect();
    let route = Route {
        provider: "speed test".into(),
        geometry,
        sections,
    };
    let charge = Charge {
        soc: 85,
        read_at_s: None,
    };
    let mut times: Vec<f64> = (0..15)
        .map(|_| {
            let start = Instant::now();
            let p = plan(&route, charge, Car::default(), &chargers, Wishes::default());
            let ms = start.elapsed().as_secs_f64() * 1000.0;
            assert!(!p.expect("plan").stops.is_empty());
            ms
        })
        .collect();
    times.sort_by(f64::total_cmp);
    let median = times[times.len() / 2];
    let p = plan(&route, charge, Car::default(), &chargers, Wishes::default()).expect("plan");
    println!(
        "plan: {median:.1} ms (median of 15), {} stops, {:.1} h",
        p.stops.len(),
        p.total_s() / 3600.0
    );
    assert!(median < 50.0, "the plan must take less than 50 ms");
}
