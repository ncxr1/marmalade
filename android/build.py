#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Builds Marmalade for Android phones, 32-bit ones too: android/build.py [--install]

It needs Qt 6.8.2 for android_armv7 in ANDROID_WORK/qt (~/.cache/marmalade-android), the Android SDK
in ANDROID_HOME, and Rust with the armv7-linux-androideabi target.
"""

import argparse
import hashlib
import os
import shutil
import subprocess
import tarfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORK = Path(os.environ.get("ANDROID_WORK", "~/.cache/marmalade-android")).expanduser()
SDK = Path(os.environ.get("ANDROID_HOME", "~/Android/Sdk")).expanduser()
NDK = SDK / "ndk/26.1.10909125"
LLVM = NDK / "toolchains/llvm/prebuilt/linux-x86_64/bin"
QT = WORK / "qt/6.8.2/android_armv7"
QT_HOST_CMAKE = "/usr/lib/x86_64-linux-gnu/cmake"
ABI = "armeabi-v7a"
API = "28"
# A phone only takes updates signed with the same key.
KEY = Path("~/.android/marmalade.jks").expanduser()
CORES = str(max(1, (os.cpu_count() or 2) // 3))  # the computer stays usable

# The release that is looked after until 2030.
OPENSSL = "openssl-3.5.10"
OPENSSL_SUM = (
    "49493c3a39e46275140dba404d6f0130a5c9a55523284ac2982954fb4797eeb0"
    "4ae5bccd01efc86f97444cff2416b3a1f684a664be8d7ca098455d9a741987dd"
)


def run(*command: object, cwd: Path | None = None, **env: str) -> None:
    subprocess.run([str(c) for c in command], check=True, cwd=cwd, env={**os.environ, **env})


def make_openssl() -> Path:
    """For the database and for Qt's connections. Slow, so only when it isn't there yet."""
    home = WORK / OPENSSL
    if (home / "lib/libssl_3.so").exists():
        return home
    shutil.rmtree(home, ignore_errors=True)
    address = f"https://github.com/openssl/openssl/releases/download/{OPENSSL}/{OPENSSL}.tar.gz"
    packed = WORK / f"{OPENSSL}.tar.gz"
    urllib.request.urlretrieve(address, packed)
    if hashlib.sha512(packed.read_bytes()).hexdigest() != OPENSSL_SUM:
        raise SystemExit("OpenSSL arrived damaged.")
    with tarfile.open(packed) as files:
        files.extractall(WORK, filter="data")
    packed.unlink()
    env = {"ANDROID_NDK_ROOT": str(NDK), "PATH": f"{LLVM}:{os.environ['PATH']}"}
    (home / "phone.conf").write_text(  # with the names that Qt looks for
        'my %targets = ("phone-arm" => '
        '{inherit_from => ["android-arm"], shared_extension => "_3.so"});'
    )
    asked = ("--config=phone.conf", "phone-arm", "shared", "no-tests", "no-apps", "no-docs")
    nowhere = ("--prefix=/marmalade", "--openssldir=/marmalade")  # it reads no settings
    run("perl", "Configure", *asked, *nowhere, f"-D__ANDROID_API__={API}", cwd=home, **env)
    run("make", "-s", "-j", CORES, "build_generated", cwd=home, **env)
    run("make", "-s", "-j", CORES, "libcrypto_3.so", cwd=home, **env)
    # Without its plain name there, the other one takes in a copy of it.
    (home / "libcrypto.so").symlink_to("libcrypto_3.so")
    run("make", "-s", "-j", CORES, "build_libs", cwd=home, **env)
    (home / "lib").mkdir()
    for name in ("libcrypto_3.so", "libssl_3.so"):
        run(LLVM / "llvm-strip", "--strip-unneeded", home / name)
        shutil.copy(home / name, home / "lib")
    return home


def make_fonts(assets: Path) -> None:
    """Qt for Android can't read woff2."""
    code = (
        "import sys; from fontTools.ttLib import TTFont; f = TTFont(sys.argv[1]);"
        "f.flavor = None; f.save(sys.argv[2])"
    )
    python = ("uv", "run", "-q", "--no-project", "--with", "fonttools,brotli", "python", "-c", code)
    for font in (ROOT / "assets/fonts").glob("*.woff2"):
        run(*python, font, assets / f"{font.stem}.ttf")


def make_app(openssl: Path, package: Path) -> Path:
    build = WORK / "build"
    known = {
        "QT_HOST_PATH": "/usr",
        "QT_HOST_PATH_CMAKE_DIR": QT_HOST_CMAKE,
        "ANDROID_SDK_ROOT": SDK,
        "ANDROID_NDK_ROOT": NDK,
        "ANDROID_ABI": ABI,
        "ANDROID_PLATFORM": f"android-{API}",
        "CMAKE_TOOLCHAIN_FILE": QT / "lib/cmake/Qt6/qt.toolchain.cmake",
        "CMAKE_BUILD_TYPE": "Release",
        "OPENSSL_INCLUDE_DIR": openssl / "include",
        "OPENSSL_CRYPTO_LIBRARY": openssl / "lib/libcrypto_3.so",
        "OPENSSL_SSL_LIBRARY": openssl / "lib/libssl_3.so",
        "PHONE_OPENSSL": openssl,
        "PHONE_PACKAGE": package,
        "READER_TARGET": "armv7-linux-androideabi",
    }
    given = [f"-D{k}={v}" for k, v in known.items()]
    clang = str(LLVM / f"armv7a-linux-androideabi{API}-clang")
    env = {
        "RUSTFLAGS": f"--remap-path-prefix={Path.home()}=~",
        "CARGO_BUILD_JOBS": CORES,
        "CC_armv7_linux_androideabi": clang,
        "CARGO_TARGET_ARMV7_LINUX_ANDROIDEABI_LINKER": clang,
        "AR_armv7_linux_androideabi": str(LLVM / "llvm-ar"),
    }
    run("cmake", "-S", ROOT / "native", "-B", build, "-G", "Ninja", *given)
    run("cmake", "--build", build, "--target", "apk", "-j", CORES, **env)
    return next((build / "android-build/build/outputs/apk").rglob("*.apk"))


def sign(app: Path) -> Path:
    if not KEY.exists():
        store = ("-keystore", KEY, "-storepass", "marmalade", "-alias", "marmalade")
        kind = ("-keyalg", "RSA", "-keysize", "2048", "-validity", "10000")
        run("keytool", "-genkeypair", *store, *kind, "-dname", "CN=Marmalade")
    tools = max((SDK / "build-tools").iterdir())
    signed = WORK / "marmalade.apk"
    run(tools / "zipalign", "-f", "-p", "4", app, signed)
    run(tools / "apksigner", "sign", "--ks", KEY, "--ks-pass", "pass:marmalade", signed)
    return signed


def main() -> None:
    ask = argparse.ArgumentParser(description=__doc__)
    ask.add_argument("--install", action="store_true", help="on the phone that is connected")
    chosen = ask.parse_args()
    package = WORK / "package"
    shutil.rmtree(package, ignore_errors=True)
    shutil.copytree(ROOT / "android/app", package)
    shutil.copy(ROOT / "assets/logo-1024-square.png", package / "res/drawable/logo.png")
    (package / "assets").mkdir()
    make_fonts(package / "assets")
    app = sign(make_app(make_openssl(), package))
    print(app, f"{app.stat().st_size / 1e6:.0f} MB")
    if chosen.install:
        run(SDK / "platform-tools/adb", "install", "-r", app)


if __name__ == "__main__":
    main()
