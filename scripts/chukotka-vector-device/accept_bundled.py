#!/usr/bin/env python3
"""Read/click an already booted, installed, fresh private AVD; never build/install/clear."""
import argparse, io, json, re, shlex, subprocess, time
from pathlib import Path
from xml.etree import ElementTree as ET
import numpy as np
from PIL import Image

PKG = "ru.dikora.app.chukotkapilot"
TOGGLE = "DV test · переключить слой"
OVERVIEW = "Обзор · не для навигации · Natural Earth"
AREAS = (
    ("anadyr-b9f78fa3b7d7", "Анадырь", 64.734, 177.518),
    ("provideniya-962e24315876", "Провидения", 64.423, -173.225),
    ("uelen-cb528445d595", "Уэлен", 66.159, -169.810),
)
REGION = "Чукотский автономный округ"
WITNESS = re.compile(r"DV_MF_V1 id=debug-chukotka-([a-z0-9-]+) visible=(true|false) z=(\d+) lat=([-\d.]+) lon=([-\d.]+) rotation=([-\d.]+)")
RECT = re.compile(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]")
BLOCKED = ("documentsui", "permissioncontroller", "resolveractivity")
SCREEN = (1080, 2400)
CROP_HEIGHT = 825  # exact 300 dp at 440 dpi, reject partially visible native map ROI
STAGES = ("on-1", "off", "on-2")


def require(ok, reason):
    if not ok:
        raise AssertionError(reason)


def parse_hierarchy(raw):
    # The adb shell can append a status line; only parse one entire hierarchy block.
    head,tail = raw.find(b"<hierarchy"),raw.rfind(b"</hierarchy>")
    require(head >= 0 and tail >= head, "missing complete UIAutomator XML")
    return ET.fromstring(raw[head:tail+len(b"</hierarchy>")])


def box(n):
    m = RECT.fullmatch(n.get("bounds",""))
    if not m:
        return None
    x,y,r,b = map(int,m.groups())
    return (x,y,r,b) if 0 <= x < r <= SCREEN[0] and 0 <= y < b <= SCREEN[1] else None


def app_nodes(tree):
    return [n for n in tree.iter("node") if n.get("package")==PKG and box(n)
            and n.get("visible-to-user")!="false"]


def text(n):
    return n.get("text") or n.get("content-desc", "")


def visible(tree, label):
    return any(text(n) == label for n in app_nodes(tree))


def clickables(tree, label):
    parents = {child:parent for parent in tree.iter() for child in parent}
    out = {}
    for n in app_nodes(tree):
        if text(n)!=label or n.get("enabled")=="false":
            continue
        node=n
        while node is not None and node.get("package")==PKG:
            r=box(node)
            if r and node.get("enabled")!="false" and node.get("clickable")=="true":
                out[r]=node
                break
            node=parents.get(node)
    return list(out)


def require_no_prompt(tree):
    require(not any(any(blocked in n.get("package","").lower() for blocked in BLOCKED)
                for n in tree.iter("node")), "a permission, system picker or resolver appeared")


def intersect(a,b):
    return min(a[2],b[2]) > max(a[0],b[0]) and min(a[3],b[3]) > max(a[1],b[1])


def witness(tree, area, wanted):
    info, title, lat, lon = area
    require_no_prompt(tree)
    ns=app_nodes(tree)
    observed = [(WITNESS.fullmatch(text(n)),box(n)) for n in ns if WITNESS.fullmatch(text(n))]
    require(len(observed)<=1,"ambiguous native map witness")
    if not observed:
        return None
    m,rect=observed[0]
    got = (int(m[3]), float(m[4]),float(m[5]),float(m[6]))
    require(m[1]==info,"witness picked a different local asset")
    require(got[0]==16 and abs(got[1]-lat)<1e-5 and abs(got[2]-lon)<1e-5
            and abs(got[3])<1e-3,"wrong camera or rotation")
    if (m[2]=="true")!=wanted or rect[3]-rect[1]!=CROP_HEIGHT:
        return None
    require(rect[2]-rect[0]>=800,"native crop too narrow or clipped")
    forbidden=("Подробный слой недоступен","Открываем карту движком Mapsforge…","Открываем заголовок карты…",
                "Текущая область просмотра вне покрытия этой карты.")
    require(not any(text(n) in forbidden for n in ns),"overlay/error is present")
    if not visible(tree,title+" · дороги на тестовом участке") or not any(
        "OpenStreetMap contributors" in text(n) and "ODbL 1.0" in text(n) for n in ns
    ): return None
    for n in ns:
        if WITNESS.fullmatch(text(n)) or not box(n):
            continue
        require(not (text(n) and intersect(rect,box(n))),"text/overlay intersects native map crop")
    require(not any(n.get("package") not in (PKG,"", "android", "com.android.systemui")
                    and box(n) and intersect(rect,box(n)) for n in tree.iter("node")), "another app/IME intersects map")
    return (rect,got)


