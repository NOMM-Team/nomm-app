import math
from xmlrpc.client import Boolean
import json
import os
import yaml
import requests
import re
import html
import urllib
import configparser
import subprocess
import datetime
import time
import gettext
from pathlib import Path
from packaging.version import parse, InvalidVersion
from gi.repository import GLib, Gio

_ = gettext.gettext


def load_yaml(path: str) -> dict:
    if os.path.exists(path):
        try:
            with open(path, 'r', encoding='utf-8') as f:
                return yaml.safe_load(f) or {}
        except Exception as e:
            print(f"Error while loading {path}: {e}")
            return {}


def write_yaml(data: dict, path: str) -> bool:
    # difference here: creates the path if needed
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        with open(path, 'w', encoding='utf-8') as f:
            yaml.safe_dump(data, f, default_flow_style=False, sort_keys=False)
            return True
    except Exception as e:
        print(f"Error while writing in {path}: {e}")
        return False
    return False


def timestamp_converter(timestamp: str, timestamp_type="short") -> str:
    """Converts standard time timestamps (2026-04-28 15:52:14.249614) into localised text"""

    # TODO: review this method to produce a nicer timestamp format
    legible_timestamp = timestamp
    try:
        timestamp.strftime("%c")
    except ValueError:
        print(f"Could not translate timestamp: {timestamp}")
        return timestamp
    if timestamp_type == "long":  # used for tooltips
        return timestamp.strftime("%c")
    if timestamp_type == "short":  # used for the base UI
        return timestamp.strftime("%x %H:%M")
    return legible_timestamp


def translate_fuse_path(folder_info) -> tuple[str, str]:
    folder_path = folder_info.get_path()
    translated_path = ""
    if "run/user" in folder_path:
        print(f"Detected sandboxed path: {folder_path}")
        try:
            # Get FileInfo for File
            file_info = folder_info.query_info("xattr::document-portal.host-path", Gio.FileQueryInfoFlags.NONE, None)

            # Query file attribute for real path
            real_path = file_info.get_attribute_string("xattr::document-portal.host-path")
            if real_path is not None:  # Attribute does not exist if None
                print(f"Real path parsed: {real_path}")
                translated_path = real_path
        except GLib.Error:
            print("Can not get real path. If you see this message you will need to manually give NOMM host filesystem permissions.")
    return folder_path, translated_path


def retrieve_casesensitive_paths(path: str):
    parts = path.split('/')
    part_list = ['/']
    for part in parts[1:]:
        try:
            new_path = os.path.join(*part_list) if part_list else '/'
        except TypeError as e:
            print(f"[!] Error: {e}")
            return None
        found_item = next((f for f in os.listdir(new_path) if f.lower() == part.lower()), None)
        if found_item:
            part_list.append(found_item)
    path = os.path.join(*part_list)
    return path


# TODO: change this method so it becomes an async method (heavy gains for multiple images downloads)
def download_image(url: str, save_path: str) -> bool:
    # Send a GET request to the URL
    response = requests.get(url, stream=True)

    Path(save_path).parent.mkdir(parents=True, exist_ok=True)

    # Check if the request was successful (Status Code 200)
    if response.status_code == 200:
        with open(save_path, 'wb') as f:
            for chunk in response.iter_content(1024):
                f.write(chunk)
        print(f"Image successfully downloaded and stored in cache: {save_path}")
        return True
    else:
        print(f"Failed to download image. Status code: {response.status_code}")
        return False


