//! Plans the reference trips on a charger file, and fails if one is impossible,
//! slow to plan or stops somewhere odd.
//!
//!     cargo run --release --example reference_trips -- CHARGERS.txt fixtures/trips

use hudnav_core::bluelink::spa::Charge;
use hudnav_core::car::Car;
use hudnav_core::charger::{load, Access};
use hudnav_core::geo::LatLon;
use hudnav_core::plan::{plan, Wishes};
use hudnav_core::route::{Route, Section};
use serde::Deserialize;
use std::time::Instant;

/// A real road between two city centres, without traffic.
#[derive(Deserialize)]
struct Trip {
    provider: String,
    /// Latitude and longitude in 1/100,000 of a degree.
    points: Vec<(i32, i32)>,
    /// Metres and seconds.
    sections: Vec<(f64, f64)>,
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let [chargers, trips] = args.as_slice() else {
        panic!("usage: reference_trips CHARGERS.txt TRIPS_FOLDER");
    };
    let start = Instant::now();
    let db = load(&std::fs::read(chargers).expect("charger file")).expect("sound charger file");
    println!(
        "{} chargers of {}, loaded in {:.0} ms",
        db.chargers.len(),
        db.built,
        start.elapsed().as_secs_f64() * 1000.0
    );
    let mut files: Vec<_> = std::fs::read_dir(trips)
        .expect("trips folder")
        .map(|f| f.expect("trip").path())
        .filter(|p| p.extension().is_some_and(|e| e == "json"))
        .collect();
    files.sort();
    assert!(!files.is_empty(), "no trip in {trips}");
    for file in files {
        let text = std::fs::read_to_string(&file).expect("trip");
        let trip: Trip = serde_json::from_str(&text).expect("trip format");
        let route = Route {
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
                    temp_c: 10.0,
                    headwind_kmh: 0.0,
                })
                .collect(),
        };
        let charge = Charge {
            soc: 90,
            read_at_s: None,
        };
        let run = || {
            plan(
                &route,
                charge,
                Car::default(),
                &db.chargers,
                Wishes::default(),
            )
        };
        let mut times: Vec<f64> = (0..9)
            .map(|_| {
                let start = Instant::now();
                let _ = run();
                start.elapsed().as_secs_f64() * 1000.0
            })
            .collect();
        times.sort_by(f64::total_cmp);
        let name = file.file_stem().unwrap_or_default().to_string_lossy();
        let p = run().unwrap_or_else(|e| panic!("{name}: {e:?}"));
        println!(
            "\n{name}: {:.0} km, {:.1} h driving, {:.0} min stopped, arrival {:.0} %, planned in {:.1} ms",
            route.length_m() / 1000.0,
            p.drive_s / 3600.0,
            p.stopped_s / 60.0,
            p.arrival_soc,
            times[4]
        );
        for s in &p.stops {
            let c = &db.chargers[s.charger];
            let access = match c.access {
                Access::Streets => "exit",
                Access::Area { one_way: true, .. } => "area, this side",
                Access::Area { one_way: false, .. } => "area",
            };
            println!(
                "  km {:>4.0}  {:>2.0} -> {:>2.0} % in {:>2.0} min  {:>3} kW, {access}: {}",
                s.along_m / 1000.0,
                s.arrival_soc,
                s.departure_soc,
                s.charge_s / 60.0,
                c.power_kw,
                c.name
            );
            // With hundreds of strong chargers on these roads, a weak one is a fault.
            assert!(c.power_kw >= 150.0, "{name}: a stop at {} kW", c.power_kw);
            assert!(s.charge_s < 45.0 * 60.0, "{name}: an endless stop");
        }
        assert!(
            times[4] < 50.0,
            "{name}: the plan must take less than 50 ms"
        );
    }
}
