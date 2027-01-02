import SwiftUI
import UIKit

/// Bluelink account, the two test runs, a plan from the car's charge, and the
/// one line the user copies back into the chat.
struct DiagnosticView: View {
    @StateObject private var model = DiagnosticModel()
    @State private var copied = false
    @FocusState private var focus: Field?

    private enum Field { case email, password, pin }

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

                Section("Plan") {
                    Button("Plan Paris to Marseille") {
                        copied = false
                        Task { await model.plan() }
                    }
                    .accessibilityIdentifier("planButton")
                    if let text = model.planText {
                        Text(text)
                            .textSelection(.enabled)
                            .accessibilityIdentifier("planText")
                    }
                    Text(model.planSources).font(.footnote).foregroundStyle(.secondary)
                        .accessibilityIdentifier("planSources")
                }
                .disabled(model.running)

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
    @Published var planSources = "Reading the charger file."
    @Published var running = false
    @Published var repairOffered = false

    @Published var email = Keychain.read(Keychain.email) ?? ""
    @Published var password = ""
    @Published var pin = ""
    @Published var passwordSaved = Keychain.read(Keychain.password) != nil
    @Published var pinSaved = Keychain.read(Keychain.pin) != nil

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
        planText = nil
        repairOffered = outcome.repairSignature
        note = outcome.allOk ? "All ok." : nil
    }

    func loadSources() async {
        planSources = await RoutePlanner.sources()
    }

    func plan() async {
        guard let charge else {
            planText = "Check the connection first: a plan starts from the car's charge."
            return
        }
        running = true
        let outcome = await RoutePlanner.plan(from: charge)
        running = false
        planText = outcome.text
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
