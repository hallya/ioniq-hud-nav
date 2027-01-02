import SwiftUI
import UIKit

/// Bluelink account, the two test runs, the routes compared from the car's
/// charge, and the one line the user copies back into the chat.
struct DiagnosticView: View {
    @StateObject private var model = DiagnosticModel()
    @State private var copied = false
    @FocusState private var focus: Field?

    private enum Field { case email, password, pin, googleKey, from, to }

    var body: some View {
        NavigationStack {
            List {
                Section("Status") {
                    Text(model.line)
                        .font(.system(.body, design: .monospaced))
                        .textSelection(.enabled)
                        .accessibilityIdentifier("statusLine")
                    Button(copied ? "Copied" : "Copy status line") {
                        UIPasteboard.general.string = model.line
                        copied = true
                    }
                    if let note = model.note {
                        Text(note).font(.footnote).foregroundStyle(.secondary)
                            .accessibilityIdentifier("note")
                    }
                }

                Section {
                    TextField("Email", text: $model.email)
                        .textContentType(.username)
                        .keyboardType(.emailAddress)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .focused($focus, equals: .email)
                        .submitLabel(.next)
                        .onSubmit { focus = .password }
                        .accessibilityIdentifier("emailField")
                    SecureField(model.passwordSaved ? "Password (saved)" : "Password", text: $model.password)
                        .textContentType(.password)
                        .focused($focus, equals: .password)
                        .submitLabel(.next)
                        .onSubmit { focus = .pin }
                        .accessibilityIdentifier("passwordField")
                    SecureField(model.pinSaved ? "PIN (saved)" : "Bluelink PIN", text: $model.pin)
                        .keyboardType(.numberPad)
                        .focused($focus, equals: .pin)
                        .accessibilityIdentifier("pinField")
                    Button("Save to Keychain") {
                        focus = nil
                        model.saveCredentials()
                    }
                    .accessibilityIdentifier("saveButton")
                } header: {
                    Text("Bluelink account")
                } footer: {
                    Text("Stored in this iPhone's Keychain only. Empty fields keep the saved value.")
                }

                Section("Test") {
                    Button("Check connection only") { start(send: false) }
                        .accessibilityIdentifier("checkButton")
                    Button("Send test destination") { start(send: true) }
                        .accessibilityIdentifier("sendButton")
                    if model.repairOffered {
                        Button("Update signature and retry") {
                            copied = false
                            Task { await model.repairAndRetry() }
                        }
                        .accessibilityIdentifier("repairButton")
                    }
                    if model.running {
                        ProgressView()
                    }
                }
                .disabled(model.running)

                googleSection
                planSection

                Section("Core") {
                    LabeledContent("Rust core", value: coreVersion())
                    LabeledContent("Paris to Lyon", value: parisLyonKm())
                }
            }
            .navigationTitle("Diagnostic")
            .task { await model.loadSources() }
            .toolbar {
                // The number pad has no return key: this closes the keyboard.
                ToolbarItemGroup(placement: .keyboard) {
                    Spacer()
                    Button("Done") { focus = nil }
                        .accessibilityIdentifier("keyboardDone")
                }
            }
        }
    }

    private var googleSection: some View {
        Section {
            SecureField(model.googleKeySaved ? "Google key (saved)" : "Google key", text: $model.googleKey)
                // Not a password: no offer to save or to make one.
                .textContentType(.oneTimeCode)
                .focused($focus, equals: .googleKey)
                .accessibilityIdentifier("googleKeyField")
            Button("Save Google key") {
                focus = nil
                model.saveGoogleKey()
            }
            .disabled(model.googleKey.isEmpty)
            .accessibilityIdentifier("googleKeyButton")
        } header: {
            Text("Google Routes")
        } footer: {
            Text("Stored in this iPhone's Keychain only. Without a key, the plan is for Paris to Marseille.")
        }
    }

    private var planSection: some View {
        Section("Plan") {
            if model.googleKeySaved {
                TextField("From", text: $model.from)
                    .textContentType(.fullStreetAddress)
                    .autocorrectionDisabled()
                    .focused($focus, equals: .from)
                    .submitLabel(.next)
                    .onSubmit { focus = .to }
                    .accessibilityIdentifier("fromField")
                TextField("To", text: $model.to)
                    .textContentType(.fullStreetAddress)
                    .autocorrectionDisabled()
                    .focused($focus, equals: .to)
                    .accessibilityIdentifier("toField")
            }
            Button(model.googleKeySaved ? "Compare routes" : "Plan Paris to Marseille") {
                focus = nil
                copied = false
                Task { await model.plan() }
            }
            .accessibilityIdentifier("planButton")
            if !model.ways.isEmpty {
                RoutesMap(ways: model.ways)
                    .listRowInsets(EdgeInsets())
            }
            if let text = model.planText {
                Text(text)
                    .textSelection(.enabled)
                    .accessibilityIdentifier("planText")
            }
            if let credit = model.routeCredit {
                Text(credit)
                    .font(.system(size: 13))
                    .accessibilityIdentifier("routeCredit")
            }
            Text(model.planSources).font(.footnote).foregroundStyle(.secondary)
                .accessibilityIdentifier("planSources")
        }
        .disabled(model.running)
    }

