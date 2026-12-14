"""다른 PC 로 옮길 배포 폴더 만들기(원본은 읽기만). python tools/make_package.py [대상 폴더]
기본 대상: C:\\Users\\mingy\\레몽_챗봇_배포  (OneDrive 밖: 약 6GB 라 동기화되지 않게)"""
import shutil, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DST = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(r'C:\Users\mingy\레몽_챗봇_배포')
DEPLOY = Path(r'C:\Users\mingy\OneDrive\바탕 화면\deploy_lemong_20261121\deploy_lemong_20261121')
MAP = ROOT.parent / '카카오맵_연동' / 'map'
EXAONE = next((Path.home() / '.cache/huggingface/hub/models--LGAI-EXAONE--EXAONE-3.5-2.4B-Instruct/snapshots').iterdir())
IGN = shutil.ignore_patterns('__pycache__', '*.pyc')


def copy(src, dst):
    dst.parent.mkdir(parents=True, exist_ok=True)
    if src.is_dir():
        shutil.copytree(src, dst, ignore=IGN, dirs_exist_ok=True, symlinks=False)
    else:
        shutil.copy2(src, dst)
    print('copied', dst.relative_to(DST))


DST.mkdir(parents=True, exist_ok=True)
for f in ['app.py', 'config.json', 'README_결과보고.md']:
    copy(ROOT / f, DST / f)
for f in (ROOT / 'package').iterdir():
    copy(f, DST / f.name)
copy(ROOT / 'chatbot', DST / 'chatbot')
for f in ['chat.html', 'map.html']:
    copy(ROOT / 'web' / f, DST / 'web' / f)
for f in ['stores.js', 'config.js']:
    copy(MAP / f, DST / 'web' / 'mapdata' / f)
copy(ROOT / 'data' / 'chatbot.sqlite3', DST / 'data' / 'chatbot.sqlite3')
copy(EXAONE, DST / 'models' / 'exaone3.5-2.4b')
copy(DEPLOY / 'code' / 'src' / 'lemong', DST / 'vision_pkg' / 'code' / 'src' / 'lemong')
copy(DEPLOY / 'vision', DST / 'vision_pkg' / 'vision')
for m in ['models--facebook--dinov2-base', 'models--google--owlv2-base-patch16-ensemble', 'models--facebook--sam2.1-hiera-small']:
    copy(DEPLOY / 'hf_cache' / m, DST / 'vision_pkg' / 'hf_cache' / m)
size = sum(p.stat().st_size for p in DST.rglob('*') if p.is_file() and '.venv' not in p.parts)
print(f'done {DST}  {size / 2**30:.2f} GB')
