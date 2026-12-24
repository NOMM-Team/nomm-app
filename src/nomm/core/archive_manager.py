import os
import shutil
import subprocess
import xml.etree.ElementTree as ET
import zipfile
import gettext
from pathlib import Path
from urllib.parse import unquote

import yaml

from nomm.core.fomod_manager import parse_fomod_xml
import rarfile

from nomm.core.tools import load_yaml
from nomm.core.mod_manager import load_staging_metadata

_ = gettext.gettext
# Point rarfile to the bundled binary
rarfile.UNRAR_TOOL = "/app/bin/unrar"


def get_archive_type(file_path: str) -> str:
    lower_path = file_path.lower()
    if lower_path.endswith(".zip"):
        return 'zip'
    elif lower_path.endswith(".rar"):
        return 'rar'
    elif lower_path.endswith((".7z", ".7zip", ".tar", ".gz", ".tar.gz", ".tgz")):
        return '7z'
    return 'non-archive'


# Cleaning method after extracting the archive
def delete_downloaded_archive(widget, btn, file_name):
    zip_path = os.path.join(widget.downloads_path, file_name)
    if os.path.exists(zip_path):
        os.remove(zip_path)


def extract_archive(archive_path: str, destination_path: str, deployment_target={}) -> bool:
    arc_type = get_archive_type(archive_path)
    os.makedirs(destination_path, exist_ok=True)

    if deployment_target.get("extract_mod_archives") is False:  # rare case: mod must be kept as archive
        shutil.copy2(archive_path, destination_path)
    else:  # standard case: the mod is extracted
        try:
            if arc_type == "zip":
                with zipfile.ZipFile(archive_path, 'r') as zf:
                    zf.extractall(destination_path)
            elif arc_type == "rar":
                with rarfile.RarFile(archive_path, 'r') as rf:
                    rf.extractall(destination_path)
            elif arc_type == "7z":
                subprocess.run(
                    ["7z", "x", archive_path, f"-o{destination_path}", "-y"],
                    capture_output=True,
                    text=True,
                    check=True
                )
            else:  # if it's not an archive, we can just copy contents over
                shutil.copy2(archive_path, destination_path)
        except Exception as e:
            raise Exception(f"Error while extracting {arc_type} : {e}")
            return False

    for root, dirs, files in os.walk(destination_path):
        for file_name in files:
            if "\\" in file_name:
                broken_file_path = os.path.join(root, file_name)
                relative_segments = file_name.split("\\")

                correct_file_path = os.path.join(root, *relative_segments)
                correct_dir_path = os.path.dirname(correct_file_path)

                os.makedirs(correct_dir_path, exist_ok=True)

                shutil.move(broken_file_path, correct_file_path)
                print(_(f"[!] Corrected path malformation: {file_name} -> {os.path.join(*relative_segments)}"))
    return True


# Builds path toward the desired file by returning the files one by one in a list of string
def get_all_relative_files(directory_path: str) -> list[str]:
    all_files = []
    for root, _, files in os.walk(directory_path):
        for file in files:
            full_path = os.path.join(root, file)
            rel_path = os.path.relpath(full_path, directory_path)
            all_files.append(rel_path.replace('\\', '/'))
    return all_files


# Drop file on the download tab to import mods
def process_dropped_files(uri_list: list[str], destination_path: str) -> list[str]:
    # Init var
    copied_files = []
    dest_path = Path(destination_path)
    dest_path.mkdir(parents=True, exist_ok=True)

    # For each file/archive dropped
    for uri in uri_list:
        if not uri.strip():
            continue

        file_path = unquote(uri.replace('file://', '').strip())
        file_path = file_path.replace('\r', '').replace('\n', '')

        src_file = Path(file_path)

        if src_file.is_file():
            try:
                target_file = dest_path / src_file.name
                # Copy 2 is like shutil.copy but keeps metadata
                shutil.copy2(src_file, target_file)
                copied_files.append(src_file.name)
            except Exception as e:
                print(f"Error while copying  {src_file.name}: {e}")

    return copied_files


def prepare_mod_installation(parent, archive_full_path, mod_staging_dir, filename, deployment_target: dict):
    if extract_archive(archive_full_path, mod_staging_dir, deployment_target):
        files = get_all_relative_files(mod_staging_dir)

        if not files:
            parent.show_message(_("Error"), _("No files were found in your mod archive."))
            return

        fomod_xml_path = next((f for f in files if f.lower().endswith("fomod/moduleconfig.xml")), None)
        fomod_metadata = None

        if fomod_xml_path:
            xml_path = os.path.join(mod_staging_dir, fomod_xml_path)
            tree = ET.parse(xml_path)
            fomod_metadata = parse_fomod_xml(tree.getroot())

        data = {
            'files': files,
            'fomod': fomod_metadata
        }
        return data
    return None

def bundle_current_mods(staging_dir: str, game_name: str) -> bool:
    files_list = get_all_relative_files(staging_dir)
    export_dir = os.path.join(Path(staging_dir).parent, "Exported Instance")
    zip_path = os.path.join(export_dir, f"{game_name}_instance.nomm")

    os.makedirs(export_dir, exist_ok=True)

    with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zip_archive:
        metadata = load_staging_metadata(os.path.join(staging_dir, '.staging.nomm.yaml'))
        new_metadata = cleanup_metadata(metadata)

        for rel_path in files_list:
            if rel_path == '.staging.nomm.yaml':
                continue
            full_path = os.path.join(staging_dir, rel_path)
            zip_archive.write(full_path, arcname=rel_path)
        zip_archive.writestr(".staging.nomm.yaml", yaml.safe_dump(new_metadata, default_flow_style=False, sort_keys=False))
    return True

def import_from_archive(source: str, staging_dir: str) -> bool:
    if not Path(source).exists():
        print("Tried to import a file that does not exist")
        return False
    try:
        os.makedirs(staging_dir, exist_ok=True)
        with zipfile.ZipFile(source, 'r') as zip_archive:
            zip_archive.extractall(staging_dir)
    except zipfile.BadZipFile as e:
        print(f"Invalid instance: {e}")
        return False
    return True

def get_game_and_validate_instance(source: str) -> str | None:
    src_path = Path(source)
    if not src_path.exists():
        print("Tried to import a file that does not exist")
        return None

    try:
        with zipfile.ZipFile(src_path, 'r') as zip_archive:
            if ".staging.nomm.yaml" not in zip_archive.namelist():
                print("This archive is not considered as compatible")
                return None
            with zip_archive.open('.staging.nomm.yaml', 'r') as metadata:
                result: dict | None = yaml.safe_load(metadata)
                if not result:
                    return None

    except (zipfile.BadZipFile, yaml.YAMLError) as e:
        print(f"Invalid instance archive: {e}")
        return None

    info = result.get("info") if isinstance(result, dict) else None
    game = info.get("game") if isinstance(info, dict) else None
    return game or None

def cleanup_metadata(metadata: dict) -> dict:
    for mod_info in (metadata.get("mods") or {}).values():
        mod_info.pop("enabled_timestamp", None)
    return metadata
