"""Writes car2.lua next to OSRM's car profile: a nav that sticks to big roads and dislikes turns."""
import os

import osrm

folder = os.path.join(os.path.dirname(osrm.__file__), "share", "profiles")
s = open(os.path.join(folder, "car.lua")).read()
run = "  WayHandlers.run(profile, way, result, data, handlers, relations)\n"
turn = "turn_penalty              = 7.5"
assert s.count(run) == 1 and s.count(turn) == 1, "car.lua has changed, update this script"
s = s.replace(turn, "turn_penalty              = 15").replace(run, run + """
  local f = ({motorway = 1.0, motorway_link = 1.0, trunk = 0.95, primary = 0.8, secondary = 0.7, tertiary = 0.6})[way:get_value_by_key('highway')] or 0.8
  for _, k in ipairs({'forward_speed', 'backward_speed', 'forward_rate', 'backward_rate'}) do
    if result[k] and result[k] > 0 then result[k] = result[k] * f end
  end
""")
open(os.path.join(folder, "car2.lua"), "w").write(s)
