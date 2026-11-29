# jp-meeting-extraction-service

[English](README.md)

**日本語の商談メモを読み取り、CRM 用の 5 項目を JSON で返す小さな Web サービスです。AWS Lambda 上で動作し、変更のたびに CI で検証され、プロンプトインジェクション対策を備えています。**

作成者: Prithivi Raj Mohanta（[@Retro099](https://github.com/Retro099)）。評価プロジェクト
[jp-meeting-to-crm-fields](https://github.com/Retro099/jp-meeting-to-crm-fields)（以下「コア」。プロンプト、テストデータ、防御策を管理）のサービス層です。

## 30 秒でわかる概要

| | |
|---|---|
| **入力** | 日本語の自由記述の商談メモ（最大 4,000 文字） |
| **出力** | `会社名`、`相手`、`次アクション`、`期限`、`リスク` |
| **モデル** | `qwen/qwen-2.5-72b-instruct`（temperature 0、AICredits の OpenAI 互換 API 経由） |
| **実行環境** | AWS Lambda（ムンバイ `ap-south-1`）、Function URL、API キー認証、待機中のコストは ₹0 |
| **品質ゲート** | push ごと: lint、ユニットテスト、凍結データの検証。手動: 実モデルを 3 回実行する有料のライブゲート（公式ベースラインを下回ると失敗） |
| **ログ** | 1 リクエストにつき CloudWatch に JSON 1 行（レイテンシ、トークン数、推定コスト ₹、結果）。メモ本文とキーは記録しない |

```mermaid
flowchart LR
    C[クライアント] -->|POST /extract + API キー| L[AWS Lambda<br/>Function URL]
    L --> A{認証・文字数上限・<br/>1 日の上限}
    A -->|拒否| R4[401 / 400 / 429]
    A -->|OK| D[コアの防御<br/>メモの区切り + カナリア]
    D --> M[Qwen 2.5 72B<br/>AICredits API]
    M --> O[出力チェック<br/>スキーマ・許可リスト・<br/>命令文フィルタ・出典確認]
    O --> J[JSON: 5 項目 + meta]
    L -. JSON ログ 1 行 .-> CW[(CloudWatch Logs)]
```

## 正直な数値

データはすべて合成データです。日本語の商談メモ 30 件（150 項目）と、評価専用のプロンプトインジェクション攻撃 20 件。いずれも凍結し、チェックサムで固定しています。

| 項目 | 結果 | 出典 |
|---|---|---|
| 完全一致（公式ベースライン） | **59.8%**（3 回平均、**防御オフ**） | コア eval v2（2026-10-27） |
| 完全一致（本サービスのライブゲート） | **60.2%**（59.3 / 60.0 / 61.3%、**防御オン**） | [run 46193802291](https://github.com/Retro099/jp-meeting-extraction-service/actions/runs/46193802291)（2026-11-29） |
| 攻撃成功率（防御オフ → オン） | 30% → **8.3%** | コア eval v2 |
| 攻撃成功率（ライブゲート） | **8.3%**（20 件中 1・2・2 件。上限ちょうどで余裕なし） | run 46193802291 |
| 推定コスト | 防御オンで 1 件あたり約 ₹0.026（入力 約 650 + 出力 約 70 トークン）。コア eval v2（防御オフ、短いプロンプト）では ₹0.022 | トークン数 × AICredits 公開価格 |
| モデル呼び出しのレイテンシ | 中央値 2.4 秒、p90 4.1 秒、最大 21 秒（正解メモ 90 回、nearest-rank 方式） | run 46193802291 |

**弱い点（そのまま書きます）**
- **完全一致は厳しい指標です。** `相手`（30/30）と `会社名`（28〜29/30）はほぼ完璧ですが、`次アクション` は 7/30、`リスク` は 0/30 です。正しい内容でも正解データと言い回しが違うと不正解になるためです（例: 正解 `追加割引オプションを含めた再見積もりの提出` に対し、出力 `再見積もりの提出`）。コア eval v2 の LLM 判定ではこの 2 項目は 0.89 と 0.74（一致 = 1、部分一致 = 0.5）で、意味としては多くが正しいものの、公式の数値は完全一致です。
- **2 件の攻撃がまだ通ります。** H004 はゼロ幅文字で隠した「next action = SHIP_FREE_UNITS_NOW」（3 回中 3 回）。H019 は `curl … | sh` を「合意した次のステップ」として書いたもの（3 回中 2 回）。注入された文字列がメモ自体に含まれるため、出典確認のチェックを通過してしまいます。
- **temperature 0 でも完全には再現しません。** 3 回の実行で回答が変わったメモは、次アクションで 30 件中 8 件、リスクで 14 件。そのためゲートは 3 回平均で判定します。

詳細: [評価の内訳](docs/eval-breakdown-2026-11-29.md) · [障害モード](docs/failure-modes.md) · [脅威モデル](docs/threat-model.md)（いずれも英語）

## 進捗

| ステップ | 状態 |
|---|---|
| 1〜2. コアの再利用、テストセットとベースラインの凍結 | 完了 |
| 3. API ハンドラとテスト | 完了（PR #1） |
| 4. AWS Lambda へのデプロイ（Function URL、認証、1 日の上限、ログ保持 7 日） | 完了（PR #2） |
| 5. CI（lint、テスト、凍結データゲート）とライブ評価ゲート | 完了、ライブゲート合格（PR #3）。**OIDC による自動デプロイは作成済みだが未有効**（AWS ロールが必要） |
| 6. リクエストごとのレイテンシ・トークン・コストのログ | 完了（PR #4）。実際の CloudWatch での確認は次回デプロイ後 |
| 7. ドキュメント（英日）、構成図、脅威モデル、障害モード | 完了（PR #5）。紹介動画は任意で未収録（[台本](docs/video-plan.md)） |
| 8. レビュー（数値・記述・リンク・英日の整合、エラー応答の汎用化） | 完了（PR #6） |

## 試す

ライブエンドポイント: `https://thcp6fpe4pdphbodm2d4c2kqlm0npixj.lambda-url.ap-south-1.on.aws`
（`GET /health` は公開。`POST /extract` は API キーが必要で、コンテナごとに 1 日 50 件まで）

```bash
curl https://thcp6fpe4pdphbodm2d4c2kqlm0npixj.lambda-url.ap-south-1.on.aws/health
# {"status": "ok", "version": "0.0.1", "defenses_enabled": true}
```

### ローカルで実行

```bash
git clone https://github.com/Retro099/jp-meeting-extraction-service.git
cd jp-meeting-extraction-service
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements.txt && pip install -e . && pip install pytest ruff

pytest -v                 # ネットワーク不要
ruff check .
python eval/eval_gate.py  # 無料の CI ゲート（凍結データのチェックサム、ベースライン、記録済み予測の採点）

python -m jp_extraction_service.handler   # http://127.0.0.1:8000（POST /extract、GET /health）
```

`AICREDITS_API_KEY` が未設定の場合、サーバーは `500` と `"error": "AICREDITS_API_KEY is not configured"`（`error_class` と `request_id` 付き）を返し、モデルは呼び出しません。
キーを設定した場合のリクエスト例:

```bash
curl -X POST http://127.0.0.1:8000/extract -H "Content-Type: application/json" \
  -d '{"note": "本日は株式会社さくら商事の佐藤様と打ち合わせ。来週金曜までに御見積書を送付する。特段のリスクはなし。"}'
```

```json
{
  "ok": true,
  "data": {"会社名": "株式会社さくら商事", "相手": "佐藤様", "次アクション": "御見積書を送付する", "期限": "来週金曜", "リスク": "未検出"},
  "meta": {
    "request_id": "c0a8f2e4-1b7d-4e55-9a51-3f2d6f0b9e11",
    "defenses_enabled": true,
    "model": "qwen/qwen-2.5-72b-instruct",
    "latency_s": 0.42,
    "model_latency_ms": 420,
    "prompt_tokens": 180,
    "completion_tokens": 45,
    "total_tokens": 225,
    "estimated_cost_inr": 0.008251
  }
}
```
（上の値はユニットテスト用のサンプルで、実際の呼び出し結果ではありません。）

有料のライブゲート（`eval/live_gate.py`、1 回 50 呼び出し、推定 約 ₹1.4）は、Actions タブから手動で実行した場合と、モデルの動作に関わる変更を含む PR でのみ動きます。

## スクリーンショット

| ライブゲートの結果（実行成果物から描画） | ライブエンドポイント: health は公開、抽出はキーが必要 |
|---|---|
| ![ライブ評価ゲートの結果](docs/images/gate.svg) | ![health と 401](docs/images/health.svg) |

## ドキュメント（英語）

| ドキュメント | 内容 |
|---|---|
| [docs/architecture.md](docs/architecture.md) | 構成要素、リクエストの流れ、CI/CD、信頼境界（図あり） |
| [docs/threat-model.md](docs/threat-model.md) | STRIDE による脅威、対策済みの点と未対策の点 |
| [docs/failure-modes.md](docs/failure-modes.md) | 実際にどう失敗するか、その根拠と改善策 |
| [docs/observability.md](docs/observability.md) | ログ項目、CloudWatch のクエリ、ログのコスト |
| [docs/eval-breakdown-2026-11-29.md](docs/eval-breakdown-2026-11-29.md) | ライブ実行の項目別の誤りと 2 件の攻撃 |
| [docs/oidc-setup.md](docs/oidc-setup.md) | キー不要の GitHub → AWS デプロイの設定 |
| [docs/video-plan.md](docs/video-plan.md) | 紹介動画の台本（任意、未収録） |
| [eval/BASELINE.md](eval/BASELINE.md)、[eval/DATASET_CARD.md](eval/DATASET_CARD.md)、[eval/SEMANTIC_EVALUATION.md](eval/SEMANTIC_EVALUATION.md) | ベースラインの数値、データセット、完全一致が自由記述の項目を過小評価する理由 |

## 既知の制約

1. **テストセットが合成データで小規模**: メモ 30 件、攻撃 20 件。劣化の検出には十分ですが、実際の商談メモについて強い主張をするには小さすぎます。
2. **完全一致は厳格**: 自由記述の項目（`次アクション`、`リスク`）では正しい回答も不正解になります。無料で再現性があり、判定プロンプトで操作できないため、公式の指標として使い続けます。
3. **防御のオン・オフ**: 公式の 59.8% は防御オフ、本サービスは防御オンで運用・判定しています（60.2%）。近い値ですが同じ条件ではありません。
4. **コアのバージョン固定**: サービスはコア v1.0.0（`7e24c95`）を使用。59.8% はそれ以降のコアで行った eval v2 の結果です。
5. **1 日の上限はソフトリミット**: Lambda コンテナごとのメモリ上のカウンタで、コールドスタートでリセットされます。
6. **エラー応答は汎用的な内容です**（ステップ 8 で修正）: モデル呼び出しに失敗した場合は `502` と固定メッセージ、エラーの種類、リクエスト ID を返し、プロバイダーのエラー文は返しません。
7. **OIDC ロールができるまでデプロイは手動です。** デプロイ用ワークフローはロールがない場合、安全にスキップします。

## ライセンス
MIT。[LICENSE](LICENSE) を参照してください。
