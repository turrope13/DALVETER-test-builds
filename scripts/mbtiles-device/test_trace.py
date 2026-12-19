from trace import *
root=ET.fromstring('<hierarchy><node package="app" content-desc="Офлайн-карта MBTiles. Масштаб 13. Сохранённых точек в слое: 0; DV_RASTER_V1 x=61712.25 y=500000.5 w=512 h=512 fmt=png" bounds="[10,20][522,532]"/></hierarchy>')
assert canvas(root,"app")==((10,20,522,532),13,61712.25,500000.5)
assert canvas(root,"foreign") is None
import copy
for old,new in (("w=512","w=510"),("x=61712.25","x=1e400"),("fmt=png","fmt=jpeg")):
 t=copy.deepcopy(root); t[0].set("content-desc",t[0].get("content-desc").replace(old,new))
 try: canvas(t,"app")
 except ValueError: pass
 else: raise AssertionError("invalid witness accepted")
t=copy.deepcopy(root);t[0].set("content-desc",t[0].get("content-desc").split(";")[0])
assert canvas(t,"app") is None
ET.SubElement(root,"node",root[0].attrib)
try: canvas(root,"app")
except ValueError: pass
else: raise AssertionError("ambiguous canvas accepted")
print("PASS: actual projected center witness, missing/foreign/clipped/nonfinite/wrong-format/ambiguous rejected")