def process_bbcode(raw_desc: str) -> str:

    # 1. Convert BBCode/HTML-ish to Pango Markup
    pango_text = raw_desc.replace("<br />", "\n")
    pango_text = pango_text.replace("[b]", "<b>").replace("[/b]", "</b>")
    pango_text = pango_text.replace("[u]", "<u>").replace("[/u]", "</u>")
    pango_text = pango_text.replace("[i]", "<i>").replace("[/i]", "</i>")

    # Handle centering
    pango_text = pango_text.replace("[center]", "").replace("[/center]", "")

    # Handle fonts
    pango_text = re.sub(r'\[font=([^\]]+)\]', r'<span font_family="\1">', pango_text)
    pango_text = pango_text.replace("[/font]", "</span>")

    # Handle lists
    pango_text = pango_text.replace("[*]", "  • ").replace("[list]", "").replace("[/list]", "").replace("[/*]", "")

    # Handle colors: [color=#hex] -> <span foreground="#hex">
    pango_text = re.sub(r'\[color=([^\]]+)\]', r'<span foreground="\1">', pango_text)
    pango_text = pango_text.replace("[/color]", "</span>")

    # Handle sizes: [size=4] -> <span size="large">
    pango_text = re.sub(r'\[size=[^\]]+\]', r'<span size="large">', pango_text)
    pango_text = pango_text.replace("[/size]", "</span>")

    # Handle urls
    pango_text = re.sub(
        r'\[url=([^\]]+)\](.*?)\[/url\]',
        r'<a href="\1">\2</a>',
        pango_text,
        flags=re.DOTALL
    )

    # Handle youtube links
    pango_text = re.sub(
        r'\[youtube\](.*?)\[/youtube\]',
        r'<a href="https://youtu.be/\1">YouTube Video (\1)</a>',
        pango_text,
        flags=re.DOTALL
    )

    # Remove image tags
    pango_text = re.sub(r'\[img\].*?\[/img\]', '', pango_text)

    # Handle line tags
    divider = '<span foreground="gray">' + ("─" * 40) + '</span>'
    pango_text = pango_text.replace("[line]", f"\n{divider}\n")

    # Handle spoiler tags
    pango_text = pango_text.replace("[spoiler]", "\n--- SPOILER ---\n").replace("[/spoiler]", "\n----------------\n")

    pango_text = re.sub(r'\n\s*\n', '\n', pango_text)  # Collapse excessive newlines

    print("BBCode successfuly parsed into HTML")
    return pango_text


def sanitize_for_pango(raw_html: str) -> str:
    """Class-free HTML sanitizer that auto-closes unclosed tags for GTK Pango. Mainly used for GameBanana descriptions."""
    if not raw_html:
        return ""

    text = raw_html
    text = re.sub(r'<br\s*/?>', '\n', text, flags=re.IGNORECASE)
    text = re.sub(r'</?(p|div)[^>]*>', '\n', text, flags=re.IGNORECASE)
    text = re.sub(r'<a\s+[^>]*href=["\']([^"\']+)["\'][^>]*>', r'___A_HREF___\1___', text, flags=re.IGNORECASE)
    text = re.sub(r'</a>', '___A_END___', text, flags=re.IGNORECASE)
    text = re.sub(r'<(b|strong)[^>]*>', '___B_START___', text, flags=re.IGNORECASE)
    text = re.sub(r'</(b|strong)>', '___B_END___', text, flags=re.IGNORECASE)
    text = re.sub(r'<(i|em)[^>]*>', '___I_START___', text, flags=re.IGNORECASE)
    text = re.sub(r'</(i|em)>', '___I_END___', text, flags=re.IGNORECASE)
    text = re.sub(r'<u[^>]*>', '___U_START___', text, flags=re.IGNORECASE)
    text = re.sub(r'</u>', '___U_END___', text, flags=re.IGNORECASE)
    text = re.sub(r'<[^>]+>', '', text)
    text = html.escape(text)
    text = text.replace('___B_START___', '<b>').replace('___B_END___', '</b>')
    text = text.replace('___I_START___', '<i>').replace('___I_END___', '</i>')
    text = text.replace('___U_START___', '<u>').replace('___U_END___', '</u>')
    text = re.sub(r'___A_HREF___(.*?)___', r'<a href="\1">', text)
    text = text.replace('___A_END___', '</a>')
    for tag in ['b', 'i', 'u', 'a']:
        open_count = len(re.findall(f'<{tag}[^>]*>', text))
        close_count = len(re.findall(f'</{tag}>', text))
        if open_count > close_count:
            text += f"</{tag}>" * (open_count - close_count)

    return text.strip()


