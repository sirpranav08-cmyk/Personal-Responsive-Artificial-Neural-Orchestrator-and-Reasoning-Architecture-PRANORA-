#!/usr/bin/env bash
# Local smoke test for the VERONICA unified API.
# Usage: bash tests/smoke_api.sh [base-url]
# Requires the server to be running (python -m veronica.server).
set -u
B="${1:-http://127.0.0.1:8765}"
PY="${VERONICA_PYTHON:-/c/Users/Admin/anaconda3/envs/ai/python.exe}"
TMP="${TMPDIR:-/tmp}"
pass=0
fail=0

ok() { echo "PASS  $1"; pass=$((pass + 1)); }
no() { echo "FAIL  $1 :: $2"; fail=$((fail + 1)); }

check() { # name expected_substring json
  case "$3" in
    *"$2"*) ok "$1" ;;
    *) no "$1" "${3:0:300}" ;;
  esac
}

echo "== health"
H=$(curl -s -m 10 "$B/api/health")
check "health online" '"status":"online"' "$H"

echo
echo "== memory CRUD"
M=$(curl -s -X POST "$B/api/memory" -H 'Content-Type: application/json' \
  -d '{"value":"Smoke test preference: dark interface","kind":"preference","key":"smoke_test","pinned":true}')
check "memory created" '"kind":"preference"' "$M"
MID=$(printf '%s' "$M" | "$PY" -c "import sys,json;print(json.load(sys.stdin).get('id',''))")
check "memory search" 'dark interface' "$(curl -s "$B/api/memory?q=smoke_test")"
check "memory updated" 'updated' "$(curl -s -X PATCH "$B/api/memory/$MID" -H 'Content-Type: application/json' -d '{"value":"Smoke test preference: updated"}')"
check "memory deleted" '"ok":true' "$(curl -s -X DELETE "$B/api/memory/$MID")"

echo
echo "== automation"
A=$(curl -s -X POST "$B/api/automations" -H 'Content-Type: application/json' \
  -d '{"title":"Smoke test task","action":{"type":"prompt","prompt":"Say OK"},"schedule":{"type":"interval","minutes":120}}')
check "automation created" '"title":"Smoke test task"' "$A"
AID=$(printf '%s' "$A" | "$PY" -c "import sys,json;print(json.load(sys.stdin).get('id',''))")
BAD=$(curl -s -o /dev/null -w '%{http_code}' -X POST "$B/api/automations" -H 'Content-Type: application/json' \
  -d '{"title":"bad","action":{"type":"notify","message":"x"},"schedule":{"type":"once","at":"not-a-date"}}')
if [ "$BAD" = "400" ]; then ok "invalid schedule rejected (400)"; else no "invalid schedule rejected" "got $BAD"; fi
check "automation listed" 'Smoke test task' "$(curl -s "$B/api/automations")"
check "automation deleted" '"ok":true' "$(curl -s -X DELETE "$B/api/automations/$AID")"

echo
echo "== documents"
printf 'VERONICA document smoke test.\nLine two about Tamil support.\n' > "$TMP/veronica_smoke.txt"
UP=$(curl -s -X POST "$B/api/documents" -F "file=@$TMP/veronica_smoke.txt")
check "txt upload + extraction" 'Tamil support' "$UP"
DID=$(printf '%s' "$UP" | "$PY" -c "import sys,json;print(json.load(sys.stdin).get('id',''))")
check "document detail" 'document smoke test' "$(curl -s "$B/api/documents/$DID")"
check "document deleted" '"ok":true' "$(curl -s -X DELETE "$B/api/documents/$DID")"

