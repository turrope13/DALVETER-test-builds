#!/usr/bin/env python3
"""Patch only the disposable overlay. Called from the exact already-staged checkout."""
import shutil
import sys
from pathlib import Path
src = Path(sys.argv[1])
p = Path("app/build.gradle.kts")
target = Path("app/src/androidTest/java/ru/dalveter/qwenprobe/QwenOfflineInstrumentation.kt")
text = p.read_text()
suffix = 'applicationIdSuffix = ".weatherpilot"'
assert text.count(suffix)==1, "wrong target debug package"
marker = '    defaultConfig {\n'
assert text.count(marker)==1 and "testInstrumentationRunner" not in text and not target.exists()
test = '''        testApplicationId = "ru.dikora.app.weatherpilot.test"
        testInstrumentationRunner = "ru.dalveter.qwenprobe.QwenOfflineInstrumentation"
'''
target.parent.mkdir(parents=True, exist_ok=True)
shutil.copyfile(src, target)
p.write_text(text.replace(marker, marker+test, 1))
