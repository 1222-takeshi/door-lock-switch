#!/bin/sh
# tools/bench.sh - helper for the bench units U1-U6 (see docs/BENCH_QUICKSTART.md).
# POSIX sh; works on macOS and Linux. Never installs anything, never edits
# tracked source (variant builds are made from temporary copies), and never
# uploads without an explicit port and a typed confirmation.
#
# Environment: FQBN (default esp32:esp32:esp32), BENCH_DRY_RUN=1 (build, ask,
# but print the upload/monitor command instead of running it).
set -eu

repo=$(cd "$(dirname "$0")/.." && pwd)
FQBN=${FQBN:-esp32:esp32:esp32}
VERIFIED_CORE=4.0.0
VERIFIED_SERVO=3.2.1
TMP=

die() { printf 'bench: error: %s\n' "$*" >&2; exit 1; }
need_source() { [ -f "$1" ] || die "expected a regular file: $1"; }
cleanup() { [ -z "$TMP" ] || rm -rf "$TMP"; }
mk_tmp() {
  [ -n "$TMP" ] && return 0
  TMP=$(mktemp -d "${TMPDIR:-/tmp}/bench.XXXXXX") || die "cannot create a temporary directory"
  trap cleanup EXIT
  trap 'exit 130' INT TERM HUP
}

usage() {
  cat <<'USAGE'
usage: tools/bench.sh <command> [args]

  doctor              check arduino-cli, esp32 core, ESP32Servo (read-only)
  u1                  compile the production and bench sketches (no hardware)
  ports               list serial ports seen by arduino-cli
  u2 PORT             build a TEMPORARY 60 s timer variant, upload after confirmation
  flash-main PORT     build and upload the tracked production firmware (6 h timer)
  u5 PORT [--cal C] [--ratio R]
                      build a TEMPORARY variant that also prints battery volts at
                      boot; --cal/--ratio set a candidate ADC_CAL / DIVIDER_RATIO
                      for the remeasurement (default: the tracked values)
  u5-calc CSV [--verify] [--cal C] [--ratio R] [--rtop OHM --rbot OHM]
                      U5 maths on a CSV (columns: see docs/BENCH_QUICKSTART.md);
                      use - for piped CSV data
                      default = candidate ADC_CAL, --verify = pass/fail (no hardware)
  monitor PORT        open the serial monitor at 115200 baud
  u6 PORT             build and upload tools/light_servo_bench (AUTO-CYCLES the servo)
  help                this text

Env: FQBN=<board> (default esp32:esp32:esp32), BENCH_DRY_RUN=1 (never upload;
monitor only prints its command).
Uploads need the port named explicitly and the word UPLOAD typed in.
USAGE
}

find_cli() {
  if command -v arduino-cli >/dev/null 2>&1; then CLI=$(command -v arduino-cli)
  elif [ -x "$HOME/.local/bin/arduino-cli" ]; then CLI="$HOME/.local/bin/arduino-cli"
  else CLI=
  fi
}
need_cli() {
  find_cli
  [ -n "$CLI" ] || die "arduino-cli not found. Install it yourself (see firmware/README.md, 'Firmware build check'); this script installs nothing."
}

# Print core/library status; return 1 if something required is missing.
check_toolchain() {
  need_cli
  ok=0
  printf 'arduino-cli: %s\n' "$("$CLI" version 2>&1 | head -n 1)"
  core=$("$CLI" core list 2>/dev/null | awk '$1=="esp32:esp32"{print $2}')
  if [ -z "$core" ]; then
    printf 'esp32 core : MISSING (firmware/README.md lists the install commands)\n'; ok=1
  else
    printf 'esp32 core : %s' "$core"
    [ "$core" = "$VERIFIED_CORE" ] || printf '  (verified with %s)' "$VERIFIED_CORE"
    printf '\n'
  fi
  servo=$("$CLI" lib list 2>/dev/null | awk '$1=="ESP32Servo"{print $2}')
  if [ -z "$servo" ]; then
    printf 'ESP32Servo : MISSING (firmware/README.md lists the install commands)\n'; ok=1
  else
    printf 'ESP32Servo : %s' "$servo"
    [ "$servo" = "$VERIFIED_SERVO" ] || printf '  (verified with %s)' "$VERIFIED_SERVO"
    printf '\n'
  fi
  printf 'FQBN       : %s\n' "$FQBN"
  return $ok
}