def list_archives(archives_directory: str):

    ARCHIVE_MIME_TYPES = {
                "application/zip",
                "application/x-zip-compressed",
                "application/x-rar",
                "application/vnd.rar",
                "application/x-rar-compressed",
                "application/x-7z-compressed"
            }

    archive_list = []

    for file in os.listdir(archives_directory):
        full_path = os.path.join(archives_directory, file)

        if not os.path.isfile(full_path):
            continue

        try:
            gio_file = Gio.File.new_for_path(full_path)
            file_info = gio_file.query_info("standard::content-type", Gio.FileQueryInfoFlags.NONE, None)
            mime_type = file_info.get_content_type()

            # If the OS identifies it as a known archive file type, pull it in
            if mime_type in ARCHIVE_MIME_TYPES:
                archive_list.append(file)
            else:
                if "yaml" not in mime_type and "zerosize" not in mime_type:
                    print(f"[i] Could not identify mime type in download folder: {mime_type}")
        except Exception as e:
            print(f"Error reading file metadata for {file}: {e}")

    return archive_list


def slugify(text: str) -> str:
    return re.sub(r'[^a-z0-9]', '', text.lower())


def load_cached_assets(game_name: str, platform: str) -> dict[str, str]:
    """Attempts to load game poster and hero from cache, or downloads them"""
    from nomm.core.user_config import DATA_DIR
    cache_base = os.path.join(DATA_DIR, "image-cache", f"{platform}", f"{game_name}")

    if os.path.exists(cache_base):
        existing_files = {}
        for entry in os.listdir(cache_base):
            if entry.startswith("art_grid"):
                existing_files["poster"] = os.path.join(cache_base, entry)
            elif entry.startswith("art_hero"):
                existing_files["hero"] = os.path.join(cache_base, entry)

        if "poster" in existing_files:
            print(f"Using cached assets for {game_name}")
            return existing_files

    return None


def get_flathub_package_version(headers: dict, package: str) -> list:
    url = f"https://flathub.org/api/v2/appstream/{package}"
    try:
        response = requests.get(url, headers=headers)
    except requests.exceptions.ConnectionError as e:
        print(f"[!] Could not connect to flathub servers: {e}")
        return None

    if response.status_code == 200:
        release_versions = []
        flathub_data_json = response.json()
        for release in flathub_data_json["releases"]:
            release_versions.append(release["version"])
        return release_versions
    else:
        return None


def load_nomm_version() -> str:
    base_dir = os.path.dirname(os.path.abspath(__file__))
    release_bites_path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(base_dir))), "release_bites.yaml")
    if not os.path.exists(release_bites_path):
        release_bites_path = "/app/bin/release_bites.yaml"

    with open(release_bites_path, 'r') as f:
        release_bites = list(yaml.safe_load_all(f))

    return release_bites[0]["Version"]


def get_bundled_data_dir() -> str:
    """Returns the absolute path to the directory containing assets/ and config files."""
    candidates = [
        "/app/share/nomm",  # Flatpak directory
        os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))  # Local python dir
    ]

    for path in candidates:
        if os.path.exists(os.path.join(path, "assets")) or os.path.exists(os.path.join(path, "resources.gresource.xml")):
            return path

    # Default fallback to current working directory
    return os.getcwd()


def interpret_filter_string(input_string):
    output_list = []
    if not input_string:
        return None
    elif "," in input_string:
        output_list = input_string.split(",")
    elif ";" in input_string:
        output_list = input_string.split(";")
    else:
        output_list = [input_string]
    return output_list


