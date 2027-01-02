import CoreLocation
import Foundation

/// Routes from Google, or the built-in one without a key, compared by the
/// core on the charger file of the app bundle, off the main thread.
enum RoutePlanner {
    struct Stop: Identifiable {
        let id: Int
        let name: String
        let at: CLLocationCoordinate2D
    }

    /// One way to go; 0 is the best.
    struct Way: Identifiable {
        let id: Int
        let line: [CLLocationCoordinate2D]
        let stops: [Stop]
    }

    struct Outcome {
        /// The comparison, or why there is none.
        let text: String
        var ways: [Way] = []
        /// Shown next to the routes, as their provider requires.
        var credit: String?
        /// For the status line.
        var route: CheckState = .pending
        /// Time the core took, if it planned.
        var ms: UInt32?
    }

    /// `chargers.txt`, written into the bundle by the build scripts. Read once.
    private static let planner: Result<Planner, Error> = Result {
        let file = Bundle.main.url(forResource: "chargers", withExtension: "txt")
        // Empty when missing: the core then reports `chargers-format`.
        return try Planner(chargerFile: file.flatMap { try? Data(contentsOf: $0) } ?? Data())
    }

    /// Where the chargers come from: their licences ask for it.
    static func sources() async -> String {
        switch planner {
        case let .success(planner):
            return "Chargers of \(planner.chargersBuilt()): \(planner.chargersCredit())."
        case let .failure(error):
            return "Charger file refused (\(code(error)))."
        }
    }

    /// `googleKey` missing: the built-in route, whatever the addresses.
    static func compare(from: String, to: String, googleKey: String?, charge: Charge) async -> Outcome {
        let planner: Planner
        switch Self.planner {
        case let .success(loaded): planner = loaded
        case let .failure(error): return Outcome(text: "Charger file refused (\(code(error))).")
        }

        var routes = Routes.builtIn()
        var check = CheckState.pending
        if let googleKey {
            do {
                routes = try await ask(from: from, to: to, key: googleKey)
                check = .ok
            } catch {
                let reason = code(error)
                return Outcome(text: "No route (\(reason)). \(googleAdvice(code: reason))", route: .ko(reason: reason))
            }
        }

        let nowMs = BluelinkClient.nowMs()
        let offset = Int32(TimeZone.current.secondsFromGMT())
        let start = ContinuousClock.now
        let found = planner.compare(routes: routes, charge: charge, nowMs: nowMs, utcOffsetS: offset)
        let took = start.duration(to: .now)
        return Outcome(
            text: found.text,
            ways: found.choices.enumerated().map { way($0.offset, $0.element) },
            credit: routes.provider(),
            route: check,
            ms: UInt32((took / .milliseconds(1)).rounded())
        )
    }

    /// In a session of its own that keeps nothing on disk: Google's results
    /// may not be stored.
    private static func ask(from: String, to: String, key: String) async throws -> Routes {
        let request = googleRequest(constantsJson: BundledConstants.text, query: GoogleQuery(
            from: from,
            to: to,
            key: key,
            bundleId: Bundle.main.bundleIdentifier ?? "",
            language: BluelinkClient.language,
            region: Locale.current.region?.identifier ?? ""
        ))
        let session = URLSession(configuration: .ephemeral)
        defer { session.finishTasksAndInvalidate() }
        return try Routes.fromGoogle(input: await BluelinkClient.perform(request, in: session))
    }

    private static func way(_ index: Int, _ choice: Choice) -> Way {
        let stops = choice.plan?.stops ?? []
        return Way(
            id: index,
            line: choice.line.map { CLLocationCoordinate2D(latitude: $0.lat, longitude: $0.lon) },
            stops: stops.enumerated().map { index, stop in
                let at = CLLocationCoordinate2D(latitude: stop.lat, longitude: stop.lon)
                return Stop(id: index, name: stop.name, at: at)
            }
        )
    }

    private static func code(_ error: Error) -> String {
        if case let .Invalid(code)? = error as? BridgeError { return code }
        return "unknown"
    }
}
