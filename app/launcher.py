#!/usr/bin/env python3

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile


def configure_console_encoding() -> None:
    seen = set()
    for stream in (sys.stdout, sys.stderr, sys.__stdout__, sys.__stderr__):
        if stream is None or id(stream) in seen:
            continue
        seen.add(id(stream))
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(errors="replace")
            except (OSError, ValueError):
                pass


configure_console_encoding()

APP_DIR = os.path.dirname(os.path.abspath(__file__))
BASE_DIR = os.path.dirname(APP_DIR)
os.chdir(BASE_DIR)

MIN_PYTHON = (3, 9)
VENV_DIR = os.path.join(APP_DIR, ".venv")
REQUIREMENTS = os.path.join(APP_DIR, "requirements.txt")
REQ_STAMP = os.path.join(VENV_DIR, ".requirements.sha256")
CHECKER = os.path.join("app", "checker.py")
PUBLISHER = os.path.join("app", "publish.py")
SOURCE_FILE = os.path.join("other", "source")
SETTINGS_FILE = os.path.join("other", "settings.txt")
XRAY_DIR = os.path.join(APP_DIR, "xray")
XRAY_VERSION_FILE = os.path.join(XRAY_DIR, "version.txt")
XRAY_REPO = "XTLS/Xray-core"
API_ROOT = f"https://api.github.com/repos/{XRAY_REPO}/releases"
EXE = "xray.exe" if os.name == "nt" else "xray"


#---------
# ВЫВОД
#---------

BANNER = r"""
 _  __ _   _ _____ _____   _
| |/ /| \ | | ____|_   _| / \
| ' / |  \| |  _|   | |  / _ \
| . \ | |\  | |___  | | / ___ \
|_|\_\|_| \_|_____| |_|/_/   \_\

    Telegram: @KnetaProject
"""

def say(text: str = "") -> None:
    print(text, flush=True)


def fail(text: str, code: int = 1) -> None:
    print(f"\n[ОШИБКА] {text}\n", file=sys.stderr, flush=True)
    sys.exit(code)


#---------
# PYTHON И ЗАВИСИМОСТИ
#---------

def check_python() -> None:
    if sys.version_info < MIN_PYTHON:
        need = ".".join(map(str, MIN_PYTHON))
        have = ".".join(map(str, sys.version_info[:3]))
        fail(f"Нужен Python {need} или новее, сейчас {have}. Установите свежий Python с python.org")


def venv_python() -> str:
    folder = "Scripts" if os.name == "nt" else "bin"
    return os.path.join(VENV_DIR, folder, "python.exe" if os.name == "nt" else "python")


def file_hash(path: str) -> str:
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def ensure_environment() -> str:
    python = venv_python()
    if not os.path.exists(python):
        say("[1/4] Создаю окружение Python (один раз)...")
        subprocess.run([sys.executable, "-m", "venv", VENV_DIR], check=True)
    wanted = file_hash(REQUIREMENTS)
    current = open(REQ_STAMP, encoding="utf-8").read().strip() if os.path.exists(REQ_STAMP) else ""
    if wanted != current:
        say("[1/4] Устанавливаю зависимости...")
        result = subprocess.run([python, "-m", "pip", "install", "--disable-pip-version-check", "-r", REQUIREMENTS])
        if result.returncode != 0:
            fail("Не удалось установить зависимости. Проверьте интернет и запустите снова")
        with open(REQ_STAMP, "w", encoding="utf-8") as f:
            f.write(wanted)
    else:
        say("[1/4] Окружение Python готово")
    return python


#---------
# ПРОВЕРКА ФАЙЛОВ
#---------

def has_sources() -> bool:
    if not os.path.exists(SOURCE_FILE):
        return False
    with open(SOURCE_FILE, "r", encoding="utf-8-sig") as f:
        return any(line.strip() and not line.strip().startswith("#") for line in f)


