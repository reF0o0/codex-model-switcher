"""Fetch stable GitHub releases and exchange only verified, same-signer app bundles."""
import ctypes
import hashlib
from io import BytesIO
import os
from pathlib import Path
import plistlib
import re
import shutil
import stat
import subprocess
import tempfile
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
import zipfile

from .signature import BUNDLE_ID, requirement_for, validate_requirement, validate_update

RELEASES = 'https://github.com/reF0o0/codex-model-switcher/releases'
APP_NAME = 'Codex 模型切换器.app'
MAX_ARCHIVE = 64 * 1024 * 1024


def version_key(version):
    if not isinstance(version, str) or not re.fullmatch(r'[0-9]{1,9}\.[0-9]{1,9}\.[0-9]{1,9}', version):
        raise ValueError('版本号格式无效，请查看 GitHub 发布页。')
    return tuple(map(int, version.split('.')))


def fetch(url, limit):
    request = Request(url, headers={'User-Agent': 'Codex-Model-Switcher', 'Cache-Control': 'no-cache'})
    try:
        with urlopen(request, timeout=20) as response:
            final = urlsplit(response.url)
            if final.scheme != 'https' or final.hostname not in ('github.com', 'release-assets.githubusercontent.com'):
                raise ValueError('更新地址异常，请查看 GitHub 发布页。')
            if limit == 0:
                return response.url
            data = response.read(limit + 1)
            if len(data) > limit:
                raise ValueError('更新文件超出大小限制。')
            return data
    except HTTPError as error:
        raise ValueError(f'GitHub 返回 HTTP {error.code}，请稍后重试或查看发布页。') from None
    except OSError:
        raise ValueError('无法连接 GitHub，请检查网络后重试。') from None


def check_update(current):
    url = fetch(RELEASES + '/latest', 0)
    if not url.startswith(RELEASES + '/tag/v'):
        raise ValueError('无法识别 GitHub 的最新正式版，请查看发布页。')
    latest = url.removeprefix(RELEASES + '/tag/v')
    return {'latest': latest, 'newer': version_key(latest) > version_key(current)}


def download(version):
    version_key(version)
    name = f'Codex-Model-Switcher-v{version}.zip'
    url = f'{RELEASES}/download/v{version}/{name}'
    checksum = fetch(url + '.sha256', 1024).split()
    if len(checksum) != 2 or checksum[1] != name.encode():
        raise ValueError('发布包校验文件格式错误。')
    archive = fetch(url, MAX_ARCHIVE)
    if hashlib.sha256(archive).hexdigest().encode() != checksum[0].lower():
        raise ValueError('更新包 SHA-256 校验失败，请重新下载。')
    return archive


def extract_archive(data, directory):
    # ditto encodes some macOS filenames as UTF-8 without the ZIP UTF-8 flag.
    with zipfile.ZipFile(BytesIO(data), metadata_encoding='utf-8') as archive:
        entries = archive.infolist()
        if len(entries) > 4096 or sum(entry.file_size for entry in entries) > 4 * MAX_ARCHIVE:
            raise ValueError('更新包展开后超出大小限制。')
        for entry in entries:
            path = Path(entry.filename)
            mode = entry.external_attr >> 16
            if (not path.parts or path.parts[0] != APP_NAME or '..' in path.parts
                    or stat.S_IFMT(mode) not in (0, stat.S_IFDIR, stat.S_IFREG)):
                raise ValueError('更新包包含不支持的路径或文件类型。')
            output = directory / path
            if entry.is_dir():
                output.mkdir(parents=True, exist_ok=True)
                continue
            output.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(entry) as source, output.open('xb') as destination:
                shutil.copyfileobj(source, destination)
            output.chmod(0o755 if mode & 0o111 else 0o644)
    return directory / APP_NAME


def bundle_version(app):
    info = plistlib.loads((app / 'Contents/Info.plist').read_bytes())
    if info.get('CFBundleIdentifier') != BUNDLE_ID or info.get('CFBundleExecutable') != 'ProviderSwitcher':
        raise ValueError('更新包与当前应用不匹配。')
    version = info.get('CFBundleShortVersionString')
    version_key(version)
    return version


def verify_bundle(app, required, version):
    # Enforce the installed requirement against the signature, not just its declared text.
    result = subprocess.run(['/usr/bin/codesign', '--verify', '--deep', '--strict',
                             '-R=' + required, str(app)], capture_output=True, timeout=20)
    if result.returncode:
        raise ValueError('应用签名或文件完整性校验失败。')
    validate_update(required, requirement_for(app))
    if bundle_version(app) != version:
        raise ValueError('更新包内的版本号与发布版本不一致。')


def exchange_apps(first, second):
    # RENAME_SWAP leaves the prior bundle in the staging directory as a backup.
    rename = ctypes.CDLL(None, use_errno=True).renamex_np
    rename.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
    if rename(os.fsencode(first), os.fsencode(second), 0x00000002) != 0:
        raise OSError(ctypes.get_errno(), '应用替换失败')


def install_archive(target, version, data, backup_root):
    if target.is_symlink() or version_key(version) <= version_key(bundle_version(target)):
        raise ValueError('只允许安装更高版本。')
    requirement = validate_requirement(requirement_for(target))
    backup_root.mkdir(mode=0o700, parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix='update-', dir=backup_root))
    try:
        candidate = extract_archive(data, folder)
        verify_bundle(candidate, requirement, version)
        exchange_apps(target, candidate)
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    try:
        verify_bundle(target, requirement, version)
    except BaseException:
        exchange_apps(target, candidate)
        raise
    return candidate


def install_update(switcher, version, current):
    target = Path('/Applications') / APP_NAME
    if Path(__file__).resolve().parents[4] != target:
        raise ValueError('请先从“应用程序”文件夹打开切换器。')
    if version_key(version) <= version_key(current) or current != bundle_version(target):
        raise ValueError('本机版本已变化，请重新启动切换器并检查更新。')
    archive = download(version)
    backups = Path.home() / 'Library/Application Support/Codex Model Switcher/Previous Apps'
    try:
        with switcher.lock(closed=False):
            if bundle_version(target) != current:
                raise ValueError('本机应用已更新，请重新打开切换器。')
            previous = install_archive(target, version, archive, backups)
    except (zipfile.BadZipFile, plistlib.InvalidFileException, UnicodeError):
        raise ValueError('下载的更新包无法解析，请检查发布文件。') from None
    except (OSError, subprocess.SubprocessError):
        raise ValueError('安装未完成，请检查应用程序目录的写入权限和磁盘空间。') from None
    return {'version': version, 'previous': str(previous)}
