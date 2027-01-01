//! Timestamps of the vehicle status (upstream `parse_datetime`): either
//! `Tue, 24 Jun 2025 16:18:10 GMT`, or compact digits whose zone depends on the
//! field. Europe/Berlin follows the EU rule, so no time zone database is needed.

use serde_json::Value;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Zone {
    Utc,
    /// CET, and CEST from the last Sunday of March to the last of October.
    CentralEurope,
}

/// Unix seconds, or `None` when the text is not a date.
pub fn parse(value: &Value, zone: Zone) -> Option<u64> {
    let text = value.as_str()?.trim();
    let (local, zone) = match text.strip_suffix(" GMT") {
        Some(spelled) => (from_words(spelled)?, Zone::Utc),
        None => (from_digits(text)?, zone),
    };
    let offset = match zone {
        Zone::Utc => 0,
        Zone::CentralEurope => 3600 + 3600 * i64::from(is_summer(local - 7200)),
    };
    u64::try_from(local - offset).ok()
}

/// `20250624161810`, `2025-06-24T16:18:10Z`; what follows the seconds is ignored.
fn from_digits(text: &str) -> Option<i64> {
    let digits: String = text
        .chars()
        .filter(|c| !matches!(c, '-' | 'T' | ':' | 'Z' | ' '))
        .take(14)
        .collect();
    if digits.len() != 14 || !digits.bytes().all(|b| b.is_ascii_digit()) {
        return None;
    }
    let n = |from: usize, to: usize| digits[from..to].parse::<i64>().ok();
    seconds(
        [n(0, 4)?, n(4, 6)?, n(6, 8)?],
        [n(8, 10)?, n(10, 12)?, n(12, 14)?],
    )
}

/// `Tue, 24 Jun 2025 16:18:10`.
fn from_words(text: &str) -> Option<i64> {
    const MONTHS: [&str; 12] = [
        "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
    ];
    let mut words = text.split_once(", ")?.1.split(' ');
    let day = words.next()?.parse().ok()?;
    let name = words.next()?;
    let month = MONTHS.iter().position(|m| *m == name)? as i64 + 1;
    let year = words.next()?.parse().ok()?;
    let mut clock = words.next()?.split(':').map(|n| n.parse::<i64>().ok());
    let time = [clock.next()??, clock.next()??, clock.next()??];
    seconds([year, month, day], time)
}

fn seconds([y, m, d]: [i64; 3], [h, min, s]: [i64; 3]) -> Option<i64> {
    let valid = (1970..=9999).contains(&y)
        && (1..=12).contains(&m)
        && (1..=31).contains(&d)
        && (0..24).contains(&h)
        && (0..60).contains(&min)
        && (0..=60).contains(&s);
    valid.then(|| days(y, m, d) * 86_400 + h * 3600 + min * 60 + s)
}

/// Days since 1970-01-01 (Howard Hinnant's `days_from_civil`).
fn days(y: i64, m: i64, d: i64) -> i64 {
    let y = if m <= 2 { y - 1 } else { y };
    let era = y.div_euclid(400);
    let yoe = y - era * 400;
    let doy = (153 * ((m + 9) % 12) + 2) / 5 + d - 1;
    era * 146_097 + yoe * 365 + yoe / 4 - yoe / 100 + doy - 719_468
}

/// Whether a local time falls in CEST, given the UTC time it would then be.
/// Both changes happen at 01:00 UTC. The hour repeated in October is read as
/// its first pass, in summer time.
fn is_summer(utc: i64) -> bool {
    let year = 1970 + utc.div_euclid(31_556_952);
    let change = |month| {
        let last = days(year, month, 31);
        // 1970-01-01 was a Thursday, so this removes the days since Sunday.
        (last - (last + 4).rem_euclid(7)) * 86_400 + 3600
    };
    (change(3)..change(10)).contains(&utc)
}