def get_latest_github_release_asset_url(
    repo_url: str, filename_pattern: str
) -> str:
    """Queries GitHub's API for the latest release of a repository and returns

    the direct download URL for an asset matching the regex pattern.

    :param repo_url: Full URL to the GitHub repository (e.g.,
    'https://github.com/Kron4ek/Wine-Builds')
    :param filename_pattern: Regex pattern string to match against asset filenames
    :return: Direct download URL string for the matching asset
    """
    # Parse 'owner' and 'repo' from the GitHub URL
    parsed_path = urllib.parse.urlparse(repo_url).path.strip("/")
    parts = parsed_path.split("/")

    if len(parts) < 2:
        raise ValueError(f"Invalid GitHub repository URL: {repo_url}")

    owner, repo = parts[0], parts[1].replace(".git", "")

    # Query GitHub's API for the latest release metadata
    api_url = f"https://api.github.com/repos/{owner}/{repo}/releases/latest"
    headers = {
        "User-Agent": "Mozilla/5.0",
        "Accept": "application/vnd.github.v3+json",
    }

    req = urllib.request.Request(api_url, headers=headers)
    try:
        with urllib.request.urlopen(req) as response:
            release_data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise RuntimeError(
            f"Failed to fetch release metadata from GitHub API (HTTP {e.code}): {e.reason}"
        )

    # Compile the regex pattern (case-insensitive for convenience)
    pattern = re.compile(filename_pattern, re.IGNORECASE)

    # Find asset matching the regex pattern
    assets = release_data.get("assets", [])
    for asset in assets:
        asset_name = asset.get("name", "")
        if pattern.search(asset_name):
            return asset["browser_download_url"]

    available_assets = [a.get("name") for a in assets]
    raise FileNotFoundError(
        f"No asset matching regex '{filename_pattern}' found in latest release ({release_data.get('tag_name')}). "
        f"Available assets: {available_assets}"
    )


def get_dir_size_bytes(folder_path: Path | str) -> int:
    """Fast recursive directory size calculation using os.walk."""
    total_size = 0
    for root, _, files in os.walk(folder_path):
        for f in files:
            fp = os.path.join(root, f)
            try:
                # Use lexists to safely skip broken symlinks
                if os.path.exists(fp) and not os.path.islink(fp):
                    total_size += os.path.getsize(fp)
            except OSError:
                # Ignore permission errors or unreadable files
                continue
    return total_size


def format_gb_size(size_bytes: int) -> str:
    """Formats bytes directly into GB (or MB if under 1 GB)."""
    gb_size = size_bytes / (1024**3)
    if gb_size >= 1.0:
        return f"{gb_size:.2f} GB"

    mb_size = size_bytes / (1024**2)
    return f"{mb_size:.1f} MB"


def format_count(value: int) -> str:
    """Formats a non-negative integer with K/M suffixes, keeping the numeric part <= 3 chars."""
    if value < 1000:
        return str(value)

    for threshold, suffix in ((1_000_000, "M"), (1_000, "K")):
        if value >= threshold:
            scaled = value / threshold
            if scaled < 10:
                formatted = f"{scaled:.1f}"
                if len(formatted) > 3:
                    formatted = f"{int(scaled)}"
            else:
                formatted = f"{int(scaled)}"
            return f"{formatted}{suffix}"

    return str(value)


def get_flatpak_context():
    info_path = "/.flatpak-info"
    if not os.path.exists(info_path):
        return None  # Not running inside a Flatpak

    config = configparser.ConfigParser()
    config.read(info_path)

    permissions = {
        "talk-name": []
    }

    if "Context" in config:
        for key, value in config["Context"].items():
            permissions[key] = value.strip(";").split(";")

    if "Session Bus Policy" in config:
        for dbus_name, policy in config["Session Bus Policy"].items():
            if policy == "talk":
                permissions["talk-name"].append(dbus_name)

    return permissions


def get_missing_rights(inaccessible_library_paths, inaccessible_essential_paths, permissions):
    inacessible_paths = inaccessible_library_paths + inaccessible_essential_paths
    if not permissions:
        return inacessible_paths
    fs_permissions = [p.split(":")[0] for p in permissions.get("filesystems", [])]

    actually_missing_paths = []
    for path in inacessible_paths:
        if path in fs_permissions:
            print(f"Detected a no longer accessible library that NOMM still has rights to: {path}")
        else:
            actually_missing_paths.append(path)
    return actually_missing_paths


