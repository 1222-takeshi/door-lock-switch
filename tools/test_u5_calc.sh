#!/bin/sh
# Synthetic checks of 'tools/bench.sh u5-calc' (no hardware, no toolchain).
# Expected exit codes: candidate 0, verify-pass 0, verify-fail 3, bad input 1.
set -u
here=$(cd "$(dirname "$0")" && pwd)
b="$here/bench.sh"; s="$here/samples"
fails=0
expect() { # WANT DESC cmd...
  want=$1; desc=$2; shift 2
  "$@" >/dev/null 2>&1; rc=$?
  if [ "$rc" -eq "$want" ]; then echo "ok   $desc"; else echo "FAIL $desc (rc=$rc, want $want)"; fails=$((fails+1)); fi
}
tmp=$(mktemp -d "${TMPDIR:-/tmp}/u5t.XXXXXX"); trap 'rm -rf "$tmp"' EXIT
head -n 6 "$s/u5_verify_pass.csv" >"$tmp/five.csv"
sed 's/^4.50,/4.90,/' "$s/u5_verify_pass.csv" >"$tmp/offpoint.csv"
sed 's/^6.60,3.000/6.60,3.400/' "$s/u5_verify_pass.csv" >"$tmp/pinhigh.csv"
sed 's/^5.00,2.273,4.98,4.99,4.97/5.00,2.273,4.98,4.99/' "$s/u5_verify_pass.csv" >"$tmp/short.csv"
expect 0 "candidate from first measurement" "$b" u5-calc "$s/u5_initial.csv"
expect 0 "verify pass" "$b" u5-calc "$s/u5_verify_pass.csv" --verify --cal 1.0638
expect 3 "verify fail (0.13 V point)" "$b" u5-calc "$s/u5_verify_fail.csv" --verify --cal 1.0638
cp "$s/u5_verify_fail.csv" "$tmp/verify=0"
check_filename() (cd "$tmp" && "$b" u5-calc verify=0 --verify <"$s/u5_verify_pass.csv")
expect 3 "CSV filename cannot override verify mode" check_filename
expect 1 "five points rejected" "$b" u5-calc "$tmp/five.csv" --verify
expect 1 "off-nominal point rejected" "$b" u5-calc "$tmp/offpoint.csv" --verify
expect 1 "short row rejected" "$b" u5-calc "$tmp/short.csv" --verify
expect 3 "pin above 3.3 V fails verify" "$b" u5-calc "$tmp/pinhigh.csv" --verify
expect 4 "pin above 3.3 V stops candidate" "$b" u5-calc "$tmp/pinhigh.csv"
"$b" u5-calc "$s/u5_verify_fail.csv" --verify --cal 1.0638 2>&1 | grep -q '6.600 V: residual -0.130 V (outside)' && echo "ok   verify residual lines" || { echo "FAIL verify residual lines"; fails=$((fails+1)); }
"$b" u5-calc "$s/u5_verify_pass.csv" --verify --cal 1.0638 2>&1 | grep -q 'no meter uncertainty added' && echo "ok   verify assumptions" || { echo "FAIL verify assumptions"; fails=$((fails+1)); }
# the candidate must come out near 1.0638 for the synthetic data
"$b" u5-calc "$s/u5_initial.csv" | grep -q 'candidate = .* = 1\.063[78]' && echo "ok   candidate value" || { echo "FAIL candidate value"; fails=$((fails+1)); }
[ "$fails" -eq 0 ] && echo "all u5-calc checks passed" || { echo "$fails check(s) failed"; exit 1; }
