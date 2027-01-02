import Foundation

/// The charger file of the app bundle and the core's planner, used off the
/// main thread. All planning is in the Rust core.
enum RoutePlanner {
    struct Outcome {
        /// The plan, or why there is none.
        let text: String
        /// Time the core took, if it planned.
        let ms: UInt32?
    }

    /// `chargers.txt`, written into the bundle by the build scripts. Read once.
    private static let planner: Result<Planner, Error> = Result {
        let file = Bundle.main.url(forResource: "chargers", withExtension: "txt")
        // Empty when missing: the core then reports `chargers-format`.
        return try Planner(chargerFile: file.flatMap { try? Data(contentsOf: $0) } ?? Data())
    }

    /// Where the route and the chargers come from: their licences ask for it.
    static func sources() async -> String {
        let route = "Route without traffic: \(builtInRoute().provider())."
        switch planner {
        case let .success(planner):
            return "\(route) Chargers of \(planner.chargersBuilt()): \(planner.chargersCredit())."
        case let .failure(error):
            return "\(route) \(refusal(error))"
        }
    }

    static func plan(from charge: Charge) async -> Outcome {
        switch planner {
        case let .success(planner):
            let route = builtInRoute()
            let nowMs = UInt64(Date().timeIntervalSince1970 * 1000)
            let start = ContinuousClock.now
            let report = planner.plan(route: route, charge: charge, nowMs: nowMs)
            let took = start.duration(to: .now)
            return Outcome(text: report.text, ms: UInt32((took / .milliseconds(1)).rounded()))
        case let .failure(error):
            return Outcome(text: refusal(error), ms: nil)
        }
    }

    private static func refusal(_ error: Error) -> String {
        if case let .Invalid(code)? = error as? BridgeError { return "Charger file refused (\(code))." }
        return "Charger file refused."
    }
}