cmd_doctor() {
  rc=0
  for f in firmware/door_lock.ino firmware/battery_estimator.h firmware/light_press.h tools/light_servo_bench/light_servo_bench.ino; do
    [ -f "$repo/$f" ] || { printf 'missing repo file: %s\n' "$f"; rc=1; }
  done
  check_toolchain || rc=1
  if [ "$rc" -eq 0 ]; then echo "doctor: OK"; else echo "doctor: problems found"; fi
  return $rc
}

# stage_main NAME [SED_EXPR EXPECT]: copy the production sketch into
# $TMP/NAME/door_lock/ (Arduino wants folder name == sketch name). With a sed
# expression, EXPECT must appear in the result, else the source changed and
# the variant is refused.
stage_main() {
  need_source "$repo/firmware/door_lock.ino"
  need_source "$repo/firmware/battery_estimator.h"
  need_source "$repo/firmware/light_press.h"
  mk_tmp
  d="$TMP/$1/door_lock"; mkdir -p "$d"
  cp "$repo/firmware/battery_estimator.h" "$repo/firmware/light_press.h" "$d/"
  if [ $# -ge 3 ]; then
    LC_ALL=C sed -e "$2" "$repo/firmware/door_lock.ino" >"$d/door_lock.ino"
    grep -qF -- "$3" "$d/door_lock.ino" || die "variant edit did not apply (firmware/door_lock.ino changed?); nothing built"
  else
    cp "$repo/firmware/door_lock.ino" "$d/"
  fi
  STAGED=$d
}

# compile LABEL SKETCHDIR -> build in $TMP/build-LABEL
compile() {
  mk_tmp
  printf '== compile %s ...\n' "$1"
  if "$CLI" compile --fqbn "$FQBN" --build-path "$TMP/build-$1" "$2" >"$TMP/$1.log" 2>&1; then
    grep -i 'sketch uses' "$TMP/$1.log" || true
    printf 'PASS: %s\n' "$1"
  else
    tail -n 25 "$TMP/$1.log" >&2
    printf 'FAIL: %s (full log not kept; rerun with the same command to reproduce)\n' "$1" >&2
    return 1
  fi
}

need_port() {
  [ -n "${1:-}" ] || die "serial port required, e.g. /dev/cu.usbserial-0001 or /dev/ttyUSB0 (list: tools/bench.sh ports)"
  case $1 in -*) die "port must not start with '-' (looks like an option): $1";; esac
  [ "${BENCH_DRY_RUN:-}" = 1 ] || [ -e "$1" ] || die "port not found: $1 (list: tools/bench.sh ports)"
}

# upload LABEL PORT WHAT: confirm by typing, then upload what was compiled.
upload() {
  printf '\nAbout to overwrite the firmware on the board at %s\n  what : %s\n  board: %s\n' "$2" "$3" "$FQBN"
  printf 'Type UPLOAD to continue (anything else cancels): '
  IFS= read -r ans || die "no confirmation (stdin closed); nothing uploaded"
  [ "$ans" = UPLOAD ] || die "not confirmed; nothing uploaded"
  if [ "${BENCH_DRY_RUN:-}" = 1 ]; then
    printf 'dry run: %s upload -p %s --fqbn %s --input-dir %s/build-%s\n' "$CLI" "$2" "$FQBN" "$TMP" "$1"
    return 0
  fi
  "$CLI" upload -p "$2" --fqbn "$FQBN" --input-dir "$TMP/build-$1" || die "upload failed"
  echo "uploaded: $3"
}

cmd_u1() {
  check_toolchain || die "toolchain incomplete; fix the items above first"
  rc=0
  stage_main main
  compile production "$STAGED" || rc=1
  compile bench "$repo/tools/light_servo_bench" || rc=1
  if [ "$rc" -eq 0 ]; then echo "U1: both sketches compile"; else echo "U1: FAILED"; fi
  return $rc
}

cmd_u2() {
  need_port "${1:-}"; need_cli
  stage_main u2 's/TIMER_WAKEUP_US = 6ULL \* 3600ULL \* 1000000ULL;/TIMER_WAKEUP_US = 60ULL * 1000000ULL;/' \
    'TIMER_WAKEUP_US = 60ULL * 1000000ULL;'
  compile u2 "$STAGED"
  echo "NOTE: temporary build, timer wake every 60 s. Re-flash with 'flash-main' afterwards."
  upload u2 "$1" "TEMPORARY 60 s timer build of firmware/door_lock.ino"
  echo "next: tools/bench.sh monitor $1"
}