def validate_project() -> None:
    say("[2/4] Проверяю файлы проекта...")
    for name in (CHECKER, PUBLISHER, REQUIREMENTS, SETTINGS_FILE):
        if not os.path.exists(os.path.join(BASE_DIR, name)):
            shown = os.path.relpath(name, BASE_DIR) if os.path.isabs(name) else name
            fail(f"Не найден файл {shown}. Распакуйте архив целиком и не удаляйте файлы")
    if not has_sources():
        fail(
            f"В файле {SOURCE_FILE} нет ни одного источника.\n"
            "Откройте его в блокноте, удалите пояснение и впишите ссылки на подписки,\n"
            "каждую с новой строки. Затем запустите программу снова.",
            2,
        )
    say("      источники найдены")


def read_setting(key: str) -> str:
    if not os.path.exists(SETTINGS_FILE):
        return ""
    with open(SETTINGS_FILE, "r", encoding="utf-8-sig") as f:
        for raw in f:
            line = raw.strip()
            if line.startswith("#") or "=" not in line:
                continue
            name, _, value = line.partition("=")
            if name.strip().lower() == key:
                return value.strip()
    return ""


#---------
# XRAY
#---------

def http_get(url: str, timeout: int = 30) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "Kneta", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def system_name() -> str:
    if os.name == "nt":
        return "windows"
    return "macos" if sys.platform == "darwin" else "linux"


def is_legacy_windows() -> bool:
    return system_name() == "windows" and sys.getwindowsversion().major < 10


def asset_names(pinned: bool = False) -> list[str]:
    machine = platform.machine().lower()
    system = system_name()
    if system == "windows":
        if "arm" in machine:
            return ["Xray-windows-arm64-v8a.zip"]
        is64 = machine in {"amd64", "x86_64"} or sys.maxsize > 2**32
        if is_legacy_windows():
            legacy = "Xray-win7-64.zip" if is64 else "Xray-win7-32.zip"
            plain = "Xray-windows-64.zip" if is64 else "Xray-windows-32.zip"
            return [legacy, plain] if pinned else [legacy]
        return ["Xray-windows-64.zip" if is64 else "Xray-windows-32.zip"]
    if system == "macos":
        return ["Xray-macos-arm64-v8a.zip"] if "arm" in machine else ["Xray-macos-64.zip"]
    if "aarch64" in machine or "arm64" in machine:
        return ["Xray-linux-arm64-v8a.zip"]
    return ["Xray-linux-64.zip"]


def installed_version() -> str:
    if os.path.exists(XRAY_VERSION_FILE) and os.path.exists(os.path.join(XRAY_DIR, EXE)):
        return open(XRAY_VERSION_FILE, encoding="utf-8").read().strip()
    return ""


def fetch_release(wanted: str) -> dict:
    if wanted not in {"", "latest"}:
        return json.loads(http_get(f"{API_ROOT}/tags/{wanted}").decode("utf-8"))
    names = asset_names()
    releases = json.loads(http_get(f"{API_ROOT}?per_page=30").decode("utf-8"))
    for release in releases:
        if release.get("draft"):
            continue
        have = {str(a.get("name", "")).lower() for a in release.get("assets", [])}
        if any(n.lower() in have for n in names):
            return release
    fail(f"В последних релизах Xray нет сборки под вашу систему ({', '.join(names)})")
    return {}


def parse_sha256(dgst_text: str) -> str:
    for line in dgst_text.splitlines():
        match = re.match(r"^\s*SHA2?-?256\s*=\s*([0-9a-fA-F]{64})", line)
        if match:
            return match.group(1).lower()
    return ""


