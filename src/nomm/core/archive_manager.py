import os
import shutil
import subprocess
import tempfile
from typing import Callable
import xml.etree.ElementTree as ET
import zipfile
import gettext
from pathlib import Path
from urllib.parse import unquote

import yaml

from nomm.core.fomod_manager import parse_fomod_xml
import rarfile

from nomm.core.tools import convert_size, write_yaml
from nomm.core.mod_manager import disable_all_mods, load_staging_metadata, merge_metadata

_ = gettext.gettext
# Point rarfile to the bundled binary
rarfile.UNRAR_TOOL = "/app/bin/unrar"

THROTTLE_RATIO = 0.01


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

def bundle_current_mods(staging_dir: str, game_name: str, progress_cb: Callable[[int, int]] | None = None) -> bool:
    files_list = get_all_relative_files(staging_dir)
    export_dir = os.path.join(Path(staging_dir).parent, "Exported Instance")
    zip_path = os.path.join(export_dir, f"{game_name}_instance.nomm")

    os.makedirs(export_dir, exist_ok=True)

    with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zip_archive:
        metadata = load_staging_metadata(os.path.join(staging_dir, '.staging.nomm.yaml'))
        new_metadata = cleanup_metadata(metadata)

        files_list = [f for f in files_list if f!='.staging.nomm.yaml']
        total_files = len(files_list)
        sent = 0
        for i, rel_path in enumerate(files_list):
            full_path = os.path.join(staging_dir, rel_path)
            zip_archive.write(full_path, arcname=rel_path)
            zip_ratio = (i+1) / total_files
            if progress_cb and ((zip_ratio - sent) >= THROTTLE_RATIO or i == total_files - 1):
                progress_cb(i+1, total_files)
                sent = zip_ratio
        zip_archive.writestr(".staging.nomm.yaml", yaml.safe_dump(new_metadata, default_flow_style=False, sort_keys=False))
    return True

def import_from_archive(source: str, staging_dir: str, deployment_path: str, erase: bool = False, progress_cb: Callable[[int, int]] | None  = None) -> bool:
    if not Path(source).exists():
        print("Tried to import a file that does not exist")
        return False

    os.makedirs(staging_dir, exist_ok=True)

    if not check_zip_integrity(source) or not check_disk_space(source, staging_dir):
        return False

    try:
        with zipfile.ZipFile(source, 'r') as zip_archive:
            updated_metadata = None
            staging_metadata_path = os.path.join(staging_dir, '.staging.nomm.yaml')
            if not erase and ".staging.nomm.yaml" in zip_archive.namelist():
                with zip_archive.open('.staging.nomm.yaml', 'r') as metadata:
                    imported_metadata: dict | None = yaml.safe_load(metadata)
                    imported_metadata = update_metadatas_deployment_path(deployment_path, imported_metadata)
                    updated_metadata = merge_instances(imported_metadata, staging_dir)
            elif not erase:
                print("User picked merge but there is no staging metadata - files have been extracted without deleting the directory content")
            else:
                current_metadata = load_staging_metadata(staging_metadata_path)
                disable_all_mods(staging_dir, current_metadata)

                if ".staging.nomm.yaml" in zip_archive.namelist():
                    with zip_archive.open('.staging.nomm.yaml', 'r') as metadata:
                        imported_metadata = yaml.safe_load(metadata)
                        updated_metadata = update_metadatas_deployment_path(deployment_path, imported_metadata)

                for mod_name, mod_info in (current_metadata.get("mods") or {}).items():
                    folder_name = mod_info.get("folder_name", mod_info.get("display_name", mod_name))
                    folder_path = os.path.join(staging_dir, folder_name)

                    if os.path.isdir(folder_path):
                        shutil.rmtree(folder_path)

                if Path(staging_metadata_path).exists() and os.path.isfile(staging_metadata_path):
                    os.unlink(staging_metadata_path)

            temp_dir = tempfile.mkdtemp(prefix = os.path.basename(staging_dir + "_temp"), dir = os.path.dirname(staging_dir))
            try:
                members = zip_archive.infolist()
                total = len(members)
                sent = 0
                for i, member in enumerate(members):
                    zip_archive.extract(member, temp_dir)

                    # Callback + throttle
                    ext_ratio = (i+1) / total
                    if progress_cb and ((ext_ratio - sent) >= THROTTLE_RATIO or i == total - 1):
                        progress_cb(i+1, total)
                        sent = ext_ratio
                # Apply the extraction into the desired directory
                for f in os.listdir(temp_dir):
                    dest = os.path.join(staging_dir, f)
                    src = os.path.join(temp_dir, f)
                    if Path(dest).exists() and os.path.isdir(dest):
                        shutil.rmtree(dest)
                    os.replace(src, dest)
                if updated_metadata is not None:
                    write_yaml(updated_metadata, os.path.join(staging_metadata_path))
            finally:
                try:
                    shutil.rmtree(temp_dir)
                except OSError:
                    print("Temp directory has not been deleted, this could be caused by a permission error")

    except (zipfile.BadZipFile, yaml.YAMLError) as e:
        print(f"Invalid instance: {e}")
        return False
    return True

def get_game_and_validate_instance(source: str) -> str | None:
    src_path = Path(source)
    if not src_path.exists():
        print("Tried to import a file that does not exist")
        return None

    if not check_zip_integrity(source):
        return None

    # TODO: implement a file scanning on import_from_archive() to import mods without
    # staging metadata and trigger the game selection
    try:
        with zipfile.ZipFile(src_path, 'r') as zip_archive:
            if ".staging.nomm.yaml" not in zip_archive.namelist():
                print("This archive is not compatible with Nomm")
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
    '''Pop the timestamp from the metadatas - this is used to set the mods as disabled when a user is importing an instance'''
    for mod_info in (metadata.get("mods") or {}).values():
        mod_info.pop("enabled_timestamp", None)
    return metadata

def merge_instances(imported_metadata: dict | None, staging_path: str) -> dict | None:
    staging_metadata_path = os.path.join(staging_path, '.staging.nomm.yaml')
    current_metadata = load_staging_metadata(staging_metadata_path)
    if not imported_metadata:
        return None

    disable_all_mods(staging_path, current_metadata)

    current_metadata = load_staging_metadata(staging_metadata_path)
    return merge_metadata(imported_metadata, current_metadata)

def update_metadatas_deployment_path(deployment_path: str, imported_metadata: dict | None) -> dict | None:
    if imported_metadata is None:
        return None
    for mods in (imported_metadata.get("mods") or {}).values():
        mods.pop("deployment_path", None)
        mods["deployment_path"] = deployment_path
    return imported_metadata


def check_zip_integrity(zip_path:str):
    try:
        with zipfile.ZipFile(zip_path) as zip_archive:
            ret = zip_archive.testzip()
            if ret is not None:
                print(f"The archive seems to be corrupter: {ret}")
                return False
    except Exception as ex:
        print("Exception:", ex)
        return False

    return True

def check_disk_space(src : str, staging_dir: str) -> bool:
    try:
        with zipfile.ZipFile(src) as zip_archive:
            zip_size = sum(info.file_size for info in zip_archive.infolist())
    except Exception as e:
        print(f"Invalid archive: {e}")
        return False

    free_space = shutil.disk_usage(staging_dir).free

    if free_space < zip_size:
        missing_space = convert_size(abs(free_space - zip_size))
        print(f"Not enough free disk space: missing {missing_space}")
        return False
    return True