cmd_flash_main() {
  need_port "${1:-}"; need_cli
  stage_main main
  compile main "$STAGED"
  upload main "$1" "tracked production firmware (6 h timer)"
}

# numeric_arg NAME VALUE: plain positive decimal in a sane range (also keeps
# the value safe to splice into the sed expression below).
numeric_arg() {
  case $2 in
    ''|*[!0-9.]*|.*|*.|*.*.*) die "$1 must be a plain decimal such as 1.064, got '$2'";;
  esac
  awk -v v="$2" 'BEGIN { exit !(v >= 0.5 && v <= 5) }' || die "$1 = $2 is outside 0.5-5; refusing"
}

cmd_u5() {
  need_port "${1:-}"; need_cli
  port=$1; shift
  ucal=; uratio=
  while [ $# -gt 0 ]; do
    [ $# -ge 2 ] || die "option $1 needs a value"
    case $1 in
      --cal) numeric_arg --cal "$2"; ucal=$2;;
      --ratio) numeric_arg --ratio "$2"; uratio=$2;;
      *) die "unknown option: $1";;
    esac
    shift 2
  done
  expr='s/DBG("\[boot\] /DBG("[u5] volts="); DBGLN(rest, 3); &/'
  if [ -n "$ucal" ]; then
    expr="$expr
s/^\(static const float ADC_CAL *= *\)[0-9.]*f;/\1${ucal}f;/"
  fi
  if [ -n "$uratio" ]; then
    expr="$expr
s/^\(static const float DIVIDER_RATIO *= *\)[0-9.]*f;/\1${uratio}f;/"
  fi
  stage_main u5 "$expr" 'DBG("[u5] volts=");'
  if [ -n "$ucal" ]; then
    grep -q "^static const float ADC_CAL *= *${ucal}f;" "$STAGED/door_lock.ino" || die "ADC_CAL edit did not apply; nothing built"
  fi
  if [ -n "$uratio" ]; then
    grep -q "^static const float DIVIDER_RATIO *= *${uratio}f;" "$STAGED/door_lock.ino" || die "DIVIDER_RATIO edit did not apply; nothing built"
  fi
  used_cal=$(sed -n 's/^static const float ADC_CAL *= *\([0-9.]*\)f.*/\1/p' "$STAGED/door_lock.ino")
  used_ratio=$(sed -n 's/^static const float DIVIDER_RATIO *= *\([0-9.]*\)f.*/\1/p' "$STAGED/door_lock.ino")
  compile u5 "$STAGED"
  echo "NOTE: temporary build with ADC_CAL=$used_cal DIVIDER_RATIO=$used_ratio; prints '[u5] volts=' after every reset."
  echo "      Re-flash with 'flash-main' afterwards. Record these two numbers with the readings."
  upload u5 "$port" "TEMPORARY U5 firmware (ADC_CAL=$used_cal, DIVIDER_RATIO=$used_ratio, prints battery volts at boot)"
  echo "next: tools/bench.sh monitor $port   (press the board's EN/reset button for each reading)"
}

cmd_u6() {
  need_port "${1:-}"; need_cli
  need_source "$repo/tools/light_servo_bench/light_servo_bench.ino"
  cat <<'WARN'
WARNING: this bench sketch AUTO-CYCLES. The servo goes to 90 deg at power-up and
then presses (alternating A/B) every 4 s with no pause command. The only way to
stop it is to remove servo power or USB. Keep fingers and cables clear of the arm.
Serial commands: a, b (single press), + / - (swing +/-2 deg), r (report).
WARN
  compile bench "$repo/tools/light_servo_bench"
  upload bench "$1" "tools/light_servo_bench (bench only, not for installation)"
  echo "next: tools/bench.sh monitor $1"
}

