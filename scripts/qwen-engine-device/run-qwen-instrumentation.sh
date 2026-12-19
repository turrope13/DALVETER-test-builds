#!/usr/bin/env bash
# Appropriate only on a fresh isolated AVD with official, fixture-staged model.
set -euo pipefail
out=${1:-evidence}
mkdir -p "$out"
receipt="$out/qwen-inference.txt"
pkg=ru.dikora.app.weatherpilot
test_pkg="$pkg.test"
component="$test_pkg/ru.dalveter.qwenprobe.QwenOfflineInstrumentation"
adb shell cmd connectivity airplane-mode enable
adb shell svc wifi disable
adb shell svc data disable
adb shell am force-stop "$pkg"
adb shell settings get global airplane_mode_on | tr -d '\r' | grep -Fx 1
if ! timeout 240 adb shell am instrument -w "$component" | tr -d '\r' > "$receipt.raw"; then
  printf 'result=FAIL_INSTRUMENTATION_TRANSPORT\n' > "$receipt"
  rm -f "$receipt.raw"
  exit 1
fi
grep -E '^(INSTRUMENTATION_RESULT: (result|stage|provider|model_sha256|inference_ms|elapsed_ms|russian_word_count)=|INSTRUMENTATION_CODE: )' "$receipt.raw" > "$receipt" || true
rm -f "$receipt.raw"
grep -Fx 'INSTRUMENTATION_RESULT: result=PASS_NATIVE_OFFLINE_GENERATION' "$receipt"
grep -Fx 'INSTRUMENTATION_RESULT: provider=LocalLlmProvider/llama.cpp' "$receipt"
grep -Fx 'INSTRUMENTATION_RESULT: model_sha256=74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db' "$receipt"
grep -Fx 'INSTRUMENTATION_CODE: -1' "$receipt"
