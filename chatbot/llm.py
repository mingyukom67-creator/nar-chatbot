"""로컬 LLM 백엔드(transformers). 어떤 한국어 모델이든 같은 방식으로 불러 비교·서비스에 쓴다."""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# 배포 폴더(다른 PC)에서는 ROOT/vision_pkg, ROOT/models 안의 것을 쓰고, 이 PC 개발 폴더에서는 원본 위치를 쓴다
DEPLOY = ROOT / 'vision_pkg' if (ROOT / 'vision_pkg').exists() else \
    Path(r'C:\Users\mingy\OneDrive\바탕 화면\deploy_lemong_20261121\deploy_lemong_20261121')
MODELS_DIR = ROOT / 'models'
QWEN_SNAP = DEPLOY / 'hf_cache' / 'models--Qwen--Qwen3.5-2B' / 'snapshots' / '15852e8c16360a2fea060d615a32b45270f8a8fc'

# 이름 → (허깅페이스 id 또는 로컬 경로, 옵션)
MODELS = {
    'exaone4-1.2b': ('LGAI-EXAONE/EXAONE-4.0-1.2B', {}),
    'exaone3.5-2.4b': ('LGAI-EXAONE/EXAONE-3.5-2.4B-Instruct', {'trust_remote_code': True}),
    'kanana2-1.3b': ('kakaocorp/kanana-2-1.3b-instruct', {'trust_remote_code': True}),
    'kanana1.5-2.1b': ('kakaocorp/kanana-1.5-2.1b-instruct-2505', {}),
    'bllossom-3b': ('Bllossom/llama-3.2-Korean-Bllossom-3B', {}),
    'hyperclovax-1.5b': ('naver-hyperclovax/HyperCLOVAX-SEED-Text-Instruct-1.5B', {}),
    'qwen3.5-2b': (str(QWEN_SNAP), {}),     # deploy 폴더의 기반 모델(비교 기준, 한국어 특화 아님)
}


HF_HOME_HUB = Path.home() / '.cache' / 'huggingface' / 'hub'


def local_path(path: str, key: str | None = None) -> str:
    """배포 폴더의 models/<이름> → 그대로, 아니면 허깅페이스 id → 기본 캐시의 스냅샷 폴더."""
    if key and (MODELS_DIR / key / 'config.json').exists():
        return str(MODELS_DIR / key)
    if Path(path).exists():
        return path
    snaps = HF_HOME_HUB / ('models--' + path.replace('/', '--')) / 'snapshots'
    found = sorted(snaps.glob('*'), key=lambda p: p.stat().st_mtime, reverse=True) if snaps.exists() else []
    return str(found[0]) if found else path


class HFChat:
    def __init__(self, key: str, device: str | None = None, max_new_tokens: int = 320):
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer
        device = device or ('cuda' if torch.cuda.is_available() else 'cpu')     # GPU 가 없는 PC 에서는 CPU(느림)
        path, opt = MODELS[key]
        path = local_path(path, key)
        self.key = key; self.device = device; self.max_new_tokens = max_new_tokens
        t = time.time()
        self.tok = AutoTokenizer.from_pretrained(path, local_files_only=True, **opt)
        self.model = AutoModelForCausalLM.from_pretrained(path, local_files_only=True, dtype=torch.bfloat16, **opt).to(device).eval()
        self.load_seconds = round(time.time() - t, 1)
        self.params = sum(p.numel() for p in self.model.parameters())
        eos = {self.tok.eos_token_id} if self.tok.eos_token_id is not None else set()
        vocab = self.tok.get_vocab()
        for s in ('<|im_end|>', '[|endofturn|]', '<|eot_id|>', '<|endofturn|>', '<|end_of_text|>', '<|endoftext|>'):
            if s in vocab:
                eos.add(vocab[s])
        gc = getattr(self.model, 'generation_config', None)
        if gc is not None and gc.eos_token_id is not None:
            eos |= set(gc.eos_token_id if isinstance(gc.eos_token_id, list) else [gc.eos_token_id])
        self.eos = sorted(eos)

    def _prompt(self, messages):
        kw = {'add_generation_prompt': True, 'tokenize': False}
        try:
            return self.tok.apply_chat_template(messages, enable_thinking=False, **kw)
        except TypeError:
            return self.tok.apply_chat_template(messages, **kw)

    def generate(self, messages: list[dict], max_new_tokens: int | None = None) -> dict:
        import torch
        prompt = self._prompt(messages)
        ids = self.tok(prompt, return_tensors='pt', add_special_tokens=False).to(self.device)
        t = time.time()
        with torch.no_grad():
            out = self.model.generate(**ids, max_new_tokens=max_new_tokens or self.max_new_tokens, do_sample=False,
                                      eos_token_id=self.eos, pad_token_id=self.tok.pad_token_id or self.eos[0])
        gen = out[0][ids['input_ids'].shape[1]:]
        text = self.tok.decode(gen, skip_special_tokens=True)
        text = re.sub(r'<think>.*?</think>', '', text, flags=re.S).strip()
        sec = time.time() - t
        return {'text': text, 'seconds': sec, 'new_tokens': int(gen.shape[0]), 'prompt_tokens': int(ids['input_ids'].shape[1])}


def extract_json(text: str):
    """응답에서 첫 JSON 객체를 꺼낸다(코드 블록·앞뒤 말 허용)."""
    text = re.sub(r'```(?:json)?', '', text)
    start = text.find('{')
    while start >= 0:
        depth = 0
        for i in range(start, len(text)):
            if text[i] == '{':
                depth += 1
            elif text[i] == '}':
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(text[start:i + 1])
                    except json.JSONDecodeError:
                        break
        start = text.find('{', start + 1)
    return None
