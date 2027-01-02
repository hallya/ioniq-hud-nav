//! What the Diagnostic screen shows: a plan as text, and the one-line status
//! the user copies.
//!
//! Format: `D0.1.0 auth ok · veh ok · soc 78 (12 min) · send ok · route ok · plan 41 ms`.
//! The time in brackets is the age of the charge: Hyundai serves a cached one.
//! A failing check shows its short reason instead of `ok`, e.g. `auth ko:401`.

use crate::bluelink::spa::Charge;
use crate::charger::Charger;
use crate::plan::{Choice, PlanError};
use crate::route::Answer;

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
    /// Routes from Google.
    pub route: Check,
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
            route: Check::Pending,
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
            "D{} auth {} · veh {} · soc {} · send {} · route {} · plan {}",
            crate::VERSION,
            self.auth.render(),
            self.vehicle.render(),
            soc,
            self.send.render(),
            self.route.render(),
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

/// The alternatives, best first, for a charge read from the car. What the car
/// will have left is rounded down, what the driver has to add is rounded up.
/// `utc_offset_s`: of the iPhone's time zone, to show arrivals on its clock.
pub fn comparison_text(
    answer: &Answer,
    choices: &[Choice],
    charge: Charge,
    now_s: u64,
    utc_offset_s: i32,
    chargers: &[Charger],
) -> String {
    let read = match charge.read_at_s {
        Some(at) => format!("read {} ago", age(now_s.saturating_sub(at) / 60)),
        None => "read at an unknown time".into(),
    };
    let mut lines = vec![format!("Leave at {} % ({read})", charge.soc)];
    let first = answer.alternatives.first();
    if let Some(s) = first.and_then(|a| a.route.sections.first()) {
        lines.push(format!("Assumed: {} °C, no wind, no slope", s.temp_c));
    }
    if !answer.live {
        lines.push("No live traffic in these times".into());
    }
    if answer.guessed_place {
        lines.push("An address was only partly understood: check the length".into());
    }

    // On the iPhone's clock, in whole minutes.
    let minute = |after_s: f64| {
        let local_s = now_s as f64 + f64::from(utc_offset_s) + after_s;
        (local_s / 60.0).round() as i64
    };
    let best = choices.first().and_then(|c| c.found.as_ref().ok());
    for (i, choice) in choices.iter().enumerate() {
        let a = &answer.alternatives[choice.alternative];
        let name = if a.name.is_empty() { "Route" } else { &a.name };
        lines.push(format!("\n{}. {name}", i + 1));
        lines.extend(a.warnings.iter().cloned());
        let total_km = (a.route.length_m() / 1000.0).round();
        let plan = match &choice.found {
            Ok(plan) => plan,
            Err(PlanError::OutOfReach { reached_m }) => {
                lines.push(format!(
                    "{total_km} km · out of reach: no charger in time, the car gets to km {}",
                    km(*reached_m)
                ));
                continue;
            }
            Err(PlanError::Route(e)) => {
                lines.push(format!("{total_km} km · refused: {e:?}"));
                continue;
            }
        };
        let arrival = minute(plan.total_s());
        let later = best.map_or(0, |b| arrival - minute(b.total_s()));
        lines.push(format!(
            "Arrive {} with {} %{}",
            clock(arrival, minute(0.0)),
            plan.arrival_soc.floor(),
            match later {
                0 => String::new(),
                minutes => format!(", {} later", duration(minutes as f64 * 60.0)),
            }
        ));
        let traffic = match duration(a.delay_s) {
            none if none == "0 min" => String::new(),
            lost => format!(" ({lost} of traffic)"),
        };
        lines.push(format!(
            "{total_km} km · {} driving{traffic} + {} stopped",
            duration(plan.drive_s),
            duration(plan.stopped_s)
        ));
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
    }
    lines.join("\n")
}

/// A place on the road: the kilometre already driven.
fn km(metres: f64) -> f64 {
    (metres / 1000.0).floor()
}

