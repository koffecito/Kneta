#!/usr/bin/env python3

import base64
import hashlib
import os
import re
import sys
import time
from datetime import datetime
from urllib.parse import quote

import requests

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE_DIR)

SETTINGS_FILE = os.path.join("other", "settings.txt")
TOKEN_FILE = os.path.join("other", "github_token")
SOURCE_DIR = "sub"
FILES = ("bl.txt", "fullbl.txt")
API = "https://api.github.com"
TOKEN_PATTERN = re.compile(r"^(github_pat_[A-Za-z0-9_]+|gh[pousr]_[A-Za-z0-9]+)$")
REPO_PATTERN = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


#---------
# ИСКЛЮЧЕНИЯ И ЧТЕНИЕ НАСТРОЕК
#---------

class PublishError(Exception):
    pass


def read_settings() -> dict[str, str]:
    values: dict[str, str] = {}
    if not os.path.exists(SETTINGS_FILE):
        return values
    with open(SETTINGS_FILE, "r", encoding="utf-8-sig") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            values[key.strip().lower()] = value.strip()
    return values


def read_token() -> str:
    if not os.path.exists(TOKEN_FILE):
        return ""
    with open(TOKEN_FILE, "r", encoding="utf-8-sig") as f:
        for raw in f:
            line = raw.strip()
            if line and not line.startswith("#") and TOKEN_PATTERN.match(line):
                return line
    return ""


#---------
# ЗАПРОСЫ К GITHUB
#---------

def blob_sha(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def api_request(method: str, url: str, token: str, **kwargs) -> requests.Response:
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "Kneta",
    }
    try:
        return requests.request(method, url, headers=headers, timeout=40, **kwargs)
    except requests.RequestException as exc:
        raise PublishError(f"нет связи с GitHub ({exc.__class__.__name__})") from exc


def explain(response: requests.Response) -> str:
    code = response.status_code
    if code == 401:
        return "токен не принят (неверный или истёк срок действия)"
    if code == 403:
        return "доступ запрещён: у токена нет права Contents: Read and write на этот репозиторий"
    if code == 404:
        return "репозиторий, ветка или папка не найдены (или токен не имеет доступа к этому репозиторию)"
    if code == 422:
        return "GitHub отклонил запрос (проверьте название ветки)"
    return f"ответ GitHub {code}"


def remote_sha(token: str, url: str, branch: str) -> str:
    response = api_request("GET", url, token, params={"ref": branch})
    if response.status_code == 404:
        return ""
    if response.status_code != 200:
        raise PublishError(explain(response))
    data = response.json()
    return str(data.get("sha", "")) if isinstance(data, dict) else ""


def publish_file(token: str, repo: str, branch: str, folder: str, name: str) -> tuple[str, str]:
    local = os.path.join(SOURCE_DIR, name)
    if not os.path.exists(local):
        return "нет локального файла, пропущен", ""
    with open(local, "rb") as f:
        data = f.read()
    path = f"{folder}/{name}" if folder else name
    url = f"{API}/repos/{repo}/contents/{quote(path)}"
    raw_link = f"https://raw.githubusercontent.com/{repo}/{branch}/{quote(path)}"
    for attempt in range(2):
        sha = remote_sha(token, url, branch)
        if sha == blob_sha(data):
            return "без изменений", raw_link
        body = {
            "message": f"Kneta: обновление {name} ({datetime.now().strftime('%d.%m.%Y %H:%M')})",
            "content": base64.b64encode(data).decode("ascii"),
            "branch": branch,
        }
        if sha:
            body["sha"] = sha
        response = api_request("PUT", url, token, json=body)
        if response.status_code in (200, 201):
            return ("создан" if response.status_code == 201 else "обновлён"), raw_link
        if response.status_code in (409, 422) and attempt == 0:
            time.sleep(2)
            continue
        raise PublishError(explain(response))
    raise PublishError("не удалось записать файл после повторной попытки")


#---------
# ЗАПУСК
#---------

def main() -> int:
    settings = read_settings()
    repo = settings.get("github_repo", "").strip().strip("/")
    token = read_token()
    if not repo and not token:
        return 0
    if not repo or not token:
        print("[!] GitHub: публикация не настроена полностью (нужны github_repo в settings.txt и токен в other/github_token)")
        return 0
    if not REPO_PATTERN.match(repo):
        print(f"[!] GitHub: репозиторий '{repo}' указан неверно, ожидается формат владелец/название")
        return 1
    branch = settings.get("github_branch", "").strip() or "main"
    folder = settings.get("github_folder", "").strip().strip("/")
    print(f"[+] GitHub: публикация в {repo} (ветка {branch})")
    failed = False
    for name in FILES:
        try:
            status, link = publish_file(token, repo, branch, folder, name)
        except PublishError as exc:
            print(f"[!] GitHub: {name}: {exc}")
            failed = True
            continue
        print(f"    {name}: {status}")
        if link and status != "нет локального файла, пропущен":
            print(f"      {link}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
