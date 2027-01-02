// Fast chargers of Europe with their place, then motorway areas with their outline.
// Read by scripts/build-chargers.py, which uses the same box.
[out:json][timeout:300][maxsize:1000000000][bbox:35,-11,71.3,32];
(
  nwr["amenity"="charging_station"][~"^socket:.*(combo|ccs)"~"."];
  nwr["amenity"="charging_station"]["charging_station:output"];
);
out tags center;
wr["highway"~"^(services|rest_area)$"];
out tags geom;
