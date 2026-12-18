"""Build the portable Windows client from an isolated staging directory."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parent
ENGINE = "1.14.10"
DIST = ROOT / "dist"
ARCHIVE = f"sing-box-{ENGINE}-windows-amd64"
SHA = "d7511909646e200c4e37ca518755d9c111d890eb41db7314e88c92c5f8005a77"
SOURCES = ("Core.cs", "Design.cs", "Program.cs", "Tests.cs", "Evermore.ico",
           "build.py", "README.md", "README.txt", "GPL-3.txt")


def version():
    value = re.search(r'Current="(\d+\.\d+\.\d+)"', (ROOT / "Core.cs").read_text("utf8"))[1]
    if os.getenv("GITHUB_REF_TYPE") == "tag" and os.getenv("GITHUB_REF_NAME") != "pc-v" + value:
        raise ValueError("Windows release tag must match Updates.Current")
    return value


def build():
    v = version()
    csc = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    compiler = [str(csc), "/nologo", "/codepage:65001", "/platform:x64", "/optimize+",
                "/r:System.Runtime.Serialization.dll", "/r:System.Security.dll",
                "/r:System.Drawing.dll", "/r:System.Windows.Forms.dll"]
    DIST.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as temp:
        stage = Path(temp)
        app = stage / "Evermore"
        src = app / "src"
        src.mkdir(parents=True)
        for name in SOURCES:
            shutil.copyfile(ROOT / name, src / name)
        shutil.copyfile(src / "README.txt", app / "README.txt")
        subprocess.run(compiler + ["/target:winexe", "/win32icon:Evermore.ico",
                       "/out:" + str(app / "Evermore.exe"), "Core.cs", "Design.cs", "Program.cs"], cwd=ROOT, check=True)
        tests = stage / "Tests.exe"
        subprocess.run(compiler + ["/out:" + str(tests), "Core.cs", "Tests.cs"], cwd=ROOT, check=True)
        config = subprocess.check_output([str(tests)], timeout=30)
        archive = stage / "engine.zip"
        urllib.request.urlretrieve(
            f"https://github.com/SagerNet/sing-box/releases/download/v{ENGINE}/{ARCHIVE}.zip", archive)
        if hashlib.sha256(archive.read_bytes()).hexdigest() != SHA:
            raise ValueError("Invalid sing-box checksum")
        engine = app / "engine"
        engine.mkdir()
        with zipfile.ZipFile(archive) as z:
            for name in ("sing-box.exe", "libcronet.dll", "LICENSE"):
                (engine / name).write_bytes(z.read(ARCHIVE + "/" + name))
        shutil.copyfile(src / "GPL-3.txt", engine / "GPL-3.txt")
        subprocess.run([str(engine / "sing-box.exe"), "check", "-c", "stdin", "--disable-color"],
                       cwd=engine, input=config, check=True, timeout=30)
        urllib.request.urlretrieve(
            f"https://codeload.github.com/SagerNet/sing-box/tar.gz/refs/tags/v{ENGINE}",
            src / f"sing-box-{ENGINE}.tar.gz")
        output = DIST / f"Evermore-Windows-x64-{v}.zip"
        with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as z:
            for path in sorted(app.rglob("*")):
                if path.is_file():
                    z.write(path, path.relative_to(stage))
        with zipfile.ZipFile(output) as z:
            if z.testzip():
                raise ValueError("Corrupt ZIP")
        print(output, hashlib.sha256(output.read_bytes()).hexdigest())


if __name__ == "__main__":
    build()
