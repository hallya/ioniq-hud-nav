"""Writes two more navs next to OSRM's car profile: car2.lua sticks to big roads and dislikes turns, car3.lua avoids motorways."""
import os

import osrm

HABITS = {
    "car2": ("15", "motorway = 1.0, motorway_link = 1.0, trunk = 0.95, primary = 0.8, secondary = 0.7, tertiary = 0.6"),
    "car3": ("4", "motorway = 0.8, motorway_link = 0.8, trunk = 0.95, primary = 1.0, secondary = 0.95, tertiary = 0.8"),
}
folder = os.path.join(os.path.dirname(osrm.__file__), "share", "profiles")
car = open(os.path.join(folder, "car.lua")).read()
run = "  WayHandlers.run(profile, way, result, data, handlers, relations)\n"
turn = "turn_penalty              = 7.5"
assert car.count(run) == 1 and car.count(turn) == 1, "car.lua has changed, update this script"
for name, (penalty, speeds) in HABITS.items():
    s = car.replace(turn, f"turn_penalty              = {penalty}").replace(run, run + """
  local f = ({%s})[way:get_value_by_key('highway')] or 0.8
  for _, k in ipairs({'forward_speed', 'backward_speed', 'forward_rate', 'backward_rate'}) do
    if result[k] and result[k] > 0 then result[k] = result[k] * f end
  end
""" % speeds)
    open(os.path.join(folder, name + ".lua"), "w").write(s)
