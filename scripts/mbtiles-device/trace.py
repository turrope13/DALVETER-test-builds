#!/usr/bin/env python3
"""Internal emulator-only driver. Run against pinned candidate on a fresh isolated
API 35 AVD already booted, installed; uses Pillow oracle.py beside this script.
Requires an independently measured, per-capture debug-only camera witness,
see README. Never builds/installs an APK, clears app data, or modifies a phone.
"""
import argparse,json,math,re,sqlite3,subprocess,time,xml.etree.ElementTree as ET
from pathlib import Path
from oracle import require, png, tile_grid, compare

BOUNDS=r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]"
CANVAS=r"Офлайн-карта MBTiles\. Масштаб (\d+)\. Сохранённых точек в слое: 0; DV_RASTER_V1 x=([0-9.Ee+\-]+) y=([0-9.Ee+\-]+) w=(\d+) h=(\d+) fmt=([a-z0-9]+)"
PICKER="com.google.android.documentsui"
def bounds(n):
    m=re.fullmatch(BOUNDS,n.get("bounds",""))
    if not m: return None
    x,y,r,b=map(int,m.groups())
    return (x,y,r,b) if x<r and y<b else None

def matching(tree, package, label):
    return [n for n in tree.iter("node") if n.get("package")==package and bounds(n)
            and label in (n.get("text"),n.get("content-desc"))]

