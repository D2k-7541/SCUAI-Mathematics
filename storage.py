"""SCUAI local archive. Run with other writers closed. No network access."""
import argparse
import json
import re
import shutil
import stat
import tempfile
import zipfile
from pathlib import Path
from datetime import datetime

ROOT = Path(__file__).resolve().parent
PROFILE = 'math'
NAMES = ('USER.md', 'MEMORY.md', 'FORMULAS.md', 'QUESTIONS.md')
META = 'archive.json'
LEDGER = '.review-events.json'
PENDING = '.review-pending.json'


def require(ok, why):
    if not ok:
        raise ValueError(why)


def plain(p):
    require(not p.is_symlink() and not (p.exists() and
            getattr(p.lstat(), 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT),
            '拒绝链接或重定向 ' + p.name)
    return p


def unique(pairs):
    out = dict(pairs)
    require(len(out) == len(pairs), 'JSON 字段重复')
    return out


def load(p):
    return json.loads(p.read_text('utf-8-sig'), object_pairs_hook=unique)


def files(p):
    plain(p)
    if p.is_dir():
        for q in sorted(p.iterdir()):
            yield from files(q)
    else:
        require(p.is_file(), '缺失文件 ' + p.name)
        yield p


def validate(d, marked=True):
    plain(d)
    if marked:
        meta = load(plain(d/META))
        require(meta == dict(schema=1, profile=PROFILE) and type(meta['schema']) is int,
                '院系、隔离模式或数据版本不匹配')
    require(not plain(d/PENDING).exists(), '先在原版完成待写批次')
    for f in files(d):
        if f.parent == d and f.suffix == '.json':
            load(f)
    if PROFILE.startswith('math'):
        for name in NAMES:
            require((d/name).read_text('utf-8-sig').strip(), '空档案 '+name)
        if marked:
            require((d/LEDGER).is_file(), '缺失事件账本，检查备份')
        if (d/LEDGER).exists():
            ledger = load(d/LEDGER)
            require(isinstance(ledger, dict) and all(k.strip() and isinstance(v,str)
                    and re.fullmatch('[0-9a-f]{64}',v) for k,v in ledger.items()), '事件账本异常')
    if PROFILE == 'office':
        for f in d.glob('*.local.json'):
            require(isinstance(load(f),dict),'校务档案结构异常')
    if PROFILE == 'english':
        (d/'USER.md').read_text('utf-8-sig')
        book = load(d/'events.json')
        require(book['version']==1 and isinstance(book['events'], list), '英语账本版本错误')
        ids = [row['id'] for row in book['events']]
        require(len(set(ids)) == len(ids), '英语事件重复')
    if marked:
        require((d/'attachments').is_dir(), '附件目录缺失')
        require((d/'PERSONA.md').is_file(), '缺失人格配置')
        (d/'PERSONA.md').read_text('utf-8-sig')


def legacy(root):
    names = ['USER.md','PERSONA.md','personal','attachments','私人材料','配图']
    if PROFILE.startswith('math'):
        names += list(NAMES[1:]) + [LEDGER]
    if PROFILE == 'office':
        names += ['office.local.json'] + [p.name for p in root.glob('day-*.local.json')]
    return [plain(root/n) for n in names if plain(root/n).exists()]


def backup(root, sources):
    dest = plain(root/'backups')
    dest.mkdir(exist_ok=True)
    name = dest/(datetime.now().strftime('%Y%m%d-%H%M%S-%f')+'.zip')
    with zipfile.ZipFile(name,'x',zipfile.ZIP_DEFLATED) as z:
        for src in sources:
            for f in files(src):
                z.write(f,f.relative_to(root).as_posix())
    with zipfile.ZipFile(name) as z:
        require(z.testzip() is None, '备份校验失败')
        for src in sources:
            for f in files(src):
                require(z.read(f.relative_to(root).as_posix())==f.read_bytes(),'备份期间资料变化')
    return name


def setup(root=ROOT, check=False, snapshot=False):
    root = root.resolve()
    d = plain(root/'data')
    require(not plain(root/PENDING).exists(), '先在旧版处理待写批次')
    require(not list(root.glob('*.lock')) and not list(d.glob('*.lock')), '有未完成的写入锁')
    old = legacy(root)
    if plain(d/META).exists():
        require(not old, '发现两套档案，保留现场并核对来源')
        validate(d)
        if snapshot:
            backup(root,[d])
        return []
    if PROFILE.startswith('math') and d.exists():
        require(not any((d/n).exists() for n in NAMES), '缺失 archive.json，先核对备份')
    require(not check, '尚未迁移，请运行 storage.py')
    if d.exists():
        list(files(d))
        require(not (d/PENDING).exists(), '待写批次尚未完成')
    for src in old:
        require(not (d/src.name).exists(), '同名资料冲突 '+src.name)
        list(files(src))
    fresh = PROFILE.startswith('math') and not old and not d.exists()
    if fresh:
        require(not (root/'.shadow').exists() and not (root/'STATUS.json').exists()
                and not (root/'backups').exists(), '疑似已有档案遗失，先核对备份')
    if PROFILE == 'office' and not d.exists() and not old:
        require(not (root/'backups').exists(), '未找到教务档案，请核对备份')
    sources = old + ([d] if d.exists() else [])
    if sources:
        backup(root,sources)
    with tempfile.TemporaryDirectory(dir=root,prefix='.migration-') as tmp:
        stage = Path(tmp)/'data'
        if d.exists():
            shutil.copytree(d,stage)
        else:
            stage.mkdir()
        for src in old:
            (shutil.copytree if src.is_dir() else shutil.copyfile)(src,stage/src.name)
        if fresh:
            for name in NAMES:
                shutil.copyfile(plain(root/'templates'/name),stage/name)
        if PROFILE.startswith('math') and not (stage/LEDGER).exists():
            (stage/LEDGER).write_text('{}','utf8')
        if PROFILE == 'english' and not (stage/'USER.md').exists():
            (stage/'USER.md').write_text('# 个人偏好','utf8')
        if not (stage/'PERSONA.md').exists():
            (stage/'PERSONA.md').write_text('# 个人互动设定\n\n设置状态：待选择\n角色名称：\n对我的称呼：\n性格与语气：\n互动偏好：\n形象设定（可选）：\n','utf8')
        (stage/'attachments').mkdir(exist_ok=True)
        (stage/META).write_text(json.dumps(dict(schema=1,profile=PROFILE))+'\n','utf8')
        validate(stage)
        # Keep the original set available until the new folder passes validation.
        moved = []
        installed = False
        try:
            for src in sources:
                saved = Path(tmp)/('old-'+src.name)
                src.rename(saved)
                moved.append((src,saved))
            stage.rename(d)
            installed = True
            validate(d)
        except BaseException:
            if installed:
                d.rename(stage)
            for src,saved in reversed(moved):
                saved.rename(src)
            raise
    return list(NAMES) if fresh else []


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--check',action='store_true')
    mode.add_argument('--backup',action='store_true')
    args = parser.parse_args()
    setup(check=args.check,snapshot=args.backup)
    print(PROFILE, 'data OK')
