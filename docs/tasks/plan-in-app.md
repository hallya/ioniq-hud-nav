# Plan shown in the app (step 2)

## Goal
Route and charge in, stops out, across the bridge, shown as text on the Diagnostic screen: the whole chain before any nicer screen (rule 6).

## Steps
1. Export `plan` and its types in `ffi/src/lib.rs`; a built-in synthetic route stands for Google's until step 3.
2. End-to-end on Linux, then a text block on the Diagnostic screen with its UI test in the Simulator.
3. Say how old the charge is: the plan already carries `soc_read_at_s`.

## Done when
`scripts/e2e-linux.sh` and the iOS Simulator job check the displayed stops, CI is green, and STATE points to the next task.

## Read
`docs/reference/app-and-tests.md`, `docs/reference/planner.md`, `core/src/plan.rs`; `scripts/topic.sh planner build`.