def to_image(raw):
    im=Image.open(io.BytesIO(raw))
    require(im.size==SCREEN,"unexpected screenshot dimensions")
    return im.convert("RGB")


def visual_oracle(on1, off, on2):
    # Also tolerate a whole uniform background-value change when the layer is hidden.
    a,b,c=(np.asarray(im.convert("RGB")).astype(np.int16) for im in (on1,off,on2))
    require(a.shape==b.shape==c.shape and min(a.shape[:2])>=180, "different/small crop")
    require(np.array_equal(a,c),"visible road layer did not restore pixel-identically")
    changed=np.max(np.abs(a-b),axis=2)>=12
    def edges(im):
        e=np.zeros(im.shape[:2],dtype=bool)
        e[:,1:] |= np.max(np.abs(im[:,1:]-im[:,:-1]),axis=2)>=13
        e[1:,:] |= np.max(np.abs(im[1:,:]-im[:-1,:]),axis=2)>=13
        return e
    road = edges(a) & ~edges(b)
    road &= changed
    road[:8,:]=False; road[-8:,:]=False; road[:,:8]=False; road[:,-8:]=False
    ys,xs=np.where(road)
    require(len(ys)>=64,"blank or insufficient actual new contrast edges")
    h,w=road.shape
    cells={(int(x)*6//w,int(y)*6//h) for x,y in zip(xs,ys)}
    require(int(np.ptp(xs))>=w*.12 and int(np.ptp(ys))>=h*.12 and len(cells)>=4,
            "small local text/icon/overlay, not spatially distributed road content")
    return {"new_contrast_edge_pixels":len(ys),"occupied_grid_cells":len(cells),
            "crop_width":w,"crop_height":h,"visible_restore_exact":True}


def run(args):
    require(args.disposable and re.fullmatch(r"emulator-\d+", args.serial), "private disposable emulator required")
    args.out.mkdir(parents=True,exist_ok=False)
    result={"result":"FAIL","last_stage":"setup","areas":[],"cold_restart":"NOT_RUN","outside":"NOT_RUN"}
    def a(*parts, timeout=16):
        return subprocess.check_output(["adb","-s",args.serial,*map(str,parts)], timeout=timeout, stderr=subprocess.STDOUT)
    def sh(*parts, timeout=16):
        return a("shell",*parts,timeout=timeout).decode(errors="replace").strip()
    def xml():
        sh("uiautomator","dump","/data/local/tmp/dv-mf-acceptance.xml")
        return parse_hierarchy(a("exec-out","cat","/data/local/tmp/dv-mf-acceptance.xml"))
    def poll(predicate, description, tries=8):
        for _ in range(tries):
            try:
                state=xml()
            except (subprocess.TimeoutExpired,subprocess.CalledProcessError,ET.ParseError):
                time.sleep(.5); continue
            require_no_prompt(state)
            r=predicate(state)
            if r:
                return r
            time.sleep(.5)
        raise AssertionError("bounded wait failed: "+description)
    def tap(rect):
        sh("input","tap",(rect[0]+rect[2])//2,(rect[1]+rect[3])//2)
    def click(label, swipes=0, bottom=False, x=540):
        for i in range(swipes+1):
            for _ in range(3):
                t=xml()
                require_no_prompt(t)
                options=clickables(t,label)
                if options:
                    require(bottom or len(options)==1,"ambiguous click path: "+label)
                    tap(max(options,key=lambda r:r[3]) if bottom else options[0])
                    return
                time.sleep(.5)
            if i<swipes:
                sh("input","swipe",x,2010,x,1350,400)
                time.sleep(.6)
        raise AssertionError("button not reachable (bounded): "+label)
    def launch():
        require("Status: ok" in sh("am","start","-W","-n",PKG+"/ru.dikora.app.MainActivity",timeout=30),"could not open pilot app")
    def offline():
        for _ in range(10):
            airplane = sh("settings","get","global","airplane_mode_on")
            wifi = sh("settings","get","global","wifi_on")
            connectivity = sh("dumpsys","connectivity",timeout=22)
            # Android 35 emits either an explicit empty default or the standalone no-default line.
            statuses = re.findall(r"^\s*Active default network:\s*([^\r\n]+)$", connectivity,re.M|re.I)
            explicit_none = len(statuses)==1 and statuses[0].strip().lower() in {"none","null"}
            no_default = not statuses and bool(re.search(r"^\s*No active default network\.?\s*$",connectivity,re.M|re.I))
            if airplane=="1" and wifi=="0" and (explicit_none or no_default):
                with (args.out/"offline.txt").open("a",encoding="utf-8") as receipt:
                    receipt.write("airplane=1 wifi=0 default=absent\n")
                return
            time.sleep(2)
        raise AssertionError(f"offline setup not established: airplane={airplane!r} wifi={wifi!r} default_status={statuses!r}")
    def unicode(query):
        p=sh("am instrument -w -e query "+shlex.quote(query)+" ru.dalveter.probe/.SearchInput",timeout=30)
        # The Android shell can format the Instrumentation stream differently.
        # Prove the actual input in the active app instead of parsing a transport marker.
        with (args.out/"unicode-probe.txt").open("a",encoding="utf-8") as receipt:
            receipt.write(p+"\n")
        poll(lambda t:any(n.get("class")=="android.widget.EditText"
                          and n.get("focused")=="true" and n.get("text")==query
                          for n in app_nodes(t)), "exact Unicode query in the focused application input")
    def find_key():
        def find(t):
            fields=[n for n in app_nodes(t) if "EditText" in n.get("class","") and n.get("focusable")=="true"]
            require(len(fields)<=1,"multiple active input fields")
            return box(fields[0]) if fields else None
        tap(poll(find,"one visible input field"))
    def overview(t):
        return visible(t,OVERVIEW) and not any(WITNESS.fullmatch(text(n)) for n in app_nodes(t))
    def open_map():
        click("Карта",swipes=3,bottom=True)
        poll(overview,"offline Natural Earth overview before any detail")
    def capture(area, mode):
        shown=mode!="off"
        records=[]
        for i in range(2):
            t,obs=poll(lambda t:(t,w) if (w:=witness(t,area,shown)) else None, mode+" viewport")
            raw=a("exec-out","screencap","-p")
            im=to_image(raw)
            require(witness(xml(),area,shown)==obs,"viewport/camera changes across screencap")
            phase=area[0]+"-"+mode+"-"+str(i)
            (args.out/(phase+".png")).write_bytes(raw)
            (args.out/(phase+".xml")).write_bytes(ET.tostring(t,encoding="utf-8"))
            records.append((im.crop(obs[0]),obs))
            time.sleep(1.5)
        require(records[0][1]==records[1][1] and np.array_equal(np.asarray(records[0][0]),np.asarray(records[1][0])),
                "native pixels not stable across two captures")
        return records[0]
    try:
        require(sh("getprop","ro.kernel.qemu")=="1" and sh("getprop","ro.build.version.sdk")=="35"
                and sh("getprop","ro.product.cpu.abi")=="x86_64", "wrong AVD image")
        display_size, display_density = sh("wm","size"), sh("wm","density")
        (args.out/"display.txt").write_text(display_size+"\n"+display_density+"\n")
        require(re.search(r"(?m)^(?:Override|Physical) size: 1080x2400$",display_size)
                and re.search(r"(?m)^(?:Override|Physical) density: 440$",display_density),"AVD resolution/density not verified")
        require("package:" in sh("pm","path",PKG), "exact app ID not installed")
        offline()
        result["last_stage"]="guest and region"
        launch()
        poll(lambda t:visible(t,"Выбрать регион"),"fresh guest onboarding")
        click("Выбрать регион",swipes=4)
        poll(lambda t:visible(t,"Поиск региона"),"region search")
        find_key()
        unicode("чукотский")
        click(REGION)
        poll(lambda t:visible(t,REGION) and not visible(t,"Поиск региона"),"persisted RU-CHU selection")
        click("Продолжить как гость",swipes=5)
        result["last_stage"]="overview"
        open_map()
        for area in AREAS:
            result["last_stage"]=area[0]
            click("Дороги: "+area[1],swipes=5)
            # If map is clipped, move one short step using the page gutter only.
            for i in range(4):
                t=xml()
                if witness(t,area,True) and clickables(t,TOGGLE):
                    break
                if visible(t,area[1]+" · дороги на тестовом участке"):
                    sh("input","swipe",24,2000,24,1700,420)
                else:
                    sh("input","swipe",24,1500,24,1850,420)
                time.sleep(.75)
            else:
                raise AssertionError("cannot frame whole native viewport with test switch")
            first=capture(area,"on-1"); click(TOGGLE)
            blank=capture(area,"off"); click(TOGGLE)
            restored=capture(area,"on-2")
            require(first[1]==blank[1]==restored[1],"crop/camera changed while toggling roads")
            stats=visual_oracle(first[0],blank[0],restored[0])
            first[0].save(args.out/(area[0]+"-viewport.png"))
            result["areas"].append({"name":area[1],"camera_crop":first[1],**stats})
            click("Вернуться к обзорной карте",swipes=3,x=24)
            poll(overview,"overview on return")
            offline()
        if args.cold:
            result["last_stage"]="cold"
            click("Дороги: Анадырь",swipes=4)
            poll(lambda t:visible(t,"Анадырь · дороги на тестовом участке"),"map explicitly opened before force-stop")
            old=sh("pidof",PKG)
            require(re.fullmatch(r"\d+",old),"single original process not found")
            sh("am","force-stop",PKG)
            old_proc=subprocess.run(["adb","-s",args.serial,"shell","pidof",PKG],capture_output=True,timeout=8)
            require(old_proc.returncode==1 and not old_proc.stdout.strip(),"force-stop did not remove the test process")
            launch()
            new=sh("pidof",PKG)
            require(new!=old and re.fullmatch(r"\d+",new),"new process not proved")
            open_map()
            result["cold_restart"]="PASS_OVERVIEW_DEFAULT"
        if args.outside:
            result["last_stage"]="outside"
            click("Поиск населённого пункта",swipes=0)
            poll(lambda t:visible(t,"Название населённого пункта"),"offline place lookup")
            find_key()
            unicode("энурмино")
            click("Энурмино")
            t=poll(lambda t:t if overview(t) and visible(t,"Найдено: Энурмино") else None,"outside pinned map windows")
            require(not any(text(n).startswith("Дороги: ") for n in app_nodes(t)),"detail shown for an out-of-window place")
            (args.out/"outside.xml").write_bytes(ET.tostring(t,encoding="utf-8"))
            result["outside"]="PASS_NO_DETAIL_FOR_ENURMINO"
        offline()
        result["result"]="PASS_CONTROLLED_RENDER_LAYER"
    finally:
        (args.out/"result.json").write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")
        if result["result"]=="FAIL":
            try:
                (args.out/"failure.xml").write_bytes(ET.tostring(xml(),encoding="utf-8"))
                (args.out/"failure.png").write_bytes(a("exec-out","screencap","-p"))
            except Exception:
                pass # retain original failure/stage
    print(json.dumps(result,ensure_ascii=False))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--serial",required=True); p.add_argument("--out",required=True,type=Path)
    p.add_argument("--disposable",action="store_true"); p.add_argument("--cold",action="store_true")
    p.add_argument("--outside",action="store_true")
    run(p.parse_args())
