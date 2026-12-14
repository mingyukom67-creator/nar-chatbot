"""사진 모델 향상 1단계: 피자 사진마다 DINOv2(deploy 폴더의 고정 백본) 특징을 뽑는다.
출력: data/cheonan/photo_feats.npz (paths, feats[N,1536] = CLS + 패치 평균)"""
import sys, time
from pathlib import Path
import numpy as np, pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / '_pkgs55'), str(ROOT / '_pkgs')]
CODEX = ROOT.parent if (ROOT.parent / '카카오맵_연동').exists() else ROOT.parent / '코덱스'
SRC = CODEX / '배달앱_리뷰수집'
N88 = Path(r'C:\Users\mingy\Downloads\천안아산_피자집88곳_종합_20261123')
DEPLOY = Path(r'C:\Users\mingy\OneDrive\바탕 화면\deploy_lemong_20261121\deploy_lemong_20261121')
OUT = ROOT / 'data' / 'cheonan'
import torch
from PIL import Image
from transformers import AutoImageProcessor, AutoModel

P = pd.read_csv(OUT / 'photo_preds_all.csv', encoding='utf-8-sig')
P = P[P.is_pizza == 1].reset_index(drop=True)
paths = [(N88 / '04_사진' / r['사진']) if r['플랫폼'] == '네이버' else (SRC / r['사진']) for _, r in P.iterrows()]
cache = str(DEPLOY / 'hf_cache')
proc = AutoImageProcessor.from_pretrained('facebook/dinov2-base', revision='f9e44c814b', cache_dir=cache, local_files_only=True)
model = AutoModel.from_pretrained('facebook/dinov2-base', revision='f9e44c814b', cache_dir=cache, local_files_only=True, dtype=torch.float16).cuda().eval()
feats, ok = [], []
t0 = time.time(); B = 32
for i in range(0, len(paths), B):
    imgs, idx = [], []
    for j, p in enumerate(paths[i:i + B]):
        try:
            imgs.append(Image.open(p).convert('RGB')); idx.append(i + j)
        except Exception:
            pass
    if not imgs:
        continue
    x = proc(images=imgs, return_tensors='pt')['pixel_values'].cuda().half()
    with torch.no_grad():
        h = model(pixel_values=x).last_hidden_state.float()
    f = torch.cat([h[:, 0], h[:, 1:].mean(1)], 1).cpu().numpy()
    feats.append(f); ok += idx
    if (i // B) % 20 == 0:
        print(i, '/', len(paths), round(time.time() - t0), 's', flush=True)
F = np.concatenate(feats).astype(np.float32)
np.savez_compressed(OUT / 'photo_feats.npz', idx=np.array(ok), feats=F, photo=P['사진'].values[ok], platform=P['플랫폼'].values[ok], store=P['가게명'].values[ok])
print('done', F.shape, round(time.time() - t0), 's')
