"""Exact official DALVETER Robolectric SDK input stage. No runtime tests."""
import hashlib
import json
import os
from pathlib import Path
import ssl
import sys
import time
import urllib.request as web

SIZES = {
    "android-all-instrumented-8.0.0_r4-robolectric-r1-i7.jar": 94512384,
    "android-all-instrumented-8.1.0-robolectric-4611349-i7.jar": 96651178,
    "android-all-instrumented-14-robolectric-10818077-i7.jar": 151142227,
    "android-all-instrumented-15-robolectric-12650502-i7.jar": 199527464,
}
LOCK_DIGEST = "99146764c2d6a53282f1fdb37fc14fbc484e370fc1f678dc64d1508f9ec4fc88"
BASE = "https://maven-central.storage-download.googleapis.com/maven2/org/robolectric/android-all-instrumented/"

class Stop(ValueError):
    pass

def need(ok):
    if not ok:
        raise Stop("SDK_INPUT_REJECTED")

class NoRedirect(web.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise Stop("SDK_REDIRECT_REJECTED")

def copy_checked(response, output, url, size, pin, deadline):
    need(response.status == 200 and response.geturl() == url)
    need(response.headers.get_all("Content-Length") == [str(size)])
    need(response.headers.get_all("Transfer-Encoding") is None)
    need(response.headers.get_all("Content-Encoding") in (None, ["identity"]))
    h = hashlib.sha512()
    remaining = size
    while remaining:
        need(time.monotonic() < deadline)
        chunk = response.read(min(remaining, 1024*1024))
        need(0 < len(chunk) <= remaining)
        h.update(chunk)
        output.write(chunk)
        remaining -= len(chunk)
    need(time.monotonic() < deadline and response.read(1) == b"" and h.hexdigest() == pin)

def fetch(root):
    lock = (root / "robo-lock.json").read_bytes()
    need(hashlib.sha256(lock).hexdigest() == LOCK_DIGEST)
    expected = json.loads(lock)
    need(set(expected) == set(SIZES))
    target = root / "sdks"
    partial = root / ".sdks-in-progress"
    need(not os.path.lexists(target) and not os.path.lexists(partial))
    partial.mkdir(mode=0o700)
    # No inherited proxies, credentials, cookies, redirect, retries or resume.
    ctx = ssl.create_default_context()
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    open_url = web.build_opener(web.ProxyHandler({}), NoRedirect(),
                                web.HTTPSHandler(context=ctx)).open
    stop = time.monotonic()+360
    for name, size in SIZES.items():
        version = name.removeprefix("android-all-instrumented-").removesuffix(".jar")
        url = BASE + version + "/" + name
        request = web.Request(url, headers={"Accept-Encoding": "identity"}, method="GET")
        with open_url(request, timeout=15) as response, (partial/name).open("xb") as out:
            copy_checked(response, out, url, size, expected[name], stop)
        (partial/name).chmod(0o444)
    partial.chmod(0o555)
    partial.rename(target)

if __name__ == "__main__":
    try:
        fetch(Path(sys.argv[1]))
    except Exception:
        print("sdk_bodies=BLOCKED")
        sys.exit(2)
    print("sdk_bodies=4/4 expected_bytes_and_sha512=VERIFIED")
