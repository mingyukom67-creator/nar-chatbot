"""deploy(lemong)의 피자 사진 모델을 그대로 불러 쓴다(가중치·코드 수정 없음, 읽기만).
사진 → 피자 여부·토핑 면적 비율 → 챗봇의 피자 토핑 검색 조건으로 이어 준다."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from .llm import DEPLOY

# 토핑 이름(비전 모델 클래스) → 챗봇 토핑 키
VISION_TO_KEY = {'페퍼로니·살라미': 'pepperoni', '올리브': 'olive', '버섯': 'mushroom', '피망·파프리카': 'pepper', '양파': 'onion', '햄': 'ham', '옥수수': 'corn'}
VISION_TO_STYLE = {'불고기': '불고기', '새우': '쉬림프', '감자·웨지감자': '포테이토', '고구마·단호박': '고구마', '베이컨': '베이컨', '파인애플': '하와이안'}


def load_vision():
    os.environ['HF_HUB_CACHE'] = str(DEPLOY / 'hf_cache')       # 사진 기반 모델(dinov2·owlv2·sam2)은 deploy 폴더에서
    os.environ['HF_HUB_OFFLINE'] = '1'
    import huggingface_hub.constants as C
    C.HF_HUB_CACHE = str(DEPLOY / 'hf_cache')
    src = str(DEPLOY / 'code' / 'src')
    if src not in sys.path:
        sys.path.insert(0, src)
    from lemong.vision.service import VisionService
    return VisionService(DEPLOY / 'vision')


def analyze_and_explain(vs, img) -> dict:
    from . import search as S
    res = vs.analyze(img)
    if not res.get('is_pizza'):
        return {'is_pizza': False, 'answer': f"피자로 보이지 않아요(피자 점수 {res.get('pizza_score')}). 피자가 잘 보이는 사진으로 다시 올려 주세요.", 'raw': res}
    share = res.get('topping_share') or {}
    keys, lines = [], []
    styles = []
    for name, v in sorted(share.items(), key=lambda kv: -kv[1]):
        k = VISION_TO_KEY.get(name)
        lines.append(f'{name} {round(100 * v, 1)}%')
        if k and v >= 0.01 and k not in keys:
            keys.append(k)
        st = VISION_TO_STYLE.get(name)
        if st and v >= 0.01 and st not in styles:
            styles.append(st)
    words = [S.TOPPING_KO[k] for k in keys] + styles
    reg = res.get('region_share') or {}
    ans = '사진 모델 추정 결과예요. ' + (f"토핑 면적: {', '.join(lines)}." if lines else '토핑을 뚜렷하게 찾지 못했어요.')
    if reg:
        ans += f" 피자 면적 중 크러스트 {round(100 * reg.get('크러스트', 0))}%, 치즈·소스 {round(100 * (reg.get('치즈', 0) + reg.get('소스', 0)))}%, 토핑 {round(100 * reg.get('토핑', 0))}%."
    if words:
        ans += ' 비슷한 토핑의 피자집을 찾으려면 아래 버튼을 눌러 주세요.'
    ans += ' (사진 모델은 처음 보는 사진에서 토핑 면적 오차가 클 수 있어요.)'
    return {'is_pizza': True, 'answer': ans, 'toppings': keys, 'suggest': (', '.join(words) + ' 들어간 피자 맛집') if words else None,
            'raw': {k: v for k, v in res.items() if k in ('pizza_score', 'region_share', 'topping_share', 'crust_dark_ratio')}}
