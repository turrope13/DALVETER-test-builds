#!/usr/bin/env python3
"""Internal clean-AVD Qwen UI smoke. No network calls, no screenshots/prompt output."""
import json
import re
import subprocess
import sys
import time
from pathlib import Path
from xml.etree import ElementTree as ET

PKG = "ru.dikora.app.weatherpilot"
PROMPT = "Объясни по-русски разницу между спиннингом и поплавочной удочкой"
ATTRIBUTION = "Ответ локальной нейросети Qwen2.5 с контекстом Core 3.0"
HEADER = "DALVETER AI · Qwen2.5 (On-Device)"
NO_SUCCESS = ("нейросеть недоступна", "без нейросетевой генерации", "недостаточно свободной оперативной памяти")

def adb(*args, timeout=13):
    p = subprocess.run(["adb", *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
    if p.returncode:
        raise AssertionError(f"ADB operation failed: {args[0]} rc={p.returncode}")
    return p.stdout

def hierarchy():
    adb("shell", "uiautomator", "dump", "/sdcard/dv-qwen-diag.xml")
    xml = adb("exec-out", "cat", "/sdcard/dv-qwen-diag.xml")
    return ET.fromstring(xml[xml.index(b"<hierarchy"):])

def value(node):
    return node.get("text") or node.get("content-desc", "")

def nodes(tree):
    return [n for n in tree.iter("node") if n.get("package")==PKG and n.get("visible-to-user") != "false"]

def find(tree, labels):
    return next((n for n in nodes(tree) if value(n) in labels and n.get("enabled") != "false"), None)

def ready(tree):
    return any(ATTRIBUTION in value(n) for n in nodes(tree))

def response(tree):
    vals = [value(n) for n in nodes(tree)]
    if not any(ATTRIBUTION in text for text in vals) or HEADER not in vals:
        return None
    parents = {child: parent for parent in tree.iter() for child in parent}
    marker = next(n for n in nodes(tree) if value(n)==HEADER)
    scope = marker
    for _ in range(5):
        scope = parents.get(scope)
        if scope is None or scope.tag == "hierarchy":
            break
        texts = [value(n) for n in nodes(scope)]
        if any(ATTRIBUTION in t for t in texts):
            choices = [t for t in texts if len(t) >= 24 and t not in (HEADER, PROMPT) and
                       ATTRIBUTION not in t and not any(b in t.lower() for b in NO_SUCCESS) and
                       any(word in t.lower() for word in ("спиннинг","поплав","удоч","приманк","ловл"))]
            return max(map(len, choices), default=0) or None
    return None

def wait(predicate, seconds, stage):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            actual = predicate(hierarchy())
            if actual:
                return actual
        except (ET.ParseError, ValueError, subprocess.TimeoutExpired, AssertionError):
            pass
        time.sleep(1)
    raise AssertionError(f"Timed out: {stage}")

def point(n):
    bounds = [int(x) for x in re.findall(r"\d+", n.get("bounds",""))]
    if len(bounds) != 4 or bounds[2] <= bounds[0] or bounds[3] <= bounds[1]:
        raise AssertionError("Invalid UI bounds")
    return tuple(str((bounds[i]+bounds[i+2])//2) for i in (0,1))

def tap(*labels):
    adb("shell", "input", "tap", *point(wait(lambda r: find(r,labels), 20, "/".join(labels))))

def tap_welcome(label):
    for attempt in range(7):
        r=hierarchy()
        node=find(r,(label,))
        if node is not None:
            adb("shell","input","tap",*point(node))
            return
        if attempt < 6:
            adb("shell","input","swipe","535","1960","535","1000","380")
            time.sleep(1)
    raise AssertionError("Welcome control not visible after bounded scrolling: " + label)

def type_unicode(query):
    import shlex
    command = "am instrument -w -e query " + shlex.quote(query) + " ru.dalveter.probe/.SearchInput"
    out = adb("shell", command, timeout=40)
    assert b"UNICODE_QUERY_SET" in out and b"INSTRUMENTATION_CODE: -1" in out, "Unicode probe did not insert query"

def offline():
    switches = all(adb("shell","settings","get","global",key).strip() == want
                   for key, want in (("airplane_mode_on",b"1"),("wifi_on",b"0")))
    state = adb("shell","dumpsys","connectivity",timeout=20).decode(errors="replace")
    # mobile_data is a persisted preference, not the route. Same condition as the
    # already verified Android35 offline map run; assert there is no default.
    return switches and bool(re.search(r"^\s*Active default network:[ \t]*(?:none|null)[ \t]*$",state,re.M|re.I))

def stop_network():
    adb("shell","cmd","connectivity","airplane-mode","enable")
    adb("shell","svc","wifi","disable")
    adb("shell","svc","data","disable")
    end=time.monotonic()+42
    while time.monotonic()<end:
        if offline(): return
        time.sleep(2)
    raise AssertionError("Android active default network not demonstrably absent")

def open_assistant():
    def find_with_scroll(labels):
        for attempt in range(7):
            node=find(hierarchy(),labels)
            if node is not None: return node
            if attempt < 6:
                adb("shell","input","swipe","535","1960","535","1060","380")
                time.sleep(.6)
        raise AssertionError("Home shortcut not visible: " + labels[0])
    ai=("ИИ-помощник",)
    node=find(hierarchy(),ai)
    if node is None:
        expanded=("Свернуть инструменты",)
        try:
            state=find_with_scroll(("Все инструменты",*expanded))
            if value(state)!="Свернуть инструменты":
                adb("shell","input","tap",*point(state))
        except AssertionError:
            raise AssertionError("Home tools control not reachable")
        node=find_with_scroll(ai)
    adb("shell","input","tap",*point(node))

def select_local():
    tree = wait(lambda r:r if find(r,("Только локальный AI (100% офлайн)",)) is not None else None,20,"provider controls")
    target = find(tree,("Только локальный AI (100% офлайн)",))
    target_y = int(point(target)[1])
    radios = [n for n in nodes(tree) if "RadioButton" in n.get("class","") or n.get("checkable")=="true"]
    same_row = [n for n in radios if abs(int(point(n)[1])-target_y)<=30]
    assert len(same_row)==1, "Could not uniquely resolve the local provider radio"
    radio = same_row[0]
    adb("shell","input","tap",*point(radio))
    wait(lambda r:any(n.get("checked")=="true" and abs(int(point(n)[1])-target_y)<=30
                        for n in nodes(r) if n.get("checkable")=="true"),15,"local provider checked")

def main(stage):
    out = Path("evidence"); out.mkdir(exist_ok=True)
    evidence = {"stage":stage,"result":"FAIL","ui_download_tested":False}
    current = "offline"
    try:
        assert adb("shell","getprop","ro.kernel.qemu").strip()==b"1"
        assert adb("shell","getprop","ro.build.version.sdk").strip()==b"35"
        assert adb("shell","getprop","ro.product.cpu.abi").strip()==b"x86_64"
        stop_network()
        current = "launch"
        assert b"Status: ok" in adb("shell","am","start","-W","-n",PKG+"/ru.dikora.app.MainActivity",timeout=35)
        if stage == "before":
            current = "guest"
            wait(lambda r:any("DALVETER" in value(n) or "Выбрать регион" in value(n) for n in nodes(r)),
                 100,"welcome")
            tap_welcome("Выбрать регион")
            wait(lambda r:find(r,("Поиск региона",)) is not None,25,"region search")
            type_unicode("калининград")
            tap_welcome("Калининградская область")
            wait(lambda r:(find(r,("Калининградская область",)) is not None
                           and find(r,("Поиск региона",)) is None),30,"region saved in welcome")
            tap_welcome("Продолжить как гость")
            wait(lambda r:find(r,("Карта",)) is not None,65,"guest Home")
        current = "assistant"
        open_assistant()
        wait(lambda r:find(r,("Отправить",)) is not None or any(value(n).startswith("Вопрос ·") for n in nodes(r)),25,"assistant composer")
        assert not ready(hierarchy()), "Premature local model attribution before sending"
        if stage == "before":
            current = "empty-model"
            tap("Настроить локальную модель Qwen")
            wait(lambda r:find(r,("Установить Qwen (491 МБ)",)) is not None,22,"explicit Qwen install affordance")
            assert not ready(hierarchy()), "Premature local model attribution in setup"
            adb("shell","input","keyevent","4")
            evidence["result"]="PASS_NO_PREMATURE_ATTRIBUTION"
            return
        current = "provider"
        tap("🧠 Авто (Core 3.0)","⚡ On-Device")
        select_local()
        tap("Сохранить","Готово")
        wait(lambda r:find(r,("⚡ On-Device",)) is not None,20,"local assistant mode")
        current = "generation"
        type_unicode(PROMPT)
        tap("Отправить")
        count = wait(response,150,"actual verified Qwen reply")
        assert offline(), "Network isolation changed during generation"
        evidence.update(result="PASS_NATIVE_OFFLINE_GENERATION", response_characters=count, offline_after=True)
    finally:
        # Last-screen labels aid UI selector triage. The fixture has no personal data;
        # avoid recording any generated output or query text.
        if current in ("launch","guest","assistant") and evidence["result"]=="FAIL":
            try:
                allowed = {"Выбрать регион","Поиск региона","Калининградская область",
                           "Продолжить как гость","Карта","Все инструменты","ИИ-помощник"}
                evidence["visible_known_controls"] = sorted({value(n) for n in nodes(hierarchy())} & allowed)
            except Exception:
                pass
        evidence["last_stage"]=current
        (out/f"qwen-{stage}.json").write_text(json.dumps(evidence, indent=2)+"\n")

if __name__ == "__main__":
    assert len(sys.argv)==2 and sys.argv[1] in ("before","after")
    main(sys.argv[1])
