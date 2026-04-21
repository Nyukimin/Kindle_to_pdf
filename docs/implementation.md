# 実装仕様書 — kindle-capture

| 項目 | 値 |
|---|---|
| 対象システム | `kindle-capture` |
| バージョン | 0.1.0 |
| 最終更新 | 2026-04-21 |
| 対応する機能仕様 | [`spec.md`](./spec.md) |

---

## 1. アーキテクチャ概要

```
┌─────────────────────────────────────────────────────────────┐
│                          cli.py                              │
│              (typer エントリポイント)                          │
└──────────────────┬───────────────────────────────────────────┘
                   │ login            │ capture
                   ▼                  ▼
       ┌────────────────┐    ┌─────────────────────────┐
       │   browser.py   │    │      pipeline.py        │
       │ run_login_flow │    │      run_capture        │
       └────────────────┘    └────┬────────────────────┘
                                  │
              ┌───────────────────┼───────────────────────┐
              ▼                   ▼                       ▼
     ┌────────────────┐  ┌────────────────┐    ┌────────────────────┐
     │   browser.py   │  │   capture.py   │    │ markdown_builder.py│
     │  open_session  │  │ capture_pages  │    │  write_book_md     │
     └────────────────┘  └────────┬───────┘    └────────────────────┘
                                  │
                ┌─────────────────┼─────────────────┐
                ▼                                   ▼
       ┌─────────────────┐                  ┌──────────────┐
       │ dom_extractor   │  (空ならフォール) │    ocr.py    │
       │  extract_page   │ ─────────────────│ ocr_image    │
       └─────────────────┘                  └──────────────┘

すべてのモジュールは config.py の Settings / Selectors を参照する。
```

### 設計原則
- **DOM 優先**: テキスト品質と速度の観点から、取得可能なら必ず DOM を採用する
- **遅延 import**: `paddleocr` などの重量級依存は使用箇所で `import` する（CLI 起動時間と最小依存）
- **セレクタ集約**: Cloud Reader の DOM 変化リスクを `config.py:Selectors` に閉じ込める（ルール 40-modularization の根拠2: 変更隔離）
- **副作用の局在化**: ファイル I/O は `markdown_builder.py` と `pipeline.py` のみに留める
- **失敗の継続**: DOM 失敗時は OCR、OCR 失敗時は空文字列で継続。1 ページの失敗で全体停止しない

## 2. モジュール構成と責務

| モジュール | 責務 | 主要 API | 副作用 |
|---|---|---|---|
| `config.py` | 設定値とセレクタの集約 | `Settings`, `Selectors`, `settings` | なし |
| `browser.py` | Playwright ライフサイクル、認証永続化 | `BrowserSession`, `open_session`, `run_login_flow` | ブラウザ起動、`storage_state.json` 書込 |
| `dom_extractor.py` | iframe 内 DOM テキスト抽出 | `extract_page`, `DomPage` | なし（読み取りのみ） |
| `capture.py` | ページ送り、スクショ、終端検知 | `capture_pages`, `CapturedPage`, `TerminalDetector` | スクショ画像書込 |
| `ocr.py` | PaddleOCR ラッパー（縦書き対応） | `ocr_image` | OCR モデルロード（初回のみ） |
| `markdown_builder.py` | MD 生成 | `write_page_md`, `write_book_md`, `PageRecord` | MD ファイル書込 |
| `pipeline.py` | 全体オーケストレーション | `run_capture`, `BookAlreadyExistsError` | ディレクトリ作成、メタ JSON 書込 |
| `cli.py` | CLI コマンド定義 | `app` (typer) | 標準出力・終了コード |

## 3. データフロー

### 3.1 login フロー

```
cli.login()
  └─> run_login_flow(settings)
        ├─> BrowserSession.__enter__()         # Chromium 起動
        ├─> page.goto(cloud_reader_home)
        ├─> page.wait_for_url("**/kindle-library**")    # 有人ログイン待ち（最大10分）
        └─> session.save_storage_state()       # auth/storage_state.json 書込
```

