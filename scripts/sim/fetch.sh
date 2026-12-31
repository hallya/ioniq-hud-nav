#!/usr/bin/env bash
# Downloads open map data and builds the tiles for the route-follow simulation.
# Data stays outside the repo (SIM_DATA, default /tmp/hudnav-sim). Needs:
#   pip install pyvalhalla shapely networkx
set -euo pipefail
data="${SIM_DATA:-/tmp/hudnav-sim}"
mkdir -p "$data/tiles"
raw=https://raw.githubusercontent.com
curl -fsSL -o "$data/roads.geojson" "$raw/nvkelso/natural-earth-vector/master/geojson/ne_10m_roads.geojson"
curl -fsSL -o "$data/utrecht.pbf" "$raw/valhalla/valhalla/master/test/data/utrecht_netherlands.osm.pbf"
python3 - "$data" <<'PY'
import json, sys
from valhalla.config import get_config
c = get_config(tile_extract="", tile_dir=f"{sys.argv[1]}/tiles", verbose=False)
c["mjolnir"].pop("tile_extract", None)
c["mjolnir"]["admin"] = c["mjolnir"]["timezone"] = ""
json.dump(c, open(f"{sys.argv[1]}/valhalla.json", "w"))
PY
python3 -m valhalla valhalla_build_tiles -c "$data/valhalla.json" "$data/utrecht.pbf" >"$data/build.log" 2>&1 \
  || { tail -5 "$data/build.log" >&2; exit 1; }
test -n "$(find "$data/tiles" -name '*.gph' -print -quit)" || { echo "fetch: no routing tiles built" >&2; exit 1; }
echo "ok: $data"
