"""Read-only checks on the target, as the real service/worker account."""

import argparse
import grp
import importlib.metadata
import locale
import os
from pathlib import Path
import platform
import pwd
import re
import stat
import subprocess
import sys


ROOT = Path(__file__).absolute().parents[2]
VENV = Path("/opt/kb/venv")
REQUIREMENTS = (
    ROOT / "requirements.txt",
    ROOT / "requirements-pdf-converter.txt",
    ROOT / "deploy/native-astra/requirements-native.txt",
)


def command(args, env=None):
    return subprocess.run(
        args, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, errors="replace", timeout=30, env=env,
    ).stdout


def check_dependencies():
    for path in REQUIREMENTS:
        for line in path.read_text(encoding="utf-8").splitlines():
            spec = line.split("#", 1)[0].strip()
            if not spec:
                continue
            name, expected = spec.split("==")
            try:
                actual = importlib.metadata.version(name)
            except importlib.metadata.PackageNotFoundError:
                actual = ""
            if actual != expected:
                raise ValueError(f"{name}: required {expected} not installed")
    try:
        pip_env = {key: value for key, value in os.environ.items() if not key.startswith("PIP_")}
        pip_env["PIP_CONFIG_FILE"] = "/dev/null"
        command([
            sys.executable, "-IB", "-m", "pip", "--isolated", "--disable-pip-version-check",
            "--no-cache-dir", "check",
        ], pip_env)
        command([
            sys.executable, "-IB", "-c",
            "import psycopg2, cryptography, _cffi_backend, pdfplumber, pypdf, "
            "pypdfium2.raw, gunicorn, multipart; from PIL import _imaging",
        ])
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError("pip check or native dependency imports failed") from exc


def check_ocr():
    env = dict(
        os.environ, LC_ALL="C.UTF-8", OMP_THREAD_LIMIT="1",
        XDG_CACHE_HOME="/dev/null", FONTCONFIG_FILE="/etc/fonts/fonts.conf",
    )
    env.pop("TESSDATA_PREFIX", None)
    previous = locale.setlocale(locale.LC_ALL)
    try:
        locale.setlocale(locale.LC_ALL, "C.UTF-8")
        if locale.nl_langinfo(locale.CODESET).upper() != "UTF-8":
            raise ValueError("C.UTF-8 did not select UTF-8")
    finally:
        locale.setlocale(locale.LC_ALL, previous)
    exe = "/usr/bin/tesseract"
    output = command([exe, "--version"], env)
    match = re.match(r"tesseract (\d+\.\d+(?:\.\d+)?)", output)
    if not match:
        raise ValueError("could not identify Tesseract version")
    langs = set(command([exe, "--list-langs"], env).splitlines())
    if not {"rus", "eng"} <= langs:
        raise ValueError("Tesseract does not list both rus and eng in default tessdata")
    family = command([
        "/usr/bin/fc-match", "--format=%{family}\n", "DejaVu Sans:lang=ru",
    ], env).strip()
    if "DejaVu Sans" not in family.split(","):
        raise ValueError("fontconfig did not resolve DejaVu Sans")
    font = command([
        "/usr/bin/fc-list", "--format=%{family}\n", "DejaVu Sans:lang=ru",
    ], env)
    if not font.strip():
        raise ValueError("fontconfig did not list DejaVu Sans with Russian support")
    return match[1]


def mount_for(path):
    """Report the covering filesystem without disclosing mount sources."""
    best = None
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        fields, fs = line.split(" - ", 1)
        parts = fields.split()
        mount = Path(re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), parts[4]))
        if path.is_relative_to(mount) and (best is None or len(mount.parts) >= best[0]):
            fstype, _, options = fs.split(maxsplit=2)
            read_only = "ro" in parts[5].split(",") or "ro" in options.split(",")
            best = (len(mount.parts), fstype, read_only)
    if best is None:
        raise ValueError("could not identify covering filesystem")
    return best[1:]


def real_directory(path):
    for entry in (*reversed(path.parents), path):
        info = entry.lstat()
        if not stat.S_ISDIR(info.st_mode):
            raise ValueError(f"{entry}: not a real directory (no symlinks)")
    return info


def check_media(path, media_gid, *, writable):
    info = real_directory(path)
    kind, read_only = mount_for(path)
    if info.st_gid != media_gid or info.st_mode & 0o007:
        raise ValueError(f"{path}: expected kbmedia group and no permissions for others")
    if info.st_mode & 0o050 != 0o050 or info.st_mode & 0o020:
        raise ValueError(f"{path}: expected group r-x and no group write")
    if writable and not info.st_mode & stat.S_ISGID:
        raise ValueError(f"{path}: expected setgid for new files")
    if not os.access(path, os.R_OK | os.X_OK, effective_ids=True):
        raise ValueError(f"{path}: cannot read/traverse as effective user")
    if os.access(path, os.W_OK, effective_ids=True) != writable or (writable and read_only):
        raise ValueError(f"{path}: effective write access differs from expected")
    print(f"OK {path}: {kind}, effective {'RW' if writable else 'RO'}")


