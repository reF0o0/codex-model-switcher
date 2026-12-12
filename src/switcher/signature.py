"""Check the signing identity shared by the build and in-app installers."""
import re
import subprocess

BUNDLE_ID = 'io.github.ref0o0.codex-model-switcher'


def requirement_for(app):
    result=subprocess.run(['/usr/bin/codesign','-d','-r-',str(app)],capture_output=True,text=True,timeout=15)
    if result.returncode:raise ValueError('应用签名无法读取，未替换现有应用。')
    text=result.stdout+'\n'+result.stderr
    for line in text.splitlines():
        if 'designated =>' in line:return line.split('designated =>',1)[1].strip()
    raise ValueError('应用缺少签名身份，未替换现有应用。')


def validate_requirement(requirement):
    if 'cdhash' in requirement:raise ValueError('临时签名不能用于更新：每次构建都会改变权限身份。')
    if ('identifier "'+BUNDLE_ID+'"' not in requirement or
            not re.search(r'(?:anchor|certificate\s+(?:leaf|0))\s*(?:=\s*)?H"[a-fA-F0-9]{40}"',requirement)):
        raise ValueError('更新包必须绑定固定证书身份，不能只匹配应用名称或标识符。')
    return requirement


def validate_update(previous, candidate, migrate_legacy=False):
    validate_requirement(candidate)
    if previous==candidate:return
    if 'cdhash' in previous and migrate_legacy:return
    if 'cdhash' in previous:
        raise ValueError('旧版是临时签名；首次迁移固定身份可能需要一次权限确认。请等用户方便时再迁移，现有应用保留。')
    raise ValueError('更新的签名身份与已安装版本不同，已停止更新，现有应用和授权保留。')
