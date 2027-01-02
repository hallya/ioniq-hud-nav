//! What the Diagnostic screen shows: a plan as text, and the one-line status
//! the user copies.
//!
//! Format: `D0.1.0 auth ok · veh ok · soc 78 (12 min) · send ok · plan 41 ms`.
//! The time in brackets is the age of the charge: Hyundai serves a cached one.
//! A failing check shows its short reason instead of `ok`, e.g. `auth ko:401`.

use crate::bluelink::spa::Charge;
use crate::charger::Charger;
use crate::plan::{Plan, PlanError};
use crate::route::Route;

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Check {
    /// Not run yet.
    Pending,
    Ok,
    /// Failed, with a short reason (an HTTP status, an error code).
    Ko(String),
}

impl Check {
    fn render(&self) -> String {
        match self {
            Check::Pending => "-".to_string(),
            Check::Ok => "ok".to_string(),
            Check::Ko(reason) => format!("ko:{}", sanitize(reason)),
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Report {
    pub auth: Check,
    pub vehicle: Check,
    /// State of charge in percent, if read.
    pub soc: Option<u8>,
    /// Minutes since the car reported that charge, if it says so.
    pub soc_age_min: Option<u32>,
    pub send: Check,
    /// Duration of the last plan computation, in milliseconds.
    pub plan_ms: Option<u32>,
}

impl Default for Report {
    fn default() -> Self {
        Self {
            auth: Check::Pending,
            vehicle: Check::Pending,
            soc: None,
            soc_age_min: None,
            send: Check::Pending,
            plan_ms: None,
        }
    }
}

impl Report {
    pub fn line(&self) -> String {
        let age = self
            .soc_age_min
            .map_or(String::new(), |m| format!(" ({})", age(m.into())));
        let soc = self.soc.map_or("-".to_string(), |s| format!("{s}{age}"));
        let plan = self
            .plan_ms
            .map_or("-".to_string(), |ms| format!("{ms} ms"));
        format!(
            "D{} auth {} · veh {} · soc {} · send {} · plan {}",
            crate::VERSION,
            self.auth.render(),
            self.vehicle.render(),
            soc,
            self.send.render(),
            plan
        )
    }

    /// True when every check passed: the exit criterion of step 1.
    pub fn all_ok(&self) -> bool {
        self.auth == Check::Ok
            && self.vehicle == Check::Ok
            && self.send == Check::Ok
            && self.soc.is_some()
    }
}

fn age(minutes: u64) -> String {
    match minutes {
        m if m < 120 => format!("{m} min"),
        m if m < 48 * 60 => format!("{} h", m / 60),
        m => format!("{} d", m / (24 * 60)),
    }
}

/// A plan in driving order, for a charge read from the car. What the car will
/// have left is rounded down, what the driver has to add is rounded up.
pub fn plan_text(
    route: &Route,
    charge: Charge,
    now_s: u64,
    found: &Result<Plan, PlanError>,
    chargers: &[Charger],
) -> String {
    let read = match charge.read_at_s {
        Some(at) => format!("read {} ago", age(now_s.saturating_sub(at) / 60)),
        None => "read at an unknown time".into(),
    };
    let km = |metres: f64| (metres / 1000.0).floor();
    let total_km = (route.length_m() / 1000.0).round();
    let mut lines = vec![format!("Leave at {} % ({read})", charge.soc)];
    match found {
        Ok(plan) => {
            for s in &plan.stops {
                let c = &chargers[s.charger];
                lines.push(format!("km {} · {}", km(s.along_m), c.name));
                lines.push(format!(
                    "\u{2003}{} → {} % in {} min, {} kW",
                    s.arrival_soc.floor(),
                    s.departure_soc.ceil(),
                    (s.charge_s / 60.0).ceil(),
                    c.power_kw
                ));
            }
            if plan.stops.is_empty() {
                lines.push("No stop".into());
            }
            lines.push(format!("Arrive at {} %", plan.arrival_soc.floor()));
            lines.push(format!(
                "{total_km} km · {} driving + {} stopped",
                duration(plan.drive_s),
                duration(plan.stopped_s)
            ));
        }
        Err(PlanError::OutOfReach { reached_m }) => lines.push(format!(
            "Out of reach: no charger in time, the car gets to km {} of {total_km}",
            km(*reached_m)
        )),
        Err(PlanError::Route(e)) => lines.push(format!("Route refused: {e:?}")),
    }
    lines.join("\n")
}

fn duration(seconds: f64) -> String {
    let minutes = (seconds / 60.0).round() as u64;
    match minutes / 60 {
        0 => format!("{minutes} min"),
        hours => format!("{hours} h {:02} min", minutes % 60),
    }
}

/// Keep only the leading code of a reason (e.g. `401`), so no message text,
/// token or address can end up in a line the user pastes into a chat.
fn sanitize(reason: &str) -> String {
    reason
        .trim()
        .chars()
        .take_while(|c| c.is_ascii_alphanumeric() || matches!(c, '-' | '_' | '.'))
        .take(16)
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::charger::tests::charger;
    use crate::plan::Stop;
    use crate::route::tests::road;
    use crate::route::RouteError;

    #[test]
    fn pending_line() {
        let line = Report::default().line();
        assert!(line.starts_with("D"));
        assert!(
            line.ends_with("auth - · veh - · soc - · send - · plan -"),
            "{line}"
        );
    }

    #[test]
    fn all_ok_line() {
        let r = Report {
            auth: Check::Ok,
            vehicle: Check::Ok,
            soc: Some(78),
            soc_age_min: None,
            send: Check::Ok,
            plan_ms: Some(41),
        };
        assert!(r.all_ok());
        assert!(r
            .line()
            .ends_with("auth ok · veh ok · soc 78 · send ok · plan 41 ms"));
    }

    #[test]
    fn the_charge_shows_its_age() {
        let shown = |age| {
            let r = Report {
                soc: Some(78),
                soc_age_min: Some(age),
                ..Report::default()
            };
            r.line()
        };
        assert!(shown(0).contains("· soc 78 (0 min) ·"), "{}", shown(0));
        assert!(shown(119).contains("· soc 78 (119 min) ·"));
        assert!(shown(120).contains("· soc 78 (2 h) ·"));
        assert!(shown(47 * 60 + 59).contains("· soc 78 (47 h) ·"));
        assert!(shown(48 * 60).contains("· soc 78 (2 d) ·"));
    }

    #[test]
    fn reasons_are_short_and_clean() {
        let r = Report {
            auth: Check::Ko("401 Unauthorized: token=abc def ghi jkl".into()),
            ..Report::default()
        };
        assert!(!r.all_ok());
        let line = r.line();
        assert!(line.contains("auth ko:401 · veh"), "{line}");
        assert!(!line.contains("token"), "{line}");
    }

    const READ_AT_S: u64 = 1_793_739_280;

    fn stop(along_m: f64, arrival_soc: f64, departure_soc: f64, charge_s: f64) -> Stop {
        Stop {
            charger: 1,
            along_m,
            arrival_soc,
            departure_soc,
            charge_s,
            warm: true,
        }
    }

    fn shown(age_s: Option<u64>, found: &Result<Plan, PlanError>) -> String {
        let chargers = [charger(0.0, 0.0, 50.0), charger(382.0, 0.0, 300.0)];
        let charge = Charge {
            soc: 80,
            read_at_s: age_s.map(|_| READ_AT_S),
        };
        let now_s = READ_AT_S + age_s.unwrap_or(0);
        plan_text(&road(&[(774.6, 110.0)]), charge, now_s, found, &chargers)
    }

    fn found(stops: Vec<Stop>) -> Result<Plan, PlanError> {
        Ok(Plan {
            stops,
            arrival_soc: 10.5,
            drive_s: 8.0 * 3600.0 + 12.0 * 60.0 + 20.0,
            stopped_s: 25.0 * 60.0,
            soc_read_at_s: Some(READ_AT_S),
        })
    }

    /// In driving order. What the car will have is rounded down, what the
    /// driver must add or wait is rounded up.
    #[test]
    fn a_plan_reads_from_departure_to_arrival() {
        let stops = vec![stop(382_400.0, 12.5, 85.5, 19.2 * 60.0)];
        assert_eq!(
            shown(Some(12 * 60 + 20), &found(stops)),
            "Leave at 80 % (read 12 min ago)\n\
             km 382 · km 382\n\
             \u{2003}12 → 86 % in 20 min, 300 kW\n\
             Arrive at 10 %\n\
             775 km · 8 h 12 min driving + 25 min stopped"
        );
    }

    #[test]
    fn a_plan_says_how_old_its_charge_is() {
        let first = |age_s| {
            let text = shown(age_s, &found(Vec::new()));
            text.lines().next().expect("line").to_owned()
        };
        assert_eq!(first(Some(30)), "Leave at 80 % (read 0 min ago)");
        assert_eq!(first(Some(5 * 3600)), "Leave at 80 % (read 5 h ago)");
        assert_eq!(first(Some(3 * 86_400)), "Leave at 80 % (read 3 d ago)");
        assert_eq!(first(None), "Leave at 80 % (read at an unknown time)");
    }

    #[test]
    fn a_plan_without_a_stop_or_without_a_way_says_so() {
        let text = shown(Some(0), &found(Vec::new()));
        assert!(text.contains("\nNo stop\nArrive at 10 %\n"), "{text}");
        let e = PlanError::OutOfReach {
            reached_m: 312_900.0,
        };
        let text = shown(Some(0), &Err(e));
        assert!(
            text.ends_with("\nOut of reach: no charger in time, the car gets to km 312 of 775"),
            "{text}"
        );
        let text = shown(Some(0), &Err(PlanError::Route(RouteError::BadSection(3))));
        assert!(text.ends_with("\nRoute refused: BadSection(3)"), "{text}");
    }
}
