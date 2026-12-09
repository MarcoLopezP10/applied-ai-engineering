#!/usr/bin/env bash
# Shortens the idle stretches of a VHS GIF (mostly waits for the Gemini API).
# Every frozen stretch is cut to MAX_PAUSE seconds, except the last one (the
# final screen), which keeps up to FINAL_PAUSE so it can be read.
# Typing and streamed text keep their real speed.
#
# Usage, from the repo root: docs/trim_waits.sh docs/demo.gif
set -euo pipefail

gif="$1"
MAX_PAUSE="${MAX_PAUSE:-1.8}"
FINAL_PAUSE="${FINAL_PAUSE:-4.0}"

# Frozen stretches as "start end" lines (in seconds).
freezes=$(ffmpeg -nostats -i "$gif" -vf "freezedetect=n=0.0005:d=${MAX_PAUSE}" -map 0:v -f null - 2>&1 |
  awk '/freeze_start/ {s=$NF} /freeze_end/ {print s, $NF}')
total=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$gif")
# A freeze still running at the end of the GIF has no freeze_end.
last_start=$(ffmpeg -nostats -i "$gif" -vf "freezedetect=n=0.0005:d=${MAX_PAUSE}" -map 0:v -f null - 2>&1 |
  awk '/freeze_start/ {s=$NF} /freeze_end/ {s=""} END {print s}')
[ -n "$last_start" ] && freezes="$freezes"$'\n'"$last_start $total"

drop=$(echo "$freezes" | awk -v max="$MAX_PAUSE" -v fin="$FINAL_PAUSE" '
  NF == 2 { s[NR] = $1; e[NR] = $2; n = NR }
  END {
    for (i = 1; i <= n; i++) {
      keep = (i == n) ? fin : max
      if (e[i] - s[i] > keep) printf "%sbetween(t,%.3f,%.3f)", (out++ ? "+" : ""), s[i] + keep, e[i]
    }
  }')
[ -z "$drop" ] && { echo "Nothing to trim"; exit 0; }

tmp="$(mktemp -d)/trimmed.gif"
ffmpeg -v error -y -i "$gif" -filter_complex \
  "[0:v]select='not(${drop})',setpts=N/FRAME_RATE/TB,split[a][b];[a]palettegen[p];[b][p]paletteuse" \
  "$tmp"
mv "$tmp" "$gif"
echo "$(printf '%.1f' "$total") s -> $(printf '%.1f' "$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$gif")") s"