def canvas(tree,package):
    result=[]
    for n in tree.iter("node"):
        m=re.fullmatch(CANVAS,n.get("content-desc",""))
        if m and n.get("package")==package and bounds(n):
            rect=bounds(n)
            zoom,w,h=int(m[1]),int(m[4]),int(m[5])
            x,y=float(m[2]),float(m[3])
            require(0<=zoom<=19 and m[6]=="png","unknown zoom/format")
            require((w,h)==(rect[2]-rect[0],rect[3]-rect[1]) and 12<=w<=4096 and 12<=h<=4096,"Canvas clipped or mismatched")
            globe=256 << zoom
            require(math.isfinite(x) and math.isfinite(y) and 0<=x<globe and 0<=y<=globe,"invalid camera witness")
            result.append((rect,zoom,x,y))
    require(len(result)<=1, "ambiguous Canvas")
    return result[0] if result else None

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--serial",required=True)
    p.add_argument("--fixtures",required=True,type=Path)
    p.add_argument("--out",required=True,type=Path)
    p.add_argument("--package",required=True)
    a=p.parse_args()
    require(re.fullmatch(r"emulator-\d+",a.serial), "isolated emulator serial required")
    require(a.package == "ru.dikora.app.regionaldiagnostic", "pinned diagnostic package required")
    a.out.mkdir(exist_ok=False,parents=True)
    def adb(*args,timeout=15):
        return subprocess.check_output(["adb","-s",a.serial,*map(str,args)],timeout=timeout,stderr=subprocess.STDOUT)
    def sh(*args): return adb("shell",*args).decode().strip()
    require(sh("getprop","ro.kernel.qemu")=="1" and sh("getprop","ro.build.version.sdk")=="35","unexpected device")
    def tree():
        path="/sdcard/dv-raster.xml"
        sh("rm","-f",path)
        sh("uiautomator","dump",path)
        root=ET.fromstring(adb("exec-out","cat",path))
        if root.tag!="hierarchy" or not list(root.iter("node")):
            raise ET.ParseError("empty UI hierarchy")
        return root
    def poll(f,what,seconds=35):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            try:
                result=f()
            except (subprocess.SubprocessError, ET.ParseError):
                time.sleep(2)
                continue
            if result: return result
            time.sleep(.7)
        raise TimeoutError(what)
    def tap(n):
        x,y,r,b=bounds(n)
        sh("input","tap",(x+r)//2,(y+b)//2)
    def click(package,label,seconds=40,scroll=False):
        swipes=0
        def one():
            nonlocal swipes
            root=tree()
            parents={child:parent for parent in root.iter() for child in parent}
            candidates=[]
            for n in matching(root,package,label):
                while n is not None and n.get("package")==package:
                    if n.get("clickable")=="true" and n.get("enabled")=="true" and bounds(n):
                        candidates.append(n)
                        break
                    n=parents.get(n)
            require(len({bounds(n) for n in candidates})<=1,"ambiguous "+label)
            if candidates: return candidates[0]
            if scroll and swipes<7:
                sh("input","swipe",535,1960,535,1000,380)
                swipes+=1
                time.sleep(1)
        tap(poll(one,label,seconds))
    def off(label):
        def check():
            values=[sh("settings","get","global",key) for key in ("airplane_mode_on","wifi_on","mobile_data")]
            no_net=any(line.strip()=="Active default network: none" for line in sh("dumpsys","connectivity").splitlines())
            (a.out/(label+"-offline.json")).write_text(json.dumps({"settings":values,"no_active_default":no_net}))
            return values[:2]==["1","0"] and no_net
        poll(check,"network still active",42)
    def launch():
        require("Status: ok" in sh("am","start","-W","-n",a.package+"/ru.dikora.app.MainActivity"),"cannot launch")
    def snap(name,r):
        a.out.joinpath(name+".xml").write_bytes(ET.tostring(r,encoding="utf-8"))
        path=a.out/(name+".png")
        path.write_bytes(adb("exec-out","screencap","-p"))
        png(path)
        return path
    sh("cmd","connectivity","airplane-mode","enable")
    sh("svc","wifi","disable")
    sh("svc","data","disable")
    off("initial")
    names=("uelen-roads-pilot.mbtiles","anadyr-roads-pilot.mbtiles")
    for name in names:
        local=a.fixtures/name
        require(local.is_file() and local.stat().st_size <= 1024*1024,"fixture unavailable/too large")
        adb("push",local,"/sdcard/Download/"+name,timeout=30)
    launch()
    poll(lambda:(r if matching(r,a.package,"DALVETER") or matching(r,a.package,"Выбрать регион") else None) if (r:=tree()) is not None else None,"Welcome",100)
    click(a.package,"Выбрать регион",seconds=85,scroll=True)
    poll(lambda:matching(tree(),a.package,"Поиск региона"),"region field")
    typed=adb("shell","am","instrument","-w","ru.dalveter.probe/.SearchInput",timeout=40)
    require(b"UNICODE_QUERY_SET" in typed and b"INSTRUMENTATION_CODE: -1" in typed,"region input failed")
    click(a.package,"Калининградская область")
    poll(lambda:(r if matching(r,a.package,"Калининградская область") and
         not matching(r,a.package,"Поиск региона") else None) if (r:=tree()) is not None else None,"region saved")
    click(a.package,"Продолжить как гость",seconds=60,scroll=True)
    def map_tab():
        ns=matching(tree(),a.package,"Карта")
        return max(ns,key=lambda n:bounds(n)[3]) if ns else None
    def open_raster(name,phase):
        tap(poll(map_tab,"bottom map tab"))
        poll(lambda:matching(tree(),a.package,"Карты и офлайн"),"map header")
        require(canvas(tree(),a.package) is None,"raster already open")
        blank=snap(phase+"-blank",tree())
        click(a.package,"Карты и офлайн")
        click(a.package,"Открыть MBTiles офлайн")
        # A fresh Downloads chooser may open in Recent. User names are ASCII;
        # use the drawer if this exact file is not visibly selectable.
        r=poll(lambda: (v if any(n.get("package")==PICKER for n in v.iter("node")) else None) if (v:=tree()) is not None else None,"system DocumentsUI")
        if not matching(r,PICKER,name):
            click(PICKER,"Show roots")
            click(PICKER,"Downloads")
        click(PICKER,name)
        def ready():
            r=tree()
            result=canvas(r,a.package)
            if result:
                require(result[1]==13,"z13 not selected; do not infer camera from approximate center")
                return r,result
        frames=[]
        for i in range(2):
            r,observed=poll(ready,"local MBTiles Canvas and camera witness")
            crop,z,x,y=observed
            if i==0: first=observed
            require(observed==first,"Canvas/camera moved between frames")
            frames.append(snap(phase+f"-frame-{i}",r))
            require(canvas(tree(),a.package)==observed,"Canvas/camera changed during screencap")
            time.sleep(2)
        return blank,frames,crop,z,x,y
    for name in names:
        ident=name.split("-")[0]
        prev=None
        for seq in ("before","after"):
            phase=ident+"-"+seq
            blank,frames,crop,z,x,y=open_raster(name,phase)
            w,h=crop[2]-crop[0],crop[3]-crop[1]
            grids=[]
            for filename in (name,next(n for n in names if n!=name)):
                db=sqlite3.connect((a.fixtures/filename).resolve().as_uri()+"?mode=ro",uri=True)
                try: grids.append(tile_grid(db,z,None,w,h,pixel_center=(x,y)))
                finally: db.close()
            evidence=compare(*grids,*(png(f).crop(crop) for f in (*frames,blank)),{(42,81,57)})
            a.out.joinpath(phase+"-metadata.json").write_text(json.dumps(
                {"bounds":crop,"zoom":z,"fixture":name,"pixel_center":[x,y],"status":"PIXEL_MATCH",**evidence},
                indent=2))
            off(phase)
            pid=sh("pidof",a.package)
            require(pid and pid!=prev,"new app process not proven")
            if seq=="before":
                prev=pid
                sh("am","force-stop",a.package)
                poll(lambda: subprocess.run(
                      ["adb","-s",a.serial,"shell","pidof",a.package],
                      capture_output=True,timeout=10).returncode==1,"pid still running")
                launch()
            else:
                click(a.package,"Закрыть MBTiles")
                sh("am","force-stop",a.package)
                launch()
    print("PASS: four SAF captures matched exact offline road pixels, with camera witness and cold-reopen controls.")

if __name__=="__main__":
    main()

