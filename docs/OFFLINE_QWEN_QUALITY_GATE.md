# Offline assistant acceptance: factual gate

Decision: **not READY**. The download and Android chat path work, but the model output is not trustworthy enough to ship. A shorter prompt reduced repetition in one fixture; it did not prevent fabrication. Do not equate metadata, Russian words or a green smoke test with correctness.

- `50575104775`: exact chat product profile `9fced6da8270ea45c7d3950f3451ef205dc09eaf`, visible attributed answer, but English and inaccurate.
- `50577729999`: same product profile, actual Cyrillic Android input, a long repetitive Russian response filled with invented facts.
- `50580213190`: bounded diagnostic, tree `e54ccc789dabae8f857385da31ad5bfdaa44ec9e`, 281 prompt tokens, 144.8 s end-to-end on Android emulator. All workflow assertions passed but the Russian answer still incorrectly described using a spinning rod to locate animals; the visible source badge was a partly verified article on trout, not a reference comparing fishing methods. No product promotion, no release, no phone result.

The fixed reference for this fixture: a spinning lure is commonly cast and retrieved; a float supports the bait at a chosen depth and indicates a bite. These facts are described by [Take Me Fishing, Cast and Retrieve Fishing](https://www.takemefishing.org/how-to-fish/fishing-with-lures/cast-and-retrieve-fishing/) and [NYSDEC, Fishing Basics](https://dec.ny.gov/things-to-do/freshwater-fishing/learn-to-fish/tips-skills/basics). This is not a statement of fishing regulations.

Next acceptance: exact-source answers must actually address the concepts, disclose missing support, and avoid arbitrary species excerpts. Check at least direct wording, paraphrase, and no-source negative control. Keep speculative chat separate from verified field guidance. The helper below is a smoke check for this one fixture, not a general factuality classifier and not evidence that the final product is safe.

```python
"""One fixed smoke fixture, not a general factuality checker."""
import re
import sys
import zipfile
from xml.etree import ElementTree as ET

def fishing_facts(answer):
    text = answer.lower().replace("ё", "е")
    spin = re.search(r"спиннинг[^.;\n!?]{0,160}(?:провод\w*|подмат\w*|подтяг\w*)[^.;\n!?]{0,80}", text)
    float_setup = re.search(r"поплав\w*[^.;\n!?]{0,160}(?:поклев\w*|глубин\w*)[^.;\n!?]{0,80}", text)
    wrong = re.search(r"\b(?:охот\w*|лошад\w*|олен\w*|лес\w*)\b", text)
    return bool(spin and float_setup and not wrong)

def extract(archive):
    with zipfile.ZipFile(archive) as z:
        for name in ("chat/verified-reply.xml","chat/last-visible.xml"):
            try: root = ET.fromstring(z.read(name))
            except KeyError: continue
            texts = [n.get("text", "") for n in root.iter("node")]
            for index,value in enumerate(texts[:-1]):
                if value == "DALVETER AI · Qwen2.5 (On-Device)":
                    return next((t for t in texts[index+1:] if t), "")
    return ""

if __name__ == "__main__":
    assert fishing_facts("Спиннингом забрасывают искусственную приманку и ведут её проводкой. Поплавок держит насадку на заданной глубине и показывает поклёвку.")
    assert not fishing_facts("При спиннинге ловят крупных лошадей, а поплавок нужен для охоты.")
    for archive in sys.argv[1:]:
        assert extract(archive), ("missing visible reply",archive)
        assert not fishing_facts(extract(archive)), ("expected historical failure",archive)
    print("PASS: positive control, invented answer control and historical invalid answer(s) rejected")

```
