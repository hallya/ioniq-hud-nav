import XCTest

/// End to end on the Simulator, against scripts/e2e/mock_bluelink.py on
/// 127.0.0.1 (the app bundles the mock's constants for this build).
/// Run by scripts/ios-sim-test.sh. Account values match the mock's.
final class DiagnosticUITests: XCTestCase {
    private let app = XCUIApplication()

    override func setUpWithError() throws {
        continueAfterFailure = false
        app.launch()
    }

    func testCheckConnectionThenSendThenCompareRoutes() throws {
        let line = app.staticTexts["statusLine"]
        XCTAssertTrue(line.waitForExistence(timeout: 20), "the Diagnostic screen did not appear")
        XCTAssertTrue(line.label.contains("auth -"), "fresh line: \(line.label)")

        type("e2e@example.test", into: app.textFields["emailField"])
        type("e2e-Password-1", into: app.secureTextFields["passwordField"])
        type("1234", into: app.secureTextFields["pinField"])
        closeKeyboard()
        tap(app.buttons["saveButton"])
        XCTAssertTrue(app.staticTexts["Saved."].waitForExistence(timeout: 5), "Keychain save failed")

        tap(app.buttons["checkButton"])
        wait(for: line, toContain: "auth ok · veh ok · soc 80 (12 min) · send -")

        tap(app.buttons["sendButton"])
        wait(for: line, toContain: "auth ok · veh ok · soc 80 (12 min) · send ok")
        XCTAssertTrue(app.staticTexts["All ok."].exists)

        // Without a Google key: the built-in route. The bundled chargers change
        // every week, so their names are not checked here: scripts/e2e-linux.sh
        // does, on a file of its own.
        let planButton = app.buttons["planButton"]
        scroll(to: planButton)
        tap(planButton)
        waitUntilEnabled(planButton)
        let plan = app.staticTexts["planText"]
        scroll(to: plan)
        let head = #"^Leave at 80 % \(read 1\d min ago\)\nAssumed: 10 °C, no wind, no slope\n"#
        let way = #"Arrive (tomorrow )?at \d\d:\d\d with \d+ %(, \d+ min later)?\n775 km · .+ stopped\n(km \d+ · .+\n\s*\d+ → \d+ % in \d+ min, \d+ kW(\n|$))+"#
        check(plan, #"\#(head)No live traffic in these times\n\n1\. Paris to Marseille\n\#(way)$"#)
        let credit = app.staticTexts["routeCredit"]
        scroll(to: credit)
        check(credit, "© OpenStreetMap contributors")
        let sources = app.staticTexts["planSources"]
        scroll(to: sources)
        check(sources, #"^Chargers of \d{4}-\d\d-\d\d: .*© OpenStreetMap contributors"#)

        // With one: two ways from Google, the jammed one second.
        let keyField = app.secureTextFields["googleKeyField"]
        scroll(to: keyField, down: false)
        if !keyField.isHittable { app.swipeDown() }
        type("e2e-google-key", into: keyField)
        closeKeyboard()
        tap(app.buttons["googleKeyButton"])
        type("Paris", into: app.textFields["fromField"])
        type("Marseille", into: app.textFields["toField"])
        closeKeyboard()
        tap(planButton)
        waitUntilEnabled(planButton)
        scroll(to: app.descendants(matching: .any)["routesMap"].firstMatch)
        keepScreenshot("routes-map")
        scroll(to: plan)
        check(plan, #"\#(head)\n1\. A77 et A7\nCet itinéraire comporte des péages\.\n\#(way)\n2\. A6 et A7\n\#(way)$"#)
        scroll(to: credit)
        XCTAssertEqual(credit.label, "Google Maps")
        keepScreenshot("routes-text")

        scroll(to: line, down: false)
        check(line, #"send ok · route ok · plan \d+ ms$"#)
    }

    func testAPlanNeedsACharge() throws {
        scroll(to: app.buttons["planButton"])
        tap(app.buttons["planButton"])
        let plan = app.staticTexts["planText"]
        scroll(to: plan)
        XCTAssertTrue(plan.label.hasPrefix("Check the connection first"), "plan: \(plan.label)")
    }

    /// The button is disabled while the routes are asked and planned.
    private func waitUntilEnabled(_ button: XCUIElement) {
        let enabled = XCTNSPredicateExpectation(predicate: NSPredicate(format: "isEnabled == true"), object: button)
        XCTAssertEqual(XCTWaiter().wait(for: [enabled], timeout: 60), .completed, "the plan never ended")
    }

    private func check(_ element: XCUIElement, _ pattern: String) {
        let found = element.label.range(of: pattern, options: .regularExpression)
        XCTAssertNotNil(found, "\(element.label) does not match \(pattern)")
    }

    /// In the result bundle, to look at the map.
    private func keepScreenshot(_ name: String) {
        let shot = XCTAttachment(screenshot: app.screenshot())
        shot.name = name
        shot.lifetime = .keepAlways
        add(shot)
    }

    /// The keyboard of the previous field can cover the next one: close it
    /// first, tap the field, and check it took the focus before typing.
    private func type(_ text: String, into field: XCUIElement) {
        XCTAssertTrue(field.waitForExistence(timeout: 5), "missing field \(field)")
        closeKeyboard()
        tap(field)
        let focused = NSPredicate(format: "hasKeyboardFocus == true")
        let expectation = XCTNSPredicateExpectation(predicate: focused, object: field)
        XCTAssertEqual(XCTWaiter().wait(for: [expectation], timeout: 5), .completed, "\(field) took no focus")
        field.typeText(text)
    }

    /// Only shown with the software keyboard (not when a hardware one is attached).
    private func closeKeyboard() {
        let done = app.buttons["keyboardDone"]
        if done.exists && done.isHittable { done.tap() }
    }

    /// Scrolls the list until the element can be tapped.
    private func tap(_ element: XCUIElement) {
        XCTAssertTrue(element.waitForExistence(timeout: 5), "missing \(element)")
        var swipes = 0
        while !element.isHittable && swipes < 5 {
            app.swipeUp()
            swipes += 1
        }
        element.tap()
    }

    /// A row exists only near the visible part of the list.
    private func scroll(to element: XCUIElement, down: Bool = true) {
        var swipes = 0
        while !element.waitForExistence(timeout: 2) && swipes < 5 {
            if down { app.swipeUp() } else { app.swipeDown() }
            swipes += 1
        }
        XCTAssertTrue(element.exists, "\(element) is not in the list")
    }

    private func wait(for element: XCUIElement, toContain text: String) {
        let found = NSPredicate(format: "label CONTAINS %@", text)
        let expectation = XCTNSPredicateExpectation(predicate: found, object: element)
        let result = XCTWaiter().wait(for: [expectation], timeout: 60)
        XCTAssertEqual(result, .completed, "status line is \(element.label), wanted \(text)")
    }
}