### 3.2 capture フロー

```
cli.capture(asin, slug, headless)
  └─> run_capture(settings, asin, slug, headless)
        ├─> 認証ファイル存在チェック
        ├─> open_session(settings, headless)
        │     └─> Playwright Chromium + storage_state ロード
        ├─> _navigate_to_book(page, asin)
        ├─> slug 解決:
        │     ├─ slug 引数があれば優先
        │     └─ なければ page.title() から自動生成
        ├─> 既存ディレクトリチェック → BookAlreadyExistsError
        ├─> ディレクトリ作成 (images/, text/)
        └─> capture_pages() ループ:
              ├─> _take_screenshot()           # PNG 保存
              ├─> _read_location()             # 位置No 取得
              ├─> _phash_of()                  # pHash 計算
              ├─> extract_page()               # DOM テキスト抽出
              ├─> dom.text 空 → ocr_image()    # OCR フォールバック
              ├─> _to_record()                 # PageRecord 構築
              ├─> write_page_md()              # text/page_NNNN.md 書込
              ├─> meta_pages.append(PageMeta)
              ├─> TerminalDetector.observe()   # 終端判定
              └─> page.keyboard.press(PageDown) # 次ページへ
        ├─> write_book_md()                    # book.md 書込
        └─> meta.json 書込
```

## 4. 主要データ構造

### 4.1 `Settings` (`config.py`)

```python
@dataclass(frozen=True)
class Settings:
    project_root: Path
    auth_dir: Path
    data_dir: Path
    storage_state_file: Path
    cloud_reader_home: str           # "https://read.amazon.co.jp/kindle-library"
    cloud_reader_book_url: str       # "https://read.amazon.co.jp/?asin={asin}"
    page_turn_key: str               # 既定 "PageDown"
    page_turn_wait_ms: int           # 既定 800
    end_detect_repeat: int           # 既定 2
    selectors: Selectors
```

### 4.2 `Selectors` (`config.py`)

セレクタはすべてここに集約。Cloud Reader の DOM 変化時はこのクラスのみ更新。

```python
@dataclass(frozen=True)
class Selectors:
    reader_iframe: str
    content_iframe_candidates: tuple[str, ...]
    location_indicator: str
    next_button: str
    canvas_marker: str
    text_layer_candidates: tuple[str, ...]
```

### 4.3 `DomPage` (`dom_extractor.py`)

```python
@dataclass(frozen=True)
class DomPage:
    text: str | None        # None = 抽出失敗 / 空
    is_vertical: bool       # writing-mode: vertical-* なら True
    has_canvas: bool        # 固定レイアウト本の判定材料
    source_frame: str       # 成功したセレクタチェーン
```

### 4.4 `CapturedPage` (`capture.py`)

```python
@dataclass
class CapturedPage:
    index: int
    image_path: Path
    location_text: str | None  # 位置No表示テキスト
    phash: str                 # pHash 文字列
```

### 4.5 `PageRecord` (`markdown_builder.py`)

```python
@dataclass(frozen=True)
class PageRecord:
    index: int
    text: str               # "" = empty
    source: str             # "dom" | "ocr" | "empty"
    location: str | None
    is_vertical: bool
```

### 4.6 `PageMeta` (`pipeline.py`, `meta.json` 用)

```python
@dataclass
class PageMeta:
    index: int
    image: str              # book_dir 相対
    text_file: str          # book_dir 相対
    source: str
    location: str | None
    is_vertical: bool
    has_canvas: bool
    phash: str
```

## 5. 重要アルゴリズム

### 5.1 終端検知 (`capture.py:TerminalDetector`)

**目的**: 最終ページに到達したことを自動判定する。

**戦略（優先順）**:
1. **位置インジケータ監視**: Cloud Reader の `location_text` が連続 `repeat` ページ同一なら終端
2. **pHash フォールバック**: 位置インジケータが取得できない/変化しない場合、画像 pHash の連続一致で判定

**疑似コード**:

```python
def observe(location, phash) -> bool:
    if location:
        history.append(location)
        if 全要素が同一 and len >= repeat:
            return True
    phash_history.append(phash)
    if 全要素が同一 and len >= repeat:
        return True
    return False
```

**閾値根拠**: 既定 `repeat=2`。1 では誤判定リスク（一時的な遷移失敗）、3 以上では無駄な余分ページ取得。

**既知の限界**:
- 後書き・奥付など内容が酷似するページが連続すると pHash で誤検知の可能性
- 対策: `Settings.end_detect_repeat` を引き上げる

### 5.2 DOM 抽出 (`dom_extractor.py`)

**手順**:
1. `iframe#KindleReaderIFrame` に入る（外側 iframe）
2. 候補セレクタリストから内側 iframe（コンテンツ frame）を見つける
3. 見つかった frame で JavaScript 評価:
   - `<rt>`, `<rp>` を除去
   - `innerText` を取得
4. `writing-mode` を判定し縦書きフラグを設定
5. `canvas` 要素の有無を `has_canvas` に記録（固定レイアウト本の判定材料）

**フォールバック**:
- 外側 frame が取れない場合、`page.query_selector_all("iframe")` の最初に成功するものを採用
- 内側 frame が取れない場合、外側 frame を直接使う

### 5.3 OCR フォールバック (`ocr.py`)

**手順**:
1. `PaddleOCR(lang="japan", use_angle_cls=True)` を遅延ロード
2. 画像読み込み → RGB 変換
3. 縦書きフラグが True なら `image.rotate(-90, expand=True)` で時計回り 90° 回転
4. `numpy.ndarray` 化して `ocr.ocr(arr, cls=True)` 実行
5. 結果を行単位で結合して文字列として返す

**回転方向の根拠**:
- 日本語縦書きは「右上→下→次の列は左」と読む
- 時計回り 90° 回転すると、上記が「左上→右→次の行は下」となり、横書きと同じ並びになる
- PaddleOCR は横書きでテキストブロックを上から下、左から右に出力する

**遅延ロードの根拠**:
- `paddlepaddle` のロードは数秒かかる
- DOM だけで完結する書籍では OCR が一切走らないので、`cli` 起動時にロードしないことで体感速度を維持

### 5.4 slug 解決 (`pipeline.py`)

```python
def 解決(slug_arg, page):
    if slug_arg:
        return slug_arg                       # 引数優先
    title = _resolve_title(page)              # page.title() から不要文字を除去
    return _slugify(title)                    # 空白→_、禁止文字除去、80文字切詰
```

## 6. セレクタ管理方針

Cloud Reader の DOM は不定期に変更される。本実装では:

- **集約**: 全セレクタを `config.py:Selectors` に置く
- **複数候補**: `content_iframe_candidates` のように tuple 形式で複数セレクタを順に試す
- **失敗時継続**: セレクタ失敗は例外送出ではなく `None` 返却で扱い、上位層で OCR にフォールバック

DOM 変化時の修正手順:
1. 取得失敗が起きたページについて手動でブラウザ DevTools を開く
2. 実際の iframe 構造とセレクタを確認
3. `Selectors.content_iframe_candidates` 等に新セレクタを追加
4. 既存セレクタは互換のため残す（古い Cloud Reader バージョンが他環境に存在する可能性）

## 7. エラー処理

| 状況 | 動作 | 終了コード |
|---|---|---|
| `auth/storage_state.json` がない | `RuntimeError` でガイダンス出力 | 1 |
| 出力ディレクトリ既存 | `BookAlreadyExistsError` | 2 |
| Playwright 起動失敗 | 例外伝播、`cli` で `[NG]` 出力 | 1 |
| ページ送り失敗 | 終端検知が pHash 経由で停止 | 0（部分成果物を残す） |
| DOM 抽出失敗（個別ページ） | `dom.text=None` → OCR にフォールバック | 継続 |
| OCR 失敗（個別ページ） | `source: "empty"` で記録 | 継続 |

**設計判断**: ページ単位の失敗は処理停止に繋げない。全体停止は環境問題（認証切れ・ブラウザクラッシュ）に限定する。