"$PY" - "$TMP/veronica_smoke.pdf" <<'PYEOF'
import sys
from pathlib import Path
objs = [
    b"<< /Type /Catalog /Pages 2 0 R >>",
    b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
    b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
]
stream = b"BT /F1 16 Tf 72 720 Td (VERONICA PDF extraction test) Tj ET"
objs.append(b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream")
objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
out = bytearray(b"%PDF-1.4\n")
offsets = []
for i, body in enumerate(objs, start=1):
    offsets.append(len(out))
    out += str(i).encode() + b" 0 obj\n" + body + b"\nendobj\n"
xref = len(out)
out += b"xref\n0 " + str(len(objs) + 1).encode() + b"\n0000000000 65535 f \n"
for off in offsets:
    out += ("%010d 00000 n \n" % off).encode()
out += (b"trailer\n<< /Size " + str(len(objs) + 1).encode() + b" /Root 1 0 R >>\nstartxref\n"
        + str(xref).encode() + b"\n%%EOF\n")
Path(sys.argv[1]).write_bytes(out)
PYEOF
PUP=$(curl -s -X POST "$B/api/documents" -F "file=@$TMP/veronica_smoke.pdf")
check "pdf upload + extraction" 'PDF extraction test' "$PUP"
PID=$(printf '%s' "$PUP" | "$PY" -c "import sys,json;print(json.load(sys.stdin).get('id',''))" 2>/dev/null)
[ -n "$PID" ] && curl -s -X DELETE "$B/api/documents/$PID" > /dev/null

printf 'MZ' > "$TMP/veronica_smoke.exe"
REJ=$(curl -s -o /dev/null -w '%{http_code}' -X POST "$B/api/documents" -F "file=@$TMP/veronica_smoke.exe")
if [ "$REJ" = "400" ] || [ "$REJ" = "422" ]; then ok "unsupported extension rejected ($REJ)"; else no "unsupported extension rejected" "got $REJ"; fi

echo
echo "== voice"
check "voice status" '"stt"' "$(curl -s "$B/api/voice/status")"
check "voice config" '"active_profile"' "$(curl -s "$B/api/voice/config")"
WAV="$TMP/veronica_smoke.wav"
TTS_CODE=$(curl -s -o "$WAV" -w '%{http_code}' -X POST "$B/api/voice/speak" -H 'Content-Type: application/json' \
  -d '{"text":"Hello Sir. Veronica is online and ready."}')
WAV_SIZE=$(wc -c < "$WAV" | tr -d ' ')
if [ "$TTS_CODE" = "200" ] && [ "$WAV_SIZE" -gt 2000 ]; then ok "tts produced wav ($WAV_SIZE bytes)"; else no "tts produced wav" "code=$TTS_CODE size=$WAV_SIZE"; fi
check "stt round-trip" '"text"' "$(curl -s -m 300 -X POST "$B/api/voice/transcribe?language=en" -F "audio=@$WAV")"
ULTRON_WAV="$TMP/ultron_smoke.wav"
ULTRON_CODE=$(curl -s -o "$ULTRON_WAV" -w '%{http_code}' -X POST "$B/api/voice/test" -H 'Content-Type: application/json' \
  -d '{"profile":"ULTRON"}')
ULTRON_SIZE=$(wc -c < "$ULTRON_WAV" | tr -d ' ')
if [ "$ULTRON_CODE" = "200" ] && [ "$ULTRON_SIZE" -gt 2000 ]; then ok "ultron voice test produced wav ($ULTRON_SIZE bytes)"; else no "ultron voice test produced wav" "code=$ULTRON_CODE size=$ULTRON_SIZE"; fi

echo
echo "== metrics and telemetry"
check "metrics" '"cpu_percent"' "$(curl -s "$B/api/system/metrics")"
check "telemetry" '"illustrative":true' "$(curl -s "$B/api/neural/telemetry")"
check "status api" '"overall"' "$(curl -s "$B/api/status")"
check "dashboard api" '"recent_conversations"' "$(curl -s "$B/api/dashboard")"

echo
echo "== settings"
check "settings read" '"active_model"' "$(curl -s "$B/api/settings")"
check "settings patch" '"ok":true' "$(curl -s -X PATCH "$B/api/settings" -H 'Content-Type: application/json' -d '{"temperature":0.65}')"
BAD_SET=$(curl -s -o /dev/null -w '%{http_code}' -X PATCH "$B/api/settings" -H 'Content-Type: application/json' -d '{"temperature":9}')
if [ "$BAD_SET" = "400" ]; then ok "out-of-range setting rejected (400)"; else no "out-of-range setting rejected" "got $BAD_SET"; fi
curl -s -X PATCH "$B/api/settings" -H 'Content-Type: application/json' -d '{"temperature":0.7}' > /dev/null

echo
echo "== conversations"
C=$(curl -s -X POST "$B/api/conversations" -H 'Content-Type: application/json' -d '{"title":"Smoke conversation"}')
check "conversation created" 'Smoke conversation' "$C"
CID=$(printf '%s' "$C" | "$PY" -c "import sys,json;print(json.load(sys.stdin).get('id',''))")
check "conversation messages" '"messages"' "$(curl -s "$B/api/conversations/$CID/messages")"
check "conversation deleted" '"ok":true' "$(curl -s -X DELETE "$B/api/conversations/$CID")"

echo
echo "-----------------------------------------"
echo "PASSED: $pass   FAILED: $fail"
[ "$fail" -eq 0 ]
