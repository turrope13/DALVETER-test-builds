#!/usr/bin/env python3
"""Prove a single app-started model download; never stage data or alter app settings."""
import argparse
import re
import subprocess
import time
import xml.etree.ElementTree as ET
from pathlib import Path

MODEL = "files/ai_models/qwen2.5-0.5b-instruct-q4.gguf"
HASH = "74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db"
READY = "✓ Модель Qwen2.5 успешно загружена и верифицирована!"

def tap_targets(root, pkg, label):
    result = set()
    def walk(node, clickable=None):
        if node.get("package")==pkg and node.get("clickable")=="true" and node.get("enabled")=="true":
            clickable = node
        if node.get("package")==pkg and label in (node.get("text"),node.get("content-desc")) and clickable is not None:
            m=re.fullmatch(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]",clickable.get("bounds",""))
            if m:
                a,b,c,d=map(int,m.groups())
                if a<c and b<d: result.add(((a+c)//2,(b+d)//2))
        for child in node: walk(child,clickable)
    walk(root)
    return result

def run(serial,pkg,out):
    if not re.fullmatch(r"emulator-\d+",serial) or pkg!="ru.dikora.app.chukotkapilot":
        raise RuntimeError("Only the designated disposable AVD and debug app are allowed")
    out.mkdir(parents=True,exist_ok=False)
    stage="starting"
    pid=None
    after_tap=False
    def adb(*args,timeout=22):
        return subprocess.check_output(["adb","-s",serial,*args],timeout=timeout,stderr=subprocess.STDOUT).decode("utf-8").strip()
    def sh(*args,timeout=22): return adb("shell",*args,timeout=timeout)
    def process_id():
        try: return sh("pidof",pkg)
        except subprocess.CalledProcessError: return ""
    def ui():
        dst="/data/local/tmp/dv-model-probe.xml"
        sh("uiautomator","dump",dst)
        return ET.fromstring(adb("exec-out","cat",dst))
    def poll(fn,seconds,why):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            try: result=fn(ui())
            except (subprocess.CalledProcessError,subprocess.TimeoutExpired,ET.ParseError): result=None
            if result: return result
            time.sleep(2)
        raise AssertionError(why)
    def find(root,label):
        choices=tap_targets(root,pkg,label)
        if len(choices)>1: raise AssertionError("ambiguous app control: "+label)
        return next(iter(choices)) if choices else None
    def click(label):
        x,y=poll(lambda root:find(root,label),30,"app control not found: "+label)
        sh("input","tap",str(x),str(y))
    def shown(root,label):
        return any(n.get("package")==pkg and n.get("text")==label for n in root.iter("node"))
    def get_install_button(target):
        for i in range(5):
            root=ui()
            option=find(root,target)
            if option:
                sh("input","tap",str(option[0]),str(option[1]))
                return
            if i<4:
                sh("input","swipe","535","1290","535","920","360")
                time.sleep(0.7)
        raise AssertionError("Qwen install button not visible in setup dialog after scrolling")
    try:
        if sh("getprop","ro.kernel.qemu")!="1" or sh("getprop","ro.build.version.sdk")!="35":
            raise RuntimeError("Wrong Android environment")
        # No model has been copied into this install. An inaccessible application is NOT an empty one.
        listing=sh("run-as",pkg,"sh","-c","'if test -e "+MODEL+"; then echo present; else echo absent; fi'")
        if listing!="absent": raise AssertionError("Model not proved absent before the UI action")
        stage="guest"
        sh("am","start","-W","-n",pkg+"/ru.dikora.app.MainActivity",timeout=30)
        click("Продолжить как гость")
        stage="drawer"
        click("Открыть меню")
        click("ИИ-помощник")
        stage="setup dialog"
        click("Настроить локальную модель Qwen")
        t=poll(lambda t:t if shown(t,"Локальная модель Qwen") else None,20,"Qwen setup dialog did not open")
        (out/"before-install.xml").write_bytes(ET.tostring(t,encoding="utf-8"))
        stage="wifi-only UI action"
        if sh("settings","get","global","wifi_on")!="1":
            raise AssertionError("Arguably metered fallback was not authorized")
        pid=process_id()
        if not re.fullmatch(r"\d+",pid): raise AssertionError("App PID missing before install tap")
        stage="install tap"
        get_install_button("Установить Qwen (491 МБ)")
        after_tap=True
        stage="waiting for verified candidate"
        frame=0
        def capture(root):
            nonlocal frame
            if frame<3:
                (out/f"after-tap-{frame}.xml").write_bytes(ET.tostring(root,encoding="utf-8"))
            frame+=1
            if process_id()!=pid:
                raise AssertionError("App process exited or restarted after install tap")
            from_app=[n for n in root.iter("node") if n.get("package")==pkg]
            if not from_app:
                raise AssertionError("App lost foreground after install tap")
            if shown(root,READY): return root
            for n in from_app:
                msg=n.get("text","")
                if msg.startswith(("Не удалось загрузить","Загрузка доступна только","Эта сборка не поддерживает","Устройство не подключено")):
                    raise AssertionError("App reported a download precondition or error; see UI evidence")
            return None
        t=poll(capture,420,"App did not confirm a verified download")
        (out/"installed.xml").write_bytes(ET.tostring(t,encoding="utf-8"))
        stage="file integrity"
        size=sh("run-as",pkg,"stat","-c","%s",MODEL)
        digest=sh("run-as",pkg,"sha256sum",MODEL,timeout=120).split()[0]
        if size!="491400032" or digest!=HASH: raise AssertionError("Persisted file does not match the pinned model")
        (out/"result.txt").write_text(f"PASS_APP_DOWNLOAD\nsize={size}\nsha256={digest}\n")
    except Exception:
        (out/"result.txt").write_text("FAIL_STAGE: "+stage+"\n")
        try: (out/"last-ui.xml").write_bytes(ET.tostring(ui(),encoding="utf-8"))
        except (subprocess.SubprocessError,ET.ParseError): pass
        if after_tap:
            (out/"process.txt").write_text(f"initial_pid={pid}\nfinal_pid={process_id()}\n")
            if pid:
                try:
                    crash=sh("logcat","-b","crash","-d",f"--pid={pid}","-t","180",timeout=8)
                    # Disposable guest app only; include AndroidRuntime records, not network logs.
                    rows=[line for line in crash.splitlines() if "AndroidRuntime" in line]
                    (out/"app-crash.txt").write_text("\n".join(rows[-120:])+"\n")
                except subprocess.SubprocessError:
                    pass
        raise

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--serial",required=True)
    p.add_argument("--pkg",required=True)
    p.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    run(a.serial,a.pkg,a.out)
