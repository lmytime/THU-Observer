"""Check an expanded release package, including its Mach-O architecture slices."""
from pathlib import Path
from macholib.MachO import MachO
import subprocess, sys, plistlib, tarfile, tempfile

root = Path(sys.argv[1]).resolve() / "THU-Component.pkg/Payload"
app = root / "Applications/THU Observer.app"
tools = root / "Library/PrivilegedHelperTools/org.thu-observer.client"
assert (
    plistlib.loads((app / "Contents/Info.plist").read_bytes())["CFBundleShortVersionString"]
    == "0.2.1"
)
subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", str(app)], check=True)
with tarfile.open(app / "Contents/Resources/Sources.tar.gz") as archive:
    names = archive.getnames()
    assert all(
        name in names
        for name in [
            "gui/src/Keychain.h",
            "vpn_engine.py",
            "gui/src/Observer.m",
            "gui/build.sh",
            "lco_vpn.py",
        ]
    )
    assert not any("test-fixture" in name or "session-ui" in name for name in names)
subprocess.run([tools / "lco-engine", "self-test"], env={"PATH": "/usr/bin:/bin"}, check=True)
with tempfile.NamedTemporaryFile() as config:
    config.write(b"charon {\n}\n")
    config.flush()
    subprocess.run(
        [tools / "lco-charon", "--version"], env={"STRONGSWAN_CONF": config.name}, check=True
    )
count = 0
for file in root.rglob("*"):
    if file.is_symlink():
        assert file.resolve().is_relative_to(root) and file.exists(), file
        continue
    if not file.is_file():
        continue
    try:
        m = MachO(str(file))
    except (ValueError, OSError):
        continue
    subprocess.run(["/usr/bin/codesign", "--verify", str(file)], check=True)
    for h in m.headers:
        for _, kind, dep in h.walkRelocatables():
            assert dep.startswith(
                ("/usr/lib/", "/System/Library/", "@loader_path/", "@rpath/", "@executable_path/")
            ), (file, kind, dep)
    assert {h.header.cputype for h in m.headers} == {0x1000007, 0x100000C}, file
    for h in m.headers:
        for _, c, _ in h.commands:
            minimum = getattr(c, "minos", 0)
            assert minimum <= (12 << 16), (file, minimum)
    count += 1
print(count, "Mach-O signatures and relocatable dependencies verified")
