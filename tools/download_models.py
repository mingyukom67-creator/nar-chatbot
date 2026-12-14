"""LLM 후보 내려받기 (Hugging Face 기본 캐시 ~/.cache/huggingface, OneDrive 밖)."""
import sys, os, time
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '_pkgs'))
from huggingface_hub import snapshot_download

MODELS = [
    'LGAI-EXAONE/EXAONE-4.0-1.2B',
    'kakaocorp/kanana-2-1.3b-instruct',
    'LGAI-EXAONE/EXAONE-3.5-2.4B-Instruct',
    'kakaocorp/kanana-1.5-2.1b-instruct-2505',
    'Bllossom/llama-3.2-Korean-Bllossom-3B',
    'naver-hyperclovax/HyperCLOVAX-SEED-Text-Instruct-1.5B',
]
for m in MODELS:
    t = time.time()
    try:
        p = snapshot_download(m, allow_patterns=['*.json', '*.safetensors', '*.py', '*.model', '*.txt', '*.jinja', '*.tiktoken'])
        print(f'OK {m} {time.time()-t:.0f}s {p}', flush=True)
    except Exception as e:
        print(f'FAIL {m} {type(e).__name__}: {str(e)[:200]}', flush=True)