/// `at 18:42`, and which day unless it is the one of departure. Both in
/// minutes, on the same clock.
fn clock(minute: i64, departure: i64) -> String {
    const DAY: i64 = 24 * 60;
    let time = format!("at {:02}:{:02}", minute % DAY / 60, minute % 60);
    match minute / DAY - departure / DAY {
        0 => time,
        1 => format!("tomorrow {time}"),
        days => format!("in {days} days {time}"),
    }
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
    use crate::plan::{Plan, Stop};
    use crate::route::tests::road;
    use crate::route::{Alternative, RouteError};

    #[test]
    fn pending_line() {
        let line = Report::default().line();
        assert!(line.starts_with("D"));
        assert!(
            line.ends_with("auth - · veh - · soc - · send - · route - · plan -"),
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
            route: Check::Ko("keyapp".into()),
            plan_ms: Some(41),
        };
        // The car's chain is fine even when Google refuses.
        assert!(r.all_ok());
        assert!(r
            .line()
            .ends_with("auth ok · veh ok · soc 78 · send ok · route ko:keyapp · plan 41 ms"));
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

    /// 2026-11-03, 21:34:40 UTC.
    const READ_AT_S: u64 = 1_793_741_680;
    const PARIS_S: i32 = 3600;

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

    fn planned(drive_min: f64, stops: Vec<Stop>) -> Result<Plan, PlanError> {
        Ok(Plan {
            stops,
            arrival_soc: 10.5,
            drive_s: drive_min * 60.0,
            stopped_s: 25.0 * 60.0,
            soc_read_at_s: Some(READ_AT_S),
        })
    }

    fn named(name: &str, delay_s: f64) -> Alternative {
        Alternative {
            name: name.into(),
            warnings: Vec::new(),
            delay_s,
            route: road(&[(774.6, 110.0)]),
        }
    }

    fn answer(alternatives: Vec<Alternative>) -> Answer {
        Answer {
            alternatives,
            live: true,
            guessed_place: false,
        }
    }

    fn text(age_s: Option<u64>, answer: &Answer, found: Vec<Result<Plan, PlanError>>) -> String {
        let chargers = [charger(0.0, 0.0, 50.0), charger(382.0, 0.0, 300.0)];
        let charge = Charge {
            soc: 80,
            read_at_s: age_s.map(|_| READ_AT_S),
        };
        let now_s = READ_AT_S + age_s.unwrap_or(0);
        // The last alternative is the best one here.
        let last = found.len() - 1;
        let choices: Vec<Choice> = found
            .into_iter()
            .enumerate()
            .map(|(i, found)| Choice {
                alternative: last - i,
                found,
            })
            .collect();
        comparison_text(answer, &choices, charge, now_s, PARIS_S, &chargers)
    }

    /// Best first. What the car will have is rounded down, what the driver
    /// must add or wait is rounded up.
    #[test]
    fn a_comparison_reads_from_the_best_to_the_worst() {
        let mut slow = named("A77", 0.0);
        slow.warnings = vec!["Route à péage.".into()];
        let answer = answer(vec![slow, named("A6 and A7", 25.4 * 60.0)]);
        // At 21:47 UTC, or 22:47 in Paris: 30 min of driving, then 92 more.
        let stops = vec![stop(382_400.0, 12.5, 85.5, 19.2 * 60.0)];
        let found = vec![planned(30.0, stops), planned(122.0, Vec::new())];
        assert_eq!(
            text(Some(12 * 60 + 20), &answer, found),
            "Leave at 80 % (read 12 min ago)\n\
             Assumed: 20 °C, no wind, no slope\n\
             \n\
             1. A6 and A7\n\
             Arrive at 23:42 with 10 %\n\
             775 km · 30 min driving (25 min of traffic) + 25 min stopped\n\
             km 382 · km 382\n\
             \u{2003}12 → 86 % in 20 min, 300 kW\n\
             \n\
             2. A77\n\
             Route à péage.\n\
             Arrive tomorrow at 01:14 with 10 %, 1 h 32 min later\n\
             775 km · 2 h 02 min driving + 25 min stopped\n\
             No stop"
        );
    }

    fn one(age_s: Option<u64>, found: Result<Plan, PlanError>) -> String {
        text(age_s, &answer(vec![named("", 0.0)]), vec![found])
    }

    #[test]
    fn a_plan_says_how_old_its_charge_is() {
        let first = |age_s| {
            let text = one(age_s, planned(60.0, Vec::new()));
            text.lines().next().expect("line").to_owned()
        };
        assert_eq!(first(Some(30)), "Leave at 80 % (read 0 min ago)");
        assert_eq!(first(Some(5 * 3600)), "Leave at 80 % (read 5 h ago)");
        assert_eq!(first(Some(3 * 86_400)), "Leave at 80 % (read 3 d ago)");
        assert_eq!(first(None), "Leave at 80 % (read at an unknown time)");
    }

    /// A route may come without a name, and then it has none to show.
    #[test]
    fn a_way_the_car_cannot_drive_says_why() {
        let e = PlanError::OutOfReach {
            reached_m: 312_900.0,
        };
        let text = one(Some(0), Err(e));
        assert!(
            text.ends_with(
                "\n\n1. Route\n775 km · out of reach: no charger in time, the car gets to km 312"
            ),
            "{text}"
        );
        let text = one(Some(0), Err(PlanError::Route(RouteError::BadSection(3))));
        assert!(
            text.ends_with("\n1. Route\n775 km · refused: BadSection(3)"),
            "{text}"
        );
    }

    #[test]
    fn a_comparison_says_what_is_not_sure() {
        let mut unsure = answer(vec![named("A6", 0.0)]);
        let shown = |a: &Answer| text(Some(0), a, vec![planned(60.0, Vec::new())]);
        assert!(!shown(&unsure).contains("traffic"));
        assert!(!shown(&unsure).contains("address"));
        unsure.live = false;
        unsure.guessed_place = true;
        let text = shown(&unsure);
        assert!(
            text.contains("\nNo live traffic in these times\n"),
            "{text}"
        );
        assert!(
            text.contains("\nAn address was only partly understood: check the length\n"),
            "{text}"
        );
    }

    #[test]
    fn an_arrival_days_later_says_so() {
        let text = one(Some(0), planned(50.0 * 60.0, Vec::new()));
        assert!(
            text.contains("\nArrive in 3 days at 01:00 with 10 %\n"),
            "{text}"
        );
    }
}