## 8. 設定項目一覧

| 設定 | 既定値 | 変更場所 | 変更時の影響 |
|---|---|---|---|
| `page_turn_key` | `"PageDown"` | `config.py:Settings` | ページ送りキー。書籍によっては `ArrowRight` / `ArrowLeft` |
| `page_turn_wait_ms` | `800` | 同上 | 大きいほど安定だが遅い。固定レイアウト本では大きめ推奨 |
| `end_detect_repeat` | `2` | 同上 | 大きいほど早期停止リスク減、無駄ページ増 |
| `cloud_reader_home` | `read.amazon.co.jp/kindle-library` | 同上 | 言語版違いで変更可 |
| `cloud_reader_book_url` | `read.amazon.co.jp/?asin={asin}` | 同上 | URL パターン変更時 |
| `selectors.*` | (上述) | `config.py:Selectors` | DOM 変化吸収 |

## 9. 出力ファイル仕様

### 9.1 ディレクトリ構造

```
data/<slug>/
├── images/
│   ├── page_0001.png
│   ├── page_0002.png
│   └── ...
├── text/
│   ├── page_0001.md
│   ├── page_0002.md
│   └── ...
├── meta.json
└── book.md
```

### 9.2 `page_NNNN.md`

純粋なテキスト（DOM か OCR の結果）。末尾に改行 1 個。何もない場合は空ファイル。

### 9.3 `book.md`

```markdown
# {書籍タイトル}

- ASIN: B0GTKCCXR4
- 取得日時: 2026-04-21 14:30:15 JST
- 総ページ数: 382
- 取得方式内訳: DOM 340 / OCR 42 / 空 0
- 縦書き: true

---

<!-- page 0001 | source=dom -->
（本文）

<!-- page 0002 | source=dom -->
（本文）
```

### 9.4 `meta.json`

```json
{
  "asin": "B0GTKCCXR4",
  "slug": "shosetsu_xxx",
  "title": "...",
  "is_vertical": true,
  "page_count": 382,
  "pages": [
    {
      "index": 1,
      "image": "images/page_0001.png",
      "text_file": "text/page_0001.md",
      "source": "dom",
      "location": "位置No. 1 / 4823",
      "is_vertical": true,
      "has_canvas": false,
      "phash": "ffd8c0..."
    }
  ]
}
```

## 10. 拡張ポイント

将来想定される拡張と、その挿入位置:

| 拡張 | 挿入位置 | 備考 |
|---|---|---|
| 再取得モード | 新規 `recapture` コマンド + `pipeline.py` 関数追加 | 既存 slug を上書き / マージ |
| 章構造の保持 | `dom_extractor.py` で `<h1-h6>` 検出 + `markdown_builder.py` で見出し化 | 必要時に対応 |
| ルビ保持 | `dom_extractor.py:_EXTRACT_JS` の `<rt>` 除去を変更 + 表記方式を選択 | 現仕様では除去 |
| 画像個別抽出 | `dom_extractor.py` で `<img>` 列挙 → 別途ダウンロード | 現仕様では未対応 |
| 中断再開 | `pipeline.py` で既存 `meta.json` 読込 + 続きから取得 | 別コマンド推奨 |
| 表組み認識 | OCR 後段で表構造復元（PaddleStructure 等） | 技術書向け |
| LLM Vision 補完 | `ocr.py` に LLM 経路を追加（精度低 OCR ページのみ再認識） | コスト管理が前提 |

## 11. 開発メモ

### ビルド・実行
```bash
pip install -e .
playwright install chromium
kindle-capture login
kindle-capture capture B0GTKCCXR4
```

### Lint
```bash
ruff check src/
ruff format src/
```

### 構文チェック（依存なしでも可能）
```bash
python -m py_compile src/kindle_capture/*.py
```

## 12. 参照

- 機能仕様: [`spec.md`](./spec.md)
- 共通実装ルール: `~/.claude/rules/30-coding-and-architecture.md`
- モジュール分離判断: `~/.claude/rules/40-modularization.md`
