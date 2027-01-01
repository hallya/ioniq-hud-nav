# The car: preconditioning, HUD, other ways in

Read for: preconditioning, car tests, head unit, OBD.

## Nav and HUD
- Step 0: destination sent from myHyundai reaches the car's nav and the HUD guides. The car asks for confirmation on its screen. Not yet checked: battery preconditioning on a sent DC charger, multiple waypoints.

## Preconditioning
- Conditions known for this platform: option on, DC charger as nav destination, battery below about 20 C, SoC about 24 % or more (stops at 20 %), enough travel time, charger in range. The route does not matter, so a recalculation should not stop it.
- Remote start through Hyundai's servers exists upstream (`battery-conditioning`) but the official app shows no such button for this car (user, 2026-12-31): treat as unavailable. The profile field `batteryPreconditioningOption` (2 = supported) can confirm it.
- Runtime flag `BatteryConditioning` in the CCS2 status: use it to confirm heating in tests.

## Direct access (2026-12-31)
- Bluelink stays the send path. Hyundai's stock CarPlay service has no route guidance on this head unit, per the projects below: expect Google Maps not to show in the HUD.
- The head unit is Linux Gen5W (`S5W_L`). SINON unlocks it (IONIQ 6 2023 Europe reported working on software 260128 and 260820) and addioCable then shows Google and Apple Maps in the HUD. Not chosen now: warranty, brick risk, one month old, changes daily. Note the car's software version before any update.
- An add-on kit on the multimedia CAN (tylerharvey/Ioniq5_CAN) can start preconditioning. Not chosen: writes on the car's network.
- OBD-II BLE dongle: live SoC and battery temperatures, read-only. Still open for the user.
- ioniqforum.com sends automated readers to a TollBit paywall: do not try to read it.
