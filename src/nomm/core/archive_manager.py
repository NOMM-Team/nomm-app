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

from _pytest.tmpdir import tmp_path
import yaml

from nomm.core.fomod_manager import parse_fomod_xml
import rarfile

from nomm.core.tools import convert_size, write_yaml
from nomm.core.mod_manager import completely_uninstall_mod, load_staging_metadata, merge_metadata

_ = gettext.gettext
# Point rarfile to the bundled binary
rarfile.UNRAR_TOOL = "/app/bin/unrar"

THROTTLE_RATIO = 0.01
STAGING_META = ".staging.nomm.yaml"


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
    staging_metadata = load_staging_metadata(os.path.join(staging_dir, STAGING_META))
    installed_mods = staging_metadata["mods"]
    folders = [info.get("folder_name", info.get("display_name", name)) for name, info in installed_mods.items()]
    files_list = []
    for folder in folders:
        for rel_path in get_all_relative_files(os.path.join(staging_dir, folder)):
            files_list.append(os.path.join(folder, rel_path))
    export_dir = os.path.join(Path(staging_dir).parent, "Exported Instance")
    zip_path = os.path.join(export_dir, f"{game_name}_instance.nomm")
    tmp_zip = zip_path + ".part"


    try:
        os.makedirs(export_dir, exist_ok=True)
        with zipfile.ZipFile(tmp_zip, 'w', zipfile.ZIP_DEFLATED) as zip_archive:
            metadata = load_staging_metadata(os.path.join(staging_dir, STAGING_META))
            new_metadata = cleanup_metadata(metadata)

            total_files = len(files_list)
            sent = 0
            for i, rel_path in enumerate(files_list):
                full_path = os.path.join(staging_dir, rel_path)
                zip_archive.write(full_path, arcname=rel_path)
                zip_ratio = (i+1) / total_files
                if progress_cb and ((zip_ratio - sent) >= THROTTLE_RATIO or i == total_files - 1):
                    progress_cb(i+1, total_files)
                    sent = zip_ratio
            zip_archive.writestr(STAGING_META, yaml.safe_dump(new_metadata, default_flow_style=False, sort_keys=False))
        os.replace(tmp_zip, zip_path)
    except OSError as e:
        print(f"Export failed: {e}")
        if os.path.exists(tmp_zip):
            os.unlink(tmp_zip)
        return False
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
            staging_metadata_path = os.path.join(staging_dir, STAGING_META)
            current_metadata = load_staging_metadata(staging_metadata_path)
            imported_metadata = read_archive_metadata(zip_archive)
            if imported_metadata is None:
                print("There is no staging metadata in the instance")
                return False

            temp_dir = tempfile.mkdtemp(prefix = os.path.basename(staging_dir + "_temp"), dir = os.path.dirname(staging_dir))
            try:
                extract_to_temp(zip_archive, temp_dir, progress_cb)
                updated_metadata = prepare_instance_deployment(imported_metadata, current_metadata, staging_dir, deployment_path, erase)
                move_temp_into_staging(staging_dir, temp_dir)
                if not write_yaml(updated_metadata, staging_metadata_path):
                    return False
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
            result = read_archive_metadata(zip_archive)
    except (zipfile.BadZipFile, yaml.YAMLError) as e:
        print(f"Invalid instance archive: {e}")
        return None

    if result is None:
        print("This archive is not compatible with Nomm")
        return None
    return (result.get("info") or {}).get("game") or None

def cleanup_metadata(metadata: dict) -> dict:
    '''Pop the timestamp and the deployment path from the metadatas - this is used to set the mods as disabled when a user is importing an instance'''
    for mod_info in (metadata.get("mods") or {}).values():
        mod_info.pop("enabled_timestamp", None)
        mod_info.pop("deployment_path", None)
    return metadata

def update_metadatas_deployment_path(deployment_path: str, imported_metadata: dict) -> dict:
    for mod_info in (imported_metadata.get("mods") or {}).values():
        mod_info["deployment_path"] = deployment_path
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

def read_archive_metadata(zip_archive: zipfile.ZipFile) -> dict | None:
    if STAGING_META not in zip_archive.namelist():
        return None
    with zip_archive.open(STAGING_META) as m:
        metadata = yaml.safe_load(m)
    return metadata if isinstance(metadata, dict) else None

def move_temp_into_staging(staging_dir: str, temp_dir: str):
    # Apply the extraction into the desired directory
    for f in os.listdir(temp_dir):
        dest = os.path.join(staging_dir, f)
        src = os.path.join(temp_dir, f)
        if os.path.isdir(dest):
            shutil.rmtree(dest)
        os.replace(src, dest)

def extract_to_temp(zip_archive: zipfile.ZipFile, temp_dir: str, progress_cb: Callable[[int, int]] | None = None):
    members = [f for f in zip_archive.infolist() if f.filename != STAGING_META]
    total = len(members)
    sent = 0
    for i, member in enumerate(members):
        zip_archive.extract(member, temp_dir)

        # Callback + throttle
        ext_ratio = (i+1) / total
        if progress_cb and ((ext_ratio - sent) >= THROTTLE_RATIO or i == total - 1):
            progress_cb(i+1, total)
            sent = ext_ratio

def prepare_instance_deployment(imported_metadata: dict, current_metadata: dict, staging_dir: str, deployment_path: str, erase: bool = False) -> dict:
    imported_metadata = update_metadatas_deployment_path(deployment_path, imported_metadata)
    current_mods = current_metadata["mods"]
    imported_mods = imported_metadata.get("mods") or {}
    if erase:
        mods_to_remove = current_mods
    else:
        mods_to_remove = {name: info for name, info in current_mods.items() if name in imported_mods}

    for mod_name, mod_info in mods_to_remove.items():
        folder_name = mod_info.get("folder_name", mod_info.get("display_name", mod_name))
        completely_uninstall_mod(os.path.join(staging_dir, folder_name), mod_info.get("deployment_path", ""), mod_info.get("mod_files", []))

    if erase:
        updated_metadata = imported_metadata
    else:
        updated_metadata = merge_metadata(imported_metadata, current_metadata)
    return updated_metadata