def flatpak_launch_permitted(flatpak_permissions: dict) -> bool:
    """Checks if the Flatpak sandbox context permits spawning/launching other Flatpaks."""
    # If not running inside a Flatpak sandbox, there are no sandbox restrictions
    if flatpak_permissions is None:
        return True
    print(f"permissions:{flatpak_permissions}")
    if "org.freedesktop.flatpak" in flatpak_permissions.get("talk-name", []):  # Permission to talk to Flatpak service over D-Bus
        return True
    if "session-bus" in flatpak_permissions.get("sockets", []):  # Full access to session D-Bus allows communicating with the Flatpak service
        return True
    return False


def launch_flatpak(flatpak_id: str) -> bool:
    """Launches a Flatpak app asynchronously using its application ID."""
    if not flatpak_id:
        return False

    is_sandboxed = os.path.exists("/.flatpak-info")

    if is_sandboxed:
        # Use flatpak-spawn to run the command on the host system
        cmd = ["flatpak-spawn", "--host", "flatpak", "run", flatpak_id]
    else:
        # Running directly on host
        cmd = ["flatpak", "run", flatpak_id]

    try:
        # Popen runs the process in the background without blocking execution
        subprocess.Popen(cmd)
        return True
    except (OSError, subprocess.SubprocessError) as e:
        print(f"Failed to launch Flatpak '{flatpak_id}': {e}")
        return False


def is_an_upgrade(old_version, new_version) -> Boolean | None:
    try:
        old_version_parsed = parse(old_version)
        new_version_parsed = parse(new_version)
    except InvalidVersion:
        print("[!] Could not parse version identifier, defaulting to upgrade")
        return None
    if old_version_parsed < new_version_parsed:
        return True
    else:
        return False


def format_relative_date(unix_seconds: int | float | None) -> tuple[str, str]:
    """Returns `(short_label, full_date_tooltip)` for a Unix timestamp in seconds."""
    if not unix_seconds or unix_seconds <= 0:
        return "—", ""

    ts = float(unix_seconds)
    dt = datetime.datetime.fromtimestamp(ts)
    full_date = dt.strftime("%Y-%m-%d %H:%M")

    delta_seconds = max(0, int(time.time() - ts))

    if delta_seconds < 60:
        return _("just now"), full_date
    if delta_seconds < 3600:
        mins = delta_seconds // 60
        return _("{n} minute ago").format(n=mins) if mins == 1 else _("{n} minutes ago").format(n=mins), full_date
    if delta_seconds < 86400:
        hours = delta_seconds // 3600
        return _("{n} hour ago").format(n=hours) if hours == 1 else _("{n} hours ago").format(n=hours), full_date

    days = delta_seconds // 86400
    if days < 7:
        return _("{n} day ago").format(n=days) if days == 1 else _("{n} days ago").format(n=days), full_date
    if days < 30:
        weeks = max(1, days // 7)
        return _("{n} week ago").format(n=weeks) if weeks == 1 else _("{n} weeks ago").format(n=weeks), full_date
    if days < 365:
        months = max(1, days // 30)
        return _("{n} month ago").format(n=months) if months == 1 else _("{n} months ago").format(n=months), full_date

    years = max(1, days // 365)
    return _("{n} year ago").format(n=years) if years == 1 else _("{n} years ago").format(n=years), full_date


def parse_iso_timestamp(value) -> float:
    if not value:
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, datetime.datetime):
        return value.timestamp()
    if isinstance(value, str):
        s = value.strip()
        if not s:
            return 0.0
        try:
            return float(s)
        except ValueError:
            pass
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        return datetime.datetime.fromisoformat(s).timestamp()
    return 0.0

def convert_size(size_bytes):
   if size_bytes == 0:
       return "0 B"
   size_name = ("B", "KB", "MB", "GB", "TB", "PB", "EB", "ZB", "YB")
   i = math.floor(math.log(size_bytes, 1024))
   p = math.pow(1024, i)
   s = round(size_bytes / p, 2)
   return (f"{s} {size_name[i]}")