def test_binary(path: str) -> bool:
    try:
        result = subprocess.run([path, "version"], capture_output=True, timeout=20)
        return result.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def install_xray(release: dict, pinned: bool = False) -> None:
    names = asset_names(pinned)
    assets = {a["name"].lower(): a["browser_download_url"] for a in release.get("assets", [])}
    name = next((n for n in names if n.lower() in assets), "")
    if not name:
        fail(f"В релизе Xray {release.get('tag_name')} нет сборки под вашу систему ({', '.join(names)})")
    tag = release["tag_name"]
    say(f"      скачиваю Xray {tag} ({name})...")
    with tempfile.TemporaryDirectory(prefix="kneta_xray_") as tmp:
        archive = os.path.join(tmp, name)
        with open(archive, "wb") as f:
            f.write(http_get(assets[name.lower()], timeout=180))
        expected = ""
        if f"{name}.dgst".lower() in assets:
            expected = parse_sha256(http_get(assets[f"{name}.dgst".lower()]).decode("utf-8", errors="ignore"))
        if expected:
            if file_hash(archive) != expected:
                fail("Контрольная сумма архива Xray не совпала. Загрузка отменена, повторите позже")
            say("      контрольная сумма совпала")
        else:
            say("      контрольная сумма в релизе не найдена, проверка пропущена")
        unpacked = os.path.join(tmp, "unpacked")
        with zipfile.ZipFile(archive) as z:
            z.extractall(unpacked)
        binary = os.path.join(unpacked, EXE)
        if not os.path.exists(binary):
            fail("В архиве Xray не найден исполняемый файл")
        if os.name != "nt":
            os.chmod(binary, 0o755)
        if not test_binary(binary):
            fail("Скачанный Xray не запускается на этом компьютере. Прежняя версия оставлена без изменений")
        with open(os.path.join(unpacked, "version.txt"), "w", encoding="utf-8") as f:
            f.write(tag + "\n")
        backup = XRAY_DIR + ".old"
        if os.path.exists(backup):
            shutil.rmtree(backup, ignore_errors=True)
        if os.path.exists(XRAY_DIR):
            os.replace(XRAY_DIR, backup)
        try:
            shutil.move(unpacked, XRAY_DIR)
        except OSError:
            if os.path.exists(backup) and not os.path.exists(XRAY_DIR):
                os.replace(backup, XRAY_DIR)
            fail("Не удалось заменить файлы Xray. Закройте программы, использующие папку xray, и повторите")
        shutil.rmtree(backup, ignore_errors=True)
    say(f"      Xray {tag} установлен")


def ensure_xray() -> None:
    say("[3/4] Проверяю Xray...")
    wanted = read_setting("xray_version").lower() or "latest"
    have = installed_version()
    try:
        release = fetch_release("" if wanted == "latest" else read_setting("xray_version"))
    except Exception as exc:
        if have:
            say(f"      не удалось проверить обновления ({exc.__class__.__name__}), использую установленный Xray {have}")
            return
        fail(f"Не удалось получить Xray с GitHub ({exc}). Проверьте интернет и запустите снова")
    latest = release.get("tag_name", "")
    if have and have == latest:
        say(f"      Xray {have}, это актуальная версия")
        return
    install_xray(release, wanted != "latest")


#---------
# ЗАПУСК
#---------

RESULT_FILES = (os.path.join("sub", "bl.txt"), os.path.join("sub", "fullbl.txt"))


def results_signature() -> tuple:
    signature = []
    for name in RESULT_FILES:
        try:
            stat = os.stat(os.path.join(BASE_DIR, name))
            signature.append((stat.st_mtime_ns, stat.st_size))
        except OSError:
            signature.append(None)
    return tuple(signature)


def run_once(python: str) -> int:
    say("[4/4] Запускаю проверку (остановить: Ctrl+C)\n")
    before = results_signature()
    code = subprocess.run([python, CHECKER]).returncode
    if code == 0 or results_signature() != before:
        subprocess.run([python, PUBLISHER])
    return code


def main() -> None:
    parser = argparse.ArgumentParser(description="Kneta: проверка прокси-конфигов")
    parser.add_argument("--loop", type=float, default=0, metavar="ЧАСЫ", help="повторять проверку каждые N часов")
    parser.add_argument("--no-update", action="store_true", help="не проверять обновления Xray")
    args = parser.parse_args()

    say(BANNER)
    check_python()
    python = ensure_environment()
    validate_project()
    if args.no_update and installed_version():
        say("[3/4] Проверка обновлений Xray пропущена")
    else:
        ensure_xray()

    while True:
        code = run_once(python)
        if args.loop <= 0:
            sys.exit(code)
        if code == 2:
            sys.exit(code)
        pause = int(args.loop * 3600)
        say(f"\nСледующий запуск через {args.loop:g} ч. Остановить: Ctrl+C")
        try:
            time.sleep(pause)
        except KeyboardInterrupt:
            say("\nОстановлено")
            sys.exit(0)
        validate_project()
        if not args.no_update:
            ensure_xray()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        say("\nОстановлено")
        sys.exit(130)