    private func start(send: Bool) {
        copied = false
        Task { await model.run(send: send) }
    }

    private func parisLyonKm() -> String {
        let metres = distanceM(aLat: 48.8566, aLon: 2.3522, bLat: 45.7640, bLon: 4.8357)
        return String(format: "%.0f km", metres / 1000)
    }
}

@MainActor
final class DiagnosticModel: ObservableObject {
    @Published private var report = emptyReport()
    @Published var note: String?
    @Published var planText: String?
    @Published var ways: [RoutePlanner.Way] = []
    @Published var routeCredit: String?
    @Published var planSources = "Reading the charger file."
    @Published var running = false
    @Published var repairOffered = false

    @Published var email = Keychain.read(Keychain.email) ?? ""
    @Published var password = ""
    @Published var pin = ""
    @Published var passwordSaved = Keychain.read(Keychain.password) != nil
    @Published var pinSaved = Keychain.read(Keychain.pin) != nil

    @Published var googleKey = ""
    @Published var googleKeySaved = Keychain.read(Keychain.googleKey) != nil
    @Published var from = ""
    @Published var to = ""

    private var lastSend = true
    /// From the last run.
    private var charge: Charge?

    var line: String { diagnosticLine(report: report) }

    func saveCredentials() {
        var ok = Keychain.save(email.trimmingCharacters(in: .whitespaces), for: Keychain.email)
        if !password.isEmpty { ok = Keychain.save(password, for: Keychain.password) && ok }
        if !pin.isEmpty { ok = Keychain.save(pin, for: Keychain.pin) && ok }
        password = ""
        pin = ""
        passwordSaved = Keychain.read(Keychain.password) != nil
        pinSaved = Keychain.read(Keychain.pin) != nil
        note = ok ? "Saved." : "Keychain error: not saved."
    }

    func run(send: Bool) async {
        guard let email = Keychain.read(Keychain.email), !email.isEmpty,
              let password = Keychain.read(Keychain.password), !password.isEmpty
        else {
            note = "Save your Bluelink email and password first."
            return
        }
        let pin = Keychain.read(Keychain.pin) ?? ""
        if send && pin.isEmpty {
            note = "Save your Bluelink PIN first: sending a destination needs it."
            return
        }
        lastSend = send
        running = true
        note = send ? "Running, then check the car's screen." : "Running."
        let outcome = await BluelinkClient.run(
            Credentials(email: email, password: password, pin: pin),
            destination: send ? [testDestination()] : []
        )
        running = false
        report = outcome.report
        charge = outcome.charge
        clearPlan()
        repairOffered = outcome.repairSignature
        note = outcome.allOk ? "All ok." : nil
    }

    func loadSources() async {
        planSources = await RoutePlanner.sources()
    }

    func saveGoogleKey() {
        let key = googleKey.trimmingCharacters(in: .whitespacesAndNewlines)
        note = Keychain.save(key, for: Keychain.googleKey) ? "Google key saved." : "Keychain error: not saved."
        googleKey = ""
        googleKeySaved = Keychain.read(Keychain.googleKey) != nil
    }

    /// Nothing of another charge or of other addresses stays on the screen.
    private func clearPlan() {
        planText = nil
        ways = []
        routeCredit = nil
    }

    func plan() async {
        guard let charge else {
            planText = "Check the connection first: a plan starts from the car's charge."
            return
        }
        let key = Keychain.read(Keychain.googleKey)
        if key != nil && (from.isEmpty || to.isEmpty) {
            planText = "Type both addresses first."
            return
        }
        running = true
        clearPlan()
        let outcome = await RoutePlanner.compare(from: from, to: to, googleKey: key, charge: charge)
        running = false
        planText = outcome.text
        ways = outcome.ways
        routeCredit = outcome.credit
        report.route = outcome.route
        report.planMs = outcome.ms
    }

    func repairAndRetry() async {
        running = true
        note = "Updating signature."
        let result = await SignatureRepair.update(for: BundledConstants.text)
        running = false
        guard result == "ok" else {
            note = "Signature update failed (\(result)). Use myHyundai's send-to-car for now."
            return
        }
        repairOffered = false
        await run(send: lastSend)
    }
}
