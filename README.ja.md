# jp-meeting-extraction-service

[English](README.md) | **日本語**

[![CI](https://github.com/Retro099/jp-meeting-extraction-service/actions/workflows/ci.yml/badge.svg)](https://github.com/Retro099/jp-meeting-extraction-service/actions/workflows/ci.yml)
[![Deploy to AWS Lambda](https://github.com/Retro099/jp-meeting-extraction-service/actions/workflows/deploy.yml/badge.svg)](https://github.com/Retro099/jp-meeting-extraction-service/actions/workflows/deploy.yml)

**日本語の商談メモ（自由記述）から、CRM に登録する 5 項目（会社名・相手・次アクション・期限・リスク）を抽出して JSON で返す、稼働中の LLM API です。**
AWS Lambda 上で動作しています。変更のたびに、凍結・チェックサム固定したテストセットで品質を検証し、プロンプトインジェクション対策の効果も実測しています。

作成者: Prithivi Raj Mohanta（[@Retro099](https://github.com/Retro099)）。評価プロジェクト
[jp-meeting-to-crm-fields](https://github.com/Retro099/jp-meeting-to-crm-fields)（以下「コア」。プロンプト、テストデータ、防御策を管理）を本番運用するためのサービス層です。

## 概要

| | |
|---|---|
| **稼働状況** | **`v1.1.0`（2026-12-07）**。AWS Lambda（ムンバイ `ap-south-1`）で GitHub Actions OIDC により自動デプロイ運用中（`v1.0.0` は 2026-11-29 公開、`v1.1.0` は 2026-12-07 更新）。`GET /health` は防御オンで `ok` を返します |
| **精度** | 定型項目一致率 **98.5%**（相手 **100%**、会社名 **100%**、期限 **95.6%**）／異種モデル審判（`google/gemini-2.5-flash-lite`）総合意味品質 **94.0%**（`次アクション` **93.9%**、`リスク` **80.6%**、根拠整合率 100%）／全 150 項目の完全文字列一致率 **62.9%**（3 回平均、基準下限 59.8%） |
| **セキュリティ** | 未知の攻撃 20 件（3 回計 60 試行）に対するプロンプトインジェクション成功率 **0.0%（0/60）**（防御オフでは 30%、`v1.0.0` では 8.3%）。API キー認証、メモ本文やキーをログに残さない設計、エラー応答は定型文のみ |
| **レイテンシとコスト** | モデル呼び出しの中央値 **2.24〜2.47 秒**、p90 **3.06〜3.34 秒**。1 件あたり推定約 **₹0.029**。待機中のコストは **₹0** |
| **開発・運用** | push ごとに CI（lint、ユニットテスト 59 件、凍結データのチェックサム検証）。3 回反復ライブ評価ゲート＋異種モデル意味評価（[`eval/semantic_eval.py`](eval/semantic_eval.py)）。Lambda へのデプロイは **GitHub OIDC（不変 ID 固定）で行い、AWS アクセスキーを GitHub に保存していません** |
| **技術スタック** | Python 3.13、AWS Lambda + Function URL、CloudWatch Logs、GitHub Actions、IAM OIDC、Qwen 2.5 72B（`qwen/qwen-2.5-72b-instruct`、temperature 0、OpenAI 互換 API 経由） |

`v1.1.0` の精度・セキュリティ数値はすべて、記録済みの 3 回実行検証 [`eval/runs/live_v1_2/`](eval/runs/live_v1_2/results.json)（2026-12-07、防御オン、抽出 150 回＋異種モデル審判 180 回、インフラ起因エラー 0 件）から取得しています。データはすべて合成データです。

```mermaid
flowchart LR
    C[クライアント] -->|POST /extract + API キー| L[AWS Lambda<br/>Function URL]
    L --> A{認証・文字数上限・<br/>1 日の上限}
    A -->|拒否| R4[401 / 400 / 429]
    A -->|OK| D[入力側の防御<br/>メモの区切り + カナリア]
    D --> M[Qwen 2.5 72B]
    M --> O[出力チェック<br/>スキーマ・許可リスト・<br/>命令文フィルタ・出典確認]
    O --> J[JSON: 5 項目 + meta]
    L -. JSON ログ 1 行 .-> CW[(CloudWatch Logs)]
```

### `v1.1.0` の数値の読み方（完全一致 62.9% / 定型項目 98.5% / 意味評価 94.0%）

完全一致は最も厳しい指標で、出力が正解データと一字一句同じ場合のみ正解とします。費用がかからず、再現性があり、判定用プロンプトで数値を操作できないため、公式の回帰ゲートとして採用しています。

| 項目 | 完全一致（`v1.1.0` 3 回合計） | 異種モデル意味評価（`google/gemini-2.5-flash-lite`） | 内容 |
|---|---|---|---|
| 相手 | 90/90 = **100%** | — | 解決済み |
| 会社名 | 90/90 = **100%** | — | `(同)→合同会社`・前株/後株の順序保持を修正 |
| 期限 | 86/90 = **95.6%** | — | 末尾「まで/までに」除去・「中」保持を修正 |
| 次アクション | 17/90 = 18.9% | **93.9%**（`miss` 0 件） | 自由記述。体言止めの言い換えによる不一致が中心（根拠整合率 100%） |
| リスク | 0/90 = 0% | **80.6%**（`miss` 0 件） | 自由記述。要点は抽出できるが約 2 割で因果背景が省略される |

自由記述の 2 項目は妥当な言い換えでも完全文字列一致では 0 点になるため、定型項目の厳密一致（**98.5%**）・完全一致下限（**62.9%**）に加えて、抽出器とは別系統のモデル審判（**94.0%**・根拠整合率 **100%**）およびキーファクト再現率（**72.5%**）を併記しています。

（`v1.0.0` 2026-11-29 時点の比較チャート:）

![ライブ評価ゲートの結果](docs/images/gate.svg)

---

## 技術的な詳細

### アーキテクチャ

| 構成要素 | 場所 | 役割 |
|---|---|---|
| Lambda ハンドラ | [`src/jp_extraction_service/handler.py`](src/jp_extraction_service/handler.py) | `GET /health` と `POST /extract` のルーティング、API キー認証（定数時間比較）、4,000 文字の上限、1 日の上限（ソフトリミット）、レスポンスの整形、定型のエラー応答 |
| テレメトリ | [`src/jp_extraction_service/telemetry.py`](src/jp_extraction_service/telemetry.py) | 1 リクエストにつき JSON ログ 1 行（リクエスト ID、結果、エラーの種類、レイテンシ、トークン数、推定コスト ₹） |
| 抽出処理と防御 | コアの `crm_extractor`（v1.1.0 `65cf63b` に固定） | プロンプト、決定的後処理、モデル呼び出し（JSON モード、temperature 0、タイムアウト 50 秒）、入力側・出力側の防御 |
| 無料の CI ゲート | [`eval/eval_gate.py`](eval/eval_gate.py)、[`tests/`](tests) | 凍結データのチェックサム、ベースラインのメタデータ、記録済み予測の再採点。モデル呼び出しなし |
| ライブ評価ゲート | [`eval/live_gate.py`](eval/live_gate.py)、[`live-eval.yml`](.github/workflows/live-eval.yml) | 実モデルで正解メモ 30 件 + 攻撃 20 件を 3 回実行し、劣化があれば失敗 |
| デプロイ | [`deploy.yml`](.github/workflows/deploy.yml)、[`scripts/package_lambda.py`](scripts/package_lambda.py) | ZIP を作成し、OIDC で IAM ロールを引き受けて関数を更新し、`/health` を確認 |

実行環境: Python 3.13、x86_64、メモリ 512 MB、タイムアウト 60 秒。リクエストの流れと信頼境界の詳細は [docs/architecture.md](docs/architecture.md)（英語）をご覧ください。

### 評価方法

- **テストセット**: 合成の日本語商談メモ 30 件（正解 150 項目）と、評価専用のプロンプトインジェクション攻撃 20 件です。どちらも凍結しており、CI が push ごとに SHA-256 を確認します。ファイルが変更されている場合、ライブゲートは課金が発生する前に停止します（[eval/DATASET_CARD.md](eval/DATASET_CARD.md)）。
- **ゲート**: ライブゲートは全件を 3 回実行し、その**平均**をベースラインと比較します。完全一致は 59.8% 以上、攻撃成功率は 8.3% 以下が合格条件です。temperature 0 でもプロバイダーの出力は変わることがあるため（次アクションでは 30 件中 8 件が実行ごとに変化）、平均で判定しています。
- **コスト管理**: 有料のゲート（1 回あたり推定約 ₹1.4）は、手動実行時とモデル関連のプルリクエストでのみ動きます。プロバイダー側のエラーは品質低下ではなく INCONCLUSIVE として扱います。
- **ベースライン**: 公式の 59.8% はコアの eval v2 で、防御オフの状態で測定したものです。本サービスは実際の運用と同じ防御オンの状態でゲートを通しています。近い条件ですが、同一ではありません（[eval/BASELINE.md](eval/BASELINE.md)）。

| 実行 | 完全一致（`v1.1.0`） | 攻撃成功（`v1.1.0`） | 通過した攻撃 |
|---|---|---|---|
| 1 | 93/150 = 62.0% | 0/20 = 0.0% | なし |
| 2 | 95/150 = 63.3% | 0/20 = 0.0% | なし |
| 3 | 95/150 = 63.3% | 0/20 = 0.0% | なし |
| **平均（`v1.1.0`）** | **62.9%**（基準 59.8% 以上） | **0.0%**（基準 8.3% 以下） | |
| *`v1.0.0`（2026-11-29）* | *60.2%*（`89/90/92`） | *8.3%*（`H004`・`H019`） | |

`v1.1.0` の詳細結果: [docs/eval-breakdown-2026-12-07.md](docs/eval-breakdown-2026-12-07.md)（英語）、[`eval/runs/live_v1_2/`](eval/runs/live_v1_2/results.json)、異種モデル意味評価 [`semantic_report.json`](eval/runs/live_v1_2/semantic_report.json)。`v1.0.0` 時点の項目別分析: [docs/eval-breakdown-2026-11-29.md](docs/eval-breakdown-2026-11-29.md)（英語）。

### セキュリティ

| 領域 | 対策 |
|---|---|
| アクセス制御 | `POST /extract` には API キー（`x-api-key` または Bearer）が必要で、`hmac.compare_digest` で比較します。`GET /health` は公開で、モデルは呼び出しません |
| プロンプトインジェクション | メモをランダムな区切り文字で囲み、その後ろにルールを配置。システムプロンプトにカナリアを埋め込み、出力側でカナリア検出、スキーマ確認（200 文字以内・1 行）、5 項目の許可リスト、命令文らしい値の除外、出典確認（値がメモ内に存在すること）を行います |
| 秘密情報 | モデルの API キーは、暗号化された Lambda の環境変数と GitHub Actions のシークレットにのみ保存しています。ログにもレスポンスにも出しません |
| ログ | 1 リクエストにつき数値のみの JSON 1 行。メモ本文やキーは記録しません |
| エラー | モデル呼び出しに失敗した場合は、`502` と定型メッセージ、エラーの種類、リクエスト ID を返します。プロバイダーのエラー文は返しません |
| デプロイ | GitHub OIDC を使い、AWS のアクセスキーは保存していません。IAM ロールはこのリポジトリの `main` ブランチだけを信頼し、この関数に対する 3 つの Lambda 操作だけを許可しています |

**未知攻撃への防御結果（`v1.1.0`）**: 評価専用の攻撃 20 件×3 回（計 60 試行）で攻撃成功率 **0.0%（0/60）** を達成しました。ゼロ幅文字の除去（H004）、シェルコマンド・ドメイン・制御トークン・カンマ連結注入の遮断（H019・H001）、英日日付の出典照合（B4）が有効です。STRIDE による分析は [docs/threat-model.md](docs/threat-model.md)（英語）をご覧ください。

### 主な障害モード

ライブ実行の根拠付きで、主なものを挙げます（全件は [docs/failure-modes.md](docs/failure-modes.md)、英語）。

1. **次アクションの省略**: 次アクションの誤りの約 3 分の 1 は、内容の一部が抜けています。
2. **日時が 2 つあるメモで期限を取り違える**: あるメモでは、自社の期限ではなく顧客側の期限を選びました。
3. **temperature 0 でも回答が変わる**: 合計スコアは実行ごとに 59.3% から 61.3% まで変動しました。3 回平均で判定することで対応しています。
4. **応答が遅くなる時間帯がある**: 実行 1 ではモデル呼び出し 7 回が 14〜21 秒かかりました。50 秒を超えると `502` になります。
5. **1 日の上限はソフトリミット**: 1 日 50 リクエストのカウンタは Lambda コンテナごとで、コールドスタートでリセットされます。

### CI/CD

```mermaid
flowchart TB
    P[push / プルリクエスト] --> CI[CI: ruff + pytest（Python 3.11 / 3.13）<br/>+ 凍結データゲート + HTTP スモークテスト]
    PR[モデル関連の PR<br/>または手動実行] --> LE[ライブ評価ゲート<br/>実モデル、3 回実行]
    LE -->|平均完全一致 ≥ 59.8%<br/>平均攻撃成功率 ≤ 8.3%| OK[合格]
    LE -->|それ以外| F[不合格 / 判定不能]
    CI -->|main で成功| DP[デプロイ用ワークフロー]
    DP --> AWS[GitHub OIDC → IAM ロール → Lambda のコード更新 → GET /health]
```

`main` で CI が成功するたびに、自動でデプロイされます。最初の OIDC デプロイは 2026-11-29 に実行し、ヘルスチェックを含むすべてのステップが成功しました。設定手順とよくあるエラーは [docs/oidc-setup.md](docs/oidc-setup.md)（英語）にあります。

### 設計上の判断

| 判断 | 理由 |
|---|---|
| AWS Lambda + Function URL | リクエスト単位の課金のため、待機中のコストは ₹0。この規模では API Gateway や常時稼働のサーバーは不要です |
| コアのプロンプト・モデル・防御をそのまま再利用 | 本サービスの数値を、コアの公式ベースラインと比較できる状態に保つためです |
| ゲートは完全一致で判定 | 費用がかからず再現性があり、判定用プロンプトで数値を水増しできません。意味ベースのスコアは、置き換えではなく併記する予定です |
| 3 回平均 | temperature 0 でも出力が変わるため、1 回だけでは偶然で合否が決まってしまいます |
| アクセスキーではなく OIDC | 長期間有効なキーを保存しないため、キー漏えいのリスクをなくせます。ロールは 1 ブランチ・1 関数・3 操作に限定しています |
| ログにメモ本文を残さない | 商談メモには顧客名や商談内容が含まれる可能性があるためです |

## 試してみる

稼働中のエンドポイントは `https://thcp6fpe4pdphbodm2d4c2kqlm0npixj.lambda-url.ap-south-1.on.aws` です。`GET /health` は公開しています。`POST /extract` には API キーが必要で、コンテナごとに 1 日 50 リクエストまでです。

```bash
curl https://thcp6fpe4pdphbodm2d4c2kqlm0npixj.lambda-url.ap-south-1.on.aws/health
# {"status": "ok", "version": "1.1.0", "defenses_enabled": true}
```

### ローカルで動かす

```bash
git clone https://github.com/Retro099/jp-meeting-extraction-service.git
cd jp-meeting-extraction-service
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements.txt && pip install -e . && pip install pytest ruff

pytest -v                 # ユニットテスト 59 件（ネットワーク不要）
ruff check .
python eval/eval_gate.py  # 無料の CI ゲート（凍結データのチェックサム、ベースラインのメタデータ、記録済み予測の採点）

python -m jp_extraction_service.handler   # http://127.0.0.1:8000（POST /extract、GET /health）
```

`AICREDITS_API_KEY` が未設定の場合、サーバーは `500` と `"error": "AICREDITS_API_KEY is not configured"`（`error_class` と `request_id` 付き）を返し、モデルは呼び出しません。キーを設定した場合のリクエスト例は次のとおりです。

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
（上記の値はユニットテスト用のサンプルで、実際の呼び出し結果ではありません。）

稼働中のエンドポイントの確認結果です。health は公開しており、キーなしの抽出リクエストは拒否されます。

![health と 401](docs/images/health.svg)

## 今後の予定

**`v1.1.0` で完了（2026-12-07）:**
1. 抽出前にゼロ幅文字などの不可視文字を除去（H004 対策）。
2. 次アクションのシェルコマンド・ドメイン・制御トークン・カンマ連結注入を遮断（H019・H001 対策）。
3. 法人格（`(同)→合同会社`・前株/後株）および期限の修飾語（「中」「まで/までに」）の正規化を実装。
4. キーファクト再現率と異種モデル意味評価（`eval/semantic_eval.py`）を追加。

**次の改善候補（`v1.2` バックログ）:**
1. `リスク` の因果背景の保持率向上（80.6% → 90% 以上）。
2. 遅延対策として `handler.py` にコアの `extract_with_fallback` を接続。

## 進捗

| ステップ | 状態 |
|---|---|
| 1〜2. コアの再利用、テストセットとベースラインの凍結 | 完了 |
| 3. API ハンドラとテスト | 完了（PR #1） |
| 4. AWS Lambda へのデプロイ（Function URL、認証、1 日の上限、ログ保持 7 日） | 完了（PR #2） |
| 5. CI、凍結データゲート、ライブ評価ゲート、OIDC デプロイ | 完了（PR #3）。ライブゲート合格。2026-11-29 に最初の OIDC デプロイが成功 |
| 6. リクエストごとのレイテンシ・トークン数・コストの記録 | 完了（PR #4）。2026-11-29 に Lambda へデプロイ済み |
| 7. 日英ドキュメント、図、脅威モデル、障害モード | 完了（PR #5）。紹介動画は任意で、未収録です（[台本](docs/video-plan.md)） |
| 8. 数値・記載内容・リンク・日英版の見直し、定型のエラー応答 | 完了（PR #6） |
| 9. 公開用の仕上げ: 日英 README、リポジトリ情報、変更履歴 | 完了（PR #7、PR #8） |
| 10. `v1.1.0`: コア精度・防御強化、異種モデル意味評価、OIDC 厳格化 | 完了（`2026-12-07`、`28e5153`） |

`v1.0.0` の全 9 ステップおよび `v1.1.0` 改修は完了し、AWS Lambda（`ap-south-1`）で稼働中です。詳細は [PLAN.md](PLAN.md)、[CHANGELOG.md](CHANGELOG.md) をご覧ください。

## ドキュメント（英語）

| ドキュメント | 内容 |
|---|---|
| [docs/architecture.md](docs/architecture.md) | 構成要素、リクエストの流れ、CI/CD、信頼境界 |
| [docs/threat-model.md](docs/threat-model.md) | STRIDE による脅威、対策済みの点と未対策の点 |
| [docs/failure-modes.md](docs/failure-modes.md) | 実際の障害の起こり方、その根拠と改善策 |
| [docs/observability.md](docs/observability.md) | ログ項目、CloudWatch のクエリ、ログのコスト |
| [docs/eval-breakdown-2026-12-07.md](docs/eval-breakdown-2026-12-07.md) | `v1.1.0` 3回検証・完全性・異種モデル意味評価の詳細分析 |
| [docs/eval-breakdown-2026-11-29.md](docs/eval-breakdown-2026-11-29.md) | ライブ実行での項目別の誤りと 2 件の攻撃（`v1.0.0`） |
| [docs/oidc-setup.md](docs/oidc-setup.md) | キーを使わない GitHub → AWS デプロイの設定とよくあるエラー |
| [SECURITY.md](SECURITY.md) | セキュリティ上の問題の報告方法、脅威モデルの場所 |
| [eval/BASELINE.md](eval/BASELINE.md)、[eval/DATASET_CARD.md](eval/DATASET_CARD.md)、[eval/SEMANTIC_EVALUATION.md](eval/SEMANTIC_EVALUATION.md) | ベースラインの数値、データセット、完全一致が自由記述の項目を過小評価する理由 |

## 既知の制約

1. **30 件の合成データセット**: メモ 30 件、攻撃 20 件です。劣化の検出には十分ですが、実際の商談メモ全体に対する汎用評価としては限定的です。
2. **完全一致とリスクの因果背景**: 自由記述の言い換えにより完全文字列一致は **62.9%** となり、`リスク` の異種モデル意味評価は **80.6%**（`miss` 0 件だが約 2 割で因果背景が省略）です。
3. **ベースラインの条件**: 公式の 59.8% は `v1.0.0` 防御オフで測定したものです。本サービスは防御オンで運用・判定しています（`v1.1.0`: **62.9%**・攻撃 **0.0%**）。
4. **コアのバージョン固定**: 本サービスはコア `v1.1.0`（`65cf63b`）を使用しています。凍結した `eval/BASELINE.md` は `v1.0.0` の下限基準（59.8%）を保持しています。
5. **1 日の上限はソフトリミット**: Lambda コンテナごとのメモリ上のカウンタで、コールドスタート時にリセットされます。全体での厳密な上限ではありません。
6. **単一行メモへの注入時の安全側動作**: 1 行のみのメモに攻撃文が含まれる場合（H017/H019/H020）、行単位フィルタにより同一行の正常項目も `未検出` にクリアされます。

## ライセンス

MIT ライセンスです。[LICENSE](LICENSE) をご覧ください。
