"""Ollamaへの共通呼び出しヘルパー。

stage1_filter(LLMフォールバック)・stage2_classify(軸1・軸2分類)の両方から
利用する。reference/gijinka-extraction-pipeline/src/pipeline/classifiers/
local_llm_strategy.py の call_ollama_json() を移植したもの。
"""
from __future__ import annotations

import json
from typing import Optional

import requests

DEFAULT_OLLAMA_BASE_URL = "http://localhost:11434"
DEFAULT_MODEL = "qwen2.5:14b-instruct"


class OllamaCallError(Exception):
    pass


class OllamaConnectionError(OllamaCallError):
    """Ollama につながらない・時間切れ・HTTP のエラー(第124回 追補 パートA の1)。

    **読めない答えとは分ける。**読めない答えは、モデルは答えているので先へ進んでよいが、
    つながらないときに先へ進むと、1回しか流せない評価を空振りで使い切ってしまう
    (`e3e375f` で、8回目から切れると120回すべてが「壊れた答え」になり、印に完走が
    書かれた)。`OllamaCallError` の子なので、`except OllamaCallError` で受けている
    ほかの呼び出し元の動きは変わらない。
    """


def call_ollama_json(
    prompt: str,
    model: str = DEFAULT_MODEL,
    base_url: str = DEFAULT_OLLAMA_BASE_URL,
    timeout: int = 300,
    max_retries: int = 2,
    temperature: float = 0.0,
    schema: Optional[dict] = None,
    on_retry=None,
) -> dict:
    """OllamaにJSON形式での応答を強制して呼び出す。

    1回目は`temperature`(既定0.0)で呼び出す(再現性のため。reference/README.md方針に準拠)。
    `temperature`を明示的に上げられるようにしたのは、前段のAction正規化が同じ入力を
    k回実行して選択の一致を見る(自己一貫性。前段設計書P7)ためである。0.0は決定論的
    デコードなので、同じ入力をk回送っても同じ答えしか返らず、一致が常に k/k になって
    ゲートが機能しない。
    format="json"制約下でも、生成が途中で打ち切られ不正なJSON(文字列が
    閉じていない等)が返ることがまれにあるため、その場合はmax_retries回まで
    再試行する。temperature=0.0は決定論的デコードのため、同じ入力を単純に
    再送しても同じ壊れた出力が返るだけで無意味(実際に3連続で同一の破損JSONが
    返る事例を観測済み)。そのためリトライ時のみ小さな非ゼロtemperatureを与え、
    デコード経路を変えて回復を狙う。

    `schema`を渡すと、`format`に`"json"`ではなく**JSONスキーマ**を渡す(構造化出力。
    Ollama 0.5以降。実行時の設計書R15)。キーと値の語をデコードの段階で縛れるので、
    プロンプトの文面で頼むより確実である。渡さなければ、これまでどおり`"json"`で呼ぶ
    (ほかの段の呼び出しは変わらない)。

    `on_retry`を渡すと、再試行のたびに`(attempt, error)`で呼ぶ(件数を記録するため)。
    """
    last_error: Exception | None = None
    for attempt in range(max_retries + 1):
        attempt_temperature = temperature if attempt == 0 else max(temperature, 0.3)
        try:
            resp = requests.post(
                f"{base_url.rstrip('/')}/api/generate",
                json={
                    "model": model,
                    "prompt": prompt,
                    "stream": False,
                    "format": schema if schema is not None else "json",
                    "options": {"temperature": attempt_temperature},
                },
                timeout=timeout,
            )
            resp.raise_for_status()
        except requests.RequestException as e:
            raise OllamaConnectionError(
                f"failed to call ollama at {base_url} (model={model}): {e}"
            ) from e
        raw = resp.json().get("response", "")
        try:
            return json.loads(raw)
        except json.JSONDecodeError as e:
            last_error = e
            if attempt < max_retries:
                if on_retry is not None:
                    on_retry(attempt, e)
                continue
            raise OllamaCallError(
                f"LLM response is not valid JSON after {max_retries + 1} attempt(s): {raw!r}"
            ) from last_error
    raise AssertionError("unreachable")