def check_postgres():
    from contextlib import closing

    import psycopg2

    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        raise ValueError("DATABASE_URL is not injected")
    try:
        with closing(psycopg2.connect(
            dsn, application_name="kb_native_preflight_ro", connect_timeout=5,
        )) as connection:
            connection.set_session(readonly=True)
            with connection.cursor() as cursor:
                cursor.execute("SHOW server_version_num")
                version = int(cursor.fetchone()[0])
    except Exception:
        # libpq diagnostics can mention credentials/connection parameters.
        raise ValueError("read-only PostgreSQL check failed (details suppressed)") from None
    if not 160000 <= version < 170000:
        raise ValueError(f"expected PostgreSQL major 16, server_version_num={version}")
    print(f"OK PostgreSQL server_version_num={version} (read-only)")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--role", required=True, choices=("app", "pdf-worker", "nginx"))
    parser.add_argument("--nginx-user", help="actual nginx worker OS user (not the master)")
    parser.add_argument("--managed-videos", action="store_true", help="check the optional managed MP4 root")
    parser.add_argument("--managed-hls", action="store_true", help="check the optional managed HLS root")
    parser.add_argument("--postgres-version", action="store_true", help="opt in to one read-only SHOW")
    args = parser.parse_args()
    if args.role == "nginx" and (not args.nginx_user or args.postgres_version):
        parser.error("nginx role needs --nginx-user and must not receive database credentials")
    if args.role == "pdf-worker" and (args.managed_videos or args.managed_hls):
        parser.error("the PDF worker has no managed video write duties")
    try:
        media_gid = grp.getgrnam("kbmedia").gr_gid
        app_uid = pwd.getpwnam("kbapp").pw_uid
        uid = os.geteuid()
        is_service = args.role != "nginx"
        expected_uid = app_uid if is_service else pwd.getpwnam(args.nginx_user).pw_uid
        if uid == 0 or uid != expected_uid or (not is_service and uid == app_uid):
            raise ValueError("run as the actual non-root account, with a distinct nginx UID")
        if media_gid not in (*os.getgroups(), os.getegid()):
            raise ValueError("effective user is missing the kbmedia group")
        if is_service:
            if platform.python_implementation() != "CPython" or sys.version_info[:2] != (3, 12):
                raise ValueError("requires CPython 3.12")
            if Path(sys.prefix) != VENV or not sys.dont_write_bytecode:
                raise ValueError("run /opt/kb/venv/bin/python -B")
            for path in (ROOT, VENV):
                info = real_directory(path)
                if info.st_uid != 0 or os.access(path, os.W_OK, effective_ids=True):
                    raise ValueError(f"{path}: must be root-owned and non-writable")
            if os.environ.get("KB_DEV_HTTP_COOKIE") == "1":
                raise ValueError("development HTTP cookies are not allowed")
            check_dependencies()
            version = check_ocr()
            print(f"OK CPython {platform.python_version()}, {platform.machine()}, pinned dependencies")
            print(f"OK Tesseract {version}, rus+eng, C.UTF-8, DejaVu Sans")
            print("NOT VERIFIED: target OCR pipeline on synthetic documents (5.5 reference)")
        uploads = Path("/srv/kb/uploads")
        check_media(uploads / "pdfs", media_gid, writable=is_service)
        check_media(uploads / "pdf-images", media_gid, writable=is_service)
        if args.role != "pdf-worker":
            check_media(uploads / "videos", media_gid, writable=is_service)
            check_media(uploads / "hls", media_gid, writable=False)
            if args.managed_videos or (is_service and os.getenv("KB_MANAGED_VIDEO_STORAGE") == "1"):
                check_media(Path("/srv/kb/storage/videos"), media_gid, writable=is_service)
            if args.managed_hls or (is_service and os.getenv("KB_MANAGED_HLS_STORAGE") == "1"):
                check_media(Path("/srv/kb/storage/hls"), media_gid, writable=is_service)
        if args.postgres_version:
            check_postgres()
        else:
            print("NOT RUN: PostgreSQL version/auth/schema checks")
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as exc:
        if isinstance(exc, (ValueError, KeyError)):
            print(f"FAIL: {exc}", file=sys.stderr)
        else:
            # Do not print command output, environment, or libpq error messages.
            print("FAIL: filesystem, locale or local tool check failed", file=sys.stderr)
        return 1
    print("NOT VERIFIED: existing leaf files/ACL/MAC, hardlink, renameat2, nginx and live service behavior")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