# u5-calc CSV: the U5 arithmetic, no hardware. One row per supply point:
#   meter_pack_v,adc_pin_v,serial1,serial2,serial3
# (header and #-comment lines are skipped; exactly six rows at about
# 4.0/4.5/5.0/5.5/6.0/6.6 V). Per point the reading is the median of the three
# serial values. Default mode: ADC_CAL candidate = ADC_CAL_of_the_build x
# median over the six points of (meter / median reading) - a median of
# per-point ratios, not a least-squares fit. It is only a candidate: build it
# with 'u5 PORT --cal C', remeasure all six points, run again with --verify.
# --verify: PASS only if every remeasured |median reading - meter| <= 0.10 V.
cmd_u5_calc() {
  csv=${1:-}; [ -n "$csv" ] || die "usage: u5-calc CSV [--verify] [--cal C] [--ratio R] [--rtop OHM --rbot OHM]"
  # The packet pipes the exact bytes it hashed. Keep filenames out of awk's
  # arguments, where names like verify=0 would be variable assignments.
  if [ "$csv" = - ]; then
    [ -p /dev/stdin ] || die "expected piped CSV data"
  else
    [ -f "$csv" ] || die "no such file: $csv"
    exec <"$csv"
  fi
  shift
  src="$repo/firmware/door_lock.ino"
  need_source "$src"
  cal=$(sed -n 's/^static const float ADC_CAL *= *\([0-9.]*\)f.*/\1/p' "$src")
  ratio=$(sed -n 's/^static const float DIVIDER_RATIO *= *\([0-9.]*\)f.*/\1/p' "$src")
  rtop=; rbot=; verify=0
  while [ $# -gt 0 ]; do
    case $1 in
      --verify) verify=1; shift; continue;;
    esac
    [ $# -ge 2 ] || die "option $1 needs a value"
    case $1 in
      --cal) cal=$2;; --ratio) ratio=$2;; --rtop) rtop=$2;; --rbot) rbot=$2;;
      *) die "unknown option: $1";;
    esac
    shift 2
  done
  [ -n "$cal" ] && [ -n "$ratio" ] || die "could not read ADC_CAL/DIVIDER_RATIO from firmware; pass --cal and --ratio"
  awk -F, -v cal="$cal" -v ratio="$ratio" -v rtop="$rtop" -v rbot="$rbot" -v verify="$verify" '
    function abs(x) { return x < 0 ? -x : x }
    function isnum(x) { return x ~ /^([0-9]+\.?[0-9]*|\.[0-9]+)$/ }
    function median(a, n,   i, j, t, b) {
      for (i = 1; i <= n; i++) b[i] = a[i]
      for (i = 2; i <= n; i++) { t = b[i]; for (j = i - 1; j >= 1 && b[j] > t; j--) b[j + 1] = b[j]; b[j + 1] = t }
      return (n % 2) ? b[(n + 1) / 2] : (b[n / 2] + b[n / 2 + 1]) / 2
    }
    function fail(msg) { print "bench: error: " msg > "/dev/stderr"; bad = 1; exit 1 }
    BEGIN { split("4.0 4.5 5.0 5.5 6.0 6.6", nom, " ") }
    { gsub(/[ \t\r]/, "") }
    /^(#|$)/ { next }
    !isnum($1) && n == 0 { next }                      # header line
    {
      if (NF != 5) fail("line " NR ": need 5 columns meter_pack_v,adc_pin_v,serial1,serial2,serial3")
      for (k = 1; k <= 5; k++) if (!isnum($k) || $k + 0 <= 0) fail("line " NR ": column " k " is not a positive number: " $k)
      n++; m[n] = $1 + 0; p[n] = $2 + 0
      t[1] = $3 + 0; t[2] = $4 + 0; t[3] = $5 + 0
      s1[n] = t[1]; s2[n] = t[2]; s3[n] = t[3]
      r[n] = median(t, 3)
      lo = t[1]; hi = t[1]; for (k = 2; k <= 3; k++) { if (t[k] < lo) lo = t[k]; if (t[k] > hi) hi = t[k] }
      spread[n] = hi - lo
    }
    END {
      if (bad) exit 1
      if (n != 6) fail(sprintf("need exactly 6 points, found %d", n))
      for (i = 1; i <= n; i++) { ms[i] = m[i] }
      for (i = 1; i <= n; i++) { mn = i; for (j = i + 1; j <= n; j++) if (ms[j] < ms[mn]) mn = j; tmp = ms[i]; ms[i] = ms[mn]; ms[mn] = tmp }
      for (i = 1; i <= n; i++) if (abs(ms[i] - nom[i]) > 0.15) fail(sprintf("meter values must be the six points 4.0/4.5/5.0/5.5/6.0/6.6 V (within 0.15 V); %.3f is not near %s", ms[i], nom[i]))
      for (i = 1; i <= n; i++) { q[i] = m[i] / r[i]; dr[i] = m[i] / p[i]; if (p[i] > 3.3) high = 1; if (p[i] > 3.0) over = 1 }
      printf "mode: %s   build used DIVIDER_RATIO=%s ADC_CAL=%s\n", verify ? "VERIFY (remeasured points)" : "CANDIDATE (first measurement)", ratio, cal
      printf "%8s %7s %8s %8s %8s %8s %8s %9s\n", "meter_V", "pin_V", "read_1", "read_2", "read_3", "median", "error", "meter/med"
      for (i = 1; i <= n; i++) {
        e = r[i] - m[i]; if (abs(e) > maxe) maxe = abs(e)
        printf "%8.3f %7.3f %8.3f %8.3f %8.3f %8.3f %+8.3f %9.4f\n", m[i], p[i], s1[i], s2[i], s3[i], r[i], e, q[i]
      }
      qm = median(q, n); drm = median(dr, n)
      printf "median meter/pin ratio %.4f (design DIVIDER_RATIO 2.20)\n", drm
      if (high) print "STOP: pin voltage above 3.3 V on some point; check the divider and supply before continuing"
      else if (over) print "WARNING: pin voltage above 3.0 V on some point (design target is about 3.0 V at 6.6 V)"
      if (verify) {
        printf "max |error| %.3f V over the six remeasured points (pass line 0.10 V)\n", maxe
        print "residual = median reading - meter, per point; within/outside is against the existing +/-0.10 V line only."
        print "Assumptions: the meter value is taken as true, three serial values per point, no meter uncertainty added."
        print "Descriptive arithmetic only; it changes no criterion, and synthetic data never establishes a physical result."
        for (i = 1; i <= n; i++) printf "  %.3f V: residual %+.3f V (%s)\n", m[i], r[i] - m[i], (abs(r[i] - m[i]) <= 0.10 + 1e-9 ? "within" : "outside")
        ok = (maxe <= 0.10 + 1e-9 && !high)
        print (ok ? "RESULT: PASS (every remeasured point within 0.10 V)" : "RESULT: FAIL (a remeasured point is outside 0.10 V, or the pin is above 3.3 V; report the table)")
        exit (ok ? 0 : 3)
      }
      newcal = cal * qm
      printf "max |error| of this measurement %.3f V (informational, not a pass)\n", maxe
      printf "ADC_CAL candidate = %s x median of the six meter/median ratios (%.4f) = %.4f\n", cal, qm, newcal
      if (rtop != "" && rbot != "") {
        ar = (rtop + rbot) / rbot
        printf "measured divider ratio (Rtop+Rbot)/Rbot = %.4f; pin voltage at 6.6 V = %.3f V\n", ar, 6.6 / ar
        printf "if DIVIDER_RATIO %.4f is built instead, the matching ADC_CAL candidate is %.4f\n", ar, ratio * newcal / ar
      }
      print "NOT A PASS. Next: tools/bench.sh u5 PORT --cal " sprintf("%.4f", newcal) ", remeasure ALL six points, then u5-calc --verify."
      exit (high ? 4 : 0)
    }'
}

