#!/usr/bin/env bash
# Downloads the charger file of the week for the app bundle, and refuses a page
# that is not one, or a cut one. The core checks it again on the phone.
#   scripts/fetch-chargers.sh ios/Generated/chargers.txt
set -euo pipefail
OUT="${1:?usage: fetch-chargers.sh OUTPUT}"
URL="${HUDNAV_CHARGERS_URL:-https://raw.githubusercontent.com/hallya/ioniq-hud-nav/data/chargers.txt}"
export LC_ALL=C  # names are UTF-8, which sed on the Mac may refuse

# No file is better than last month's: a failure must stop the build.
rm -f "$OUT"
curl -fsSL --retry 5 --retry-delay 5 -o "$OUT.part" "$URL" || { echo "error: no charger file at $URL"; exit 1; }
[[ "$(head -n 1 "$OUT.part")" == "hudnav-chargers 1" ]] || { echo "error: $URL is not a charger file"; exit 1; }
want=$(sed -n '1,20s/^sha256 //p' "$OUT.part")
got=$(sed '1,/^sha256 /d' "$OUT.part" | shasum -a 256 | cut -d' ' -f1)
[[ "$got" == "$want" ]] || { echo "error: $URL is damaged"; exit 1; }
mv -f "$OUT.part" "$OUT"
echo "chargers $(sed -n '1,20s/^built //p' "$OUT")"