# monitor PORT: under BENCH_DRY_RUN=1 only print the command (the CLI is not
# run and the port is not opened); the port argument is still required.
cmd_monitor() {
  need_port "${1:-}"
  if [ "${BENCH_DRY_RUN:-}" = 1 ]; then
    find_cli
    printf 'dry run: %s monitor -p %s -c baudrate=115200\n' "${CLI:-arduino-cli}" "$1"
    return 0
  fi
  need_cli
  exec "$CLI" monitor -p "$1" -c baudrate=115200
}

# max_args N ARGS...: refuse stray arguments (e.g. 'u2 PORT --cal 1.0', where
# --cal would otherwise be silently ignored) before anything is built.
max_args() {
  n=$1; shift
  [ $# -le "$n" ] || die "$cmd takes $n argument(s), got $#: $*"
}

cmd=${1:-help}
[ $# -eq 0 ] || shift
case $cmd in
  doctor) max_args 0 "$@"; cmd_doctor;;
  u1) max_args 0 "$@"; cmd_u1;;
  ports) max_args 0 "$@"; need_cli; "$CLI" board list;;
  u2) max_args 1 "$@"; cmd_u2 "$@";;
  flash-main) max_args 1 "$@"; cmd_flash_main "$@";;
  u5) cmd_u5 "$@";;
  u5-calc) cmd_u5_calc "$@";;
  monitor) max_args 1 "$@"; cmd_monitor "$@";;
  u6) max_args 1 "$@"; cmd_u6 "$@";;
  help|-h|--help) usage;;
  *) usage >&2; die "unknown command: $cmd";;
esac
