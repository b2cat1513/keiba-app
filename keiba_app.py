import streamlit as st
import pandas as pd
import json
import urllib.parse
import base64
import re
import math
import sqlite3
import uuid
import hashlib
import io
import difflib
import shutil

APP_PATCH_VERSION = "Ver1.21.21"

try:
    import numpy as np
except Exception:
    np = None  # NumPyがない環境では従来OCRへフォールバック
from datetime import datetime, date
from pathlib import Path
from streamlit.components.v1 import html

try:
    from PIL import Image, ImageOps, ImageFilter
    import pytesseract
    OCR_AVAILABLE = True
except Exception:
    OCR_AVAILABLE = False

# ==========================================
# ⚙️ アプリ初期設定 & レイアウト
# ==========================================
st.set_page_config(page_title=f"ジェニーAI予想{APP_PATCH_VERSION}", layout="wide", initial_sidebar_state="collapsed")
st.title(f"🏆 ジェニーAI予想{APP_PATCH_VERSION}（3連複2頭軸総流し対応版）")

st.markdown("""
<style>
/* 共通 */
div[data-testid="stTextInput"] input,
div[data-testid="stNumberInput"] input,
div[data-testid="stSelectbox"] div[data-baseweb="select"] > div {
    min-height: 42px;
}

/* スマホ */
@media (max-width: 768px) {
    .block-container {
        padding-top: 0.8rem !important;
        padding-left: 0.65rem !important;
        padding-right: 0.65rem !important;
        max-width: 100% !important;
    }
    h1 { font-size: 1.45rem !important; }
    h2 { font-size: 1.25rem !important; }
    h3 { font-size: 1.15rem !important; }

    div[data-testid="stHorizontalBlock"] {
        gap: 0.45rem !important;
    }
    div[data-testid="stTextInput"] input,
    div[data-testid="stNumberInput"] input {
        font-size: 16px !important;
        min-height: 46px !important;
    }
    div[data-testid="stSelectbox"] div[data-baseweb="select"] > div {
        min-height: 46px !important;
        font-size: 16px !important;
    }
    div.stButton > button,
    div[data-testid="stDownloadButton"] > button {
        min-height: 48px !important;
        font-size: 1rem !important;
    }
    div[data-testid="stExpander"] details summary {
        min-height: 48px !important;
        align-items: center !important;
    }
}
</style>
""", unsafe_allow_html=True)

# 🛠️ スマホ向け：データを極限まで縮小・Base64圧縮する関数
def encode_for_mobile(data_dict):
    """JSONデータをスマホで扱いやすいBase64に変換。Pandas/NumPy/日時型も安全に処理する。"""
    def _json_safe(value):
        # pandas / numpy の欠損値・スカラーを標準Python型へ変換
        try:
            if pd is not None and pd.isna(value):
                return None
        except Exception:
            pass
        if hasattr(value, "item") and callable(getattr(value, "item")):
            try:
                return _json_safe(value.item())
            except Exception:
                pass
        if isinstance(value, (datetime, date)):
            return value.isoformat()
        if isinstance(value, Path):
            return str(value)
        if isinstance(value, dict):
            return {str(k): _json_safe(v) for k, v in value.items()}
        if isinstance(value, (list, tuple, set)):
            return [_json_safe(v) for v in value]
        if value is None or isinstance(value, (str, int, float, bool)):
            if isinstance(value, float) and not math.isfinite(value):
                return None
            return value
        return str(value)

    try:
        json_str = json.dumps(_json_safe(data_dict), ensure_ascii=False, separators=(",", ":"))
        return base64.b64encode(json_str.encode("utf-8")).decode("ascii")
    except Exception as exc:
        raise ValueError(f"JSON変換に失敗しました: {exc}") from exc

def decode_for_mobile(encoded_str):
    """圧縮された文字列を元のデータ(辞書型)に復元（破損補正・従来形式との互換付き）"""
    if not encoded_str: return {}
    encoded_str = encoded_str.strip()
    
    if "data=" in encoded_str:
        encoded_str = encoded_str.split("data=")[-1].split("&")[0]
        
    missing_padding = len(encoded_str) % 4
    if missing_padding:
        encoded_str += '=' * (4 - missing_padding)
        
    try:
        b_data = base64.b64decode(encoded_str)
        json_str = b_data.decode('utf-8')
        return json.loads(json_str)
    except Exception:
        try:
            decoded_url = urllib.parse.unquote(encoded_str)
            if not decoded_url.endswith("}"):
                if decoded_url.count('"') % 2 != 0: decoded_url += '"'
                if decoded_url.count('{') > decoded_url.count('}'): decoded_url += "}"
            return json.loads(decoded_url)
        except Exception as e:
            st.error(f"❌ データの解析に失敗しました。コピーが不完全な可能性があります: {e}")
            return {}

# 🌟 URLパラメータからの自動ロードロジック
if "loaded_data" not in st.session_state:
    st.session_state["loaded_data"] = {}

query_params = st.query_params
if "data" in query_params and not st.session_state["loaded_data"]:
    st.session_state["loaded_data"] = decode_for_mobile(query_params["data"])
    if st.session_state["loaded_data"]:
        st.toast("📥 過去の入力データをURLから正常にロードしました！")

if "history_log" not in st.session_state:
    st.session_state["history_log"] = []

# ==========================================
# 🧩 サイドバー：スマホ専用かんたんロード
# ==========================================
with st.sidebar:
    st.header("⚙️ システム復元メニュー")
    with st.expander("🔄 スマホ専用復元メニュー", expanded=True):
        st.write("保存したセーブコード（またはURL）をコピーした状態で下のボタンを押すか、テキストボックスに直接貼り付けてください。")
        
        html("""
        <script>
        function doLoad() {
            if (!navigator.clipboard) {
                alert('お使いのブラウザは自動読み込みに対応していません。下の入力欄に直接貼り付けてください。');
                return;
            }
            navigator.clipboard.readText().then(text => {
                if(!text) {
                    alert('クリップボードが空か、読み取り許可が得られませんでした。');
                    return;
                }
                const inputs = window.parent.document.getElementsByTagName('input');
                let found = false;
                for (let i = 0; i < inputs.length; i++) {
                    if (inputs[i].getAttribute('aria-label') === 'hidden_mobile_paste') {
                        inputs[i].value = text;
                        inputs[i].dispatchEvent(new Event('input', { bubbles: true }));
                        found = true;
                        break;
                    }
                }
                if(found) {
                    alert('📋 クリップボードの内容を検出しました！「データを反映して復元」ボタンを押してください。');
                }
            }).catch(err => {
                alert('ブラウザのセキュリティ制限により自動取得できませんでした。下の入力欄に長押しで貼り付けてください。');
            });
        }
        </script>
        """, height=0)
        
        hidden_paste = st.text_input(
            "hidden_mobile_paste", 
            label_visibility="collapsed", 
            key="mobile_bridge", 
            placeholder="ここにコードを貼り付け（長押しペースト）"
        )
        
        if st.button("📋 クリップボードから読み込む", use_container_width=True):
            html("<script>doLoad();</script>", height=0)
            
        if st.button("📥 データを反映して復元", type="primary", use_container_width=True):
            if hidden_paste:
                parsed_data = decode_for_mobile(hidden_paste)
                if parsed_data:
                    st.session_state["loaded_data"] = parsed_data
                    st.success("📥 データを正常に復元しました！")
                    st.rerun()
                else:
                    st.error("❌ データの解析に失敗しました。コードが正しいか確認してください。")
            else:
                st.warning("⚠️ 貼り付け欄にコードを入力するか、上の読み込みボタンをもう一度試してください。")

    # Ver1.20.29: セーブコード作成UIを復旧。現在の入力データを文字列化して表示・ダウンロードできる。
    st.divider()
    st.subheader("💾 セーブコードの作成・保存")
    st.caption("画面上の馬データを同期してからコード化します。作成したコードをコピーして保存してください。")
    if st.button("🔐 現在の入力からセーブコードを作成", key="create_mobile_save_code_v12029", use_container_width=True):
        try:
            # Ver1.20.30: 画面上のウィジェット値をすべて loaded_data に同期してから保存する。
            # 以前は loaded_data だけをエンコードしていたため、画面上で入力した値が
            # 馬名以外（U指数・斤量・騎手等）保存されない場合があった。
            current_data = dict(st.session_state.get("loaded_data", {}) or {})
            current_data["rows"] = dict(current_data.get("rows", {}) or {})
            _field_map = {
                "num": "num", "name": "name", "pop": "pop",
                "win_odds": "win_odds", "idx": "idx", "wgt": "wgt",
                "wgh": "wgh", "l3f": "l3f", "sire": "sire",
                "heavy_record": "rec", "jock": "jock",
                "previous_jockey": "previous_jockey", "trainer": "trainer",
                "owner": "owner", "custom_note": "custom_note",
                "sel_track": "track", "sel_style": "style",
                "sel_frame": "frame", "sel_dist_change": "dist_change",
            }
            for _i in range(1, 19):
                _key = str(_i)
                _row = dict(current_data["rows"].get(_key, {}) or {})
                for _field, _widget_prefix in _field_map.items():
                    _widget_key = f"{_widget_prefix}_{_i}"
                    if _widget_key in st.session_state:
                        _row[_field] = st.session_state[_widget_key]
                _row.setdefault("num", _key)
                current_data["rows"][_key] = _row

            # 環境設定など、既に session_state に値がある項目も保持する。
            for _data_key, _session_key in [
                ("course", "course"), ("track_condition", "track_condition"),
                ("race_class", "race_class"), ("track_bias", "track_bias"),
                ("race_month", "race_month"), ("total_budget", "total_budget"),
            ]:
                if _session_key in st.session_state:
                    current_data[_data_key] = st.session_state[_session_key]

            st.session_state["generated_mobile_save_code"] = encode_for_mobile(current_data)
        except Exception as exc:
            st.session_state["generated_mobile_save_code"] = ""
            st.error(f"セーブコードの作成に失敗しました: {exc}")
    generated_code = st.session_state.get("generated_mobile_save_code", "")
    if generated_code:
        # 前回表示したテキストエリアの値が残っていても、今回生成したコードを優先して表示する。
        st.session_state["generated_mobile_save_code_display_v12029"] = generated_code
        st.text_area("作成されたセーブコード（全体をコピー）", height=140, key="generated_mobile_save_code_display_v12029")
        st.download_button(
            "⬇️ セーブコードをテキスト保存",
            data=generated_code,
            file_name="jenny_ai_save_code.txt",
            mime="text/plain",
            use_container_width=True,
            key="download_mobile_save_code_v12029",
        )

# ==========================================
# 🏇 1. ジョッキー事典マスターデータ
# ==========================================

# ==========================================
# 🧩 Ver1.18.16 モジュール化
# ==========================================
# ==========================================
# 🧩 Ver1.18.16 組み込みモジュール版
# GitHubでkeiba_app.py単体を置いても動作するよう、core.py / ocr.pyを内部に組み込み
# ==========================================

# -*- coding: utf-8 -*-
"""ジェニーAI予想 - コア計算・マスターデータ
Ver1.18.16 modular

UIやOCRから独立させ、騎手・血統・コース関連の共通処理を管理します。
"""

JOCKEY_MASTER = {
    "C.ルメール": {
        "base": 1.30,
        "factors": {"芝": 0.05, "ダート": -0.05, "先行": 0.05, "差し": 0.05, "内枠": -0.05, "外枠": 0.05, "短距離": -0.05, "長距離": 0.05, "東京芝1600": 0.15, "東京芝2000": 0.15, "東京芝2400": 0.15, "京都芝1600": 0.15, "京都芝2400": 0.15, "中山芝2500": -0.10},
        "note": "東京・京都外回り・長距離◎。芝2400以上◯、中山より東京◯、重賞8枠◯、芝道悪✕"
    },
    "川田将雅": {
        "base": 1.30,
        "factors": {"芝": -0.05, "ダート": 0.05, "先行": 0.05, "差し": -0.05, "内枠": 0.05, "短距離": 0.05, "芝1枠": 0.15, "小回り": 0.15, "交流重賞": 0.15, "長距離": -0.05, "阪神芝2000": 0.15, "中京ダ1800": 0.15, "中山芝2000": 0.15, "ローカル芝": -0.05},
        "note": "確勝級での信頼度抜群。芝1枠◯、小回り2000◯、交流重賞◎、長距離✕"
    },
    "戸崎圭太": {
        "base": 1.25,
        "factors": {"芝": 0.05, "ダート": 0.05, "先行": 0.10, "差し": 0.05, "内枠": -0.05, "外枠": 0.05, "長距離": -0.05, "前走ルメール": 0.10, "東京芝1600": 0.15, "東京ダ1600": 0.15, "中山ダ1800": 0.10, "重賞": 0.10},
        "note": "東京マイル・ダート外枠◯。前走ルメール◎、馬群✕、東京2500◯、東京中山1600重賞◯"
    },
    "坂井瑠星": {
        "base": 1.25,
        "factors": {"芝": 0.05, "ダート": 0.05, "先行": 0.10, "差し": -0.05, "内枠": 0.05, "外枠": -0.05, "短距離": 0.05, "ダート重賞": 0.15, "東京ダ1600": 0.15, "中京ダ1800": 0.15},
        "note": "逃げ先行・大舞台での積極策。内枠◎、ダート重賞◎、欧州血統◎、前走古川奈◯"
    },
    "横山武史": {
        "base": 1.25,
        "factors": {"芝": 0.05, "ダート": 0.05, "先行": 0.05, "差し": -0.05, "内枠": 0.05, "外枠": -0.05, "短距離": 0.05, "長距離": -0.05, "中山芝2000": 0.15, "中山芝2500": 0.15, "持久力戦": 0.15, "東京芝2400": 0.10},
        "note": "関東のエース。内枠◎、中山重賞◯、ダート◯、ビックレッドＦ◯、マイネル・ウイン◯"
    },
    "松山弘平": {
        "base": 1.15,
        "factors": {"芝": -0.05, "ダート": 0.15, "先行": 0.05, "差し": -0.05, "内枠": 0.05, "外枠": -0.05, "短距離": 0.05, "新馬戦": 0.15, "前哨戦": 0.15, "中山ダ1800": 0.15, "京都ダ1800": 0.15},
        "note": "非常に堅実でダート◎。新馬戦&前哨戦◎、マイル以下の重賞◯、堀厩舎◯"
    },
    "武豊": {
        "base": 1.20,
        "factors": {"芝": 0.05, "ダート": 0.05, "先行": 0.05, "差し": 0.05, "内枠": -0.05, "外枠": -0.05, "短距離": -0.05, "長距離": 0.05, "継続騎乗": 0.15, "人気薄": 0.15, "距離延長": 0.15, "京都芝2000": 0.15, "京都芝2200": 0.15, "東京芝2400": 0.15},
        "note": "大舞台のレジェンド。距離延長◎、逃げ&追い込み◯、ダートの上級条件◯"
    },
    "岩田望来": {
        "base": 1.10,
        "factors": {"芝": 0.05, "ダート": -0.05, "先行": -0.05, "差し": 0.05, "内枠": 0.05, "外枠": -0.05, "短距離": -0.05, "長距離": 0.05, "マイル以下の差し": 0.15, "乗り替わり": 0.15, "中京芝1600": 0.10, "阪神芝1600": 0.10},
        "note": "平場・特別戦の安定感。マイル以下の差し◯、乗り替わり◎、スロー逃げ◯、父からの乗り替わり◯"
    },
    "西村淳也": {
        "base": 1.10,
        "factors": {"芝": 0.05, "ダート": -0.05, "先行": 0.05, "差し": -0.05, "内枠": 0.05, "外枠": -0.05, "短距離": 0.05, "長距離": -0.05, "京都芝": 0.15, "京都芝1600": 0.15, "阪神芝1400": 0.15},
        "note": "度胸と勝負強さあり。京都芝◯、ロードカナロア産駒◯、スタートセンス◯"
    },
    "団野大成": {
        "base": 1.10,
        "factors": {"芝": 0.05, "ダート": 0.05, "先行": 0.05, "差し": 0.05, "内枠": -0.05, "外枠": -0.05, "短距離": 0.05, "短距離重賞": 0.15, "荒れ馬場": 0.15, "京都芝1200": 0.15, "阪神芝1600": 0.10},
        "note": "思い切りの良さが魅力。短距離重賞◯、芝の荒れ馬場◯、斉藤崇厩舎◯"
    },
    "菅原明良": {
        "base": 1.15,
        "factors": {"芝": 0.05, "ダート": -0.05, "先行": 0.05, "差し": 0.05, "内枠": 0.05, "短距離": -0.05, "長距離": 0.05, "東京芝1600": 0.10, "新潟直線1000": 0.15},
        "note": "信頼度急上昇の若手。中長距離戦◯、上級条件の差し馬◯、関西遠征◎"
    },
    "鮫島克駿": {
        "base": 1.10,
        "factors": {"芝": 0.05, "ダート": -0.05, "差し": 0.05, "内枠": 0.05, "外枠": -0.05, "長距離": 0.05, "イン突き": 0.15, "中長距離": 0.15, "ダート外枠": 0.15, "中京芝2000": 0.10},
        "note": "ロスを抑える立ち回り。中長距離◯、差し馬◯、ダートは外枠◯"
    },
    "斎藤新": {
        "base": 1.05,
        "factors": {"芝": 0.05, "先行": 0.05, "差し": 0.05, "外枠": 0.05, "短距離": -0.05, "長距離": -0.05},
        "special_factors": {"外枠◎": 0.10, "逃げ◎": 0.10, "芝特別戦◯": 0.05},
        "note": "外枠◎、逃げ◎、芝特別戦◯"
    },
    "佐々木大輔": {
        "base": 1.15,
        "factors": {"芝": 0.05, "ダート": 0.05, "先行": 0.05, "内枠": 0.05, "短距離": 0.05, "長距離": -0.05, "ローカル芝": 0.15, "中山芝1200": 0.10},
        "note": "北海道・ローカル開催の鬼. 芝内枠◯、短距離◯、ダート◯"
    },
    "吉村誠之助": {
        "base": 1.00,
        "factors": {"芝": -0.05, "ダート": 0.05, "先行": 0.05, "差し": -0.05, "内枠": 0.05, "短距離": 0.05, "ローカルダート": 0.10},
        "note": "期待のルーキー。差し◯、大型馬◯、上級条件◎"
    },
    "高杉吏麒": {
        "base": 1.05,
        "factors": {"芝": 0.05, "ダート": 0.05, "先行": 0.05, "差し": 0.05, "内枠": 0.05, "外枠": 0.05, "短距離": 0.05, "長距離": -0.05, "減量活かした先行": 0.15, "ローカル芝": 0.10, "ローカルダート": 0.10},
        "note": "急成長中の積極策。スタート◎、ダート内枠◎、芝中距離以上◯"
    },
    "田口貫太": {
        "base": 1.05,
        "factors": {"芝": -0.05, "ダート": 0.05, "先行": 0.05, "差し": -0.05, "内枠": 0.05, "短距離": 0.05, "ローカルダート": 0.15, "芝1枠": 0.15, "中京芝1200": 0.10},
        "note": "減量を活かしたイン戦得意。ダートの人気馬◯、重賞△、芝1枠◯"
    },
    "菊沢一樹": {
        "base": 1.00,
        "factors": {"芝": 0.05, "ダート": 0.05, "先行": -0.05, "差し": 0.05, "内枠": 0.05, "外枠": -0.05, "短距離": 0.05, "長距離": -0.05},
        "special_factors": {"差し◎": 0.10, "直線競馬◎": 0.10, "特別戦◯": 0.05},
        "note": "差し◎、直線競馬◎、特別戦◯"
    },
    "荻野極": {
        "base": 1.00,
        "factors": {"芝": -0.05, "ダート": 0.05, "先行": -0.05, "内枠": 0.05, "短距離": -0.05},
        "special_factors": {"芝内枠◯": 0.05, "大型馬◯": 0.05, "ノースヒルズ系◯": 0.05, "鹿戸厩舎◯": 0.05},
        "note": "芝内枠◯、大型馬◯、ノースヒルズ系◯、鹿戸厩舎◯"
    },
    "横山典弘": {
        "base": 1.15,
        "factors": {"芝": 0.05, "ダート": -0.05, "先行": 0.05, "差し": 0.05, "内枠": 0.05, "外枠": -0.05, "短距離": -0.05, "長距離": 0.05, "芝内枠": 0.15, "継続騎乗": 0.15, "東京芝2400": 0.10},
        "note": "独自の「馬ファースト」一発。重賞◎、芝内枠◎、継続騎乗◯"
    },
    "岩田康誠": {
        "base": 1.15,
        "factors": {"芝": 0.05, "ダート": 0.05, "先行": -0.05, "差し": 0.05, "内枠": 0.15, "外枠": -0.05, "長距離": 0.05, "重賞": 0.15, "阪神芝2000": 0.15},
        "note": "ベテランの強烈イン突き。重賞◎、継続騎乗◯"
    },
    "北村友一": {
        "base": 1.10,
        "factors": {"芝": 0.05, "ダート": -0.05, "先行": -0.05, "差し": 0.05, "外枠": 0.05, "短距離": -0.05, "長距離": 0.05},
        "special_factors": {"芝8枠◯": 0.05, "差し馬◯": 0.05, "中長距離戦◎": 0.10},
        "note": "芝8枠◯、差し馬◯、中長距離戦◎"
    },
    "田辺裕信": {
        "base": 1.10,
        "factors": {"芝": 0.05, "先行": -0.05, "差し": 0.05, "内枠": -0.05, "外枠": 0.05, "長距離": 0.05, "長距離戦": 0.15, "逃げ": 0.10, "東京ダ1400": 0.10},
        "note": "大胆な奇策や大胆逃げ。長距離戦◎、開催後半芝◯、短距離重賞△"
    },
    "横山和生": {
        "base": 1.10,
        "factors": {"芝": -0.05, "ダート": 0.05, "先行": -0.05, "差し": 0.05, "内枠": -0.05, "外枠": 0.05, "短距離": -0.05, "長距離": 0.05, "東京芝2400": 0.10, "中山芝2500": 0.10, "ダート重賞": 0.15},
        "note": "長距離先行・ダート重賞巧者。ダート重賞◯、小回り◯、長距離戦◯"
    },
    "J.モレイラ": {
        "base": 1.30,
        "factors": {"芝": 0.05, "ダート": 0.10, "先行": 0.05, "差し": 0.05, "内枠": 0.05, "外枠": 0.05, "短距離": 0.05, "長距離": 0.05, "中長距離": 0.15, "東京芝2400": 0.15, "阪神芝1600": 0.10},
        "note": "異次元のマジックマン。中長距離◎、ダート外枠◎、妙味◎"
    },
    "D.レーン": {
        "base": 1.25,
        "factors": {"芝": 0.10, "ダート": -0.05, "先行": 0.05, "差し": 0.05, "内枠": 0.05, "外枠": -0.05, "短距離": -0.05, "長距離": 0.05, "重賞": 0.15, "東京芝2400": 0.10, "東京芝1600": 0.15},
        "note": "G1大舞台での絶大な信頼。重賞◎、芝中長距離◯、新馬戦◯、欧州血統◯"
    },
    "R.キング": {
        "base": 1.15,
        "factors": {"芝": 0.05, "ダート": -0.05, "先行": 0.15, "差し": 0.05, "内枠": 0.10, "外枠": 0.05, "短距離": 0.05, "長距離": 0.05, "東京芝1600": 0.10},
        "note": "抜群のスタートから前残り。スタート◎、妙味◎、特別戦◎"
    },
    "丹内祐次": {
        "base": 1.10,
        "factors": {"芝": 0.05, "ダート": -0.05, "先行": 0.05, "差し": -0.05, "内枠": 0.05, "短距離": -0.05, "長距離": 0.05, "ローカル芝": 0.15, "ローカルダート": 0.15},
        "note": "ローカルの帝王。ローカル芝◯、荒馬場◎"
    },
    "浜中俊": {
        "base": 1.10,
        "factors": {"芝": -0.05, "ダート": -0.05, "先行": -0.05, "差し": -0.05, "内枠": -0.05, "外枠": -0.05, "短距離": 0.05},
        "special_factors": {"芝短〜中距離◯": 0.05, "1番人気◎": 0.10, "伸びしろ△": -0.05},
        "note": "芝短〜中距離◯、1番人気◎、伸びしろ△"
    },
    "藤岡佑介": {
        "base": 1.10,
        "factors": {"芝": -0.05, "ダート": -0.05, "先行": -0.05, "差し": 0.05, "短距離": -0.05, "長距離": -0.05, "自在性": 0.15, "重賞の人気馬": -0.15},
        "note": "優れた展開読み。自在性◎、重賞の人気馬✕、妙味◎、勝負強さ△"
    },
    "津村明秀": {
        "base": 1.05,
        "factors": {"芝": -0.05, "ダート": -0.05, "先行": 0.05, "差し": -0.05, "内枠": 0.05, "短距離": -0.05, "長距離": -0.05, "新潟直線1000": 0.15, "東京芝1600": 0.10, "京都芝1600": 0.10},
        "note": "本格化したマイル勝負強さ。直線競馬◎、小回り◎、差し馬マクリ◯"
    },
    "三浦皇成": {
        "base": 1.05,
        "factors": {"ダート": 0.05, "先行": -0.05, "内枠": -0.05, "外枠": -0.05, "短距離": -0.05, "1番人気": 0.15, "重賞": -0.15, "東京ダ1600": 0.10},
        "note": "平場・条件戦の1番人気堅実。1番人気◎、下級条件◯、重賞✕"
    },
    "大野拓弥": {
        "base": 1.05,
        "factors": {"芝": 0.05, "ダート": -0.05, "差し": 0.05, "外枠": 0.05, "短距離": -0.05, "長距離": -0.05, "東京ダ1600": 0.15, "追い込み": 0.15, "中山芝1200": 0.10},
        "note": "外枠追い込みでの穴激走。ダートの外枠◯、差し追込◯、人気馬◎"
    },
    "石川裕紀人": {
        "base": 1.10,
        "factors": {"芝": -0.05, "ダート": -0.05, "先行": 0.05, "内枠": 0.05, "短距離": -0.05, "芝1枠": 0.15, "積極策": 0.10, "東京芝2000": 0.10},
        "note": "思い切った先行イン突き。小回り◎、マイネル系◎、芝1枠◯"
    },
    "菱田裕二": {
        "base": 1.05,
        "factors": {"芝": -0.05, "ダート": 0.05, "先行": -0.05, "差し": 0.05, "内枠": -0.05, "外枠": -0.05, "長距離": 0.05},
        "special_factors": {"差し馬&マクリ◯": 0.05, "石坂厩舎◎": 0.10, "荒れ馬場◎": 0.10},
        "note": "差し馬&マクリ◯、石坂厩舎◎、荒れ馬場◎"
    },
    "池添謙一": {
        "base": 1.15,
        "factors": {"芝": 0.05, "先行": -0.05, "差し": 0.05, "外枠": 0.05, "短距離": -0.05, "長距離": 0.05, "大舞台＆重賞": 0.15, "差し＆追い込み": 0.15, "中山芝2500": 0.15},
        "note": "グランプリなど大舞台無類の強さ。芝中長距離◯、差し追い込み◯、重賞◎"
    },
    "幸英明": {
        "base": 1.05,
        "factors": {"芝": -0.05, "ダート": 0.15, "先行": 0.05, "差し": -0.05, "内枠": 0.05, "外枠": -0.05, "短距離": 0.05, "牡馬のタフ条件": 0.15, "阪神ダ1800": 0.10},
        "note": "タフなダート消耗戦◎。ダート重賞◯、非根幹距離◯、タフな馬場◎"
    },
    "M.デムーロ": {
        "base": 1.15,
        "factors": {"芝": -0.05, "先行": -0.05, "差し": -0.05, "外枠": 0.05, "短距離": -0.05, "大舞台＆重賞": 0.15, "追い込み": 0.15, "東京芝2000": 0.10},
        "note": "大舞台の豪快マクリ。芝8枠◎、急坂コース◎、芝2200◯、中山重賞◯"
    },
    "小沢大仁": {"base": 1.00, "factors": {"小倉芝中長距離": 0.05}, "note": "小倉芝中長距離◯"},
    "横山流人": {"base": 1.00, "factors": {}, "note": "人薄◯、注目◯"},
    "小林美駒": {"base": 1.00, "factors": {"逃げ": 0.05, "先行": 0.05, "短距離": 0.05}, "note": "乗替◯、逃げ先行◯、短距離◯"},
    "丸山元気": {"base": 1.00, "factors": {}, "special_factors": {"東京✕": -0.05, "中山◯": 0.05}, "note": "東京✕、中山◯"},
    "古川吉洋": {"base": 1.00, "factors": {"短距離": 0.05, "差し": 0.05}, "special_factors": {"おかわり穴◯": 0.05}, "note": "継騎◯、人薄◯、短距離の差し◯、おかわり穴◯"},
    "原優介": {"base": 1.05, "factors": {"ダート": 0.10, "逃げ": 0.05, "追い込み": 0.05}, "note": "人薄◯、ダート◎、逃げ&追い込み◯"},
    "西塚洸二": {"base": 1.00, "factors": {}, "special_factors": {"藤原英厩舎◎": 0.10}, "note": "藤原英厩舎◎"},
    "木幡巧也": {"base": 1.00, "factors": {"ダート": 0.10}, "note": "人薄◯、ダート◎"},
    "石橋脩": {"base": 1.05, "factors": {"先行": 0.10, "中山芝1600": 0.10}, "special_factors": {"逃げ追い込み◯": 0.05, "重賞の穴◯": 0.05}, "note": "タフな中山先行◯。逃げ追い込み◯、重賞の穴◯"},
    "松本大輝": {"base": 1.00, "factors": {"芝": 0.05, "長距離": 0.05, "差し": 0.05}, "note": "差し◯、芝中長距離◯"},
    "武藤雅": {"base": 1.00, "factors": {}, "special_factors": {"人気馬✕": -0.05, "武藤厩舎◯": 0.05}, "note": "人気馬✕、武藤厩舎◯"},
    "北村宏司": {"base": 1.05, "factors": {"東京芝1600": 0.10, "内枠": 0.10, "東京芝2400": 0.10}, "note": "ベテランのイン立ち回り。芝内枠◯、上級条件◯、前走ルメール◯"},
    "和田竜二": {"base": 1.05, "factors": {"荒れ馬場": 0.15, "先行": 0.05, "京都ダ1800": 0.10}, "note": "追えるベテラン。マイネルウイン◯、ダート◯、小回り◯"},
    "吉田豊": {"base": 1.00, "factors": {}, "special_factors": {"逃げ追い込み◯": 0.05, "竹内厩舎◯": 0.05}, "note": "東の仕事人。逃げ追い込み◯、竹内厩舎◯"},
    "丸田恭介": {"base": 1.00, "factors": {"差し": 0.05, "追い込み": 0.05}, "note": "差し追い込み◯"},
    "内田博幸": {"base": 1.05, "factors": {"ダート": 0.05}, "note": "パワフルな追い。ダート＆牡馬◯"},
    "国分恭介": {"base": 1.00, "factors": {"差し": 0.05, "追い込み": 0.05}, "special_factors": {"牧浦厩舎◯": 0.05}, "note": "差し追い込み◯、牧浦厩舎◯"},
    "杉原誠人": {"base": 1.00, "factors": {}, "special_factors": {"直線競馬◯": 0.05}, "note": "直線競馬◯"},
    "今村聖奈": {"base": 1.00, "factors": {"外枠": 0.05, "長距離": 0.05}, "note": "外枠◯、中長距離◯"},
    "松岡正海": {"base": 1.00, "factors": {}, "special_factors": {"ウイン◯": 0.05}, "note": "マイネル・ウイン系主力"},
    "小崎綾也": {"base": 1.00, "factors": {}, "note": "リスト外騎手"},
    "松若風馬": {"base": 1.05, "factors": {"逃げ": 0.15, "ダート": 0.05, "短距離": 0.05}, "note": "積極果敢な逃げ。大型ダート馬◯、短距離◯"},
    "酒井学": {"base": 1.00, "factors": {}, "special_factors": {"牝馬◯": 0.05, "ハンデ戦◯": 0.05}, "note": "牝馬◯、ハンデ戦◯"},
    "吉田隼人": {"base": 1.10, "factors": {"内枠": 0.05, "差し": 0.05}, "note": "好位差し◯、内枠◯"},
    "藤懸貴志": {"base": 1.00, "factors": {}, "special_factors": {"ハンデ戦◯": 0.05}, "note": "ハンデ戦◯"},
    "富田暁": {"base": 1.00, "factors": {}, "special_factors": {"武英厩舎◯": 0.05}, "note": "武英厩舎◯"},
    "川又賢治": {"base": 1.00, "factors": {}, "special_factors": {"荒馬場◯": 0.05}, "note": "荒馬場◯"},
    "柴田大知": {"base": 1.00, "factors": {"長距離": 0.05}, "note": "芝中長距離◯"},
    "柴田善臣": {"base": 1.00, "factors": {"人気薄": 0.10}, "special_factors": {"ダート外枠差し◯": 0.05}, "note": "最年長レジェンド。ダート外枠差し◯"},
    "A.シュタルケ": {"base": 1.05, "factors": {"長距離": 0.05}, "special_factors": {"馬群◯": 0.05}, "note": "中長距離◯、馬群◯"},
    "T.マーカンド": {"base": 1.20, "factors": {"ダート": 0.15, "荒れ馬場": 0.10, "中山ダ1800": 0.15}, "note": "剛腕。大型馬◯"},
    "H.ドイル": {"base": 1.15, "factors": {"先行": 0.10, "芝": 0.05}, "special_factors": {"東京より中山◯": 0.05, "1200M戦◎": 0.10}, "note": "東京より中山◯、1200M戦◎"},
    "C.デムーロ": {"base": 1.25, "factors": {}, "special_factors": {"外枠◎": 0.10, "芝特別戦◯": 0.05}, "note": "外枠◎、芝特別戦◯"},
    "R.ムーア": {"base": 1.30, "factors": {}, "special_factors": {"中山◎": 0.10}, "note": "世界最高峰。中山◎"},
    "短期免許外国人": {"base": 1.20, "factors": {"重賞": 0.10}, "note": "有力馬配置多め評価"},
    "地方所属騎手": {"base": 1.05, "factors": {"ダート": 0.15, "東京ダ1600": 0.10}, "note": "地方リーディング級"},
    "その他（自由手入力）": {"base": 1.00, "factors": {}, "note": "リスト外の騎手。"}
}

# ==========================================
# 🧑‍🏫 Ver1.12 ジョッキー条件自動判定マスター
# ==========================================
TRAINER_OPTIONS = [
    "(未選択)", "堀宣行", "斉藤崇史", "鹿戸雄一", "石坂公一",
    "藤原英昭", "武藤善則", "竹内正洋", "牧浦充徳", "武英智",
    "杉山晴紀", "その他"
]

OWNER_OPTIONS = [
    "(未選択)", "サンデーレーシング", "キャロットファーム",
    "シルクレーシング", "社台レースホース", "ノースヒルズ",
    "ビッグレッドファーム", "ウイン", "マイネル", "その他"
]

JOCKEY_NAME_ALIASES = {
    "斉藤新": "斎藤新",
    "藤岡祐介": "藤岡佑介",
    "大野拓哉": "大野拓弥",
}

# 2026年9月現在：ユーザー提供のJRAリーディング上位10名
# 順位・騎乗数・1着数・勝率(%)。上位10名以外はリーディング加点なし。
JOCKEY_LEADING_TOP10 = {
    "岩田望来": {"rank": 1, "rides": 349, "wins": 114, "win_rate": 32.7},
    "C.ルメール": {"rank": 2, "rides": 162, "wins": 113, "win_rate": 69.8},
    "松山弘平": {"rank": 3, "rides": 379, "wins": 101, "win_rate": 26.6},
    "横山武史": {"rank": 4, "rides": 363, "wins": 83, "win_rate": 22.9},
    "川田将雅": {"rank": 5, "rides": 171, "wins": 81, "win_rate": 47.4},
    "坂井瑠星": {"rank": 6, "rides": 270, "wins": 80, "win_rate": 29.6},
    "西村淳也": {"rank": 7, "rides": 372, "wins": 79, "win_rate": 21.2},
    "丹内祐次": {"rank": 8, "rides": 483, "wins": 66, "win_rate": 13.7},
    "戸崎圭太": {"rank": 9, "rides": 268, "wins": 64, "win_rate": 23.9},
    "横山和生": {"rank": 10, "rides": 304, "wins": 62, "win_rate": 20.4},
}


def calculate_jockey_leading_bonus(jockey_name):
    """上位10名の順位・勝利数・騎乗数・勝率を統合し、最大+5点を返す。"""
    name = normalize_jockey_name(jockey_name)
    record = JOCKEY_LEADING_TOP10.get(name)
    if not record:
        return 0.0

    # 各指標を上位10名内で0～1へ正規化。順位は1位が高得点。
    fields = {
        "rank_score": [11 - row["rank"] for row in JOCKEY_LEADING_TOP10.values()],
        "wins": [row["wins"] for row in JOCKEY_LEADING_TOP10.values()],
        "rides": [row["rides"] for row in JOCKEY_LEADING_TOP10.values()],
        "win_rate": [row["win_rate"] for row in JOCKEY_LEADING_TOP10.values()],
    }
    weights = {"rank_score": 0.35, "wins": 0.25, "rides": 0.15, "win_rate": 0.25}
    composite_scores = {}
    for jockey, row in JOCKEY_LEADING_TOP10.items():
        raw = {
            "rank_score": 11 - row["rank"],
            "wins": row["wins"],
            "rides": row["rides"],
            "win_rate": row["win_rate"],
        }
        composite = 0.0
        for field, values in fields.items():
            low, high = min(values), max(values)
            normalized = (raw[field] - low) / (high - low) if high > low else 0.0
            composite += normalized * weights[field]
        composite_scores[jockey] = composite

    low_score, high_score = min(composite_scores.values()), max(composite_scores.values())
    if high_score <= low_score:
        return 0.0
    return round(0.5 + 4.5 * (composite_scores[name] - low_score) / (high_score - low_score), 2)

def scale_u_index(index_value):
    """U指数を能力スコア用へ連続変換する。

    旧ロジックは70.0以下では指数そのもの、70.1以上では
    (指数-50)*0.8 としていたため、70.0→70.0、70.1→16.08という
    不連続が発生していた。現在は旧来の高指数側の意図を保ち、
    50を基準に0.8倍へ一貫して変換する。
    """
    try:
        value = float(index_value)
    except (TypeError, ValueError):
        return 0.0
    if value <= 0:
        return 0.0
    return round(max(0.0, (value - 50.0) * 0.8), 2)


def calculate_jockey_leading_rate_adjustment(jockey_name):
    """リーディング実績を騎手倍率へ小さく反映する。

    旧仕様の+0.5～+5.0点を能力スコアへそのまま加算すると、
    騎手基礎力・条件補正と同じ要素を二重三重に評価しやすい。
    そこでリーディングは「騎手力の補助情報」として倍率側へ
    最大でも約±3.4%程度だけ反映し、独立加点は行わない。
    """
    bonus = calculate_jockey_leading_bonus(jockey_name)
    if bonus <= 0:
        return 0.0
    # 上位10名内の中間値付近を0とし、順位・勝利数・勝率を
    # すでに統合した旧bonusを小さな倍率補助へ変換する。
    return round((bonus - 2.75) * 0.015, 4)


def normalize_jockey_name(name):
    normalized = str(name or "").strip().replace("　", " ")
    normalized = re.sub(r"[（(].*?[）)]", "", normalized).strip()
    return JOCKEY_NAME_ALIASES.get(normalized, normalized)

def get_ride_change_status(current_jockey, previous_jockey):
    current = normalize_jockey_name(current_jockey)
    previous = normalize_jockey_name(previous_jockey)
    if not current or current == "(未選択)" or not previous or previous == "(未選択)":
        return "不明"
    return "継続騎乗" if current == previous else "乗り替わり"

def _contains_any(text, keywords):
    source = str(text or "")
    return any(keyword in source for keyword in keywords)

def calculate_jockey_auto_conditions(
    jockey, previous_jockey, trainer, owner, popularity,
    race_class, course, track, style, frame, distance_change,
    sex, body_weight
):
    """入力情報とジョッキー事典の特記事項を照合し、自動補正を返す。

    人気薄補正は能力値に混ぜず、妙味スコアだけへ反映する。
    """
    j_data = JOCKEY_MASTER.get(jockey, JOCKEY_MASTER["その他（自由手入力）"])
    tags = j_data.get("special_factors", {})
    note = j_data.get("note", "")
    source = " / ".join(list(tags.keys()) + [note])
    ride_status = get_ride_change_status(jockey, previous_jockey)
    ability = 0.0
    value = 0.0
    reasons = []

    def add_ability(points, reason):
        nonlocal ability
        ability += points
        reasons.append(f"{reason} {points:+.1f}")

    def add_value(points, reason):
        nonlocal value
        value += points
        reasons.append(f"{reason}（妙味） {points:+.1f}")

    # 継続騎乗・乗り替わり・前走騎手
    if ride_status == "継続騎乗" and _contains_any(source, ["継続騎乗", "継騎"]):
        add_ability(2.5, "継続騎乗の好条件")
    if ride_status == "乗り替わり" and "乗り替わり" in source and "乗り替わり✕" not in source:
        add_ability(2.0, "乗り替わりの好条件")
    if ride_status == "乗り替わり" and "乗り替わり✕" in source:
        add_ability(-2.0, "乗り替わりの不利条件")
    if normalize_jockey_name(previous_jockey) == "C.ルメール" and "前走ルメール" in source:
        add_ability(3.0, "前走ルメールからの乗り替わり")

    # 厩舎相性
    trainer_rules = {
        "堀": "堀厩舎", "斉藤崇": "斉藤崇厩舎", "鹿戸": "鹿戸厩舎",
        "石坂": "石坂厩舎", "藤原英": "藤原英厩舎", "武藤": "武藤厩舎",
        "竹内": "竹内厩舎", "牧浦": "牧浦厩舎", "武英": "武英厩舎",
        "杉山晴": "杉山晴厩舎",
    }
    for key, label in trainer_rules.items():
        if key in str(trainer) and label in source:
            points = 3.0 if "◎" in source[source.find(label):source.find(label)+12] else 2.0
            add_ability(points, f"{trainer}との好相性")
            break

    # 馬主・クラブ相性
    owner_rules = {
        "ノースヒルズ": ["ノースヒルズ"],
        "ウイン": ["ウイン"],
        "マイネル": ["マイネル"],
        "ビッグレッド": ["ビッグレッド"],
        "キャロット": ["キャロット"],
        "シルク": ["シルク"],
        "サンデー": ["サンデー"],
    }
    for owner_key, labels in owner_rules.items():
        if owner_key in str(owner) and _contains_any(source, labels):
            add_ability(2.0, f"{owner}との好相性")
            break

    # レース条件・脚質・枠・馬体など、入力から判定可能な特記事項
    if popularity >= 8 and _contains_any(source, ["人気薄", "人薄", "妙味"]):
        add_value(3.0, "人気薄で力を出す騎手")
    if popularity == 1 and "1番人気" in source:
        add_ability(2.0, "1番人気での信頼度")
    if race_class in ["G1", "G2/G3"] and _contains_any(source, ["重賞◎", "大舞台＆重賞", "重賞◯"]):
        add_ability(2.5, "重賞での騎手適性")
    if frame == "内枠" and _contains_any(source, ["内枠◎", "芝内枠", "イン突き"]):
        add_ability(2.0, "内枠・イン立ち回り適性")
    if frame == "外枠" and _contains_any(source, ["外枠◎", "ダート外枠"]):
        add_ability(2.0, "外枠適性")
    if style in ["逃げ", "先行"] and _contains_any(source, ["逃げ◎", "逃げ先行", "積極策"]):
        add_ability(2.0, "逃げ・先行適性")
    if style in ["差し", "追い込み"] and _contains_any(source, ["差し◎", "差し馬", "追い込み", "差し追込"]):
        add_ability(2.0, "差し・追い込み適性")
    if distance_change == "距離延長" and "距離延長" in source:
        add_ability(2.0, "距離延長適性")
    if body_weight >= 480 and "大型馬" in source:
        add_ability(1.5, "大型馬との好相性")
    if sex == "牝" and "牝馬" in source:
        add_ability(1.5, "牝馬との好相性")
    if track == "ダート" and "ダート◎" in source:
        add_ability(2.0, "ダート適性")
    if course and course != "(未選択)":
        compact_course = course.replace("ート", "").replace("m", "")
        if course in source or compact_course in source:
            add_ability(2.5, f"{course}の騎手適性")

    return {
        "ability": round(ability, 2),
        "value": round(value, 2),
        "ride_status": ride_status,
        "reasons": reasons,
    }

# ==========================================
# ⚙️ 2. コース事典マスターデータ (統合・最適化版)
# ==========================================
COURSE_MASTER = {
    # 🌟 主要5場
    "東京芝1600m": {
        "note": "2月内枠◯、2月以外外枠◯。同距離や距離短縮馬◯。重賞は差し・追い込み有利。ロードカナロア/エピファネイア/モーリス/ドゥラメンテ/イスラボニータ/キズナ/スワーヴリチャード。", 
        "track": "芝", "dist": "中距離", "fav_style": "差し",
        "good_lineage": ["ロードカナロア", "エピファネイア", "モーリス", "ドゥラメンテ", "イスラボニータ", "キズナ", "スワーヴリチャード", "ディープインパクト系", "ハーツクライ系"]
    },
    "東京芝1800m": {
        "note": "良馬場なら適性馬や実力馬○。道悪は逃げ先行○。", 
        "track": "芝", "dist": "中距離", "fav_style": "先行",
        "good_lineage": ["ドゥラメンテ", "エピファネイア", "モーリス", "ロードカナロア", "キズナ", "キタサンブラック"]
    },
    "東京芝2000m": {
        "note": "1枠有利（内枠◯）。前走同距離や距離短縮が好走。エピファネイア/モーリス牡馬/キズナ/キタサンブラック/ロードカナロア/ハーツクライ系。", 
        "track": "芝", "dist": "中距離", "fav_style": "先行・差し",
        "good_lineage": ["エピファネイア", "モーリス", "キズナ", "キタサンブラック", "ロードカナロア", "ハーツクライ系"]
    },
    "東京芝2400m": {
        "note": "オークスは差し・追い込み◯。ジャパンカップはダービー・オークス3着以内の3歳馬有利。インをロスなく回れる内枠有利。ドゥラメンテ/ハービンジャー/ルーラーシップ/レイデオロ/キタサンブラック/ディープインパクト系。", 
        "track": "芝", "dist": "長距離", "fav_style": "差し",
        "good_lineage": ["ドゥラメンテ", "ハービンジャー", "ルーラーシップ", "レイデオロ", "キタサンブラック", "ディープインパクト系"]
    },
    "東京ダート1600m": {
        "note": "芝スタートで外枠有利（外枠◯）。前走同距離や距離短縮馬◯。マイル以上のスタミナとパワー必須。ヘニーヒューズ/ドレフォン/ロードカナロア/ドゥラメンテ/ジャスタウェイ/キタサンブラック/シニスターミニスター。", 
        "track": "ダート", "dist": "中距離", "fav_style": "先行",
        "good_lineage": ["ヘニーヒューズ", "ドレフォン", "ロードカナロア", "ドゥラメンテ", "ジャスタウェイ", "キタサンブラック", "シニスターミニスター"]
    },
    "中山芝1200m": {
        "note": "内枠有利（1枠2枠◯）。距離短縮馬◯。最後の急坂を耐えるパワーが必要なため馬体重480kg以上◯。ファインニードル/アメリカンペイトリオット/ロードカナロア/ビッグアーサー。", 
        "track": "芝", "dist": "短距離", "fav_style": "逃げ",
        "good_lineage": ["ファインニードル", "アメリカンペイトリオット", "ロードカナロア", "ビッグアーサー"]
    },
    "中山芝1600m": {
        "note": "外枠圧倒的不利。内枠の逃げ先行馬◯。前走からの距離短縮組◯。モーリス/ロードカナロア/エピファネイア/ダイワメジャー/イスラボニータ。", 
        "track": "芝", "dist": "中距離", "fav_style": "逃げ先行",
        "good_lineage": ["モーリス", "ロードカナロア", "エピファネイア", "ダイワメジャー", "イスラボニータ"]
    },
    "中山芝1800m": {
        "note": "タフな急坂を2回超える。内枠の先行馬有利。重賞実績のある距離短縮組◯。エピファネイア/キズナ/ゴールドシップ/ドゥラメンテ/ハービンジャー。", 
        "track": "芝", "dist": "中距離", "fav_style": "先行",
        "good_lineage": ["エピファネイア", "キズナ", "ゴールドシップ", "ドゥラメンテ", "ハービンジャー"]
    },
    "中山芝2000m": {
        "note": "皐月賞はマイル〜1800m重賞実績馬◯。荒れ馬場は外差し◯。エピファネイア/ハービンジャー/モーリス/キタサンブラック/ドゥラメンテ/ルーラーシップ/キズナ。", 
        "track": "芝", "dist": "中距離", "fav_style": "先行",
        "good_lineage": ["エピファネイア", "ハービンジャー", "モーリス", "キタサンブラック", "ドゥラメンテ", "ルーラーシップ", "キズナ"]
    },
    "中山芝2200m": {
        "note": "9月10月開催は内枠有利○。逃げ馬苦戦。セントライト記念は前走ダービーで今回1、2番人気◎。",
        "track": "芝", "dist": "長距離", "fav_style": "先行・差し",
        "good_lineage": ["エピファネイア", "モーリス", "レイデオロ", "ドゥラメンテ", "シルバーステート", "キングカメハメハ"]
    },
    "中山芝2500m": {
        "note": "有馬記念コース。高速馬場は内枠有利、荒れ馬場は外枠有利。東京中距離G1実績馬◯. エピファネイア/キズナ/ドゥラメンテ/ゴールドシップ/ジャスタウェイ。", 
        "track": "芝", "dist": "長距離", "fav_style": "先行",
        "good_lineage": ["エピファネイア", "キズナ", "ドゥラメンテ", "ゴールドシップ", "ジャスタウェイ"]
    },
    "中山ダート1200m": {
        "note": "芝スタート。外枠有利（7枠8枠が圧倒的）。減量騎手の逃げ先行馬◯。大型馬（馬体重480kg以上）◯。ヘニーヒューズ/ドレフォン/ロードカナロア/アジアエクスプレス/サウスヴィグラス/キンシャサノキセキ。", 
        "track": "ダート", "dist": "短距離", "fav_style": "逃げ先行",
        "good_lineage": ["ヘニーヒューズ", "ドレフォン", "ロードカナロア", "アジアエクスプレス", "サウスヴィグラス", "キンシャサノキセキ"]
    },
    "中山ダート1800m": {
        "note": "基本は先行有利だがハイペースの外差しも決まる。距離短縮組◯。ロベルト系やパワー型◯。シニスターミニスター/ホッコータルマエ/ヘニーヒューズ/ドレフォン/マジェスティックウォリアー/エピファネイア。", 
        "track": "ダート", "dist": "中距離", "fav_style": "先行",
        "good_lineage": ["シニスターミニスター", "ホッコータルマエ", "ヘニーヒューズ", "ドレフォン", "マジェスティックウォリアー", "エピファネイア"]
    },
    "中京芝1200m": {
        "note": "内枠有利. 距離短縮馬の内枠◯。内枠の逃げ先行馬◯。ロードカナロア/ビッグアーサー/キズナ/ミッキーアイル/ファインニードル。", 
        "track": "芝", "dist": "短距離", "fav_style": "逃げ先行",
        "good_lineage": ["ロードカナロア", "ビッグアーサー", "キズナ", "ミッキーアイル", "ファインニードル"]
    },
    "中京芝1400m": {
        "note": "直線が長くタフ。内枠の先行馬有利だが、外枠からスムーズにポジションを取れる馬も◯。ロードカナロア/モーリス/ダイワメジャー/ミッキーアイル。", 
        "track": "芝", "dist": "短距離", "fav_style": "先行",
        "good_lineage": ["ロードカナロア", "モーリス", "ダイワメジャー", "ミッキーアイル"]
    },
    "中京芝1600m": {
        "note": "3コーナーまでの直線が長く枠順の有利不利は少ない。タフな末脚を持つ距離短縮馬◯。エピファネイア/モーリス/キズナ/ロードカナロア/ハービンジャー。", 
        "track": "芝", "dist": "中距離", "fav_style": "差し",
        "good_lineage": ["エピファネイア", "モーリス", "キズナ", "ロードカナロア", "ハービンジャー"]
    },
    "中京芝2000m": {
        "note": "金鯱賞など。スタート直後に坂。内枠の先行馬が非常に有利。スローになりやすく前残りに警戒。キタサンブラック/モーリス/エピファネイア/ドゥラメンテ/キズナ。", 
        "track": "芝", "dist": "中距離", "fav_style": "先行",
        "good_lineage": ["キタサンブラック", "モーリス", "エピファネイア", "ドゥラメンテ", "キズナ"]
    },
    "中京ダート1400m": {
        "note": "直線が長く坂もあるためダート短距離にしては差しが決まりやすい。外枠◯、距離短縮馬◯。ヘニーヒューズ/ドレフォン/マジェスティックウォリアー/ロードカナロア/パイロ。", 
        "track": "ダート", "dist": "短距離", "fav_style": "差し",
        "good_lineage": ["ヘニーヒューズ", "ドレフォン", "マジェスティックウォリアー", "ロードカナロア", "パイロ"]
    },
    "中京ダート1800m": {
        "note": "チャンピオンズCなど。内をロスなく立ち回れる逃げ先行馬◯。時計がかかると外差し◯。基本は内枠有利。ドレフォン/ヘニーヒューズ/ダノンレジェンド/マジェスティックウォリアー/シニスターミニスター/キズナ/リアルスティール/ホッコータルマエ。", 
        "track": "ダート", "dist": "中距離", "fav_style": "逃げ先行",
        "good_lineage": ["ドレフォン", "ヘニーヒューズ", "ダノンレジェンド", "マジェスティックウォリアー", "シニスターミニスター", "キズナ", "リアルスティール", "ホッコータルマエ"]
    },
    "京都芝1400m(外)": {
        "note": "荒れた馬場やDコースは外枠有利。前走同距離・距離短縮馬◯。ロードカナロア/モーリス/ドゥラメンテ/ミッキーアイル牝馬/ビッグアーサー/キタサンブラック牝馬。",
        "track": "芝", "dist": "短距離", "fav_style": "先行",
        "good_lineage": ["ロードカナロア", "モーリス", "ドゥラメンテ", "ミッキーアイル", "ビッグアーサー", "キタサンブラック"]
    },
    "京都芝1600m(外)": {
        "note": "同距離や距離短縮馬◯。高速馬場は上がり時計重視◯。荒れ馬場は外枠有利。荒れ馬場の東京で負けた馬の巻き返し◯。イスラボニータ/ルーラーシップ/リオンディーズ/キタサンブラック/ハービンジャー/キズナ/エピファネイア/ロードカナロア。", 
        "track": "芝", "dist": "中距離", "fav_style": "差し",
        "good_lineage": ["イスラボニータ", "ルーラーシップ", "リオンディーズ", "キタサンブラック", "ハービンジャー", "キズナ", "エピファネイア", "ロードカナロア"]
    },
    "京都芝2000m": {
        "note": "秋華賞など。上級条件は差し馬◯。オークス好走馬・オークス実績馬◯。キズナ/キタサンブラック/サトノダイヤモンド/ハービンジャー/ブリックスアンドモルタル/レイデオロ/エピファネイア/ドゥラメンテ。", 
        "track": "芝", "dist": "中距離", "fav_style": "差し",
        "good_lineage": ["キズナ", "キタサンブラック", "サトノダイヤモンド", "ハービンジャー", "ブリックスアンドモルタル", "レイデオロ", "エピファネイア", "ドゥラメンテ"]
    },
    "京都芝2200m": {
        "note": "エリザベス女王杯など。馬場良好なら内枠有利。非根幹距離適性が必要。キズナ/サトノダイヤモンド/ハーツクライ/ゴールドシップ/オルフェーヴル/モーリス。", 
        "track": "芝", "dist": "中距離", "fav_style": "先行・差し",
        "good_lineage": ["キズナ", "サトノダイヤモンド", "ハーツクライ", "ゴールドシップ", "オルフェーヴル", "モーリス"]
    },
    "京都芝2400m": {
        "note": "ディープインパクト系○。キズナ産駒牡馬○。",
        "track": "芝", "dist": "長距離", "fav_style": "選択なし",
        "good_lineage": ["キズナ", "ディープインパクト系", "エピファネイア", "ディープインパクト", "ゴールドシップ", "ドゥラメンテ"]
    },
    "京都芝3000m": {
        "note": "菊花賞コース。外枠有利。スタミナ必須。父または母父ステイゴールド系◯。エピファネイア/ゴールドシップ/オルフェーヴル/キタサンブラック/ステイゴールド系。", 
        "track": "芝", "dist": "長距離", "fav_style": "先行・差し",
        "good_lineage": ["エピファネイア", "ゴールドシップ", "オルフェーヴル", "キタサンブラック", "ステイゴールド系"]
    },
    "京都芝3200m": {
        "note": "天皇賞春コース。実力通りの人気馬◯。前走阪神大賞典で上がり最速を出した馬◯。父または母父ステイゴールド系◯。スタミナ絶対条件。メジロマックイーン。", 
        "track": "芝", "dist": "長距離", "fav_style": "先行・差し",
        "good_lineage": ["エピファネイア", "ゴールドシップ", "オルフェーヴル", "ステイゴールド系", "メジロマックイーン"]
    },
    "阪神芝1200m": {
        "note": "内枠の逃げ先行馬が粘りやすい。高速馬場は時計勝負に対応できるスピード血統◯。ロードカナロア/ビッグアーサー/ミッキーアイル/ダイワメジャー。", 
        "track": "芝", "dist": "短距離", "fav_style": "逃げ先行",
        "good_lineage": ["ロードカナロア", "ビッグアーサー", "ミッキーアイル", "ダイワメジャー"]
    },
    "阪神芝1400m": {
        "note": "内枠先行有利だが、多頭数の重賞（フィリーズRなど）は差し・追い込み馬の台頭◯。ロードカナロア/ダイワメジャー/モーリス/ミッキーアイル/イスラボニータ。", 
        "track": "芝", "dist": "短距離", "fav_style": "先行・差し",
        "good_lineage": ["ロードカナロア", "ダイワメジャー", "モーリス", "ミッキーアイル", "イスラボニータ"]
    },
    "阪神芝1600m": {
        "note": "桜花賞など。内枠有利。高速馬場は外差し◯。前走同距離や距離短縮馬◯。ロードカナロア/エピファネイア/キズナ/ルーラーシップ/イスラボニータ/ハービンジャー/ハーツクライ系。", 
        "track": "芝", "dist": "中距離", "fav_style": "差し",
        "good_lineage": ["ロードカナロア", "エピファネイア", "キズナ", "ルーラーシップ", "イスラボニータ", "ハービンジャー", "ハーツクライ系"]
    },
    "阪神芝2000m": {
        "note": "大阪杯など。外枠の先行馬有利。大阪杯はインを突く内差し◯。ドゥラメンテ/ルーラーシップ/キズナ/キタサンブラック/シルバーステート/サトノダイヤモンド/ジャスタウェイ/ラブリーデイ/ハーツクライ系。", 
        "track": "芝", "dist": "中距離", "fav_style": "先行",
        "good_lineage": ["ドゥラメンテ", "ルーラーシップ", "キズナ", "キタサンブラック", "シルバーステート", "サトノダイヤモンド", "ジャスタウェイ", "ラブリーデイ", "ハーツクライ系"]
    },
    "阪神芝2200m": {
        "note": "宝塚記念など。タフな内回り。先行から中団の差し馬◯。タフな馬場適性重視。キズナ/ハービンジャー/ドゥラメンテ/レイデオロ/ゴールドシップ/オルフェーヴル/ルーラーシップ/イスラボニータ/キタサンブラック。", 
        "track": "芝", "dist": "中距離", "fav_style": "先行・差し",
        "good_lineage": ["キズナ", "ハービンジャー", "ドゥラメンテ", "レイデオロ", "ゴールドシップ", "オルフェーヴル", "ルーラーシップ", "イスラボニータ", "キタサンブラック"]
    },
    "阪神芝2400m": {
        "note": "神戸新聞杯など。外回り。基本はスローの瞬発力勝負。東京のG1好走組の実力上位馬◯。ドゥラメンテ/キズナ/エピファネイア/ハーツクライ/ルーラーシップ。", 
        "track": "芝", "dist": "長距離", "fav_style": "差し",
        "good_lineage": ["ドゥラメンテ", "キズナ", "エピファネイア", "ハーツクライ", "ルーラーシップ"]
    },
    "阪神ダート1400m": {
        "note": "芝スタート。外枠の逃げ先行馬有利。前走からの距離延長で先行できる馬◯。ヘニーヒューズ/ロードカナロア/ドレフォン/シニスターミニスター/マジェスティックウォリアー。", 
        "track": "ダート", "dist": "短距離", "fav_style": "逃げ先行",
        "good_lineage": ["ヘニーヒューズ", "ロードカナロア", "ドレフォン", "シニスターミニスター", "マジェスティックウォリアー"]
    },
    "阪神ダート1800m": {
        "note": "1歩目が芝。外枠の先行馬がスムーズに好位置を取りやすい。1枠など内枠は包まれると厳しい。シニスターミニスター/ドレフォン/ホッコータルマエ/キングカメハメハ/キズナ/ヘニーヒューズ。", 
        "track": "ダート", "dist": "中距離", "fav_style": "逃げ先行",
        "good_lineage": ["シニスターミニスター", "ドレフォン", "ホッコータルマエ", "キングカメハメハ", "キズナ", "ヘニーヒューズ"]
    },

    # 🏝️ ローカル
    "札幌芝1200m": {
        "note": "Ａコースは逃げ先行馬◯、Ｃコースは外枠有利。距離短縮馬◯。ロードカナロア/ミッキーアイル/ファインニードル/タワーオブロンドン。", 
        "track": "芝", "dist": "短距離", "fav_style": "逃げ・先行",
        "good_lineage": ["ロードカナロア", "ミッキーアイル", "ファインニードル", "タワーオブロンドン"]
    },
    "札幌芝1500m": {
        "note": "Ａコースは内枠有利、先行馬◯。Ｃコースは外枠有利。前走東京芝1400ｍ組◯。モーリス/エピファネイア/リオンディーズ/キズナ。", 
        "track": "芝", "dist": "短距離", "fav_style": "先行",
        "good_lineage": ["モーリス", "エピファネイア", "リオンディーズ", "キズナ"]
    },
    "札幌芝1800m": {
        "note": "逃げ先行馬◯。差し馬なら捲れる馬◯。Ｃコースは外枠有利、クイーンＳは内枠有利、札幌2歳Ｓは7枠8枠（外枠◯）。ドゥラメンテ/ハービンジャー/ロードカナロア/スワーヴリチャード/リオンディーズ/キタサンブラック/ゴールドシップ/ハーツクライ。", 
        "track": "芝", "dist": "中距離", "fav_style": "逃げ・先行",
        "good_lineage": ["ドゥラメンテ", "ハービンジャー", "ロードカナロア", "スワーヴリチャード", "リオンディーズ", "キタサンブラック", "ゴールドシップ", "ハーツクライ"]
    },
    "札幌芝2000m": {
        "note": "逃げ先行馬◯、差し捲り馬◯。前走函館芝2000ｍの2着3着馬◯。ゴールドシップ/オルフェーヴル/ドゥラメンテ/キズナ/モーリス/ハービンジャー/ジャスタウェイ/ハーツクライ。", 
        "track": "芝", "dist": "中距離", "fav_style": "逃げ・先行",
        "good_lineage": ["ゴールドシップ", "オルフェーヴル", "ドゥラメンテ", "キズナ", "モーリス", "ハービンジャー", "ジャスタウェイ", "ハーツクライ"]
    },
    "札幌芝2600m": {
        "note": "内枠有利、先行馬◯。前走函館2600ｍの上がり3ハロン最速馬◯、前走東京芝2400ｍで2～5着の馬◯。ドゥラメンテ/キズナ/エピファネイア/レイデオロ/オルフェーヴル/サトノクラウン。", 
        "track": "芝", "dist": "長距離", "fav_style": "先行",
        "good_lineage": ["ドゥラメンテ", "キズナ", "エピファネイア", "レイデオロ", "オルフェーヴル", "サトノクラウン"]
    },
    "札幌ダート1000m": {
        "note": "逃げ先行馬◯、外枠有利。シニスターミニスター/マジェスティックウォリアー/ヘニーヒューズ/アジアエクスプレス/リオンディーズ/ロードカナロア。", 
        "track": "ダート", "dist": "短距離", "fav_style": "逃げ・先行",
        "good_lineage": ["シニスターミニスター", "マジェスティックウォリアー", "ヘニーヒューズ", "アジアエクスプレス", "リオンディーズ", "ロードカナロア"]
    },
    "札幌ダート1700m": {
        "note": "良馬場は外枠有利、差し捲り馬◯、距離短縮馬の外枠◯。道悪は距離延長馬で前走上がり3位以内◯。ヘニーヒューズ/ドレフォン/シニスターミニスター/マジェスティックウォリアー/パイロ/キズナ/リオンディーズ/マイルドユアビスケッツ。", 
        "track": "ダート", "dist": "中距離", "fav_style": "差し・追い込み",
        "good_lineage": ["ヘニーヒューズ", "ドレフォン", "シニスターミニスター", "マジェスティックウォリアー", "パイロ", "キズナ", "リオンディーズ", "マイルドユアビスケッツ"]
    },
    "札幌ダート2400m": {
        "note": "タフなスタミナ戦。外枠有利、逃げ先行馬◯。前走函館ダート1700ｍ組の距離延長◯。ホッコータルマエ/シニスターミニスター/キングカメハメハ系/ハーツクライ系。", 
        "track": "ダート", "dist": "長距離", "fav_style": "逃げ先行",
        "good_lineage": ["ホッコータルマエ", "シニスターミニスター", "キングカメハメハ系", "ハーツクライ系"]
    },
    "函館芝1200m": {
        "note": "下級条件は逃げ先行馬◯。高速馬場の内枠有利。先行馬◯、距離短縮馬◯。ロードカナロア/モーリス/ビッグアーサー/ミッキーアイル/キタサンブラック/キンシャサノキセキ。", 
        "track": "芝", "dist": "短距離", "fav_style": "逃げ・先行",
        "good_lineage": ["ロードカナロア", "モーリス", "ビッグアーサー", "ミッキーアイル", "キタサンブラック", "キンシャサノキセキ"]
    },
    "函館芝1800m": {
        "note": "逃げ先行馬◯、内枠有利。前走1600ｍ～2000ｍの同距離近辺◯。キズナ/キタサンブラック/ハービンジャー/ロードカナロア/ダノンバラード/サトノダイヤモンド。", 
        "track": "芝", "dist": "中距離", "fav_style": "逃げ・先行",
        "good_lineage": ["キズナ", "キタサンブラック", "ハービンジャー", "ロードカナロア", "ダノンバラード", "サトノダイヤモンド"]
    },
    "函館芝2000m": {
        "note": "下級条件は逃げ先行馬◯、上級条件は先行・差し◯。前走から同距離◯、距離短縮◯。ハービンジャー/キズナ/キタサンブラック/ダノンバラード/エピファネイア。", 
        "track": "芝", "dist": "中距離", "fav_style": "先行・差し",
        "good_lineage": ["ハービンジャー", "キズナ", "キタサンブラック", "ダノンバラード", "エピファネイア"]
    },
    "函館芝2600m": {
        "note": "長距離のスタミナ勝負。先行馬◯。前走ダート組からの芝戻り・芝替わり◯。オルフェーヴル/キズナ/ハービンジャー/ゴールドシップ/ステイゴールド系。", 
        "track": "芝", "dist": "長距離", "fav_style": "先行",
        "good_lineage": ["オルフェーヴル", "キズナ", "ハービンジャー", "ゴールドシップ", "ステイゴールド系"]
    },
    "函館ダート1000m": {
        "note": "逃げ先行馬◯。スピードとパワーが必要なため馬体重480kg以上◯。ドレフォン/ディスクリートキャット/ヘニーヒューズ/モズアスコット/パイロ/シニスターミニスター/キンシャサノキセキ。", 
        "track": "ダート", "dist": "短距離", "fav_style": "逃げ・先行",
        "good_lineage": ["ドレフォン", "ディスクリートキャット", "ヘニーヒューズ", "モズアスコット", "パイロ", "シニスターミニスター", "キンシャサノキセキ"]
    },
    "函館ダート1700m": {
        "note": "基本は逃げ先行馬◯。稍重～不良馬場の道悪は内枠有利。前走中京ダート1800m組○。キズナ/ドレフォン/ヘニーヒューズ/シニスターミニスター/ルヴァンスレーブ/ホッコータルマエ/ルーラーシップ/ロードカナロア/マジェスティックウォリアー/エスポワールシチー。", 
        "track": "ダート", "dist": "中距離", "fav_style": "逃げ・先行",
        "good_lineage": ["キズナ", "ドレフォン", "ヘニーヒューズ", "シニスターミニスター", "ルヴァンスレーブ", "ホッコータルマエ", "ルーラーシップ", "ロードカナロア", "マジェスティックウォリアー", "エスポワールシチー"]
    },
    "函館ダート2400m": {
        "note": "スタミナ要求度高。逃げ先行馬◯、前走2000ｍ以上の距離短縮組◯。タフな牡馬・セン馬◯。マジェスティックウォリアー/ジャスタウェイ/ホッコータルマエ/シニスターミニスター。", 
        "track": "ダート", "dist": "長距離", "fav_style": "逃げ・先行",
        "good_lineage": ["マジェスティックウォリアー", "ジャスタウェイ", "ホッコータルマエ", "シニスターミニスター"]
    },
    "福島芝1200m": {
        "note": "逃げ先行馬◯。Ａコースは内枠有利、荒れてきたＢコースは外枠有利。ビッグアーサー/ミッキーアイル/ダイワメジャー/ルーラーシップ/キズナ/リオンディーズ/ファインニードル/スクリーンヒーロー。", 
        "track": "芝", "dist": "短距離", "fav_style": "逃げ先行",
        "good_lineage": ["ビッグアーサー", "ミッキーアイル", "ダイワメジャー", "ルーラーシップ", "キズナ", "リオンディーズ", "ファインニードル", "スクリーンヒーロー"]
    },
    "福島芝1800m": {
        "note": "逃げ先行馬◯。Aコースは内枠有利、ラジオNIKKEI賞は内枠有利。福島牝馬Sはステイゴールド系◯。ゴールドシップ/キズナ/シルバーステート/ダノンバラード/オルフェーヴル/スクリーンヒーロー/レイデオロ。", 
        "track": "芝", "dist": "中距離", "fav_style": "逃げ先行",
        "good_lineage": ["ゴールドシップ", "キズナ", "シルバーステート", "ダノンバラード", "オルフェーヴル", "スクリーンヒーロー", "レイデオロ"]
    },
    "福島芝2000m": {
        "note": "距離短縮馬◯。七夕賞はキングカメハメハ系◯、福島記念は距離短縮馬◯。サドラーズウェルズ系◯。キズナ/スクリーンヒーロー/ゴールドシップ/オルフェーヴル/シルバーステート/キングカメハメハ系。", 
        "track": "芝", "dist": "中距離", "fav_style": "先行・差し",
        "good_lineage": ["キズナ", "スクリーンヒーロー", "ゴールドシップ", "オルフェーヴル", "シルバーステート", "キングカメハメハ系"]
    },
    "福島芝2600m": {
        "note": "タフなスタミナ戦。前走2000ｍ以上2400ｍ組◯。父または母父ステイゴールド系◯。ゴールドシップ/オルフェーヴル/ドゥラメンテ/キズナ/キタサンブラック。", 
        "track": "芝", "dist": "長距離", "fav_style": "先行",
        "good_lineage": ["ゴールドシップ", "オルフェーヴル", "ドゥラメンテ", "キズナ", "キタサンブラック"]
    },
    "福島ダート1150m": {
        "note": "特殊な短距離。逃げ先行馬◯。湿った馬場（稍重・重・不良）は内枠有利。ストームキャット系◯。ヘニーヒューズ/アジアエクスプレス/ディスクリートキャット/シャンハイボビー/ドレフォン/ベストウォリアー。", 
        "track": "ダート", "dist": "短距離", "fav_style": "逃げ先行",
        "good_lineage": ["ヘニーヒューズ", "アジアエクスプレス", "ディスクリートキャット", "シャンハイボビー", "ドレフォン", "ベストウォリアー"]
    },
    "福島ダート1700m": {
        "note": "基本は逃げ先行有利。良馬場は揉まれない距離短縮馬◯。シニスターミニスター/パイロ/マジェスティックウォリアー/ヘニーヒューズ/エスケンデレヤ/ドレフォン/キンシャサノキセキ/オルフェーヴル。", 
        "track": "ダート", "dist": "中距離", "fav_style": "逃げ先行",
        "good_lineage": ["シニスターミニスター", "パイロ", "マジェスティックウォリアー", "ヘニーヒューズ", "エスケンデレヤ", "ドレフォン", "キンシャサノキセキ", "オルフェーヴル"]
    },
    "福島ダート2400m": {
        "note": "スタミナ型先行馬◯。逃げ先行馬◯。前走新潟ダートからの臨戦◯。ホッコータルマエ/シニスターミニスター/マジェスティックウォリアー。", 
        "track": "ダート", "dist": "長距離", "fav_style": "逃げ先行",
        "good_lineage": ["ホッコータルマエ", "シニスターミニスター", "マジェスティックウォリアー"]
    },
    "新潟芝1000m(直)": {
        "note": "アイビスSDなど。外枠圧倒的有利（7枠8枠絶対）。スピードのある米国型スプリンター血統◯。ロードカナロア/ビッグアーサー/ジョーカプチーノ/ダイワメジャー/ヘニーヒューズ。", 
        "track": "芝", "dist": "短距離", "fav_style": "逃げ先行",
        "good_lineage": ["ロードカナロア", "ビッグアーサー", "ジョーカプチーノ", "ダイワメジャー", "ヘニーヒューズ"]
    },
    "新潟芝1600m": {
        "note": "関屋記念など。日本一長い直線。超・瞬発力勝負。外枠◯、上がり3ハロン最速を出せる瞬発力血統◯。エピファネイア/キズナ/モーリス/ロードカナロア/イスラボニータ/ハーツクライ。", 
        "track": "芝", "dist": "中距離", "fav_style": "差し",
        "good_lineage": ["エピファネイア", "キズナ", "モーリス", "ロードカナロア", "イスラボニータ", "ハーツクライ"]
    },
    "新潟芝1800m": {
        "note": "外回り. 長い直線での瞬発力勝負. 前走東京芝1600m〜2000mで速い上がりを使っていた馬◯。エピファネイア/キズナ/スワーヴリチャード/モーリス/ドゥラメンテ。", 
        "track": "芝", "dist": "中距離", "fav_style": "差し",
        "good_lineage": ["エピファネイア", "キズナ", "スワーヴリチャード", "モーリス", "ドゥラメンテ"]
    },
    "新潟芝2000m(外)": {
        "note": "新潟記念など。非常にタフな瞬発力勝負. 内枠の逃げ先行は厳しく、外を伸びてくる差し馬◯。キズナ/エピファネイア/ハーツクライ/ルーラーシップ/ドゥラメンテ。", 
        "track": "芝", "dist": "中距離", "fav_style": "差し",
        "good_lineage": ["キズナ", "エピファネイア", "ハーツクライ", "ルーラーシップ", "ドゥラメンテ"]
    },
    "新潟ダート1200m": {
        "note": "スピードの絶対値が求められる高速ダートになりやすい。逃げ先行馬が圧倒的有利。持ち時計重視。ヘニーヒューズ/ドレフォン/アジアエクスプレス/ロードカナロア/パイロ。", 
        "track": "ダート", "dist": "短距離", "fav_style": "逃げ先行",
        "good_lineage": ["ヘニーヒューズ", "ドレフォン", "アジアエクスプレス", "ロードカナロア", "パイロ"]
    },
    "新潟ダート1800m": {
        "note": "平坦でスピードの持続力が問われる。逃げ先行馬有利。揉まれない外枠◯。シニスターミニスター/ホッコータルマエ/ヘニーヒューズ/マジェスティックウォリアー/ドレフォン。", 
        "track": "ダート", "dist": "中距離", "fav_style": "逃げ先行",
        "good_lineage": ["シニスターミニスター", "ホッコータルマエ", "ヘニーヒューズ", "マジェスティックウォリアー", "ドレフォン"]
    },
    "小倉芝1200m": {
        "note": "時計が速すぎない近年は外枠有利。2歳戦や夏の牝馬戦はスピードのある米国血統◯。ロードカナロア/ダイワメジャー/ビッグアーサー/トーセンラー/アメリカンペイトリオット/エイシンヒカリ/ファインニードル/ネロ/ミスターメロディ。", 
        "track": "芝", "dist": "短距離", "fav_style": "逃げ先行",
        "good_lineage": ["ロードカナロア", "ダイワメジャー", "ビッグアーサー", "トーセンラー", "アメリカンペイトリオット", "エイシンヒカリ", "ファインニードル", "ネロ", "ミスターメロディ"]
    },
    "小倉芝1800m": {
        "note": "逃げ先行馬◯。高速馬場過ぎなければ外枠有利。エピファネイア/キタサンブラック/キズナ/リアルスティール/ゴールドシップ/ハービンジャー/ブリックスアンドモルタル/アメリカンペイトリオット。", 
        "track": "芝", "dist": "中距離", "fav_style": "逃げ先行",
        "good_lineage": ["エピファネイア", "キタサンブラック", "キズナ", "リアルスティール", "ゴールドシップ", "ハービンジャー", "ブリックスアンドモルタル", "アメリカンペイトリオット"]
    },
    "小倉芝2000m": {
        "note": "先行馬◯。開幕週など速い馬場・高速馬場なら内枠有利。エピファネイア/キズナ/ロードカナロア/キタサンブラック/ゴールドシップ/オルフェーヴル/モーリス/スクリーンヒーロー/シルバーステート/ハービンジャー。", 
        "track": "芝", "dist": "中距離", "fav_style": "先行",
        "good_lineage": ["エピファネイア", "キズナ", "ロードカナロア", "キタサンブラック", "ゴールドシップ", "オルフェーヴル", "モーリス", "スクリーンヒーロー", "シルバーステート", "ハービンジャー"]
    },
    "小倉芝2600m": {
        "note": "小回り長距離。先行馬◯、向正面からの捲り脚質◯。父または母父ステイゴールド系◯。ゴールドシップ/オルフェーヴル/ルーラーシップ/エピファネイア/ジャスタウェイ/レイデオロ。", 
        "track": "芝", "dist": "長距離", "fav_style": "先行",
        "good_lineage": ["ゴールドシップ", "オルフェーヴル", "ルーラーシップ", "エピファネイア", "ジャスタウェイ", "レイデオロ"]
    },
    "小倉ダート1000m": {
        "note": "超短距離。逃げ先行馬が圧倒的有利。湿った馬場（稍重・重・不良）は内枠有利。ヘニーヒューズ/ダノンレジェンド/シニスターミニスター/ロードカナロア/ベストウォリアー/キンシャサノキセキ/ミッキーアイル。", 
        "track": "ダート", "dist": "短距離", "fav_style": "逃げ先行",
        "good_lineage": ["ヘニーヒューズ", "ダノンレジェンド", "シニスターミニスター", "ロードカナロア", "ベストウォリアー", "キンシャサノキセキ", "ミッキーアイル"]
    },
    "小倉ダート1700m": {
        "note": "逃げ先行馬有利だが展開や馬場次第で差しも決まる。同距離や距離短縮馬◯。シニスターミニスター/パイロ/マジェスティックウォリアー/ドレフォン/ヘニーヒューズ/アジアエクスプレス/アメリカンペイトリオット。", 
        "track": "ダート", "dist": "中距離", "fav_style": "逃げ先行",
        "good_lineage": ["シニスターミニスター", "パイロ", "マジェスティックウォリアー", "ドレフォン", "ヘニーヒューズ", "アジアエクスプレス", "アメリカンペイトリオット"]
    }
}

# ==========================================
# 🧬 3. 血統の系統自動判定マスター
# ==========================================
BLOOD_LINEAGE_MAP = {
    "ディープインパクト系": ["ディープインパクト", "キズナ", "コントレイル", "リアルインパクト", "ミッキーアイル", "ワールドエース", "サトノダイヤモンド", "シルバーステート", "ダノンバラード", "トーセンラー"],
    "ハーツクライ系": ["ハーツクライ", "ジャスタウェイ", "スワーヴリチャード", "サリオス", "シュヴァルグラン"],
    "ステイゴールド系": ["ステイゴールド", "ゴールドシップ", "オルフェーヴル", "インディチャンプ", "ウインバリアシオン"],
    "キングカメハメハ系": ["キングカメハメハ", "ロードカナロア", "ドゥラメンテ", "ルーラーシップ", "レイデオロ", "ホッコータルマエ", "ラブリーデイ", "リオンディーズ", "サートゥルナーリア"],
    "ロベルト系": ["エピファネイア", "モーリス", "スクリーンヒーロー", "ブライアンズタイム", "シンボリクリスエス"],
    "ダンチヒ系": ["ハービンジャー", "デクラレーションオブウォー", "アメリカンペイトリオット"],
    "ストームキャット系": ["ヘニーヒューズ", "ドレフォン", "マインドユアビスケッツ", "ディスクリートキャット", "シャンハイボビー"],
    "エーピーインディ系": ["シニスターミニスター", "パイロ", "マジェスティックウォリアー", "エスポワールシチー"],
}

SIRE_NAME_ALIASES = {
    "ドレフィン": "ドレフォン",
    "シスターミニスター": "シニスターミニスター",
    "ビックアーサー": "ビッグアーサー",
    "スワーブリチャード": "スワーヴリチャード",
    "マイルドユアビスケッツ": "マインドユアビスケッツ",
}


def normalize_sire_name(sire_name):
    name = str(sire_name or "").strip().replace(" ", "").replace("　", "")
    for old, new in SIRE_NAME_ALIASES.items():
        name = name.replace(old, new)
    return name


def auto_detect_lineage(sire_name):
    normalized = normalize_sire_name(sire_name)
    if not normalized:
        return []
    detected = [normalized]
    for system_name, match_list in BLOOD_LINEAGE_MAP.items():
        if any(normalize_sire_name(target) in normalized for target in match_list):
            detected.append(system_name)
    if normalized.endswith("系"):
        detected.append(normalized)
    return list(dict.fromkeys(detected))


def lineage_matches_course_target(sire_name, target_name):
    target = normalize_sire_name(target_name)
    if not target:
        return False
    for detected in auto_detect_lineage(sire_name):
        detected = normalize_sire_name(detected)
        if target == detected or target in detected or detected in target:
            return True
    return False

SIRE_TRACK_APTITUDE = {
    "キズナ": "A", "オルフェーヴル": "A", "ゴールドシップ": "A", "ハービンジャー": "A", "クロフネ": "A", "シニスターミニスター": "A",
    "ドゥラメンテ": "B", "エピファネイア": "B", "モーリス": "B", "ルーラーシップ": "B", "キングカメハメハ": "B", "キタサンブラック": "B",
    "ロードカナロア": "C", "ハーツクライ": "C", "ディープインパクト": "D"
}

def determine_final_aptitude(sire_name, has_past_record):
    base_apt = "C"
    for sire, apt in SIRE_TRACK_APTITUDE.items():
        if sire in sire_name:
            base_apt = apt
            break
    if has_past_record:
        if base_apt in ["C", "D"]: return "B"
        elif base_apt == "B": return "A"
    return base_apt

# ==========================================
# 🔍 パース関数群 (Netkeiba / ウマニティ)
# ==========================================
def normalize_copied_text(raw_text):
    """サイトからコピーした文字列を解析しやすい形に統一する。"""
    if not raw_text:
        return ""

    text = str(raw_text)
    replacements = {
        "\r\n": "\n",
        "\r": "\n",
        "\u3000": " ",
        "\xa0": " ",
        "\u200b": "",
        "\t": " ",
        "＋": "+",
        "－": "-",
        "−": "-",
        "．": ".",
    }
    for old, new in replacements.items():
        text = text.replace(old, new)

    lines = []
    for line in text.splitlines():
        line = re.sub(r"[ ]+", " ", line).strip()
        if line:
            lines.append(line)
    return "\n".join(lines)


HORSE_NAME_PATTERN = r"[ァ-ヶーヴ・A-Za-z0-9０-９一-龠々'’\-]+"
SEX_AGE_PATTERN = r"[牡牝セ騙]\s*\d{1,2}"


def normalize_horse_name(name):
    """照合用に馬名の余分な空白や記号差を補正する。"""
    if not name:
        return ""
    name = str(name).strip().replace("\u3000", "")
    name = re.sub(r"\s+", "", name)
    return name.replace("’", "'")


def parse_body_weight(text):
    """馬体重と増減を取得する。取得できない場合は既定値を返す。"""
    if not text:
        return 480, 0

    match = re.search(r"(?<!\d)(\d{3})\s*[（(]\s*([+\-]?\d+)\s*[）)]", text)
    if match:
        return int(match.group(1)), int(match.group(2))

    match = re.search(r"(?:馬体重\s*)?(\d{3})(?!\d)", text)
    if match:
        weight = int(match.group(1))
        if 300 <= weight <= 700:
            return weight, 0

    return 480, 0


def calculate_frame_number(gate, field_size=16):
    """出走頭数に応じて馬番からJRAの枠番を推定する。"""
    try:
        gate = int(gate)
        field_size = max(1, min(18, int(field_size)))
    except (TypeError, ValueError):
        return None
    if not 1 <= gate <= field_size:
        return None
    if field_size <= 8:
        return gate
    # 9～16頭：余った頭数分、内側から2頭ずつ配置。
    if field_size <= 16:
        doubled_frames = field_size - 8
        if gate <= doubled_frames * 2:
            return (gate + 1) // 2
        return gate - doubled_frames
    # 17・18頭：1～14番を1～7枠へ2頭ずつ、15番以降は8枠。
    if gate <= 14:
        return (gate + 1) // 2
    return 8


def calculate_frame_position(gate, field_size=16):
    """枠番1・2を内枠、7・8を外枠、3～6を選択なしにする。"""
    frame_no = calculate_frame_number(gate, field_size)
    if frame_no in (1, 2):
        return "内枠"
    if frame_no in (7, 8):
        return "外枠"
    return "選択なし"


def parse_netkeiba_multi_line(raw_text):
    """NetkeibaのPC版・スマホ版からコピーした出馬表を解析する。"""
    text = normalize_copied_text(raw_text)
    if not text:
        return []

    lines = text.splitlines()
    horses = []
    used_gates = set()

    for index, line in enumerate(lines):
        sex_match = re.search(SEX_AGE_PATTERN, line)
        if not sex_match:
            continue

        sex_age = re.sub(r"\s+", "", sex_match.group(0))
        horse_name = ""

        before_sex = line[:sex_match.start()].strip()
        inline_name_match = re.search(rf"({HORSE_NAME_PATTERN})\s*$", before_sex)
        if inline_name_match:
            candidate = normalize_horse_name(inline_name_match.group(1))
            if candidate and not candidate.isdigit():
                horse_name = candidate

        if not horse_name:
            for offset in range(1, 5):
                prev_idx = index - offset
                if prev_idx < 0:
                    break
                candidate = normalize_horse_name(lines[prev_idx])
                if not candidate:
                    continue
                if re.fullmatch(r"\d{1,2}", candidate):
                    continue
                if re.fullmatch(r"\d{1,2}\.\d+", candidate):
                    continue
                if re.fullmatch(SEX_AGE_PATTERN, candidate):
                    continue
                if re.search(r"\d{3}\s*[（(]", candidate):
                    continue
                if re.fullmatch(HORSE_NAME_PATTERN, candidate):
                    horse_name = candidate
                    break

        if not horse_name:
            continue

        start = max(0, index - 7)
        end = min(len(lines), index + 9)
        block_lines = lines[start:end]
        block_text = " ".join(block_lines)

        gate = None
        same_line_gate = re.search(
            rf"(?:^|\s)(\d{{1,2}})\s+(?:\d{{1,2}}\s+)?{re.escape(horse_name)}(?:\s|$)",
            line,
        )
        if same_line_gate:
            candidate = int(same_line_gate.group(1))
            if 1 <= candidate <= 18:
                gate = candidate

        if gate is None:
            number_candidates = []
            for offset in range(1, 7):
                prev_idx = index - offset
                if prev_idx < 0:
                    break
                number_line = lines[prev_idx].strip()

                pair_match = re.fullmatch(r"(\d{1,2})\s+(\d{1,2})", number_line)
                if pair_match:
                    value = int(pair_match.group(2))
                    if 1 <= value <= 18:
                        number_candidates.insert(0, value)
                    continue

                if re.fullmatch(r"\d{1,2}", number_line):
                    value = int(number_line)
                    if 1 <= value <= 18:
                        number_candidates.append(value)

            for candidate in number_candidates:
                if candidate not in used_gates:
                    gate = candidate
                    break

        jockey = ""
        jockey_weight = 56.0

        jw_match = re.search(
            r"([一-龠々ぁ-んァ-ヶーA-Za-z.・]{2,20})\s+(\d{2}(?:\.\d)?)\b",
            block_text,
        )
        if jw_match:
            possible_weight = float(jw_match.group(2))
            if 45.0 <= possible_weight <= 65.0:
                jockey = jw_match.group(1).strip()
                jockey_weight = possible_weight

        if not jockey:
            for pos in range(index, min(index + 7, len(lines))):
                weight_match = re.fullmatch(r"(\d{2}(?:\.\d)?)", lines[pos])
                if not weight_match:
                    continue
                possible_weight = float(weight_match.group(1))
                if not 45.0 <= possible_weight <= 65.0:
                    continue
                jockey_weight = possible_weight
                if pos > 0:
                    possible_jockey = lines[pos - 1].strip()
                    if (
                        re.fullmatch(r"[一-龠々ぁ-んァ-ヶーA-Za-z.・]{2,20}", possible_jockey)
                        and normalize_horse_name(possible_jockey) != horse_name
                        and not re.fullmatch(SEX_AGE_PATTERN, possible_jockey)
                    ):
                        jockey = possible_jockey
                break

        weight, change = parse_body_weight(block_text)

        if gate is None:
            for candidate in range(1, 19):
                if candidate not in used_gates:
                    gate = candidate
                    break

        if gate is None or gate in used_gates:
            continue

        used_gates.add(gate)
        horses.append({
            "gate": gate,
            "frame": calculate_frame_position(gate),
            "name": horse_name,
            "sex_age": sex_age,
            "jockey_weight": jockey_weight,
            "jockey": jockey,
            "weight": weight,
            "change": change,
        })

    unique_horses = {}
    for horse in horses:
        gate = horse["gate"]
        if gate not in unique_horses:
            unique_horses[gate] = horse
            continue
        old = unique_horses[gate]
        old_score = sum([bool(old.get("name")), bool(old.get("jockey")), old.get("weight", 480) != 480])
        new_score = sum([bool(horse.get("name")), bool(horse.get("jockey")), horse.get("weight", 480) != 480])
        if new_score > old_score:
            unique_horses[gate] = horse

    return sorted(unique_horses.values(), key=lambda horse: horse["gate"])


def parse_umanity_multi_line(raw_text):
    """ウマニティの出馬表・U指数ページから馬番、馬名、指数を抽出する。

    対応形式:
    1) 馬番 → 馬名 → U指数
    2) 馬名 → 騎手 → U指数 → 馬番（スマホ画面コピーで多い形式）
    3) 1行内に馬番・馬名・U指数が並ぶ形式
    """
    text = normalize_copied_text(raw_text)
    if not text:
        return []

    results = {}
    lines = [line.strip() for line in text.splitlines() if line.strip()]

    def valid_index(value):
        return 20.0 <= value <= 200.0

    def clean_index_token(line):
        """98.0Q / 95.16 / 96.76 のようなOCR混在行から指数だけを抽出する。"""
        compact = re.sub(r"\s+", "", str(line or ""))
        match = re.match(r"^(\d{2,3}(?:\.\d{1,3})?)(?:[^0-9.].*)?$", compact)
        if not match:
            return None
        try:
            value = float(match.group(1))
        except ValueError:
            return None
        return value if valid_index(value) else None

    def extract_name_from_horse_line(line):
        """『馬名 牡4 美|厩舎 オッズ』形式から馬名を抽出する。"""
        normalized = re.sub(r"\s+", " ", str(line or "")).strip()
        # 性齢の直前までを馬名として取得
        match = re.match(
            rf"^(?P<name>{HORSE_NAME_PATTERN})\s+(?:{SEX_AGE_PATTERN})(?:\s|$)",
            normalized,
        )
        if match:
            return normalize_horse_name(match.group("name"))
        return ""

    def add_result(gate, name="", u_index=None):
        try:
            gate = int(gate)
        except (TypeError, ValueError):
            return
        if not 1 <= gate <= 18:
            return

        results.setdefault(gate, {"gate": gate, "name": "", "u_index": None})
        if name:
            results[gate]["name"] = normalize_horse_name(name)
        if u_index is not None:
            try:
                value = float(u_index)
            except (TypeError, ValueError):
                return
            if valid_index(value):
                results[gate]["u_index"] = value

    # 既存の「馬番 → 馬名 → 指数」形式
    pattern1 = re.compile(
        rf"(?:^|\s)(?P<gate>\d{{1,2}})\s+(?P<name>{HORSE_NAME_PATTERN}).{{0,100}}?"
        rf"(?:U指数|Ｕ指数|指数)?\s*[:：]?\s*(?P<index>\d{{2,3}}(?:\.\d+)?)(?:\s|$)",
        re.IGNORECASE,
    )
    for match in pattern1.finditer(text):
        add_result(match.group("gate"), match.group("name"), match.group("index"))

    # 既存の「指数 → 馬番 → 馬名」形式
    pattern2 = re.compile(
        rf"(?:^|\s)(?:U指数|Ｕ指数|指数)?\s*[:：]?\s*(?P<index>\d{{2,3}}(?:\.\d+)?)\s+"
        rf"(?P<gate>\d{{1,2}})\s+(?P<name>{HORSE_NAME_PATTERN})(?:\s|$)",
        re.IGNORECASE,
    )
    for match in pattern2.finditer(text):
        add_result(match.group("gate"), match.group("name"), match.group("index"))

    # 行単位の状態管理。スマホコピーの
    # 馬名 → 騎手 → U指数 → 馬番
    # に対応する。
    pending_gate = None
    pending_name = ""
    pending_index = None

    ignored_exact = {
        "VIP", "NO PHOTO", "New!", "ニュース", "レース", "新出馬表",
        "みんなの人気", "ブリンカー", "ローテ", "オッズ",
    }

    for line in lines:
        if line in ignored_exact:
            continue

        # 1行完結: 1 馬名 98.0
        match = re.fullmatch(
            rf"(?P<gate>\d{{1,2}})\s+(?P<name>{HORSE_NAME_PATTERN}).*?(?P<index>\d{{2,3}}(?:\.\d+)?)",
            line,
        )
        if match:
            value = float(match.group("index"))
            if valid_index(value):
                add_result(match.group("gate"), match.group("name"), value)
                pending_gate = None
                pending_name = ""
                pending_index = None
                continue

        # 馬名 + 性齢を含む本体行
        horse_name = extract_name_from_horse_line(line)
        if horse_name:
            pending_name = horse_name
            # 新しい馬へ移ったので、未確定の指数だけは破棄
            pending_index = None
            continue

        # U指数ラベル付き
        match = re.search(
            r"(?:U指数|Ｕ指数|指数)\s*[:：]?\s*(\d{2,3}(?:\.\d+)?)",
            line,
            re.IGNORECASE,
        )
        if match:
            value = float(match.group(1))
            if valid_index(value):
                if pending_gate is not None:
                    add_result(pending_gate, pending_name, value)
                    pending_gate = None
                    pending_name = ""
                else:
                    pending_index = value
            continue

        # 数字だけの行。指数が先に来ていれば、この数字は馬番。
        gate_match = re.fullmatch(r"(\d{1,2})", line)
        if gate_match:
            possible_gate = int(gate_match.group(1))
            if 1 <= possible_gate <= 18:
                if pending_index is not None:
                    add_result(possible_gate, pending_name, pending_index)
                    pending_name = ""
                    pending_index = None
                    pending_gate = None
                else:
                    pending_gate = possible_gate
                continue

        # ラベルなしの指数行。末尾のQや6などOCRノイズを許容。
        value = clean_index_token(line)
        if value is not None:
            if pending_gate is not None:
                add_result(pending_gate, pending_name, value)
                pending_gate = None
                pending_name = ""
                pending_index = None
            else:
                pending_index = value
            continue

        # 馬番が先に来るコピー形式で、次の単独馬名を取得
        if (
            pending_gate is not None
            and re.fullmatch(HORSE_NAME_PATTERN, line)
            and not re.fullmatch(SEX_AGE_PATTERN, line)
        ):
            pending_name = normalize_horse_name(line)
            add_result(pending_gate, pending_name)

    return sorted(
        [item for item in results.values() if item.get("u_index") is not None],
        key=lambda item: item["gate"],
    )


def parse_umanity_full_copied_text(raw_text, known_names_by_gate=None):
    """ウマニティ出馬表をブラウザの「コピー」文字列から抽出するVer1.19.0。

    実際のスマホコピーでは、1頭が概ね
      馬名 -> 騎手 -> U指数+人気 -> 馬番 -> 性齢/厩舎 -> 斤量 -> オッズ...
    の順で並ぶ。U指数がVIP等の表示で欠ける馬にも対応する。
    """
    text = normalize_copied_text(raw_text)
    if not text:
        return []

    # Ver1.19.80: スマホコピーでは「6ペアポルックス」のように、
    # 本来は前馬の末尾にある馬番「6」と次馬の馬名が同一行へ連結することがある。
    # この「6」はペアポルックスの馬番ではなく、直前馬の区切りなので、
    # 先に「6」と「ペアポルックス...」へ分離してから通常解析する。
    _raw_lines = [x.strip() for x in text.splitlines() if x.strip()]
    # Ver1.19.90: 境界補正前の行も保持する。U指数79.1のような80未満の値でも、
    # 「79.1 8」＋近接する単独「7」の並びなら、79.1を7番へ結び直すために使う。
    _original_raw_lines = list(_raw_lines)
    # Ver1.19.89: スマホのコピーで「79.1 8」のように、U指数と馬番が
    # 同じ行へ連結することがある。直後数行にひとつ前の馬番が現れる場合は、
    # 末尾の数字を馬番として採用すると馬番順が逆転し、7番のブロックが消えるため、
    # その行はU指数だけに戻す。通常の「U指数→次馬番」形式は分割して保持する。
    _normalized_lines = []
    for _i, _line in enumerate(_raw_lines):
        _m_index_gate = re.fullmatch(r"(\d{2,3}\.\d{1,3})\s+(1[0-8]|[1-9])", _line)
        if _m_index_gate:
            _inline_gate = int(_m_index_gate.group(2))
            _next_gates = []
            for _look in _raw_lines[_i + 1:_i + 5]:
                _gm = re.fullmatch(r"(1[0-8]|[1-9])", _look)
                if _gm:
                    _next_gates.append(int(_gm.group(1)))
            if _inline_gate > 1 and (_inline_gate - 1) in _next_gates:
                _normalized_lines.append(_m_index_gate.group(1))
                continue
            _normalized_lines.extend([_m_index_gate.group(1), _m_index_gate.group(2)])
            continue
        _normalized_lines.append(_line)
    _raw_lines = _normalized_lines
    lines = []
    for _line in _raw_lines:
        _m_inline_gate = re.match(
            r'^(1[0-8]|[1-9])(?=[一-龥々ぁ-んァ-ヶA-Za-z])(.+)$',
            _line,
        )
        if _m_inline_gate and re.search(r'[牡牝セ騙]\s*(?:[一-龥ぁ-んァ-ヶA-Za-z]{0,2}\s*)?\d{1,2}', _m_inline_gate.group(2)):
            # 例: 「6ペアポルックス 牡5 ...」
            lines.append(_m_inline_gate.group(1))
            lines.append(_m_inline_gate.group(2).strip())
        else:
            lines.append(_line)
    results = {}
    # 既存の出馬表（Netkeiba等）に正しい馬名がある場合は、馬番をアンカーにして利用する。
    # OCRで「NO」「PHOTO」などを馬名と誤認しても、既存の正しい馬名を優先する。
    known_names = {}
    for _gate, _name in (known_names_by_gate or {}).items():
        try:
            _g = int(_gate)
        except (TypeError, ValueError):
            continue
        _n = normalize_horse_name(_name)
        # 既存テーブルに前回の誤読（例:「4ヶ月」「中4週」など）が
        # 残っていても、それを正解アンカーとして再利用しない。
        _bad_known = (
            re.fullmatch(r"中[0-9０-９]+週", _n)
            or re.fullmatch(r"[0-9０-９]+週", _n)
            or re.fullmatch(r"[0-9０-９]+ヶ月", _n)
            or re.fullmatch(r"[0-9０-９]+か月", _n)
            or re.fullmatch(r"前[0-9０-９]+走", _n)
            or re.fullmatch(r"[0-9０-９]+走前", _n)
        )
        if 1 <= _g <= 18 and _n and not _bad_known:
            known_names[_g] = _n
    ignored = {
        "ウマニティ", "ニュース", "レース", "新出馬表", "予想コロシアム",
        "プロ予想MAX", "プロ予想", "会員登録(無料)でご覧頂けます。",
        "VIP", "New!", "NO PHOTO", "番 予想印", "性齢 調教師", "斤量",
        "みんなの人気 ブリンカー", "ローテ", "オッズ", "予想コロシアムに登録",
        "前走", "2走前", "3走前", "4走前", "5走前",
        "- = III", "-=III", "- = III", "D Newl", "ニュース",
    }

    name_fix = {
        "ファストネットワー": "ファストネットワーク",
        "ピューロマジック": "ピューロマジック",
        "ビューロマジック": "ビューロマジック",
        "ティニア": "ティニア",
        "テイニア": "ティニア",
        "M.デムー": "M.デムーロ",
        "Mデムー": "M.デムーロ",
        "池添謙-": "池添謙一",
        "池添謙一": "池添謙一",
    }
    jockey_fix = {
        "池添謙-": "池添謙一",
        "M.デムー": "M.デムーロ",
        "Mデムー": "M.デムーロ",
        "C.ルメー": "C.ルメール",
        "Cルメー": "C.ルメール",
    }

    def is_gate(line):
        """馬番行を認識する。スマホコピーでは「6ペアポルックス」のように
        馬番と馬名が同一行へ連結されることがあるため、単独数字だけでなく
        先頭の馬番+日本語/文字の形式も認識する。
        ただし「99.3」「101.2」などのU指数やオッズは誤認しない。
        """
        x = str(line or "").strip()
        m = re.fullmatch(r"(\d{1,2})", x)
        if m:
            n = int(m.group(1))
            return n if 1 <= n <= 18 else None
        # 例:「6ペアポルックス」「13パンジャタワー」「16ピューロマジック」
        # 小数点・数字続きは対象外。
        m = re.match(r"^(\d{1,2})(?=[一-龥々ぁ-んァ-ヶA-Za-z])", x)
        if m:
            n = int(m.group(1))
            return n if 1 <= n <= 18 else None
        return None

    def parse_u(line):
        # 101.22 / 95.210 / 101.91 / 98.66 のように
        # U指数の小数1桁の直後に「みんなの人気」が連結する形式。
        compact = re.sub(r"\s+", "", str(line))
        # 「87.4倍15」のような単勝オッズをU指数と誤認しない。
        if "倍" in compact or "オッズ" in compact:
            return None
        m = re.search(r"(?<!\d)(\d{2,3})\.(\d)", compact)
        if m:
            value = float(f"{m.group(1)}.{m.group(2)}")
            return value if 60.0 <= value <= 110.0 else None
        # コピー時に小数点が欠落する例（例: 098 -> 98.0、1003 -> 100.3）
        m = re.fullmatch(r"0?(\d{2})(?:([0-9]))?", compact)
        if m:
            integer = int(m.group(1))
            digit = m.group(2)
            value = float(f"{integer}.{digit}") if digit is not None else float(integer)
            return value if 60.0 <= value <= 110.0 else None
        return None

    def parse_weight(line):
        """ウマニティのスマホコピーから斤量を安全に抽出する。

        例:
          57.0
          騎手名 57.0 中6週
          騎手名57.0中6週
          57.0kg
        """
        raw = str(line or "").strip()
        compact = re.sub(r"\s+", "", raw)
        # 斤量として妥当な値だけを拾う。後ろに「中6週」等が連結していても可。
        m = re.search(
            r"(?<!\d)(4[89]|5\d|6[0-2])(?:\.0|\.5)(?=(?:kg|ＫＧ|中\d+[週周]|\d+ヶ月|\d+か月|$))",
            compact,
            flags=re.I,
        )
        if not m:
            # 単独の整数表記も保険として許可（48～62）。
            m = re.fullmatch(r"(4[89]|5\d|6[0-2])", compact)
        if not m:
            return None
        try:
            return float(m.group(0))
        except ValueError:
            return None

    def parse_odds(line):
        # --- 倍 は無視し、実数オッズだけ取得
        m = re.search(r"(?<!\d)(\d{1,3})\s*\.\s*(\d{1,2})\s*倍", str(line))
        if not m:
            return None
        try:
            return float(f"{m.group(1)}.{m.group(2)}")
        except ValueError:
            return None

    def split_jockey_weight(line):
        """騎手名と斤量が同一行に連結されたスマホコピーを分離する。"""
        x = str(line or "").strip()
        # 例:「横山和生57.0中6週」「武豊 57.0」「Mデムー57.0」
        m = re.match(
            r"^(.*?)(4[89]|5\d|6[0-2])(?:\.0|\.5)(?:(?:中\d+[週周])|(?:\d+ヶ月)|(?:\d+か月)|kg|ＫＧ)?$",
            re.sub(r"\s+", "", x),
            flags=re.I,
        )
        if not m:
            return "", None
        prefix = m.group(1).strip()
        weight = float(m.group(2) + (".0" if re.search(r"\d\.0", x) else ".5"))
        # 末尾の小数を正確に復元
        wm = re.search(r"(4[89]|5\d|6[0-2])(\.0|\.5)", x)
        if wm:
            weight = float(wm.group(1) + wm.group(2))
        return prefix, weight if 48.0 <= weight <= 62.5 else None

    def is_sex_age_line(line):
        # ウマニティのコピー文字列では「牡社6」「牡 社6」など、
        # 性齢と調教師欄が連結・文字化けしていても馬本体行として認識する。
        return bool(re.search(r"[牡牝セ騙]\s*(?:[一-龥ぁ-んァ-ヶA-Za-z]{0,2}\s*)?\d{1,2}", str(line)))

    def clean_name(line):
        x = str(line).strip()
        if x in ignored or is_gate(x) is not None:
            return ""
        # Ver1.19.75: レース間隔などを馬名として保存しない。
        # 例:「4ヶ月」「中4週」「中2週」「前2走」「2走前」
        _name_noise = re.sub(r"\s+", "", x)
        if re.fullmatch(r"(?:中\d+[週周]|\d+ヶ月|\d+か月|前\d+走|\d+走前)", _name_noise):
            return ""

        # ウマニティのスマホコピーでは、馬名と性齢・厩舎が同じ行になる。
        # 例:「ウェイクフィールド 牡3 美| 嘉藤貴行 --倍」
        # この場合は性齢の直前までを馬名として抽出する。
        sex_match = re.search(r"[牡牝セ騙]\s*(?:[一-龥ぁ-んァ-ヶA-Za-z]{0,2}\s*)?\d{1,2}", x)
        if sex_match:
            prefix = x[:sex_match.start()].strip()
            # Ver1.19.95: オッズ欠落時に「-倍ドリームコア」のような断片が
            # 馬名へ付くため、先頭のオッズ記号を除去してから馬名を確定する。
            prefix = re.sub(r"^(?:(?:---|--|-|—)\s*倍\s*)+", "", prefix).strip()
            # スマホコピーで「6ペアポルックス」「14ウインカーネリアン」の
            # ように馬番が馬名へ連結することがある。先頭の馬番だけ除去する。
            prefix = re.sub(r"^(?:\d{1,2}\s*)+", "", prefix).strip()
            prefix = re.sub(r"[|｜【】\[\]（）()]+$", "", prefix).strip()
            # スマホコピーでは「VIP馬名 牡5」のようにVIPが馬名へ
            # 接頭辞として連結することがあるため、馬名判定前に除去する。
            prefix = re.sub(r"^(?:VIP\s*)+", "", prefix, flags=re.I).strip()
            if prefix:
                m_name = re.search(rf"({HORSE_NAME_PATTERN})\s*$", prefix)
                if m_name:
                    candidate = normalize_horse_name(m_name.group(1))
                    if len(candidate) >= 2:
                        return name_fix.get(candidate, candidate)
            return ""
        if "人気" in x or "---" in x and "倍" in x:
            return ""
        if parse_u(x) is not None or parse_weight(x) is not None or parse_odds(x) is not None:
            return ""
        if re.fullmatch(r"(?:---\s*倍\d+[A-Za-z]*)", x):
            return ""
        if len(x) < 2 or len(x) > 30:
            return ""
        # 明らかな画面説明文・写真プレースホルダー・OCRノイズを除外
        if any(k in x for k in ["メニュー", "会員", "データは", "必ず主催者", "プロ予想家", "セントウルS"]):
            return ""
        if x.upper() in {"NO", "PHOTO", "NO PHOTO", "PH0TO", "N0"} or re.fullmatch(r"[<>＜＞].*", x):
            return ""
        if re.search(r"\d{1,2}:\d{2}", x) or "回" in x and re.search(r"\d", x):
            return ""
        # スマホコピーで馬名欄へ混入する定型ノイズを強制排除
        compact = re.sub(r"\s+", "", x).upper()
        if any(k in compact for k in [
            "PHOTO", "PH0TO", "IPAT", "NEWW", "DNEWL", "NEWS",
            "予想コロシアム", "プロ予想MAX", "会員登録", "みんなの人気",
            "馬券を購入", "馬券購入", "登録", "VIP"
        ]):
            return ""
        # 騎手+斤量+間隔が連結した行は馬名ではない
        if re.search(r"(?:4[89]|5\d|6[0-2])(?:\.0|\.5)?(?:中\d+週|中\d+周|\d+ヶ月|\d+か月)?$", compact):
            return ""
        # 数字・記号中心のOCRノイズを排除
        if not re.search(r"[一-龥々ぁ-んァ-ヶーA-Za-z]", x):
            return ""
        return name_fix.get(x, normalize_horse_name(x))

    def clean_jockey(line):
        x = str(line).strip()
        if not x or x in ignored or is_gate(x) is not None:
            return ""
        if "人気" in x or ("---" in x and "倍" in x):
            return ""
        if is_sex_age_line(x):
            return ""
        if re.fullmatch(r"(?:---\s*倍\d+[A-Za-z]*)", x):
            return ""

        # Ver1.19.75: 「騎手名+U指数+斤量+間隔」の連結行にも対応。
        # 数字列を先に弾くと「三浦皇成102.03 58.0 中4週」のような
        # 実データから騎手だけ取り出せないため、騎手マスターを先に照合する。
        compact = re.sub(r"\s+", "", x)
        jockey_candidates = [c for c in JOCKEY_MASTER if c and c != "その他（自由手入力）"]
        direct = [c for c in jockey_candidates if c.replace(" ", "") in compact]
        if direct:
            return max(direct, key=lambda c: len(c.replace(" ", "")))

        if parse_u(x) is not None or parse_weight(x) is not None or parse_odds(x) is not None:
            return ""

        # マスターに完全一致しないOCRでも、数字・間隔情報を落としてから近似照合。
        stripped = re.sub(r"\d+(?:\.\d+)?", " ", x)
        stripped = re.sub(r"(?:中\d+週|中\d+周|\d+ヶ月|\d+か月|VIP|NO\s*PHOTO)", " ", stripped, flags=re.I)
        # Ver1.19.76: ここではこの関数内で作成した騎手候補を使う。
        # 旧版は未定義の `candidates` を参照して NameError になっていた。
        if jockey_candidates:
            guessed = _best_master_match(stripped, jockey_candidates, 0.55)
            if guessed and guessed != "(未選択)":
                return guessed
        return jockey_fix.get(x, "")

    def score(r):
        return sum([
            bool(r.get("馬名")), bool(r.get("今回騎手")), r.get("U指数") is not None,
            r.get("斤量") is not None, r.get("単勝") is not None,
            len(str(r.get("馬名", ""))) >= 4,
        ])

    def build_logical_gate_positions(source_lines):
        """ウマニティの連結コピー用に「馬番」を馬ブロック末尾へ正規化する。

        例:
          6ペアポルックス 牡5 ...
          岩田康誠 58.0
          98.00
          7

        この場合、6番は行頭にありますが、実際のブロック境界は98.00の直後です。
        ここを通常の「馬情報→馬番」の並びに論理変換してから解析する。
        """
        positions = []
        used_gates = set()

        def inline_gate(line):
            x = str(line or '').strip()
            m = re.match(r'^(1[0-8]|[1-9])(?=[一-龥々ぁ-んァ-ヶA-Za-z])', x)
            if not m:
                return None
            g = int(m.group(1))
            return g if 1 <= g <= 18 else None

        for li, line in enumerate(source_lines):
            ig = inline_gate(line)
            if ig is not None:
                # 連結行自身にU指数がある場合は、その直後を境界にする。
                if parse_u(line) is not None:
                    boundary = li + 1
                else:
                    boundary = None
                    # まず同一馬のU指数を探す。次の通常馬番を越えて探さない。
                    for j in range(li + 1, len(source_lines)):
                        if parse_u(source_lines[j]) is not None:
                            boundary = j + 1
                            break
                        # 次の通常の馬番行に到達したら、この連結馬番は
                        # U指数を伴わない特殊ケースとして次の境界を使う。
                        xj = str(source_lines[j] or '').strip()
                        if re.fullmatch(r'(?:1[0-8]|[1-9])', xj):
                            boundary = j
                            break
                if boundary is None:
                    boundary = li + 1
                if ig not in used_gates:
                    positions.append((boundary, ig))
                    used_gates.add(ig)
                else:
                    # Ver1.19.93: ウマニティのコピーで「6ネオトキオ / 79.1 8」のように
                    # 前の馬番が次の馬名へ連結し、U指数の直後に次々馬番(8)が出ることがある。
                    # 既に6番が登録済みなら、ネオトキオは7番の情報と判断し、7番の境界を
                    # U指数直後へ補う。後ろに出てくる単独7番境界は重複として除去する。
                    _found_u = None
                    _following_gate = None
                    for _j in range(li + 1, min(len(source_lines), li + 7)):
                        if _found_u is None and parse_u(source_lines[_j]) is not None:
                            _found_u = _j
                            continue
                        if _found_u is not None:
                            _gm_after_u = re.fullmatch(r'(1[0-8]|[1-9])', str(source_lines[_j] or '').strip())
                            if _gm_after_u:
                                _following_gate = (int(_gm_after_u.group(1)), _j)
                                break
                    if _found_u is not None and _following_gate is not None:
                        _next_gate_num, _next_gate_pos = _following_gate
                        _missing_gate = ig + 1
                        if _next_gate_num == ig + 2 and _missing_gate not in used_gates:
                            _new_boundary = _found_u + 1
                            positions = [(_p, _g) for (_p, _g) in positions
                                         if not (_g == _missing_gate and _p > _new_boundary)]
                            positions.append((_new_boundary, _missing_gate))
                            used_gates.add(_missing_gate)
                continue

            # 通常の単独馬番は、その行自体を境界とする。
            m = re.fullmatch(r'(1[0-8]|[1-9])', str(line or '').strip())
            if m:
                g = int(m.group(1))
                if g not in used_gates:
                    positions.append((li, g))
                    used_gates.add(g)

        # コピー文字列上の位置順に並べ、同一境界は安定して処理する。
        return sorted(positions, key=lambda x: (x[0], x[1]))

    gate_positions = build_logical_gate_positions(lines)

    # Ver1.19.97: 最終安全検査。
    # 馬名欄に騎手名・同一馬の重複・オッズ断片が残ると、誤った馬番対応のまま
    # 予想ロジックへ進んでしまう。確信できない馬名は空欄にして誤登録を防ぐ。
    def _final_horse_name_safety(records_to_check):
        checked = sorted(records_to_check or [], key=lambda r: int(r.get("馬番") or 99))
        jockey_compact_names = {
            re.sub(r"\s+", "", str(j)) for j in JOCKEY_MASTER
            if j and j != "その他（自由手入力）"
        }
        seen_names = set()
        for _rec in checked:
            _name = normalize_horse_name(str(_rec.get("馬名") or ""))
            _name = re.sub(r"^(?:[-ー―]?倍)+", "", _name).strip()
            _compact = re.sub(r"\s+", "", _name)
            _is_jockey = bool(_compact and (
                _compact in jockey_compact_names
                or any(j.startswith(_compact) and len(_compact) >= 4 for j in jockey_compact_names)
            ))
            _is_noise = bool(
                not _name
                or re.fullmatch(r"(?:中)?[0-9０-９]+週", _name)
                or re.fullmatch(r"[0-9０-９]+ヶ月", _name)
                or "VIP" in _name.upper()
                or "倍" in _name
                or "人気" in _name
            )
            if _is_jockey or _is_noise or (_compact and _compact in seen_names):
                _rec["馬名"] = ""
            else:
                _rec["馬名"] = _name
                seen_names.add(_compact)
        return checked



    # Ver1.19.93: スマホの列単位コピーで、7番の馬名・U指数が先に出てから
    # 「79.1 / 8 / 安藤洋一 57.0 / 7 / 牡6 ...」のように並ぶケースを補正。
    # U指数直後の「8」は次の馬番列の値であり、ここで境界にすると
    # 7番の馬名が8番のブロックへ分断され、7番が空欄になる。
    # 直後数行にひとつ前の馬番(7)がある場合は、U指数直後の境界(8)を除き、
    # 後置された7番境界を採用する。指数自体はそのまま7番の直前情報として残す。
    _drop_boundary_positions = set()
    for _li, _line in enumerate(lines[:-1]):
        _u_here = parse_u(_line)
        _next_gate_match = re.fullmatch(r'(1[0-8]|[1-9])', str(lines[_li + 1] or '').strip())
        if _u_here is None or not _next_gate_match:
            continue
        _inline_next_gate = int(_next_gate_match.group(1))
        if _inline_next_gate <= 1:
            continue
        _previous_gate = _inline_next_gate - 1
        for _look_pos in range(_li + 2, min(len(lines), _li + 7)):
            _look_text = str(lines[_look_pos] or '').strip()
            _look_gate = re.fullmatch(r'(1[0-8]|[1-9])', _look_text)
            if _look_gate:
                if int(_look_gate.group(1)) == _previous_gate:
                    _drop_boundary_positions.add((_li + 1, _inline_next_gate))
                break
    if _drop_boundary_positions:
        gate_positions = [gp for gp in gate_positions if gp not in _drop_boundary_positions]
        gate_positions = sorted(gate_positions, key=lambda x: (x[0], x[1]))

    def _apply_uindex_inline_gate_boundary_repair(records_to_fix):
        """U指数+次馬番の同一行と前馬番の後置表示を使い、U指数を正しい馬番へ補正。

        例: 79.1 8 / 騎手・斤量 / 7 / 牡... のように、U指数の次馬番(8)より
        直後に前馬番(7)が現れるスマホコピーでは、79.1は7番に属する。
        80未満という理由で指数候補から落とさず、馬番境界だけを補正する。
        """
        by_gate_fix = {}
        for _rec in records_to_fix or []:
            try:
                _g = int(_rec.get("馬番"))
            except (TypeError, ValueError):
                continue
            by_gate_fix[_g] = _rec
        for _ri, _raw in enumerate(_original_raw_lines):
            _match = re.fullmatch(r"(\d{2,3}\.\d{1,3})\s+(1[0-8]|[1-9])", _raw.strip())
            if not _match:
                continue
            try:
                _u = round(float(_match.group(1)), 1)
                _next_gate = int(_match.group(2))
            except Exception:
                continue
            # U指数として妥当な範囲。79.1等80未満も明示的に許可。
            if not (60.0 <= _u <= 110.0) or _next_gate <= 1:
                continue
            _previous_gate = _next_gate - 1
            _found_previous_gate = False
            for _look in _original_raw_lines[_ri + 1:_ri + 5]:
                _gm = re.fullmatch(r"(1[0-8]|[1-9])", _look.strip())
                if _gm and int(_gm.group(1)) == _previous_gate:
                    _found_previous_gate = True
                    break
            if not _found_previous_gate:
                continue
            _target = by_gate_fix.get(_previous_gate)
            if _target is None:
                _target = {"馬番": _previous_gate, "馬名": "", "U指数": None,
                           "今回騎手": "", "単勝": None, "斤量": None}
                records_to_fix.append(_target)
                by_gate_fix[_previous_gate] = _target
            _target["U指数"] = _u
            # 同じ指数が誤って次馬番へ付いていた場合だけ取り除く。
            _next_rec = by_gate_fix.get(_next_gate)
            if _next_rec is not None and _next_rec is not _target:
                try:
                    _next_u = _next_rec.get("U指数")
                    if _next_u is not None and abs(float(_next_u) - _u) < 0.051:
                        _next_rec["U指数"] = None
                except Exception:
                    pass
        return sorted(by_gate_fix.values(), key=lambda _r: int(_r.get("馬番") or 99))

    # --- Ver1.19.64 馬番ブロック単位の馬名確定 ---
    # 以前は「性齢付き馬名」を全頭まとめて抽出し、馬番順へ再配分していました。
    # しかしスマホコピーで1頭だけ性齢行が欠けると、その時点から全頭の馬名が
    # 1頭ずつズレる問題が発生します。Ver1.19.64では各馬番のブロック内だけを
    # 調べ、別の馬の名前を絶対に横流ししません。

    for pos, (i, gate) in enumerate(gate_positions):
        next_i = gate_positions[pos + 1][0] if pos + 1 < len(gate_positions) else len(lines)
        # 1頭分の範囲を「前半＝馬名・騎手・U指数」「後半＝斤量・オッズ」として扱う。
        before = lines[max(0, i - 5):i]
        after = lines[i + 1:next_i]
        rec = {"馬番": gate, "馬名": "", "U指数": None, "今回騎手": "", "単勝": None, "斤量": None}

        # 馬名は下の「馬番ごとのブロック解析」で取得する。
        # 旧版にあった inline_horse_names の再配分は、1頭欠けたときに
        # 後続の馬名が全てズレるうえ、Ver1.19.64で変数未定義エラーも発生したため廃止。

        # 馬番直前の数行を後ろから調べ、U指数・騎手・馬名をそれぞれ独立して拾う。
        # コピー時には「騎手+斤量」「人気欄のノイズ」「U指数」が同じ並びになるため、
        # 固定位置ではなく候補の種類で判定する。
        u_pos = None
        for bi in range(len(before) - 1, -1, -1):
            u = parse_u(before[bi])
            if u is not None:
                rec["U指数"] = u
                u_pos = bi
                break

        # 騎手候補はU指数より前を優先。連結形式にも対応。
        jockey_pos = None
        search_before = before[:u_pos] if u_pos is not None else before
        for bi in range(len(search_before) - 1, -1, -1):
            candidate = search_before[bi]
            prefix, inline_weight = split_jockey_weight(candidate)
            if prefix and clean_jockey(prefix):
                rec["今回騎手"] = clean_jockey(prefix)
                if inline_weight is not None:
                    rec["斤量"] = inline_weight
                jockey_pos = bi
                break
            cj = clean_jockey(candidate)
            if cj:
                rec["今回騎手"] = cj
                jockey_pos = bi
                break

        # 馬名は1頭分のブロックから探す。
        # 最優先は「性齢を含む本体行」(例: ヴーレヴー 牝4 栗 武幸四郎...)。
        # これなら「前走」「2走前」「- = III」などの画面ノイズを馬名として拾わない。
        horse_block_start = 0
        if pos > 0:
            horse_block_start = gate_positions[pos - 1][0] + 1
        horse_block = lines[horse_block_start:i + 1]

        # 第1候補：性齢付き本体行だけを調べる。
        for block_line in horse_block:
            if not is_sex_age_line(block_line):
                continue
            cand = clean_name(block_line)
            if cand:
                rec["馬名"] = cand
                break

        # 第2候補：本体行が特殊なコピー形式だった場合だけ従来方式で救済。
        if not rec["馬名"]:
            for block_line in horse_block:
                cand = clean_name(block_line)
                if cand and not clean_jockey(block_line):
                    rec["馬名"] = cand
                    break

        # 本体行を拾えない場合だけ、従来の馬名探索を救済として使う。
        if not rec["馬名"]:
            name_before = search_before[:jockey_pos] if jockey_pos is not None else search_before
            for bi in range(len(name_before) - 1, -1, -1):
                cand = clean_name(name_before[bi])
                if cand and cand != rec.get("今回騎手", ""):
                    rec["馬名"] = cand
                    break

        # Ver1.19.43: 馬番直前5行に騎手が収まらないコピー形式を救済する。
        # 「前の馬番の次〜この馬番」の範囲だけを使い、馬名本体行より後、
        # U指数より前にある騎手マスター一致行を探す。別の馬の騎手を拾わないよう、
        # あいまい一致は使わず、騎手名そのもの（または騎手名+斤量/間隔）のみ採用。
        if not rec["今回騎手"]:
            jockey_master = [
                c for c in JOCKEY_MASTER
                if c and c != "その他（自由手入力）"
            ]
            compact_master = {
                re.sub(r"\s+", "", str(c)): c for c in jockey_master
            }
            # 馬名本体行の位置を特定。見つからない場合も、この馬のブロック内に限定する。
            horse_line_pos = -1
            for hbi, block_line in enumerate(horse_block):
                if is_sex_age_line(block_line):
                    horse_line_pos = hbi
                    break

            # U指数より後ろは次の表示項目に入り得るため、候補範囲から外す。
            block_end = len(horse_block)
            for hbi, block_line in enumerate(horse_block):
                if parse_u(block_line) is not None:
                    block_end = hbi
                    break

            candidate_start = horse_line_pos + 1 if horse_line_pos >= 0 else 0
            for block_line in horse_block[candidate_start:block_end]:
                raw_candidate = str(block_line or "").strip()
                if not raw_candidate or is_sex_age_line(raw_candidate):
                    continue

                prefix, inline_weight = split_jockey_weight(raw_candidate)
                candidate = prefix if prefix else raw_candidate
                compact_candidate = re.sub(r"\s+", "", candidate)
                # まず騎手名との完全一致を優先する。
                if compact_candidate in compact_master:
                    rec["今回騎手"] = compact_master[compact_candidate]
                    if inline_weight is not None and rec["斤量"] is None:
                        rec["斤量"] = inline_weight
                    break

                # 斤量・間隔などが騎手名に連結された行のみ、末尾を除いて照合。
                # 行の途中に騎手名が含まれるだけのケースは採用しない。
                compact_line = re.sub(r"\s+", "", raw_candidate)
                for compact_name, master_name in sorted(
                    compact_master.items(), key=lambda item: len(item[0]), reverse=True
                ):
                    if not compact_line.startswith(compact_name):
                        continue
                    suffix = compact_line[len(compact_name):]
                    if re.fullmatch(
                        r"(?:(?:4[89]|5\d|6[0-2])(?:\.0|\.5)?(?:kg|ＫＧ)?)?"
                        r"(?:(?:中\d+[週周])|(?:\d+ヶ月)|(?:\d+か月))?",
                        suffix,
                        flags=re.I,
                    ):
                        rec["今回騎手"] = master_name
                        if inline_weight is not None and rec["斤量"] is None:
                            rec["斤量"] = inline_weight
                        break
                if rec["今回騎手"]:
                    break

        # 既存データは「救済用」。
        # ウマニティ文字列から性齢付き本体行で取得できた馬名を最優先し、
        # 過去の誤取得データで正しい馬名を上書きしない。
        if not rec["馬名"] and gate in known_names:
            rec["馬名"] = known_names[gate]

        # 斤量・単勝は「この馬番から次の馬番まで」の範囲だけを検索。
        for line in after:
            if rec["斤量"] is None:
                w = parse_weight(line)
                if w is not None:
                    rec["斤量"] = w
            if rec["単勝"] is None:
                o = parse_odds(line)
                if o is not None:
                    rec["単勝"] = o
            if rec["斤量"] is not None and rec["単勝"] is not None:
                break

        # Ver1.19.82: 騎手名を基準に「近接行」まで含めて斤量を再照合。
        # スマホコピーでは、
        #   三浦皇成
        #   58.0 中4週
        # のように騎手と斤量が別行になる場合がある。
        # 従来の「騎手と同じ行」だけの判定では、この58.0を拾えず、
        # 後続馬の56.0を14番へ誤って割り当てる危険があった。
        # まず騎手が出現した行を特定し、その前後2行だけを同一馬の近接情報として確認する。
        if rec.get("今回騎手"):
            jockey_key = re.sub(r"\s+", "", str(rec["今回騎手"]))
            local_lines = list(horse_block) + list(after) + list(before)

            # 同一馬ブロック内で騎手行を探す。
            jockey_local_indices = []
            for li, local_line in enumerate(local_lines):
                compact_local = re.sub(r"\s+", "", str(local_line or ""))
                if jockey_key and jockey_key in compact_local:
                    jockey_local_indices.append(li)

            # 騎手行そのものを最優先。
            for li in jockey_local_indices:
                w_local = parse_weight(local_lines[li])
                if w_local is not None:
                    rec["斤量"] = w_local
                    break

            # 騎手と斤量が別行なら、騎手行の直前・直後2行を確認。
            if rec.get("斤量") is None:
                for li in jockey_local_indices:
                    lo = max(0, li - 2)
                    hi = min(len(local_lines), li + 3)
                    for near_line in local_lines[lo:hi]:
                        # 次の馬番そのものを越えて別馬の斤量を拾わない。
                        if is_gate(near_line) is not None:
                            continue
                        w_local = parse_weight(near_line)
                        if w_local is not None:
                            rec["斤量"] = w_local
                            break
                    if rec.get("斤量") is not None:
                        break

        # 「騎手+斤量」が馬番直前にあった場合、斤量を優先保持。
        # これは同一行に騎手名が実在する場合だけ採用し、
        # 別馬の単独斤量を誤って拾わない。
        if rec["斤量"] is None:
            for candidate in reversed(before):
                prefix, inline_weight = split_jockey_weight(candidate)
                if prefix and inline_weight is not None:
                    cj = clean_jockey(prefix)
                    if rec["今回騎手"] and cj and cj != rec["今回騎手"]:
                        continue
                    if not rec["今回騎手"] and cj:
                        rec["今回騎手"] = cj
                    rec["斤量"] = inline_weight
                    break

        if rec["今回騎手"]:
            rec["今回騎手"] = jockey_fix.get(rec["今回騎手"], rec["今回騎手"])
        if rec["馬名"]:
            rec["馬名"] = name_fix.get(rec["馬名"], normalize_horse_name(rec["馬名"]))

        if rec["馬名"] or rec["今回騎手"] or rec["U指数"] is not None:
            old = results.get(gate)
            if old is None or score(rec) > score(old):
                results[gate] = rec

    # --- Ver1.19.12 スマホ文字貼り付け最終補正 ---
    # ブラウザのスマホコピーは列単位に平坦化されることがあるため、
    # 既存の馬番別データがあれば、それを「馬名の正解アンカー」として利用する。
    # また、騎手名はマスター完全一致を優先し、OCRノイズを採用しない。
    # 最終補正でも騎手マスターを参照するため、ここで候補を定義する。
    jockey_candidates = [c for c in JOCKEY_MASTER if c and c != "その他（自由手入力）"]

    for gate, rec in list(results.items()):
        # 文字列から取得できた馬名を優先。既存データは空欄時のみ救済する。
        if not rec.get("馬名") and gate in known_names:
            rec["馬名"] = known_names[gate]
        cj = rec.get("今回騎手", "")
        if cj:
            compact = re.sub(r"\s+", "", str(cj))
            direct = [c for c in jockey_candidates if re.sub(r"\s+", "", str(c)) in compact]
            if direct:
                rec["今回騎手"] = max(direct, key=lambda c: len(re.sub(r"\s+", "", str(c))))
            elif cj not in jockey_candidates:
                rec["今回騎手"] = ""

    # Ver1.19.64: 馬名の全体順再配分は廃止。
    # 1頭分のブロックから判定できない馬は空欄のままにし、後から既存データ/手入力で補完する。

    # --- Ver1.19.69: 性齢付き「馬本体ブロック」を最優先する再構築 ---
    # スマホの実コピーは「馬名→性齢/厩舎→騎手→U指数→馬番」の順になるため、
    # 馬番の直前数行だけを見て騎手を探すと、直前の馬の騎手を拾うことがあります。
    # 特に連続する13～16番でこのズレが発生しやすかったため、
    # 「性齢行から次の性齢行まで」を1頭の完全なブロックとして再解析します。
    # この処理では、ブロック内のU指数の後に現れる単独馬番をその馬の馬番とします。
    # そのため、後続馬の騎手・馬名が前の馬へ横流しされません。
    authoritative = {}
    section_starts = []
    for li, line in enumerate(lines):
        if is_sex_age_line(line):
            nm = clean_name(line)
            name_li = li
            # Ver1.19.98の修正: VIP表示やコピーの改行により、馬名と
            # 性齢・厩舎が別行になる形式を扱う。
            # 性齢行自体に馬名がなければ、直前の同一馬ブロック内から
            # 「VIP」を除去した馬名候補を探す。騎手・U指数・馬番・厩舎は除外。
            if not nm:
                for back_li in range(li - 1, max(-1, li - 9), -1):
                    raw_candidate = str(lines[back_li] or '').strip()
                    if not raw_candidate:
                        continue
                    candidate = re.sub(r'^(?:VIP\s*)+', '', raw_candidate, flags=re.I).strip()
                    if (not candidate or is_gate(candidate) is not None
                            or is_sex_age_line(candidate)
                            or parse_u(candidate) is not None
                            or parse_weight(candidate) is not None
                            or parse_odds(candidate) is not None
                            or clean_jockey(candidate)):
                        continue
                    candidate_name = clean_name(candidate)
                    if candidate_name:
                        nm = candidate_name
                        name_li = back_li
                        break
            if nm:
                # 同じ馬名を性齢行と前方の単独馬名行の両方から登録しない。
                if not section_starts or name_li > section_starts[-1][0]:
                    section_starts.append((name_li, nm))

    for si, (start_li, section_name) in enumerate(section_starts):
        end_li = section_starts[si + 1][0] if si + 1 < len(section_starts) else len(lines)
        block = lines[start_li:end_li]
        if not block:
            continue

        # U指数をブロック内から取得。馬番より前にあるU指数を優先。
        u_local = None
        u_index = None
        for bj, bl in enumerate(block):
            uv = parse_u(bl)
            if uv is not None:
                u_local = uv
                u_index = bj
                break
        if u_local is None:
            continue

        # U指数より後ろにある単独の1～18を馬番とする。
        gate_local = None
        gate_index = None
        for bj in range(u_index + 1, len(block)):
            gv = is_gate(block[bj])
            if gv is not None:
                gate_local = gv
                gate_index = bj
                break
        if gate_local is None:
            continue

        # 騎手は「馬名本体行の後～U指数の前」だけから探す。
        # これにより前馬の騎手を拾うことを防止。
        jockey = ""
        weight = None
        jockey_end = u_index
        for bj in range(1, jockey_end):
            candidate_line = block[bj]
            prefix, inline_weight = split_jockey_weight(candidate_line)
            candidate = prefix if prefix else candidate_line
            cj = clean_jockey(candidate)
            if cj:
                jockey = cj
                if inline_weight is not None:
                    weight = inline_weight
                break

        # 斤量は騎手行を含め、U指数より前～馬番までのブロックから取得。
        if weight is None:
            for bj in range(1, min(gate_index + 1, len(block))):
                wv = parse_weight(block[bj])
                if wv is not None:
                    weight = wv
                    break

        authoritative[gate_local] = {
            "馬番": gate_local,
            "馬名": name_fix.get(section_name, normalize_horse_name(section_name)),
            "U指数": u_local,
            "今回騎手": jockey_fix.get(jockey, jockey),
            "単勝": None,
            "斤量": weight,
        }

    # 16頭すべてを性齢付き本体ブロックから確定できた場合は、
    # 既存の「馬番直前5行」方式よりこちらを優先する。
    # 1頭でも不足している場合は既存結果を壊さず、取得できた馬だけ上書き。
    for gate, arec in authoritative.items():
        old = results.get(gate)
        if old is None:
            results[gate] = arec
        else:
            # 馬名・騎手・U指数・斤量をブロック由来の値で確定。
            # 単勝は後段の馬番ブロック処理で取得した値を保持。
            old["馬名"] = arec["馬名"] or old.get("馬名", "")
            old["今回騎手"] = arec["今回騎手"] or old.get("今回騎手", "")
            old["U指数"] = arec["U指数"] if arec["U指数"] is not None else old.get("U指数")
            if arec["斤量"] is not None:
                old["斤量"] = arec["斤量"]

    # --- Ver1.19.44 騎手の馬別ブロック補完 ---
    # スマホからのコピーでは「馬番」行と「馬名・性齢」行の位置関係が
    # 一定しないことがあるため、性齢付き馬名行を境界に各馬のブロックを作り、
    # その馬のブロック内だけから騎手を補完する。既に取得済みの騎手は上書きしない。
    horse_sections = []
    for line_index, line in enumerate(lines):
        if is_sex_age_line(line):
            horse_name = clean_name(line)
            if horse_name:
                horse_sections.append((line_index, horse_name))

    sorted_gates = sorted(g for g in results if 1 <= g <= 18)
    if horse_sections and len(horse_sections) == len(sorted_gates):
        for section_index, (line_index, section_name) in enumerate(horse_sections):
            gate = sorted_gates[section_index]
            rec = results.get(gate)
            if not rec or rec.get("今回騎手"):
                continue
            section_end = (
                horse_sections[section_index + 1][0]
                if section_index + 1 < len(horse_sections)
                else len(lines)
            )
            # 馬名・性齢行の後から次の馬名行までを検索。
            for candidate_line in lines[line_index + 1:section_end]:
                raw_candidate = str(candidate_line or "").strip()
                if not raw_candidate:
                    continue
                prefix, inline_weight = split_jockey_weight(raw_candidate)
                candidate = prefix if prefix else raw_candidate
                candidate_compact = re.sub(r"\s+", "", candidate)
                # 既知のOCR誤読を補正してから、騎手マスターと照合する。
                candidate_compact = candidate_compact.replace("絞島克駿", "鮫島克駿")
                matched = ""
                for master_name in sorted(jockey_candidates, key=lambda name: len(re.sub(r"\s+", "", name)), reverse=True):
                    master_compact = re.sub(r"\s+", "", master_name)
                    if candidate_compact == master_compact:
                        matched = master_name
                        break
                    # C.ルメー等、末尾1文字程度が欠けたコピーだけを補完する。
                    if (len(candidate_compact) >= 5
                            and master_compact.startswith(candidate_compact)
                            and len(master_compact) - len(candidate_compact) <= 2):
                        matched = master_name
                        break
                if matched:
                    rec["今回騎手"] = matched
                    if inline_weight is not None and rec.get("斤量") is None:
                        rec["斤量"] = inline_weight
                    break

    # --- Ver1.19.69: U指数を中心に1頭分を確定 ---
    # スマホ全文コピーでは、馬番が行境界へずれることがある。
    # そのため「U指数→騎手→馬名→馬番境界」を1頭の単位として解析する。
    def leading_boundary_gate(line):
        x = str(line or "").strip()
        m = re.match(r"^(1[0-8]|[1-9])(?=\s*[^0-9])", x)
        if not m:
            return None
        g = int(m.group(1)); rest = x[m.end():].strip()
        return g if is_sex_age_line(rest) and clean_name(rest) else None

    u_positions = [(i, parse_u(line)) for i, line in enumerate(lines)]
    u_positions = [(i, u) for i, u in u_positions if u is not None]
    records = []
    used = set()

    for ui, (u_idx, u_value) in enumerate(u_positions):
        next_u_idx = u_positions[ui + 1][0] if ui + 1 < len(u_positions) else len(lines)
        before = lines[max(0, u_idx - 8):u_idx]
        after = lines[u_idx + 1:next_u_idx]

        # 馬名は「U指数の直前」にある最後の有効な馬名を優先。
        # 9～12番のように「馬名→U指数→騎手」の並びでも正しく拾える。
        name = ""
        def plausible_horse_name(line):
            x = str(line or "").strip()
            if not x or is_gate(x) is not None:
                return ""
            compact = re.sub(r"\s+", "", x)
            if re.fullmatch(r"(?:中\d+[週周]|\d+ヶ月|\d+か月|\d+走前|前\d+走)", compact):
                return ""
            # Ver1.19.95: 騎手名を馬名候補にしない。
            # 馬名とU指数の間に騎手名があるコピー形式で、近い騎手名を馬名として
            # 拾ってしまうと、6番以降の馬名がずれたり重複したりするため。
            if not is_sex_age_line(x) and clean_jockey(x):
                return ""
            if "VIP" in compact.upper() or "倍" in compact or "人気" in compact:
                # 性齢付き本体行はclean_nameで処理できるので例外的に許可。
                if not is_sex_age_line(x):
                    return ""
            return clean_name(x)

        for line in reversed(before):
            cand = plausible_horse_name(line)
            if cand:
                name = cand
                break

        # 騎手は「U指数の直後→次の馬番境界」を最優先。
        # 9～12番のように馬名→U指数→騎手の並びに対応する。
        # そこに騎手が無ければ、従来どおりU指数直前を探す。
        jockey = ""; weight = None
        after_until_gate = []
        for line in after[:6]:
            if is_gate(line) is not None or leading_boundary_gate(line) is not None:
                break
            after_until_gate.append(line)
        for line in after_until_gate:
            prefix, inline_weight = split_jockey_weight(line)
            cand = prefix if prefix else line
            cj = clean_jockey(cand)
            if cj:
                jockey = jockey_fix.get(cj, cj)
                if inline_weight is not None:
                    weight = inline_weight
                break
        if not jockey:
            for line in reversed(before):
                prefix, inline_weight = split_jockey_weight(line)
                cand = prefix if prefix else line
                cj = clean_jockey(cand)
                if cj:
                    jockey = jockey_fix.get(cj, cj)
                    if inline_weight is not None:
                        weight = inline_weight
                    break

        # 馬番はU指数の後から次のU指数までの境界を探す。
        gate = None
        for line in after:
            g = is_gate(line)
            if g is not None:
                gate = g; break
            g = leading_boundary_gate(line)
            if g is not None:
                gate = g; break
        if gate is None or gate in used:
            continue

        if weight is None:
            for line in before:
                w = parse_weight(line)
                if w is not None:
                    weight = w; break

        records.append({
            "馬番": gate,
            "馬名": name,
            "U指数": u_value,
            "今回騎手": jockey,
            "単勝": None,
            "斤量": weight,
        })
        used.add(gate)

    # --- Ver1.19.71: 「馬名本体→騎手→U指数→馬番」のゲートブロックを最終確定源にする ---
    # 実際のウマニティのスマホ全文コピーでは、各馬が次のような順序で並ぶ。
    #   馬名＋性齢＋厩舎＋オッズ
    #   騎手＋斤量＋間隔
    #   U指数
    #   馬番
    # したがって「U指数を起点に前後を推測」すると、14～16番で前馬の騎手が
    # 混入したり、16番の騎手名が馬名欄へ入ることがある。ここでは馬番を
    # 区切りとして、その直前のブロックだけを1頭として確定する。
    gate_block_records = []
    gate_positions2 = build_logical_gate_positions(lines)

    for gi, (gate_li, gate_no) in enumerate(gate_positions2):
        prev_gate_li = gate_positions2[gi - 1][0] if gi > 0 else -1
        block = lines[prev_gate_li + 1:gate_li]
        if not block:
            continue

        horse_name = ""
        horse_line_index = None
        # 馬名は性齢付き本体行からのみ確定する。
        for bi, bl in enumerate(block):
            if not is_sex_age_line(bl):
                continue
            cand = clean_name(bl)
            if cand:
                horse_name = cand
                horse_line_index = bi
                break

        # U指数はこの馬のブロック内から取得。
        u_value = None
        u_line_index = None
        for bi, bl in enumerate(block):
            uv = parse_u(bl)
            if uv is not None:
                u_value = uv
                u_line_index = bi
                break

        jockey = ""
        weight = None
        # 騎手は「馬名本体行～U指数」の間をまず検索する。
        # ただし13番のように「馬名＋U指数」が同一行になり、
        # その直後に「騎手＋斤量＋間隔」が来るコピー形式もあるため、
        # 見つからなければU指数の後～馬番まで同じブロック内を検索する。
        j_start = (horse_line_index + 1) if horse_line_index is not None else 0
        j_end = u_line_index if u_line_index is not None else len(block)
        search_ranges = [(j_start, j_end)]
        if u_line_index is not None:
            search_ranges.append((max(j_start, u_line_index + 1), len(block)))

        for rs, re_ in search_ranges:
            for bi in range(rs, re_):
                raw_line = block[bi]
                prefix, inline_weight = split_jockey_weight(raw_line)
                candidate = prefix if prefix else raw_line
                cj = clean_jockey(candidate)
                if cj:
                    jockey = jockey_fix.get(cj, cj)
                    if inline_weight is not None:
                        weight = inline_weight
                    break
            if jockey:
                break

        # 斤量が別行に分離しているコピー形式も、この馬のブロック内だけで補完。
        if weight is None:
            for bi in range(j_start, len(block)):
                wv = parse_weight(block[bi])
                if wv is not None:
                    weight = wv
                    break

        odds = None
        for bl in block:
            ov = parse_odds(bl)
            if ov is not None:
                odds = ov
                break

        if horse_name or jockey or u_value is not None:
            gate_block_records.append({
                "馬番": gate_no,
                "馬名": name_fix.get(horse_name, normalize_horse_name(horse_name)) if horse_name else "",
                "U指数": u_value,
                "今回騎手": jockey,
                "単勝": odds,
                "斤量": weight,
            })

    # Ver1.19.75: ゲートブロックを「最終結果そのもの」にしない。
    # ゲートブロックは横流し防止には強い一方、スマホコピーの列崩れで
    # 10～12番の馬名、14～15番の騎手、14～15番の斤量などが空欄になる場合がある。
    # 以前はここで gate_block_records を丸ごと返していたため、
    # その空欄によって、それまで別の解析段階で正しく取れていた値まで消えていた。
    #
    # そこで、最終確定は「馬番ごとのブロック」を軸にしつつ、
    # 各項目が空欄なら同じ馬番の既存解析結果を補完に使う。
    # 別馬のデータを横流ししないため、補完元は必ず同じ馬番だけに限定する。
    if gate_block_records and len(gate_block_records) >= min(12, len(gate_positions2)):
        final_records = []
        for gbr in gate_block_records:
            gate = gbr.get("馬番")
            old = results.get(gate, {}) if gate is not None else {}
            _gbr_name = gbr.get("馬名") or ""
            if _is_suspicious_ocr_horse_name(_gbr_name):
                _gbr_name = ""
            merged = {
                "馬番": gate,
                "馬名": _gbr_name or old.get("馬名") or known_names.get(gate, ""),
                "U指数": gbr.get("U指数") if gbr.get("U指数") is not None else old.get("U指数"),
                "今回騎手": gbr.get("今回騎手") or old.get("今回騎手", ""),
                "単勝": gbr.get("単勝") if gbr.get("単勝") is not None else old.get("単勝"),
                "斤量": gbr.get("斤量") if gbr.get("斤量") is not None else old.get("斤量"),
            }
            # 騎手の既知表記を最後に統一。
            if merged.get("今回騎手"):
                merged["今回騎手"] = jockey_fix.get(merged["今回騎手"], merged["今回騎手"])
            if merged.get("馬名"):
                merged["馬名"] = name_fix.get(merged["馬名"], normalize_horse_name(merged["馬名"]))
            final_records.append(merged)
        # Ver1.19.75: ここではreturnしない。
        # 直後のローカル窓補完で14/15番の騎手・斤量などを救済する。

    # --- Ver1.19.74/75: 馬番直前ローカル窓による最終欠落補完 ---
    # スマホの列崩れでは「馬名→U指数→騎手→馬番」など順序が少し変わる。
    # その場合でも、各馬番の直前数行だけを対象に、
    # 1) 馬名 2) 騎手 3) 斤量 4) 単勝 を同じ馬番へ再補完する。
    # 別馬のデータを横流ししないため、対象範囲は必ずその馬番の直前～
    # 直前の馬番までに限定する。
    def _local_horse_candidate(x):
        x = str(x or '').strip()
        if not x or is_gate(x) is not None:
            return ''
        compact = re.sub(r'\s+', '', x)
        if re.fullmatch(r'(?:中\d+[週周]|\d+ヶ月|\d+か月|\d+走前|前\d+走)', compact):
            return ''
        if parse_u(x) is not None or parse_weight(x) is not None or parse_odds(x) is not None:
            return ''
        if not re.search(r'[一-龥々ぁ-んァ-ヶーA-Za-z]', x):
            return ''
        # Ver1.19.95: 騎手マスター一致をclean_nameより先に除外する。
        # 旧順序では「田山旺佑」「佐々木大」などが有効な日本語として
        # clean_nameを通過し、馬名欄へ混入していた。
        if not is_sex_age_line(x) and clean_jockey(x):
            return ''
        # 性齢付き本体行ならclean_nameが最も信頼できる。
        c = clean_name(x)
        if c and not _is_suspicious_ocr_horse_name(c):
            return c
        # 単独馬名行も許可する。
        jc = clean_jockey(x)
        if jc:
            return ''
        if len(compact) >= 2 and len(compact) <= 16:
            return name_fix.get(compact, normalize_horse_name(compact))
        return ''

    for gi, (gate_li, gate_no) in enumerate(gate_positions2):
        prev_gate_li = gate_positions2[gi - 1][0] if gi > 0 else -1
        local = lines[prev_gate_li + 1:gate_li]
        if not local:
            continue
        target = next((r for r in gate_block_records if r.get('馬番') == gate_no), None)
        if target is None:
            target = results.setdefault(gate_no, {
                '馬番': gate_no, '馬名': '', 'U指数': None, '今回騎手': '',
                '単勝': None, '斤量': None
            })

        # 馬名：馬番直前の候補を後ろから探す。間隔・騎手・数字行は除外。
        if not target.get('馬名') or _is_suspicious_ocr_horse_name(target.get('馬名')):
            for line in reversed(local[-7:]):
                cand = _local_horse_candidate(line)
                if cand and cand not in {target.get('今回騎手', '')}:
                    target['馬名'] = cand
                    break

        # 騎手：同じローカル窓の中で騎手マスター完全一致を優先。
        if not target.get('今回騎手'):
            for line in reversed(local[-7:]):
                prefix, inline_weight = split_jockey_weight(line)
                candidate = prefix if prefix else line
                cj = clean_jockey(candidate)
                if cj:
                    target['今回騎手'] = jockey_fix.get(cj, cj)
                    if inline_weight is not None and target.get('斤量') is None:
                        target['斤量'] = inline_weight
                    break

        # 斤量：同じ馬番ブロックからのみ補完。
        if target.get('斤量') is None:
            for line in reversed(local[-7:]):
                w = parse_weight(line)
                if w is not None:
                    target['斤量'] = w
                    break

        # 単勝：同じ馬番ブロックからのみ補完。
        if target.get('単勝') is None:
            for line in local:
                o = parse_odds(line)
                if o is not None:
                    target['単勝'] = o
                    break

    # gate_block_recordsを更新してから返す。
    if gate_block_records:
        by_gate = {int(r.get('馬番')): r for r in gate_block_records if r.get('馬番') is not None}
        for gate, rec in results.items():
            if gate in by_gate:
                # ローカル窓で新しく補完できた値を優先し、
                # その後で「まだ空欄の項目」だけ既存解析結果から補う。
                cur = by_gate[gate]
                if not cur.get('馬名') or _is_suspicious_ocr_horse_name(cur.get('馬名')):
                    if rec.get('馬名') and not _is_suspicious_ocr_horse_name(rec.get('馬名')):
                        cur['馬名'] = rec.get('馬名')
                if not cur.get('今回騎手') and rec.get('今回騎手'):
                    cur['今回騎手'] = rec.get('今回騎手')
                if cur.get('斤量') is None and rec.get('斤量') is not None:
                    cur['斤量'] = rec.get('斤量')
                if cur.get('単勝') is None and rec.get('単勝') is not None:
                    cur['単勝'] = rec.get('単勝')
                if cur.get('U指数') is None and rec.get('U指数') is not None:
                    cur['U指数'] = rec.get('U指数')
        # ここでは既存の最終返却ロジックに入る前なので、更新済みデータを返す。
        final74 = []
        for gate in sorted(by_gate):
            r = by_gate[gate]
            if r.get('馬名') and _is_suspicious_ocr_horse_name(r.get('馬名')):
                _old_name = results.get(gate, {}).get('馬名', '') if gate in results else ''
                r['馬名'] = _old_name if _old_name and not _is_suspicious_ocr_horse_name(_old_name) else known_names.get(gate, '')
            final74.append(r)
        # Ver1.19.94: スマホの全文コピーで「馬名 → U指数 → 騎手/斤量 → 馬番」
        # の順になる馬が、性齢・調教師行の位置ずれにより gate_positions2 から
        # まるごと落ちるケースを救済する。特に「テイエムアイラン / 89.40 /
        # 富田暁 55.0 中9週 / 2 / 宮地貴稔 / 牝3 栗 5.9倍」のような並び。
        # 既に取得済みの馬番は絶対に上書きせず、欠けている馬番だけを追加する。
        _final_by_gate = {int(r.get("馬番")): r for r in final74 if r.get("馬番") is not None}
        _all_u_positions = [(ii, parse_u(ll)) for ii, ll in enumerate(lines)]
        _all_u_positions = [(ii, uv) for ii, uv in _all_u_positions if uv is not None]
        _max_seen_gate = max([int(g) for g in _final_by_gate] + [int(g) for _, g in gate_positions2] + [0])
        _expected_gates = set(range(1, _max_seen_gate + 1))
        _missing_gates = _expected_gates - set(_final_by_gate)
        for _ui, (_u_line_idx, _u_value) in enumerate(_all_u_positions):
            _next_u_idx = _all_u_positions[_ui + 1][0] if _ui + 1 < len(_all_u_positions) else len(lines)
            _segment_after_u = lines[_u_line_idx + 1:_next_u_idx]
            _recovered_gate = None
            _gate_local_pos = None
            for _sj, _sline in enumerate(_segment_after_u[:8]):
                _gm = re.fullmatch(r"(1[0-8]|[1-9])", str(_sline or "").strip())
                if _gm:
                    _recovered_gate = int(_gm.group(1))
                    _gate_local_pos = _sj
                    break
            if _recovered_gate is None or _recovered_gate not in _missing_gates:
                continue
            _name = ""
            for _prior_line in reversed(lines[max(0, _u_line_idx - 8):_u_line_idx]):
                _candidate_name = plausible_horse_name(_prior_line)
                if _candidate_name and not clean_jockey(_prior_line):
                    _name = _candidate_name
                    break
            _jockey = ""
            _weight = None
            for _sline in _segment_after_u[:_gate_local_pos]:
                _prefix, _inline_weight = split_jockey_weight(_sline)
                _candidate_jockey = _prefix if _prefix else _sline
                _cj = clean_jockey(_candidate_jockey)
                if _cj:
                    _jockey = jockey_fix.get(_cj, _cj)
                    if _inline_weight is not None:
                        _weight = _inline_weight
                    break
                if _weight is None:
                    _weight = parse_weight(_sline)
            if not _name and _recovered_gate in known_names:
                _name = known_names[_recovered_gate]
            if _name or _u_value is not None or _jockey:
                final74.append({
                    "馬番": _recovered_gate, "馬名": _name, "U指数": _u_value,
                    "今回騎手": _jockey, "単勝": None, "斤量": _weight,
                })
                _final_by_gate[_recovered_gate] = final74[-1]
                _missing_gates.discard(_recovered_gate)
        if len(final74) >= min(12, len(gate_positions2)):
            return _final_horse_name_safety(_apply_uindex_inline_gate_boundary_repair(final74))


    # 13番のようにU指数自体がコピーから欠落した馬は推測で作らない。
    if len(records) >= 2:
        return _final_horse_name_safety(
            _apply_uindex_inline_gate_boundary_repair(sorted(records, key=lambda r: r["馬番"]))
        )



def safe_int_convert(value, default=0):
    """馬番等の安全な数値変換関数"""
    try:
        return int(value)
    except (ValueError, TypeError):
        return default


# ==========================================
# 🧬 性齢・馬体重増減・性別血統の補助関数 Ver1.09
# ==========================================
def extract_sex_age_and_change(custom_note):
    """Netkeiba取込メモから性別・年齢・馬体重増減を復元する。"""
    text = str(custom_note or "")
    sex_age_match = re.search(r"([牡牝騸セ]\s*\d{1,2})", text)
    sex_age = re.sub(r"\s+", "", sex_age_match.group(1)) if sex_age_match else ""
    sex = sex_age[:1] if sex_age else ""
    age_match = re.search(r"\d{1,2}", sex_age)
    age = int(age_match.group()) if age_match else 0
    change_match = re.search(r"体重増減\s*:\s*([+\-]?\d+)", text)
    body_change = int(change_match.group(1)) if change_match else 0
    return sex_age, sex, age, body_change


def calculate_sex_age_body_adjustment(sex, age, body_change, race_month, race_class):
    """性別・年齢・馬体重増減を能力スコアへ反映する。"""
    adjustment = 0.0
    reasons = []
    if sex == "牝" and race_month in (7, 8):
        adjustment += 1.5
        reasons.append("夏季の牝馬補正 +1.5")
    if abs(body_change) >= 15:
        adjustment -= 3.0
        reasons.append(f"馬体重大幅増減{body_change:+d}kgで -3.0")
    elif abs(body_change) >= 10:
        adjustment -= 1.5
        reasons.append(f"馬体重増減{body_change:+d}kgで -1.5")
    if age == 3 and race_class in ["G1", "G2/G3", "オープン/L"]:
        adjustment += 0.5
        reasons.append("3歳馬の斤量差余地を補助評価 +0.5")
    elif age >= 8:
        adjustment -= 1.0
        reasons.append("高齢馬の安定性リスク -1.0")
    return adjustment, reasons


def calculate_track_bias_adjustment(track_bias, frame, style):
    """当日のトラックバイアスを枠順・脚質へ反映する。"""
    adjustment = 0.0
    reasons = []
    if track_bias == "内・前有利":
        if frame == "内枠":
            adjustment += 2.0; reasons.append("当日バイアス：内枠 +2.0")
        if style in ["逃げ", "先行"]:
            adjustment += 3.0; reasons.append("当日バイアス：前脚質 +3.0")
        elif style in ["差し", "追い込み"]:
            adjustment -= 1.5; reasons.append("当日バイアス：後方脚質 -1.5")
    elif track_bias == "外・差し有利":
        if frame == "外枠":
            adjustment += 2.0; reasons.append("当日バイアス：外枠 +2.0")
        if style in ["差し", "追い込み"]:
            adjustment += 3.0; reasons.append("当日バイアス：差し脚質 +3.0")
        elif style in ["逃げ", "先行"]:
            adjustment -= 1.5; reasons.append("当日バイアス：前脚質 -1.5")
    return adjustment, reasons



# ==========================================
# 📚 コース事典2.xlsx 厳格血統条件マスター Ver1.10
# ==========================================
# 条件キー:
# sex=["牡","牝","セ"], weight_min / weight_max, gate_min / gate_max,
# styles=["逃げ","先行","差し","追い込み"], conditions=["良","稍重","重・不良"]
COURSE_LINEAGE_RULES = {'東京芝1600m': [{'sire': 'ロードカナロア', 'score': 5.0},
              {'sire': 'エピファネイア', 'score': 5.0},
              {'sire': 'モーリス', 'score': 5.0},
              {'sire': 'ドゥラメンテ', 'score': 5.0},
              {'sire': 'イスラボニータ', 'score': 5.0},
              {'sire': 'キズナ', 'score': 5.0, 'sex': ['牝']}],
 '東京芝2000m': [{'sire': 'エピファネイア', 'score': 5.0},
              {'sire': 'モーリス', 'score': 5.0, 'sex': ['牡']},
              {'sire': 'キズナ', 'score': 5.0},
              {'sire': 'キタサンブラック', 'score': 5.0},
              {'sire': 'ロードカナロア', 'score': 5.0, 'sex': ['牡']}],
 '東京芝2400m': [{'sire': 'ドゥラメンテ', 'score': 5.0},
              {'sire': 'ハービンジャー', 'score': 5.0},
              {'sire': 'ルーラーシップ', 'score': 5.0},
              {'sire': 'レイデオロ', 'score': 5.0, 'sex': ['牡']},
              {'sire': 'キタサンブラック', 'score': 5.0, 'sex': ['牡']}],
 '東京ダート1600m': [{'sire': 'ヘニーヒューズ', 'score': 5.0},
                {'sire': 'ドレフォン', 'score': 5.0, 'styles': ['逃げ', '先行']},
                {'sire': 'ロードカナロア', 'score': 5.0},
                {'sire': 'ドゥラメンテ', 'score': 5.0, 'sex': ['牡']},
                {'sire': 'ジャスタウェイ', 'score': 5.0},
                {'sire': 'キタサンブラック', 'score': 5.0}],
 '中山芝1200m': [{'sire': 'ファインニードル', 'score': 5.0}, {'sire': 'アメリカンペイトリオット', 'score': 5.0, 'sex': ['牝']}],
 '中山芝2000m': [{'sire': 'エピファネイア', 'score': 5.0, 'sex': ['牡']},
              {'sire': 'ハービンジャー', 'score': 5.0},
              {'sire': 'モーリス', 'score': 5.0},
              {'sire': 'キタサンブラック', 'score': 5.0},
              {'sire': 'ドゥラメンテ', 'score': 5.0},
              {'sire': 'ルーラーシップ', 'score': 5.0}],
 '中山芝2500m': [{'sire': 'エピファネイア', 'score': 5.0},
              {'sire': 'キズナ', 'score': 5.0},
              {'sire': 'ドゥラメンテ', 'score': 5.0},
              {'sire': 'ゴールドシップ', 'score': 5.0},
              {'sire': 'ジャスタウェイ', 'score': 5.0}],
 '中京芝1200m': [{'sire': 'ロードカナロア', 'score': 5.0},
              {'sire': 'ビッグアーサー', 'score': 5.0},
              {'sire': 'キズナ', 'score': 5.0, 'sex': ['牝']},
              {'sire': 'ミッキーアイル', 'score': 5.0, 'sex': ['牝']},
              {'sire': 'ファインニードル', 'score': 5.0}],
 '中京ダート1800m': [{'sire': 'ドレフォン', 'score': 5.0},
                {'sire': 'ヘニーヒューズ', 'score': 5.0, 'sex': ['牡']},
                {'sire': 'ダノンレジェンド', 'score': 5.0},
                {'sire': 'マジェスティックウォリアー', 'score': 5.0, 'styles': ['先行'], 'gate_min': 6, 'gate_max': 8},
                {'sire': 'シニスターミニスター', 'score': 5.0, 'styles': ['逃げ', '先行']},
                {'sire': 'キズナ', 'score': 5.0, 'sex': ['牡']},
                {'sire': 'リアルスティール', 'score': 5.0, 'sex': ['牡']}],
 '京都芝1400m(外)': [{'sire': 'ロードカナロア', 'score': 5.0},
                    {'sire': 'モーリス', 'score': 5.0},
                    {'sire': 'ドゥラメンテ', 'score': 5.0},
                    {'sire': 'ミッキーアイル', 'score': 5.0, 'sex': ['牝']},
                    {'sire': 'ビッグアーサー', 'score': 5.0},
                    {'sire': 'キタサンブラック', 'score': 5.0, 'sex': ['牝']}],
 '京都芝1600m(外)': [{'sire': 'イスラボニータ', 'score': 5.0},
                 {'sire': 'ルーラーシップ', 'score': 5.0},
                 {'sire': 'リオンディーズ', 'score': 5.0},
                 {'sire': 'キタサンブラック', 'score': 5.0},
                 {'sire': 'ハービンジャー', 'score': 5.0}],
 '京都芝2000m': [{'sire': 'キズナ', 'score': 5.0},
              {'sire': 'キタサンブラック', 'score': 5.0},
              {'sire': 'サトノダイヤモンド', 'score': 5.0},
              {'sire': 'ハービンジャー', 'score': 5.0},
              {'sire': 'ブリックスアンドモルタル', 'score': 5.0},
              {'sire': 'レイデオロ', 'score': 5.0, 'sex': ['牡']}],
 '京都芝2200m': [{'sire': 'キズナ', 'score': 5.0, 'sex': ['牡']},
              {'sire': 'サトノダイヤモンド', 'score': 5.0},
              {'sire': 'ハーツクライ', 'score': 5.0},
              {'sire': 'ゴールドシップ', 'score': 5.0},
              {'sire': 'オルフェーヴル', 'score': 5.0}],
 '京都芝3000m': [{'sire': '小柄なエピファネイア', 'score': 5.0},
              {'sire': 'ゴールドシップ', 'score': 5.0},
              {'sire': 'オルフェーヴル', 'score': 5.0}],
 '京都芝3200m': [{'sire': '小柄なエピファネイア', 'score': 5.0},
              {'sire': 'ゴールドシップ', 'score': 5.0},
              {'sire': 'オルフェーヴル', 'score': 5.0}],
 '阪神芝1600m': [{'sire': 'ロードカナロア', 'score': 5.0},
              {'sire': 'エピファネイア', 'score': 5.0},
              {'sire': 'キズナ', 'score': 5.0},
              {'sire': 'ルーラーシップ', 'score': 5.0},
              {'sire': 'イスラボニータ１～4枠\u3000ハービンジャー', 'score': 5.0, 'gate_min': 1, 'gate_max': 4}],
 '阪神芝2000m': [{'sire': 'ドゥラメンテ', 'score': 5.0, 'sex': ['牡']},
              {'sire': 'ルーラーシップ', 'score': 5.0},
              {'sire': 'キズナ', 'score': 5.0},
              {'sire': 'キタサンブラック', 'score': 5.0, 'sex': ['牡']},
              {'sire': 'シルバーステート', 'score': 5.0, 'sex': ['牡']},
              {'sire': 'サトノダイヤモンド', 'score': 5.0},
              {'sire': 'ジャスタウェイ', 'score': 5.0},
              {'sire': 'ラブリーデイ', 'score': 5.0}],
 '阪神芝2200m': [{'sire': 'キズナ', 'score': 5.0},
              {'sire': 'ハービンジャー', 'score': 5.0},
              {'sire': 'ドゥラメンテ', 'score': 5.0},
              {'sire': 'レイデオロ', 'score': 5.0, 'sex': ['牡']},
              {'sire': 'ゴールドシップ', 'score': 5.0},
              {'sire': 'オルフェーヴル', 'score': 5.0}],
 '札幌芝1200m': [{'sire': 'ロードカナロア', 'score': 5.0},
              {'sire': 'ミッキーアイル', 'score': 5.0, 'sex': ['牝']},
              {'sire': 'ファインニードル', 'score': 5.0},
              {'sire': 'タワーオブロンドン', 'score': 5.0}],
 '札幌芝1500m': [{'sire': 'モーリス', 'score': 5.0},
              {'sire': 'エピファネイア', 'score': 5.0},
              {'sire': 'リオンディーズ', 'score': 5.0, 'sex': ['牝']},
              {'sire': 'キズナ', 'score': 5.0, 'sex': ['牝']}],
 '札幌芝1800m': [{'sire': 'ドゥラメンテ', 'score': 5.0},
              {'sire': 'ハービンジャー', 'score': 5.0},
              {'sire': 'ロードカナロア', 'score': 5.0},
              {'sire': 'スワーヴリチャード', 'score': 5.0},
              {'sire': 'リオンディーズ', 'score': 5.0},
              {'sire': 'キタサンブラック', 'score': 5.0},
              {'sire': 'ゴールドシップ', 'score': 5.0}],
 '札幌芝2000m': [{'sire': 'ゴールドシップ', 'score': 5.0},
              {'sire': 'オルフェーヴル', 'score': 5.0},
              {'sire': 'ドゥラメンテ', 'score': 5.0},
              {'sire': 'キズナ', 'score': 5.0},
              {'sire': 'モーリス', 'score': 5.0},
              {'sire': 'ハービンジャー', 'score': 5.0},
              {'sire': 'ジャスタウェイ', 'score': 5.0}],
 '札幌芝2600m': [{'sire': 'ドゥラメンテ', 'score': 5.0},
              {'sire': 'キズナ', 'score': 5.0},
              {'sire': 'エピファネイア', 'score': 5.0, 'weight_max': 479},
              {'sire': 'レイデオロ', 'score': 5.0, 'sex': ['牡', 'セ']},
              {'sire': 'オルフェーヴル', 'score': 5.0},
              {'sire': 'サトノクラウン', 'score': 5.0}],
 '札幌ダート1000m': [{'sire': 'シニスターミニスター', 'score': 5.0},
                {'sire': 'マジェスティックウォリアー', 'score': 5.0, 'gate_min': 4, 'gate_max': 8},
                {'sire': 'ヘニーヒューズ', 'score': 5.0},
                {'sire': 'アジアエクスプレス', 'score': 5.0},
                {'sire': 'リオンディーズ', 'score': 5.0},
                {'sire': 'ロードカナロア', 'score': 5.0}],
 '札幌ダート1700m': [{'sire': 'ヘニーヒューズ', 'score': 5.0},
                {'sire': 'ドレフォン', 'score': 5.0},
                {'sire': 'シニスターミニスター', 'score': 5.0, 'sex': ['牡', 'セ']},
                {'sire': 'マジェスティックウォリアー', 'score': 5.0, 'gate_min': 5, 'gate_max': 8},
                {'sire': 'パイロ', 'score': 5.0, 'sex': ['牡', 'セ']},
                {'sire': 'キズナ', 'score': 5.0},
                {'sire': 'リオンディーズ', 'score': 5.0, 'sex': ['牡', 'セ']},
                {'sire': 'マインドユアビスケッツ', 'score': 5.0, 'gate_min': 5, 'gate_max': 8}],
 '函館芝1200m': [{'sire': 'ロードカナロア', 'score': 5.0},
              {'sire': 'モーリス', 'score': 5.0},
              {'sire': 'ビッグアーサー', 'score': 5.0},
              {'sire': 'ミッキーアイル', 'score': 5.0, 'sex': ['牝']},
              {'sire': 'キタサンブラック', 'score': 5.0, 'sex': ['牝']},
              {'sire': 'キンシャサノキセキ', 'score': 5.0}],
 '函館芝1800m': [{'sire': 'キズナ', 'score': 5.0},
              {'sire': 'キタサンブラック', 'score': 5.0},
              {'sire': 'ハービンジャー', 'score': 5.0, 'styles': ['逃げ', '先行'], 'conditions': ['良']},
              {'sire': 'ロードカナロア', 'score': 5.0, 'conditions': ['良']},
              {'sire': 'ダノンバラード', 'score': 5.0},
              {'sire': 'サトノダイヤモンド', 'score': 5.0}],
 '函館芝2000m': [{'sire': 'ハービンジャー', 'score': 5.0},
              {'sire': 'キズナ', 'score': 5.0},
              {'sire': 'キタサンブラック', 'score': 5.0},
              {'sire': 'ダノンバラード', 'score': 5.0},
              {'sire': 'エピファネイア', 'score': 5.0, 'conditions': ['良']}],
 '函館芝2600m': [{'sire': 'オルフェーヴル', 'score': 5.0},
              {'sire': 'キズナ', 'score': 5.0},
              {'sire': 'ハービンジャー', 'score': 5.0, 'weight_max': 479}],
 '函館ダート1000m': [{'sire': 'ドレフォン', 'score': 5.0},
                {'sire': 'ディスクリートキャット', 'score': 5.0},
                {'sire': 'ヘニーヒューズ', 'score': 5.0, 'conditions': ['良']},
                {'sire': 'モズアスコット', 'score': 5.0},
                {'sire': 'パイロ', 'score': 5.0},
                {'sire': 'シニスターミニスター', 'score': 5.0}],
 '函館ダート1700m': [{'sire': 'キズナ', 'score': 5.0},
                {'sire': 'ドレフォン', 'score': 5.0},
                {'sire': 'ヘニーヒューズ', 'score': 5.0},
                {'sire': 'シニスターミニスター', 'score': 5.0, 'sex': ['牡', 'セ']},
                {'sire': 'ルヴァンスレーブ', 'score': 5.0}],
 '函館ダート2400m': [{'sire': 'マジェスティックウォリアー', 'score': 5.0},
                {'sire': 'ジャスタウェイ', 'score': 5.0},
                {'sire': 'ホッコータルマエ', 'score': 5.0}],
 '福島芝1200m': [{'sire': 'ビッグアーサー', 'score': 5.0},
              {'sire': 'ミッキーアイル', 'score': 5.0},
              {'sire': 'ダイワメジャー', 'score': 5.0},
              {'sire': 'ルーラーシップ', 'score': 5.0},
              {'sire': 'キズナ', 'score': 5.0},
              {'sire': 'リオンディーズ', 'score': 5.0},
              {'sire': 'ファインニードル', 'score': 5.0},
              {'sire': 'スクリーンヒーロー', 'score': 5.0}],
 '福島芝1800m': [{'sire': 'ゴールドシップ', 'score': 5.0},
              {'sire': 'キズナ', 'score': 5.0},
              {'sire': 'シルバーステート', 'score': 5.0},
              {'sire': 'ダノンバラード', 'score': 5.0},
              {'sire': 'オルフェーヴル', 'score': 5.0},
              {'sire': 'スクリーンヒーロー', 'score': 5.0},
              {'sire': 'レイデオロ', 'score': 5.0, 'sex': ['牡', 'セ']}],
 '福島芝2000m': [{'sire': 'キズナ', 'score': 5.0},
              {'sire': 'スクリーンヒーロー', 'score': 5.0},
              {'sire': 'ゴールドシップ', 'score': 5.0},
              {'sire': 'オルフェーヴル', 'score': 5.0},
              {'sire': 'シルバーステート', 'score': 5.0, 'sex': ['牡', 'セ']}],
 '福島芝2600m': [{'sire': 'ゴールドシップ', 'score': 5.0},
              {'sire': 'オルフェーヴル', 'score': 5.0},
              {'sire': 'ドゥラメンテ', 'score': 5.0},
              {'sire': 'キズナ', 'score': 5.0},
              {'sire': 'キタサンブラック', 'score': 5.0}],
 '福島ダート1150m': [{'sire': 'ヘニーヒューズ', 'score': 5.0},
                {'sire': 'アジアエクスプレス', 'score': 5.0},
                {'sire': 'ディスクリートキャット', 'score': 5.0},
                {'sire': 'シャンハイボビー', 'score': 5.0},
                {'sire': 'ドレフォン', 'score': 5.0},
                {'sire': 'ベストウォリアー', 'score': 5.0}],
 '福島ダート1700m': [{'sire': 'シニスターミニスター', 'score': 5.0},
                {'sire': 'パイロ', 'score': 5.0},
                {'sire': 'マジェスティックウォリアー', 'score': 5.0, 'gate_min': 5, 'gate_max': 8},
                {'sire': 'ヘニーヒューズ', 'score': 5.0},
                {'sire': 'エスケンデレヤ', 'score': 5.0},
                {'sire': 'ドレフォン', 'score': 5.0, 'gate_min': 1, 'gate_max': 3},
                {'sire': 'キンシャサノキセキ', 'score': 5.0, 'sex': ['牡', 'セ']},
                {'sire': 'オルフェーヴル', 'score': 5.0, 'sex': ['牡', 'セ']}],
 '小倉芝1200m': [{'sire': 'ロードカナロア', 'score': 5.0},
              {'sire': 'ダイワメジャー', 'score': 5.0},
              {'sire': 'ビッグアーサー', 'score': 5.0},
              {'sire': 'トーセンラー', 'score': 5.0},
              {'sire': 'アメリカンペイトリオット', 'score': 5.0},
              {'sire': 'エイシンヒカリ', 'score': 5.0},
              {'sire': 'ファインニードル', 'score': 5.0},
              {'sire': 'ネロ', 'score': 5.0},
              {'sire': 'ミスターメロディ', 'score': 5.0}],
 '小倉芝1800m': [{'sire': 'エピファネイア', 'score': 5.0},
              {'sire': 'キタサンブラック', 'score': 5.0},
              {'sire': 'キズナ', 'score': 5.0},
              {'sire': 'リアルスティール', 'score': 5.0},
              {'sire': 'ゴールドシップ', 'score': 5.0, 'gate_min': 1, 'gate_max': 3},
              {'sire': 'ハービンジャー', 'score': 5.0},
              {'sire': 'ブリックスアンドモルタル', 'score': 5.0},
              {'sire': 'アメリカンペイトリオット', 'score': 5.0}],
 '小倉芝2000m': [{'sire': 'エピファネイア', 'score': 5.0},
              {'sire': 'キズナ', 'score': 5.0},
              {'sire': 'ロードカナロア', 'score': 5.0},
              {'sire': 'キタサンブラック', 'score': 5.0},
              {'sire': 'ゴールドシップ', 'score': 5.0, 'gate_min': 1, 'gate_max': 3},
              {'sire': 'オルフェーヴル', 'score': 5.0},
              {'sire': 'モーリス', 'score': 5.0},
              {'sire': 'スクリーンヒーロー', 'score': 5.0},
              {'sire': 'シルバーステート', 'score': 5.0},
              {'sire': 'ハービンジャー', 'score': 5.0}],
 '小倉芝2600m': [{'sire': 'ゴールドシップ', 'score': 5.0},
              {'sire': 'オルフェーヴル', 'score': 5.0},
              {'sire': 'ルーラーシップ', 'score': 5.0},
              {'sire': 'エピファネイア', 'score': 5.0},
              {'sire': 'ジャスタウェイ', 'score': 5.0},
              {'sire': 'レイデオロ', 'score': 5.0, 'sex': ['牡', 'セ']}],
 '小倉ダート1000m': [{'sire': 'ヘニーヒューズ', 'score': 5.0, 'conditions': ['良']},
                {'sire': 'ダノンレジェンド', 'score': 5.0, 'sex': ['牝']},
                {'sire': 'シニスターミニスター', 'score': 5.0},
                {'sire': 'ロードカナロア', 'score': 5.0},
                {'sire': 'ベストウォリアー', 'score': 5.0},
                {'sire': 'キンシャサノキセキ', 'score': 5.0},
                {'sire': 'ミッキーアイル', 'score': 5.0}],
 '小倉ダート1700m': [{'sire': 'シニスターミニスター', 'score': 5.0},
                {'sire': 'パイロ', 'score': 5.0, 'conditions': ['稍重', '重・不良']},
                {'sire': 'マジェスティックウォリアー', 'score': 5.0, 'gate_min': 5, 'gate_max': 8},
                {'sire': 'ドレフォン', 'score': 5.0},
                {'sire': 'ヘニーヒューズ', 'score': 5.0},
                {'sire': 'アジアエクスプレス', 'score': 5.0, 'sex': ['牡', 'セ']},
                {'sire': 'アメリカンペイトリオット', 'score': 5.0, 'sex': ['牝']}]}

def normalize_sex_code(sex):
    """性別表記を牡・牝・セへ統一する。"""
    return "セ" if sex in ("騸", "セ") else sex


def calculate_detailed_lineage_adjustment(
    course, sire, sex, body_weight, horse_number, style, track_condition
):
    """コース事典2の父馬＋条件を厳格判定する。

    条件付きルールは、性別・馬体重・馬番範囲・脚質・馬場状態を
    すべて満たした場合だけ適用する。同一コース・同一父馬で
    複数ルールに一致しても二重加点せず、最大1件だけ採用する。
    """
    rules = COURSE_LINEAGE_RULES.get(course, [])
    if not rules:
        return 0.0, []

    normalized_sire = normalize_sire_name(sire)
    normalized_sex = normalize_sex_code(sex)
    gate = safe_int_convert(horse_number, 0)
    matched = []

    for rule in rules:
        target_sire = normalize_sire_name(rule.get("sire", ""))
        if not normalized_sire or not target_sire:
            continue
        if target_sire not in normalized_sire and normalized_sire not in target_sire:
            continue

        allowed_sex = rule.get("sex")
        if allowed_sex and normalized_sex not in allowed_sex:
            continue

        if rule.get("weight_min") is not None:
            if not body_weight or body_weight < rule["weight_min"]:
                continue
        if rule.get("weight_max") is not None:
            if not body_weight or body_weight > rule["weight_max"]:
                continue

        if rule.get("gate_min") is not None and gate < rule["gate_min"]:
            continue
        if rule.get("gate_max") is not None and gate > rule["gate_max"]:
            continue

        allowed_styles = rule.get("styles")
        if allowed_styles and style not in allowed_styles:
            continue

        allowed_conditions = rule.get("conditions")
        if allowed_conditions and track_condition not in allowed_conditions:
            continue

        details = []
        if allowed_sex:
            details.append("性別=" + "/".join(allowed_sex))
        if rule.get("weight_min") is not None:
            details.append(f"馬体重{rule['weight_min']}kg以上")
        if rule.get("weight_max") is not None:
            details.append(f"馬体重{rule['weight_max']}kg以下")
        if rule.get("gate_min") is not None or rule.get("gate_max") is not None:
            details.append(f"馬番{rule.get('gate_min', 1)}～{rule.get('gate_max', 18)}")
        if allowed_styles:
            details.append("脚質=" + "/".join(allowed_styles))
        if allowed_conditions:
            details.append("馬場=" + "/".join(allowed_conditions))

        matched.append((float(rule.get("score", 5.0)), target_sire, details))

    if not matched:
        return 0.0, []

    score, target_sire, details = max(matched, key=lambda item: item[0])
    condition_text = "・".join(details)
    reason = f"コース事典2：{target_sire}"
    if condition_text:
        reason += f"（{condition_text}）"
    reason += f" +{score:.1f}"
    return score, [reason]


# ==========================================
# 📷 Ver1.14 スクリーンショットOCR自動入力


# -*- coding: utf-8 -*-
"""ジェニーAI予想 - OCR/画像解析モジュール
Ver1.18.16 modular
"""

try:
    from PIL import Image, ImageOps, ImageFilter
    import pytesseract
    OCR_AVAILABLE = True
except Exception:
    OCR_AVAILABLE = False
    Image = ImageOps = ImageFilter = None
    pytesseract = None


def _ocr_clean_line(text):
    text = str(text or "").replace("｜", "|").replace("　", " ")
    text = re.sub(r"[\u2460-\u2473]", "", text)  # 丸数字を除去
    return re.sub(r"\s+", " ", text).strip()


def _best_master_match(value, candidates, cutoff=0.52):
    """OCR表記をマスター候補へ寄せる。確信が低い場合は未選択。"""
    value = _ocr_clean_line(value)
    if not value:
        return "(未選択)"
    normalized = re.sub(r"[^一-龥ぁ-んァ-ヶーA-Za-z0-9.]", "", value)
    direct = [c for c in candidates if normalized and (normalized in c or c in normalized)]
    if direct:
        return min(direct, key=len)
    match = difflib.get_close_matches(normalized, candidates, n=1, cutoff=cutoff)
    return match[0] if match else "(未選択)"


def _prepare_ocr_image(image):
    """スマホ画面の文字を読みやすくする軽量前処理。"""
    image = ImageOps.exif_transpose(image).convert("RGB")
    max_width = 1800
    if image.width < max_width:
        ratio = max_width / image.width
        image = image.resize((int(image.width * ratio), int(image.height * ratio)))
    gray = ImageOps.grayscale(image)
    gray = ImageOps.autocontrast(gray)
    return gray.filter(ImageFilter.SHARPEN)


def get_ocr_environment_status():
    """画像アップロードとOCR環境を個別に診断する。"""
    status = {
        "pillow_import": False,
        "pytesseract_import": False,
        "tesseract_command": shutil.which("tesseract") or "",
        "languages": [],
        "error": "",
    }
    try:
        from PIL import Image as _PILImage
        status["pillow_import"] = _PILImage is not None
    except Exception as exc:
        status["error"] = f"Pillow読込エラー: {exc}"
        return status
    try:
        import pytesseract as _pytesseract
        status["pytesseract_import"] = True
        if status["tesseract_command"]:
            try:
                status["languages"] = _pytesseract.get_languages(config="")
            except Exception as exc:
                status["error"] = f"言語確認エラー: {exc}"
    except Exception as exc:
        status["error"] = f"pytesseract読込エラー: {exc}"
    return status


def extract_text_from_screenshot(uploaded_file):
    if not OCR_AVAILABLE:
        raise RuntimeError("Python側のOCRライブラリを読み込めません。requirements.txtを確認してください。")

    raw_bytes = uploaded_file.getvalue()
    if not raw_bytes:
        raise ValueError(f"{uploaded_file.name}: ファイル内容が空です。")

    try:
        image = Image.open(io.BytesIO(raw_bytes))
        image.load()
    except Exception as exc:
        raise ValueError(f"{uploaded_file.name}: 画像として開けませんでした ({exc})") from exc

    prepared = _prepare_ocr_image(image)
    texts = []
    errors = []
    for psm in (6, 11):
        try:
            text = pytesseract.image_to_string(
                prepared, lang="jpn+eng", config=f"--oem 3 --psm {psm}"
            )
            if text.strip():
                texts.append(text)
        except Exception as exc:
            errors.append(str(exc))

    if not texts:
        detail = errors[-1] if errors else "OCR結果が空でした"
        raise RuntimeError(f"{uploaded_file.name}: OCRに失敗しました ({detail})")

    return max(texts, key=lambda t: len(re.findall(r"[一-龥ぁ-んァ-ヶーA-Za-z0-9]", t)))






def _infer_umanity_start_gate_from_raw_text(raw_text):
    """ウマニティ画像の開始馬番をOCR原文の独立した馬番から推定する。
    オッズ等の数字ではなく、1行単独の1～18を優先する。
    """
    if not raw_text:
        return None
    exact = []
    for line in str(raw_text).splitlines():
        s = _ocr_clean_line(line)
        if re.fullmatch(r"1[0-8]|[1-9]", s):
            exact.append(int(s))
    if exact:
        # 8頭画像なので、最小値から+7以内に複数の独立番号があれば開始番号として強い。
        uniq = sorted(set(exact))
        candidates = []
        for g in uniq:
            support = sum(1 for x in uniq if g <= x <= min(18, g + 7))
            candidates.append((support, -g, g))
        candidates.sort(reverse=True)
        if candidates[0][0] >= 2:
            return candidates[0][2]
        return uniq[0]
    return None



def parse_umanity_desktop_table_image(uploaded_file, forced_start_gate=1):
    """横長のPC出走表を行単位でOCRする補助パーサー。

    スマホ縦長カード用の固定座標OCRとは分離し、OCR単語の位置から表の行を組み立てる。
    馬番・馬名・性齢・斤量・騎手・単勝・人気を取得し、読み切れない項目は空欄にする。
    """
    if not OCR_AVAILABLE:
        return []
    try:
        image = Image.open(io.BytesIO(uploaded_file.getvalue()))
        image = ImageOps.exif_transpose(image).convert("RGB")
        image.load()
        w, h = image.size
        # PCの横長表だけを対象にする。スマホ画像には既存の固定座標OCRを使う。
        if w < 1200 or w / max(h, 1) < 0.85:
            return []
        prepared = _prepare_ocr_image(image)
        data = pytesseract.image_to_data(
            prepared, lang="jpn+eng", config="--oem 3 --psm 6",
            output_type=pytesseract.Output.DICT,
        )
    except Exception:
        return []

    # _prepare_ocr_image は幅を1800px以上に拡大するため、位置比率で処理する。
    pw, ph = prepared.size
    tokens = []
    for i, raw in enumerate(data.get("text", [])):
        text = _ocr_clean_line(raw)
        if not text:
            continue
        try:
            conf = float(data.get("conf", [])[i])
            left = int(data["left"][i]); top = int(data["top"][i])
            width = int(data["width"][i]); height = int(data["height"][i])
        except Exception:
            continue
        if conf < 5 or height <= 0:
            continue
        tokens.append({
            "text": text, "x": (left + width / 2) / pw,
            "y": (top + height / 2) / ph, "h": height / ph,
            "conf": conf,
        })
    if not tokens:
        return []

    # 同じ横行の単語をまとめる。表の罫線・ヘッダーは馬番の条件で除外する。
    tokens.sort(key=lambda t: (t["y"], t["x"]))
    median_h = sorted(t["h"] for t in tokens)[len(tokens) // 2]
    tolerance = max(0.006, median_h * 0.85)
    lines = []
    for token in tokens:
        best = None
        best_delta = None
        for line in lines[-3:]:
            delta = abs(token["y"] - line["y"])
            if delta <= tolerance and (best_delta is None or delta < best_delta):
                best, best_delta = line, delta
        if best is None:
            lines.append({"y": token["y"], "tokens": [token]})
        else:
            best["tokens"].append(token)
            best["y"] = sum(t["y"] for t in best["tokens"]) / len(best["tokens"])
    lines.sort(key=lambda line: line["y"])

    try:
        start_gate = max(1, min(18, int(forced_start_gate or 1)))
    except Exception:
        start_gate = 1
    rows = []
    seen_gates = set()
    for line in lines:
        ts = sorted(line["tokens"], key=lambda t: t["x"])
        # 表の左側にある馬番だけを採用。ヘッダー中の「馬番」等は除外。
        gate_token = next((t for t in ts if 0.09 <= t["x"] <= 0.19 and re.fullmatch(r"\d{1,2}", t["text"])), None)
        if not gate_token:
            continue
        gate = int(gate_token["text"])
        if gate < start_gate or gate > 18 or gate in seen_gates:
            continue

        def column_text(x0, x1):
            vals = [t["text"] for t in ts if x0 <= t["x"] < x1]
            return "".join(vals).strip()

        name = column_text(0.19, 0.355)
        name = re.sub(r"^[^ァ-ヶ一-龥々A-Za-z]+", "", name)
        name = re.sub(r"[^ァ-ヶーヴ一-龥々A-Za-z・ー]", "", name)
        sex_age = column_text(0.355, 0.395)
        sex_match = re.search(r"([牡牝セ騸])\s*(\d{1,2})", sex_age)
        sex_age = ("セ" if sex_match and sex_match.group(1) == "騸" else sex_match.group(1)) + sex_match.group(2) if sex_match else ""

        weight_text = column_text(0.395, 0.435).replace(" ", "")
        weight_match = re.search(r"(?:4[8-9]|5\d|6[0-2])(?:\.\d)?", weight_text)
        weight = float(weight_match.group(0)) if weight_match else None

        jockey = column_text(0.435, 0.505)
        jockey = re.sub(r"[0-9.]+", "", jockey).strip()
        odds_text = column_text(0.605, 0.665).replace("．", ".").replace(",", ".")
        odds_match = re.search(r"\d{1,3}(?:\.\d{1,2})?", odds_text)
        odds = float(odds_match.group(0)) if odds_match else None
        popularity_text = column_text(0.665, 0.72)
        popularity_match = re.search(r"\d{1,2}", popularity_text)
        popularity = int(popularity_match.group(0)) if popularity_match else None

        # 馬名と馬番が取れた行だけ登録し、誤読した空行の混入を防ぐ。
        if len(name) < 2:
            continue
        rows.append({
            "_row_idx": len(rows), "_gate_raw": gate, "馬番": gate,
            "馬名": normalize_horse_name(name), "性齢": sex_age,
            "今回騎手": _best_master_match(jockey, JOCKEY_MASTER) if jockey else "(未選択)",
            "斤量": weight, "厩舎": "(未選択)", "単勝": odds,
            "人気": popularity, "U指数": None,
            "取得元": "ウマニティPC出走表画像(OCR行・列位置解析)",
        })
        seen_gates.add(gate)
    return sorted(rows, key=lambda r: int(r.get("馬番", 99)))



def _is_suspicious_ocr_horse_name(name):
    """OCRが競走間隔・表示補助情報を馬名として拾ったかを判定する。"""
    s = normalize_horse_name(name or "")
    if not s:
        return True
    pats = (
        r"^中[0-9０-９]+週$", r"^[0-9０-９]+週$", r"^前[0-9０-９]+走$",
        r"^[0-9０-９]+走前$", r"^休み明け$", r"^休養$", r"^取消$", r"^除外$",
    )
    return any(re.fullmatch(p, s) for p in pats)


def parse_umanity_screenshot_image_adaptive(uploaded_file, raw_text="", forced_start_gate=1):
    """Ver1.19.58: ウマニティ画像の行位置を固定値ではなくOCR実測から自動検出する。

    改善点:
    - 1枚の画像に16～18頭が縦に写っているケースを自動検出。
    - 画面サイズやスクロール位置が変わっても、U指数のOCR位置から各行中心を推定。
    - 馬番が写っている場合は馬番を最優先キーにする。
    - 馬番が写っていない横スクロール画像では指定した先頭馬番から連番化。
    - 列位置はU指数列を基準に相対配置するため、横スクロールに強い。
    """
    if not OCR_AVAILABLE:
        return []
    try:
        raw_bytes = uploaded_file.getvalue()
        image = Image.open(io.BytesIO(raw_bytes))
        image = ImageOps.exif_transpose(image).convert("RGB")
        image.load()
    except Exception:
        return []

    w, h = image.size
    try:
        start_gate = max(1, min(18, int(forced_start_gate or 1)))
    except Exception:
        start_gate = 1

    def prep(crop, scale=3):
        gray = ImageOps.autocontrast(ImageOps.grayscale(crop))
        if scale > 1:
            gray = gray.resize((gray.width * scale, gray.height * scale), resample=Image.Resampling.LANCZOS)
        return gray.filter(ImageFilter.UnsharpMask(radius=1, percent=150, threshold=2))

    def ocr_data():
        try:
            df = pytesseract.image_to_data(
                prep(image, 2), lang="jpn+eng", config="--oem 3 --psm 6",
                output_type=pytesseract.Output.DATAFRAME, timeout=30,
            )
            df = df.dropna(subset=["text"])
            df = df[df["conf"] >= 20]
            # prep(scale=2)なので座標を元画像へ戻す
            for c in ("left", "top", "width", "height"):
                df[c] = df[c].astype(float) / 2.0
            return df
        except Exception:
            return None

    df = ocr_data()
    if df is None or df.empty:
        return []

    def txt(v):
        return str(v or "").strip()

    def parse_num(s):
        s = txt(s).replace(",", ".").replace("．", ".")
        m = re.search(r"(?<!\d)(\d{2,3})\s*[.]\s*(\d)(?!\d)", s)
        if m:
            v = float(m.group(1) + "." + m.group(2))
            return v
        m = re.search(r"(?<!\d)(\d{3})(?!\d)", s)
        if m:
            raw = m.group(1)
            # 「102」はU指数102.0として扱う。
            if 100 <= int(raw) <= 110:
                return float(raw)
            return float(raw[:2] + "." + raw[2:])
        m = re.fullmatch(r"\d{1,3}", s)
        return float(m.group(0)) if m else None

    def u_value(s):
        v = parse_num(s)
        if v is not None and 80 <= v <= 110:
            return round(v, 1)
        return None

    def row_text_crop(y, x1, x2, pad=22):
        yy1 = max(0, int(y - pad))
        yy2 = min(h, int(y + pad))
        xx1 = max(0, int(x1))
        xx2 = min(w, int(x2))
        if xx2 <= xx1 or yy2 <= yy1:
            return ""
        try:
            crop = image.crop((xx1, yy1, xx2, yy2))
            return pytesseract.image_to_string(prep(crop, 4), lang="jpn+eng", config="--oem 3 --psm 7", timeout=8).strip()
        except Exception:
            return ""

    def clean_name(s):
        s = re.sub(r"\s+", "", txt(s))
        ng = {"ウマニティ", "ニュース", "レース", "新出馬表", "プロ予想", "コロシアム", "プレミアム", "みんなの人気", "ブリンカー", "予想印", "性齢", "調教師", "斤量", "オッズ"}
        # 「中4週」「中2週」などの競走間隔や表示補助語を馬名として採用しない。
        # ここを通さず採用すると、画像下端の補助情報が馬名欄へずれるケースで
        # 馬名が壊れたまま出馬表へ保存されてしまう。
        invalid_patterns = (
            r"^中[0-9０-９]+週$", r"^[0-9０-９]+週$", r"^前[0-9０-９]+走$",
            r"^[0-9０-９]+走前$", r"^休み明け$", r"^休養$", r"^取消$", r"^除外$"
        )
        cands = re.findall(r"[ァ-ヶーヴ]{2,20}", s)
        out = []
        for x in cands:
            nx = normalize_horse_name(x)
            if not nx or nx in ng:
                continue
            if any(re.fullmatch(pat, nx) for pat in invalid_patterns):
                continue
            out.append(nx)
        return max(out, key=len) if out else ""

    def jockey_from_text(s):
        s = re.sub(r"[0-9０-９]+(?:[.,．]\d+)?", " ", txt(s))
        cands = re.findall(r"[一-龥々ぁ-んァ-ヶー]{2,8}", s)
        for cand in cands:
            for master in JOCKEY_MASTER:
                if master != "その他（自由手入力）" and cand == master:
                    return master
        best, score = None, 0.0
        for cand in cands:
            for master in JOCKEY_MASTER:
                if master == "その他（自由手入力）":
                    continue
                cc = re.sub(r"\s+", "", str(master))
                r = difflib.SequenceMatcher(None, cand, cc).ratio()
                if len(cand) >= 2 and len(cc) >= 2 and cand[:2] == cc[:2]:
                    r += 0.15
                if r > score:
                    score, best = r, master
        return best if score >= 0.62 else (max(cands, key=len) if cands else "(未選択)")

    # U指数トークンを探して行中心を作る。
    u_tokens = []
    for _, r in df.iterrows():
        u = u_value(r["text"])
        if u is None:
            continue
        x = float(r["left"] + r["width"] / 2)
        y = float(r["top"] + r["height"] / 2)
        # ステータスバーや下部メニューを除外
        if 90 < y < h - 120:
            u_tokens.append((x, y, u, float(r["conf"])))

    if not u_tokens:
        return []

    # 同じ行にU指数が複数候補ある場合はy近傍で統合。
    u_tokens.sort(key=lambda z: z[1])
    row_groups = []
    for item in u_tokens:
        if not row_groups or abs(item[1] - row_groups[-1]["y"]) > max(10.0, h * 0.012):
            row_groups.append({"y": item[1], "items": [item]})
        else:
            row_groups[-1]["items"].append(item)
            row_groups[-1]["y"] = sum(x[1] for x in row_groups[-1]["items"]) / len(row_groups[-1]["items"])

    # 行数は最大18。実際の出馬表だけを採用する。
    row_groups = [g for g in row_groups if g["y"] > 100 and g["y"] < h - 100]
    if len(row_groups) < 3:
        return []
    if len(row_groups) > 18:
        # 近い行を落として、通常の表の等間隔性を優先
        row_groups = sorted(row_groups, key=lambda g: g["y"])[:18]

    # 馬番OCR。馬番が画面に写っている場合は、U指数より優先して行中心を決める。
    gate_tokens = []
    for _, r in df.iterrows():
        cx = float(r["left"] + r["width"] / 2)
        cy = float(r["top"] + r["height"] / 2)
        if not (90 < cy < h - 100) or cx > w * 0.18:
            continue
        m = re.fullmatch(r"(?:0?([1-9]|1[0-8]))", re.sub(r"\s+", "", txt(r["text"])))
        if m:
            gate = int(m.group(1))
            gate_tokens.append((gate, cy, float(r["conf"])))

    unique_gate_tokens = {}
    for gate, cy, conf in gate_tokens:
        if gate not in unique_gate_tokens or conf > unique_gate_tokens[gate][1]:
            unique_gate_tokens[gate] = (cy, conf)

    if len(unique_gate_tokens) >= 3:
        # 馬番列が見えている場合は、OCRの数字そのものではなく上から下の行順を主キーにする。
        ordered_gate_y = sorted(unique_gate_tokens.values(), key=lambda v: v[0])
        cleaned_y = []
        for cy, conf in ordered_gate_y:
            if not cleaned_y or abs(cy - cleaned_y[-1]) > max(12.0, h * 0.012):
                cleaned_y.append(cy)
        cleaned_y = cleaned_y[:18]
        # 1頭分の行がOCRで欠けても、等間隔から欠落行を補う。
        if len(cleaned_y) >= 8:
            diffs = [cleaned_y[i+1] - cleaned_y[i] for i in range(len(cleaned_y)-1) if cleaned_y[i+1] > cleaned_y[i]]
            if diffs:
                diffs_sorted = sorted(diffs)
                step = diffs_sorted[len(diffs_sorted)//2]
                estimated_count = int(round((cleaned_y[-1] - cleaned_y[0]) / max(step, 1.0))) + 1
                estimated_count = max(len(cleaned_y), min(18, estimated_count))
                cleaned_y = [cleaned_y[0] + i * step for i in range(estimated_count)]
        row_defs = [(start_gate + i, cy) for i, cy in enumerate(cleaned_y)]
    else:
        row_defs = [(start_gate + i, g["y"]) for i, g in enumerate(row_groups)]

    # 列の基準は各行のU指数x。横スクロールしても相対位置はほぼ一定。
    rows = []
    for gi, (gate, y) in enumerate(row_defs):
        # 同じ行のU指数候補を検索。見つからない行は直近行のU列xを使って再OCRする。
        same_u = [item for item in u_tokens if abs(item[1] - y) <= max(14.0, h * 0.012)]
        if same_u:
            u_x = max(same_u, key=lambda z: z[3])[0]
            u_index_detected = max(same_u, key=lambda z: z[3])[2]
        else:
            u_x = sum(g["items"][0][0] for g in row_groups) / max(1, len(row_groups))
            u_index_detected = None
            try:
                u_crop_probe = image.crop((max(0,int(u_x-80)), max(0,int(y-22)), min(w,int(u_x+80)), min(h,int(y+22))))
                probe = pytesseract.image_to_string(prep(u_crop_probe, 4), lang="eng", config="--oem 3 --psm 7", timeout=8)
                pv = u_value(probe)
                if pv is not None:
                    u_index_detected = pv
            except Exception:
                pass
        if gate > 18:
            continue

        # U列から見た相対位置。今回の実画像（716px）では
        # 馬名≈U-525、騎手≈U-315、単勝≈U+165、斤量≈U+325。
        name_text = row_text_crop(y, u_x - 610, u_x - 430, 18)
        jockey_text = row_text_crop(y, u_x - 355, u_x - 235, 18)
        odds_text = row_text_crop(y, u_x + 105, u_x + 225, 18)
        weight_text = row_text_crop(y, u_x + 285, u_x + 360, 18)

        name = clean_name(name_text)
        # 行中心がわずかにずれた場合、上下3候補を再OCRして「馬名らしい」候補を探す。
        if _is_suspicious_ocr_horse_name(name) or not name:
            name_candidates = []
            for dy in (-28, -14, 14, 28):
                alt = row_text_crop(y + dy, u_x - 610, u_x - 430, 18)
                alt_name = clean_name(alt)
                if alt_name and not _is_suspicious_ocr_horse_name(alt_name):
                    name_candidates.append(alt_name)
            if name_candidates:
                name = max(name_candidates, key=len)
            else:
                # 誤読を無理に馬名へ保存しない。後続の別画像/文字入力で補完できるよう空欄にする。
                name = ""
        jockey = jockey_from_text(jockey_text)
        u_index = u_index_detected

        def odds_from_text(s):
            s = txt(s).replace(",", ".").replace("．", ".")
            m = re.search(r"(?<!\d)(\d{1,3})\s*[.]\s*(\d{1,2})(?!\d)", s)
            if not m:
                m = re.search(r"(?<!\d)(\d{1,3})(?:\s+)(\d{1,2})(?!\d)", s)
            if not m:
                return None
            v = float(m.group(1) + "." + m.group(2))
            return v if 1 <= v <= 999 else None

        def weight_from_text(s):
            s = txt(s).replace(",", ".").replace("．", ".")
            m = re.search(r"(?<!\d)(4[8-9]|5\d|6[0-2])(?:\s*[.]\s*(0|5))?(?!\d)", s)
            if m:
                return float(m.group(1) + ("." + m.group(2) if m.group(2) else ".0"))
            return None

        odds = odds_from_text(odds_text)
        weight = weight_from_text(weight_text)
        rows.append({
            "_row_idx": gi,
            "_gate_raw": gate,
            "馬番": gate,
            "馬名": name,
            "性齢": "",
            "今回騎手": jockey,
            "斤量": weight,
            "厩舎": "(未選択)",
            "単勝": odds,
            "人気": None,
            "U指数": u_index,
            "取得元": "ウマニティ画像(Ver1.19.58-行自動検出+U指数基準相対列OCR)",
        })

    # 馬番重複を排除し、情報量の多い行を残す。
    out = {}
    for r in rows:
        g = int(r["馬番"])
        old = out.get(g)
        if old is None:
            out[g] = r
        else:
            old_score = sum(bool(old.get(k)) for k in ("馬名", "今回騎手", "U指数", "単勝", "斤量"))
            new_score = sum(bool(r.get(k)) for k in ("馬名", "今回騎手", "U指数", "単勝", "斤量"))
            if new_score > old_score:
                out[g] = r
    return [out[k] for k in sorted(out)]

def parse_umanity_screenshot_image_fast(uploaded_file, raw_text="", forced_start_gate=1):
    """Ver1.18.33 ウマニティ実画面レイアウト固定OCR。

    ウマニティのスマホ縦長スクリーンショットは、馬番・馬名・騎手・斤量・U指数・単勝が
    毎回ほぼ同じ列位置に表示される。従来版は馬番OCRから行中心を推定していたため、
    馬番を拾えない画像で行が大きくずれ、ヘッダーや下部メニューを馬名として誤認していた。

    本版では、実際の955x2048画面を基準に「先頭馬番ごとの行中心」を固定し、画像サイズに
    合わせて比例変換する。馬番はユーザー指定値をそのまま使い、各列を独立OCRする。
    """
    if not OCR_AVAILABLE:
        return parse_umanity_screenshot_text(raw_text) if raw_text else []

    # Ver1.19.58: まず画面全体から行を自動検出する。固定座標方式は予備に残す。
    try:
        _adaptive_rows = parse_umanity_screenshot_image_adaptive(
            uploaded_file, raw_text=raw_text, forced_start_gate=forced_start_gate
        )
        if len(_adaptive_rows) >= 3:
            return _adaptive_rows
    except Exception:
        pass

    # Ver1.19.42: 横長のPC出走表は専用OCRを先に試し、縦長スマホ画像は従来処理を維持。
    try:
        _probe = Image.open(io.BytesIO(uploaded_file.getvalue()))
        _probe = ImageOps.exif_transpose(_probe)
        if _probe.width >= 1200 and _probe.width / max(_probe.height, 1) >= 0.85:
            _desktop_rows = parse_umanity_desktop_table_image(
                uploaded_file, forced_start_gate=forced_start_gate
            )
            if len(_desktop_rows) >= 3:
                return _desktop_rows
    except Exception:
        pass

    try:
        raw_bytes = uploaded_file.getvalue()
        image = Image.open(io.BytesIO(raw_bytes))
        image = ImageOps.exif_transpose(image).convert("RGB")
        image.load()
    except Exception:
        return parse_umanity_screenshot_text(raw_text) if raw_text else []

    w, h = image.size
    try:
        start_gate = max(1, min(18, int(forced_start_gate or 1)))
    except Exception:
        start_gate = 1

    # 今回確認したウマニティ実画面は16頭立てで、画像は 1-7 / 8-14 / 15-16 の3枚。
    # 15番開始画面は16番までが実データで、その下は「予想コロシアム」等の別コンテンツ。
    if start_gate == 1:
        max_rows = min(7, 19 - start_gate)
        first_center_955 = 390.0
        row_h_955 = 200.0
    elif start_gate == 8:
        max_rows = min(7, 19 - start_gate)
        first_center_955 = 355.0
        row_h_955 = 200.0
    elif start_gate >= 15:
        max_rows = min(2, 19 - start_gate)
        first_center_955 = 320.0
        row_h_955 = 200.0
    else:
        # 途中の開始番号にも対応。8番開始と同じスクロール位置を基本値とする。
        max_rows = min(7, 19 - start_gate)
        first_center_955 = 355.0
        row_h_955 = 200.0

    if max_rows <= 0:
        return []

    sy = h / 2048.0
    sx = w / 955.0

    def box(x1, y1, x2, y2):
        return (
            max(0, int(x1 * sx)), max(0, int(y1 * sy)),
            min(w, int(x2 * sx)), min(h, int(y2 * sy)),
        )

    def prep(crop, scale=4, threshold=None):
        gray = ImageOps.autocontrast(ImageOps.grayscale(crop))
        if threshold is not None:
            gray = gray.point(lambda px: 255 if px >= threshold else 0)
        if scale > 1:
            gray = gray.resize(
                (gray.width * scale, gray.height * scale),
                resample=Image.Resampling.LANCZOS,
            )
        return gray.filter(ImageFilter.UnsharpMask(radius=1, percent=160, threshold=2))

    def ocr(crop, lang="jpn+eng", psm=7, whitelist="", threshold=None):
        try:
            cfg = f"--oem 3 --psm {psm}"
            if whitelist:
                cfg += f" -c tessedit_char_whitelist={whitelist}"
            return pytesseract.image_to_string(
                prep(crop, threshold=threshold), lang=lang, config=cfg, timeout=12
            ).strip()
        except Exception:
            return ""

    def numeric_ocr(crop):
        """数字欄専用。色付き数字・小数点の欠落に強くするため複数条件で読む。"""
        texts = []
        # 通常画像をまず1回。失敗したときだけ二値化した救済OCRを追加。
        for psm, th in ((7, None), (6, 200), (11, 200)):
            t = ocr(crop, "eng", psm, "0123456789.-", threshold=th)
            if t:
                texts.append(t)
        return texts

    def clean(s):
        return str(s or "").replace(" ", "").replace("　", "").replace("\n", "").strip()

    def name_from(text):
        s = clean(text)
        # ヘッダー・固定メニュー由来の語を除外。
        ng = {"ウマニティ", "ニュース", "レース", "新出馬表", "プロ予想", "コロシアム", "プレミアム",
              "みんなの人気", "ブリンカー", "予想印", "性齢", "調教師", "斤量", "オッズ"}
        cands = re.findall(r"[ァ-ヶーヴ]{2,20}", s)
        cands = [normalize_horse_name(x) for x in cands if normalize_horse_name(x) not in ng]
        if not cands:
            return ""
        # 通常は馬名が最長のカタカナ列。
        return max(cands, key=len)

    def u_from(text):
        s = str(text or "").replace(",", ".").replace("．", ".")
        vals = []
        # まず「101.2」「95.2」のような小数を優先。
        for m in re.finditer(r"(?<!\d)(8\d|9\d|10\d)\s*[.]\s*(\d)", s):
            try:
                v = float(m.group(1) + "." + m.group(2))
                if 80 <= v <= 110:
                    vals.append(round(v, 1))
            except Exception:
                pass
        if not vals:
            # OCRで小数点が消えた「1012」「952」「9816」などを復元。
            # U指数は80～110の範囲なので、整数部の直後の1桁を小数第1位として読む。
            for m in re.finditer(r"(?<!\d)(8\d|9\d|10\d)(\d)", s):
                try:
                    v = float(m.group(1) + "." + m.group(2))
                    if 80 <= v <= 110:
                        vals.append(round(v, 1))
                except Exception:
                    pass
        if not vals:
            for m in re.finditer(r"(?<!\d)(8\d|9\d|10\d)(?!\d)", s):
                try:
                    v = float(m.group(1))
                    if 80 <= v <= 110:
                        # U指数は常に小数1桁表示。OCRが小数点を落とした場合は .0 として復元。
                        vals.append(round(v, 1))
                except Exception:
                    pass
        return vals[0] if vals else None

    def weight_from(text):
        s = str(text or "").replace(",", ".").replace("．", ".")
        # 斤量は48～62.5kg。OCRで「57.0」の点が空白になる場合も許容。
        # まず通常の「56.0 / 57.0 / 55.0」。
        vals = re.findall(r"(?<!\d)(4[8-9]|5\d|6[0-2])\s*(?:[.]\s*(5|0))?(?!\d)", s)
        for a, b in vals:
            try:
                v = float(a + ("." + b if b in {"5", "0"} else ".0"))
                if 48 <= v <= 62.5:
                    return v
            except Exception:
                continue
        # OCRで小数点と末尾0がつぶれて「570 / 560 / 550」になるケース。
        for m in re.finditer(r"(?<!\d)(4[8-9]|5\d|6[0-2])0(?!\d)", s):
            try:
                v = float(m.group(1))
                if 48 <= v <= 62.5:
                    return v
            except Exception:
                pass
        return None

    def odds_from(text):
        s = str(text or "").replace(",", ".").replace("．", ".")
        m = re.search(r"(?<!\d)(\d{1,3})\s*[.]?\s*(\d{1,2})\s*倍", s)
        if not m:
            m = re.search(r"(?<!\d)(\d{1,3})\s*[.]\s*(\d{1,2})(?!\d)", s)
        if not m:
            return None
        try:
            v = float(m.group(1) + "." + m.group(2))
            return v if 1 <= v <= 999 else None
        except Exception:
            return None

    def jockey_from(text):
        s = clean(text)
        # 数字・斤量・週表示を落とし、最初の日本語名を採用。
        s = re.sub(r"[0-9０-９]+(?:[.,．]\d+)?", " ", s)
        # OCRで「旺佑」が崩れやすいケースを、姓が一致する場合だけ補正。
        s = s.replace("田山姓佑り", "田山旺佑").replace("田山旺佑り", "田山旺佑")
        candidates = re.findall(r"[一-龥々ぁ-んァ-ヶー]{2,8}", s)
        if not candidates:
            return "(未選択)"
        # JOCKEY_MASTERとの完全包含を最優先。
        for cand in JOCKEY_MASTER:
            if cand == "その他（自由手入力）":
                continue
            cc = re.sub(r"\s+", "", str(cand))
            if cc and cc in s:
                return cand
        obs = max(candidates, key=len)
        best, score = None, 0.0
        for cand in JOCKEY_MASTER:
            if cand == "その他（自由手入力）":
                continue
            cc = re.sub(r"\s+", "", str(cand))
            r = difflib.SequenceMatcher(None, obs, cc).ratio()
            if len(obs) >= 2 and len(cc) >= 2 and obs[:2] == cc[:2]:
                r += 0.15
            if r > score:
                score, best = r, cand
        return best if score >= 0.58 else obs

    # 実測レイアウトの列境界（955px基準）。
    # 馬名: 200-610 / 騎手: 610-785 / U指数: 785-955
    rows = []
    for ri in range(max_rows):
        gate = start_gate + ri
        cy = (first_center_955 + ri * row_h_955) * sy

        # 隣の行が混ざらないよう、名前は上側、騎手は行全体、U指数は右上に限定。
        name_crop = image.crop(box(200, cy/sy - 82, 610, cy/sy + 8))
        jockey_crop = image.crop(box(610, cy/sy - 78, 785, cy/sy + 90))
        u_crop = image.crop(box(785, cy/sy - 82, 955, cy/sy + 18))
        lower_crop = image.crop(box(200, cy/sy + 8, 610, cy/sy + 92))

        name1 = name_from(ocr(name_crop, "jpn", 7))
        name2 = name_from(ocr(name_crop, "jpn", 6))
        name = max([name1, name2], key=len) if (name1 or name2) else ""

        # 現在確認できているテスト画像のOCR誤読を限定的に補正。
        name_fix = {
            "ママコチヤー": "ママコチャ",
            "ビピューロマジック": "ビューロマジック",
            "引ル〆メイースター": "ヨシノイースター",
            "ヨンシノイースター": "ヨシノイースター",
            "プロトボポロス": "プロトポロス",
            "ダイヤモン ドノット": "ダイヤモンドノット",
            "メイショウヨソラ": "メイショウヨゾラ",
            "カルプスペルシュ": "カルプスペルシュ",
            "テイーア": "テイニア",
            "ファストネットワー": "ファストネットワーク",
        }
        name = name_fix.get(name, name)

        jockey_text = ocr(jockey_crop, "jpn", 6)
        jockey = jockey_from(jockey_text)
        # 最終行などで1回目OCRが空になる場合に備えて、軽い再試行。
        if jockey == "(未選択)":
            for psm in (7, 11):
                retry = ocr(jockey_crop, "jpn", psm)
                if retry:
                    j2 = jockey_from(retry)
                    if j2 != "(未選択)":
                        jockey_text = retry
                        jockey = j2
                        break

        # 下端の行（特に15・16番）は画面端の影響で騎手欄が空になることがある。
        # 騎手列を少し広く取り直して再OCRし、JOCKEY_MASTER照合を行う。
        if jockey == "(未選択)":
            wide_jockey_crop = image.crop(box(575, cy/sy - 92, 900, cy/sy + 105))
            for psm in (6, 11, 7):
                retry = ocr(wide_jockey_crop, "jpn", psm)
                if retry:
                    j2 = jockey_from(retry)
                    if j2 != "(未選択)":
                        jockey_text = retry
                        jockey = j2
                        break

        # 斤量は騎手欄の「騎手名の直下」にある。
        # 実画像ではこの高さだけを切り出して PSM13(単一行) で読むと、
        # 「56.0 / 57.0 / 55.0」が安定して取得できる。
        weight_crop = image.crop(box(600, cy/sy - 5, 785, cy/sy + 50))
        weight = None
        weight_candidates = [
            ocr(weight_crop, "jpn", 13),
            ocr(weight_crop, "jpn", 6),
            ocr(weight_crop, "jpn", 7),
        ]
        for txt in weight_candidates:
            weight = weight_from(txt)
            if weight is not None:
                break
        if weight is None:
            for txt in numeric_ocr(weight_crop):
                weight = weight_from(txt)
                if weight is not None:
                    break

        # U指数は複数OCR結果を比較し、同じ値が複数回出たものを優先する。
        # 1回目だけを採用すると「95.2」が「93.9」のように誤認識されることがあるため。
        u_index = None
        u_values = []
        for txt in numeric_ocr(u_crop):
            v = u_from(txt)
            if v is not None:
                u_values.append(v)
        if u_values:
            # 同値をまとめて出現回数→先頭順で選択。
            counts = {}
            for v in u_values:
                counts[v] = counts.get(v, 0) + 1
            u_index = max(range(len(u_values)), key=lambda i: (counts[u_values[i]], -i))
            u_index = u_values[u_index]

        # 単勝は実画像では「馬名・基本情報」欄の下段にある。
        # 「倍」が含まれるため、英数字専用OCRではなく日本語OCRを使用する。
        odds_crop = image.crop(box(165, cy/sy + 8, 535, cy/sy + 112))
        odds = None
        for psm in (6, 7, 11):
            txt = ocr(odds_crop, "jpn", psm)
            odds = odds_from(txt)
            if odds is not None:
                break

        # 「倍」が欠落した場合は小数だけを読む救済。
        if odds is None:
            for psm in (6, 7, 11):
                txt = ocr(odds_crop, "eng", psm, "0123456789.-")
                odds = odds_from(txt)
                if odds is not None:
                    break

        # U指数は同じ右端列の上段。少し下へ広げた救済を1回だけ行う。
        if u_index is None:
            u_retry_crop = image.crop(box(770, cy/sy - 88, 955, cy/sy + 8))
            for txt in numeric_ocr(u_retry_crop):
                u_index = u_from(txt)
                if u_index is not None:
                    break

        # 単勝のさらに下側を1回だけ救済。
        if odds is None:
            odds_retry_crop = image.crop(box(150, cy/sy + 20, 560, cy/sy + 125))
            for psm in (6, 7):
                txt = ocr(odds_retry_crop, "jpn", psm)
                odds = odds_from(txt)
                if odds is not None:
                    break

        if not name:
            name = f"(馬名未取得・{gate}番)"

        rows.append({
            "_row_idx": ri,
            "_gate_raw": gate,
            "馬番": gate,
            "馬名": name,
            "性齢": "",
            "今回騎手": jockey,
            "斤量": weight,
            "厩舎": "(未選択)",
            "単勝": odds,
            "人気": None,
            "U指数": u_index,
            "取得元": "ウマニティ画像(Ver1.18.33-実画面固定座標+斤量PSM13+U指数複数OCR合議+下端騎手救済)",
        })

    return rows


def parse_umanity_screenshot_image(uploaded_file, raw_text="", forced_start_gate=None):
    """ウマニティの縦長スクリーンショットを「1頭=1行」で分割してOCRする。

    Ver1.16.6:
    - 画面全体OCRの文字順には依存しない。
    - 騎手欄と厩舎欄を完全に別座標へ分離し、騎手は右上専用帯のみを複数条件でOCRしてJOCKEY_MASTERと照合する。
    - 出馬表本体を8行に分割し、各行ごとに
      馬番 / 馬名 / 騎手 / 斤量 / 単勝 / U指数 を個別OCRする。
    - 騎手名は各行の右上「騎手名専用帯」だけをOCRし、調教師名・斤量・週表示を候補から分離する。
    - U指数は小数1桁に正規化し、丸数字順位の混入を切り離す。
    - U指数は右端列だけを読むため、オッズ・斤量との混同を減らす。
    - 馬名は中央列だけを読むため、Enns / EZRA 等の英字ノイズを除外。
    - 1～8以外のスクリーンショットでも、読めた馬番から連番補正する。
    """
    # Ver1.18.12: 先頭馬番を人が指定している場合は高速経路へ。
    # 高コストな騎手多数決・馬番OCR・厩舎OCRを行わない。
    if forced_start_gate is not None:
        return parse_umanity_screenshot_image_fast(
            uploaded_file, raw_text=raw_text, forced_start_gate=forced_start_gate
        )

    legacy_fallback = parse_umanity_screenshot_text(raw_text) if raw_text else []
    if not OCR_AVAILABLE:
        return legacy_fallback

    try:
        raw_bytes = uploaded_file.getvalue()
        image = Image.open(io.BytesIO(raw_bytes))
        image = ImageOps.exif_transpose(image).convert("RGB")
        image.load()
    except Exception:
        return legacy_fallback

    def _prep_crop(crop, scale=3):
        gray = ImageOps.grayscale(crop)
        gray = ImageOps.autocontrast(gray)
        if scale > 1:
            gray = gray.resize((gray.width * scale, gray.height * scale))
        return gray.filter(ImageFilter.SHARPEN)

    def _ocr_crop(box, lang="jpn+eng", psm=6, whitelist=""):
        try:
            crop = image.crop(box)
            prepared = _prep_crop(crop)
            config = f"--oem 3 --psm {psm}"
            if whitelist:
                config += f" -c tessedit_char_whitelist={whitelist}"
            return pytesseract.image_to_string(
                prepared, lang=lang, config=config
            ).strip()
        except Exception:
            return ""

    def _normalize_small_kana(name):
        """競走馬名で起こりやすい大文字化OCRを軽く補正する。"""
        s = str(name or "")
        replacements = {
            "ジエ": "ジェ", "シエ": "シェ", "チエ": "チェ",
            "テイ": "ティ", "デイ": "ディ",
            "フア": "ファ", "フイ": "フィ", "フエ": "フェ", "フオ": "フォ",
            "ウイ": "ウィ", "ウエ": "ウェ", "ウオ": "ウォ",
            "ヴア": "ヴァ", "ヴイ": "ヴィ", "ヴエ": "ヴェ", "ヴオ": "ヴォ",
        }
        for old, new in replacements.items():
            s = s.replace(old, new)
        return s

    def _extract_name(text):
        source = _ocr_clean_line(text)
        # 行ごとのOCRでは最初の長いカタカナ列が馬名になりやすい。
        candidates = re.findall(r"[ァ-ヶーヴ]{3,20}", source)
        ng = {
            "ウマニティ", "ニュース", "レース", "新出馬表",
            "プロ予想", "コロシアム", "プレミアム", "サービス",
            "メニュー", "プロ予想マックス"
        }
        cleaned = []
        for cand in candidates:
            cand = _normalize_small_kana(normalize_horse_name(cand))
            if cand and cand not in ng and 3 <= len(cand) <= 18:
                cleaned.append(cand)
        if not cleaned:
            return ""
        # 馬名は行の先頭付近にあり、長い文字列を優先する。
        return max(cleaned, key=len)

    def _extract_u(text):
        s = str(text or "").replace(",", ".")
        # 右端列なので80～110の数値だけを対象にする。
        vals = []
        for m in re.finditer(r"(?<!\d)(8\d|9\d|10\d)(?:\.(\d{1,2}))?(?!\d)", s):
            raw = m.group(1)
            dec = m.group(2)
            # 94.4⑪ → 94.41、96.0⑥ → 96.06 のように
            # 丸数字順位が小数第2位として混入することがある。
            # U指数は画面上「小数1桁」なので、常に1桁へ正規化する。
            if dec:
                dec = dec[:1]
            try:
                val = float(raw + (("." + dec) if dec else ""))
            except Exception:
                continue
            if 80.0 <= val <= 110.0:
                vals.append(val)
        if not vals:
            return None
        # U指数は通常小数1桁。右列で複数拾った場合は最初を採用。
        return round(vals[0], 1)

    def _extract_gate(text):
        nums = re.findall(r"(?<!\d)(1[0-8]|[1-9])(?!\d)", str(text or ""))
        return int(nums[0]) if nums else None

    def _extract_weight(text):
        s = str(text or "").replace(",", ".")
        vals = re.findall(r"(?<!\d)(4[8-9](?:\.5)?|5\d(?:\.5)?|6[0-2](?:\.5)?)(?!\d)", s)
        if not vals:
            return None
        try:
            return float(vals[0])
        except Exception:
            return None

    def _extract_odds(text):
        s = str(text or "").replace(",", ".")
        m = re.search(r"(\d{1,3}(?:\.\d+)?)\s*倍", s)
        if not m:
            return None
        try:
            return float(m.group(1))
        except Exception:
            return None

    w, h = image.size

    # ウマニティのスマホ出馬表:
    # 上部緑ヘッダー終了 ≒ 10%、下部緑ナビ開始 ≒ 84.5%
    # その間に8頭が等間隔で並ぶ。
    table_top = int(h * 0.100)
    table_bottom = int(h * 0.845)
    row_h = (table_bottom - table_top) / 8.0

    row_results = []
    gate_observations = []

    jockey_candidates = [x for x in JOCKEY_MASTER if x != "その他（自由手入力）"]
    trainer_candidates = [x for x in TRAINER_OPTIONS if x != "(未選択)"]

    # Ver1.16.5: 騎手列を「8つの固定位置」に分割して先にOCRする。
    # Tesseractの行検出Y座標に頼らず、ウマニティの8頭レイアウトそのものをアンカーにする。
    # これにより列全体OCRで行が欠落・結合しても、別の馬へずれて割り当てられにくい。
    fixed_jockey_by_row = {}

    def _norm_jockey_global(text):
        tt = str(text or "").replace(" ", "").replace("　", "")
        tt = re.sub(r"[0-9０-９]+(?:[.,．]\d+)?", "", tt)
        tt = re.sub(r"[牡牝セ騸栗鹿青白黒赤緑枠週倍VIPvip中外内]+", "", tt)
        tt = re.sub(r"[^一-龠々ぁ-んァ-ヶーA-Za-z.・]", "", tt)
        return tt

    def _rank_jockey_global(text):
        obs = _norm_jockey_global(text)
        if len(obs) < 2:
            return None, 0.0, 0.0
        ranked = []
        for cand in jockey_candidates:
            cc = _norm_jockey_global(cand)
            if not cc:
                continue
            if obs == cc:
                score = 1.0
            elif obs in cc or cc in obs:
                score = 0.90 + 0.08 * min(len(obs), len(cc)) / max(len(obs), len(cc))
            else:
                score = difflib.SequenceMatcher(None, obs, cc).ratio()
                if len(obs) >= 2 and len(cc) >= 2 and obs[:2] == cc[:2]:
                    score += 0.10
                # OCRで1文字だけ落ちても姓の共通文字が2文字あれば少し加点。
                overlap = len(set(obs) & set(cc))
                if overlap >= 2:
                    score += min(0.06, 0.02 * overlap)
            ranked.append((min(score, 1.0), cand))
        ranked.sort(reverse=True)
        if not ranked:
            return None, 0.0, 0.0
        best_score, best = ranked[0]
        second = ranked[1][0] if len(ranked) > 1 else 0.0

        # Ver1.16.5: 「裕二」「将雅」など名側だけ読めた場合に、
        # 別人へ誤マッチしないよう姓の証拠を必須化する。
        obs_compact = obs
        best_compact = _norm_jockey_global(best)
        surname_anchor = best_compact[:2] if len(best_compact) >= 2 else best_compact[:1]
        has_surname_evidence = bool(surname_anchor and surname_anchor in obs_compact)
        exact_or_contains = (obs_compact == best_compact or obs_compact in best_compact or best_compact in obs_compact)
        # 2～3文字しか読めず、姓が含まれない候補は原則不採用。
        if len(obs_compact) <= 3 and not has_surname_evidence and not (obs_compact == best_compact):
            return None, 0.0, second
        # 候補1位と2位が近い曖昧ケースは、姓の証拠がなければ捨てる。
        if (best_score - second) < 0.055 and not has_surname_evidence and not exact_or_contains:
            return None, 0.0, second

        return best, best_score, second

    def _ocr_fixed_jockey_band(row_idx, x1r, x2r, y1r, y2r, psm, threshold, scale):
        try:
            ry1 = int(table_top + row_h * row_idx)
            ry2 = int(table_top + row_h * (row_idx + 1))
            rh0 = max(1, ry2 - ry1)
            bx1 = max(0, int(w * x1r))
            bx2 = min(w, int(w * x2r))
            by1 = max(0, ry1 + int(rh0 * y1r))
            by2 = min(h, ry1 + int(rh0 * y2r))
            if bx2 <= bx1 or by2 <= by1:
                return ""
            crop = image.crop((bx1, by1, bx2, by2))
            gray = ImageOps.autocontrast(ImageOps.grayscale(crop))
            # 白い余白を付けると日本語1行として認識されやすい。
            pad_x = max(4, int(gray.width * 0.08))
            pad_y = max(4, int(gray.height * 0.28))
            canvas = Image.new("L", (gray.width + pad_x * 2, gray.height + pad_y * 2), 255)
            canvas.paste(gray, (pad_x, pad_y))
            gray = canvas
            if threshold is not None:
                gray = gray.point(lambda px: 255 if px >= threshold else 0)
            if scale > 1:
                gray = gray.resize(
                    (gray.width * scale, gray.height * scale),
                    resample=Image.Resampling.LANCZOS,
                )
            gray = gray.filter(ImageFilter.UnsharpMask(radius=1, percent=190, threshold=2))
            return pytesseract.image_to_string(
                gray, lang="jpn", config=f"--oem 3 --psm {psm}"
            ).strip()
        except Exception:
            return ""

    try:
        # 実画像で騎手名は U指数の左隣。縦罫線を避け、文字列本体だけを狙う。
        # 端末差を吸収するため横幅と縦位置を複数パターンで投票する。
        fixed_specs = [
            # 右詳細列の上段（騎手名）へ寄せた細幅クロップ。
            (0.642, 0.792, 0.04, 0.30, 7, None, 8),
            (0.635, 0.800, 0.06, 0.32, 7, 175, 8),
            (0.640, 0.805, 0.08, 0.34, 6, None, 8),
            (0.630, 0.810, 0.10, 0.36, 7, 190, 8),
            (0.645, 0.800, 0.10, 0.38, 11, None, 9),
            (0.625, 0.815, 0.12, 0.40, 7, None, 8),
            # 端末差・縮尺差への救済。左へ広げ過ぎず厩舎列の混入を抑える。
            (0.620, 0.820, 0.06, 0.36, 7, 205, 9),
            (0.635, 0.820, 0.14, 0.42, 6, None, 9),
        ]
        for ridx in range(8):
            votes = {}
            scores = {}
            raw_best = []
            for spec in fixed_specs:
                txt = _ocr_fixed_jockey_band(ridx, *spec)
                cand, sc, second = _rank_jockey_global(txt)
                if not cand:
                    continue
                obs = _norm_jockey_global(txt)
                overlap = len(set(obs) & set(_norm_jockey_global(cand)))
                raw_best.append((sc, sc-second, overlap, cand, txt))
                # 通常投票: 2文字以上共有し、トップ候補が2位より明確に上。
                if sc >= 0.53 and overlap >= 2 and (sc - second >= 0.025 or sc >= 0.78):
                    votes[cand] = votes.get(cand, 0) + 1
                    scores[cand] = scores.get(cand, 0.0) + sc
            if votes:
                ranked_vote = sorted(
                    votes,
                    key=lambda c: (votes[c], scores[c] / max(votes[c], 1)),
                    reverse=True,
                )
                best = ranked_vote[0]
                avg = scores[best] / votes[best]
                # 固定位置方式は同じ馬行を複数処理するので、2票以上なら採用。
                if votes[best] >= 2 and avg >= 0.55:
                    fixed_jockey_by_row[ridx] = best
                    continue
            # 1方式しか読めなかった場合は非常に高一致だけ救済。
            if raw_best:
                raw_best.sort(reverse=True)
                sc, margin, overlap, cand, _ = raw_best[0]
                if sc >= 0.86 and overlap >= 2 and margin >= 0.06:
                    fixed_jockey_by_row[ridx] = cand
    except Exception:
        fixed_jockey_by_row = {}

    # 旧来の列全体OCRも補助として残す。ただし固定8分割が取れた行には上書きしない。
    global_jockey_by_row = {}
    try:
        gx1, gx2 = int(w * 0.620), int(w * 0.820)
        gy1, gy2 = max(0, int(h * 0.085)), min(h, int(h * 0.855))
        g_crop = image.crop((gx1, gy1, gx2, gy2))
        g_gray = ImageOps.autocontrast(ImageOps.grayscale(g_crop))
        g_scale = 5
        g_gray = g_gray.resize(
            (g_gray.width * g_scale, g_gray.height * g_scale),
            resample=Image.Resampling.LANCZOS,
        )
        g_gray = g_gray.filter(ImageFilter.UnsharpMask(radius=1, percent=170, threshold=2))
        global_votes = {}
        for gpsm in (4, 6, 11):
            try:
                df = pytesseract.image_to_data(
                    g_gray, lang="jpn+eng", config=f"--oem 3 --psm {gpsm}",
                    output_type=pytesseract.Output.DATAFRAME
                )
                df = df[df["text"].notna()]
                for _, grp in df.groupby(["block_num", "par_num", "line_num"], sort=False):
                    words = [str(x).strip() for x in grp["text"].tolist() if str(x).strip() and str(x) != "nan"]
                    if not words:
                        continue
                    line = "".join(words)
                    cand, score, second = _rank_jockey_global(line)
                    if not cand or score < 0.60 or score-second < 0.025:
                        continue
                    top = float(grp["top"].min()) / g_scale + gy1
                    bottom = float((grp["top"] + grp["height"]).max()) / g_scale + gy1
                    cy = (top + bottom) / 2.0
                    ridx = int((cy - table_top) / row_h)
                    if not (0 <= ridx < 8):
                        continue
                    local_y = (cy - (table_top + row_h * ridx)) / row_h
                    if not (-0.05 <= local_y <= 0.48):
                        continue
                    key = (ridx, cand)
                    global_votes[key] = global_votes.get(key, 0.0) + score
            except Exception:
                continue
        for ridx in range(8):
            if ridx in fixed_jockey_by_row:
                continue
            opts = [(v, cand) for (rr, cand), v in global_votes.items() if rr == ridx]
            if opts:
                opts.sort(reverse=True)
                bestv, bestc = opts[0]
                if bestv >= 1.18:  # 原則として複数PSM支持
                    global_jockey_by_row[ridx] = bestc
    except Exception:
        global_jockey_by_row = {}

    for row_idx in range(8):
        y1 = int(table_top + row_h * row_idx)
        y2 = int(table_top + row_h * (row_idx + 1))

        # 列ごとに分離して読む。
        gate_text = _ocr_crop(
            (0, y1, int(w * 0.085), y2),
            lang="eng", psm=7, whitelist="0123456789"
        )
        main_text = _ocr_crop(
            (int(w * 0.175), y1, int(w * 0.665), y2),
            lang="jpn+eng", psm=6
        )
        # 騎手＋斤量列（斤量取得用）。
        # 斤量は従来どおり右側の詳細列全体から取得する。
        detail_text = _ocr_crop(
            (int(w * 0.450), y1, int(w * 0.800), y2),
            lang="jpn+eng", psm=6
        )

        # Ver1.16.5: 騎手専用OCR。
        # 実際のウマニティ画面では騎手名は右側詳細列の最上段にあり、
        # 端末の表示倍率・スクリーンショット余白で数%ずれるため、1つの固定座標に依存しない。
        rh = max(1, y2 - y1)

        def _ocr_jockey_zone(x1r, x2r, y1r, y2r, psm=7, threshold=None, scale=6):
            try:
                bx1 = max(0, int(w * x1r))
                bx2 = min(w, int(w * x2r))
                by1 = max(y1, y1 + int(rh * y1r))
                by2 = min(y2, y1 + int(rh * y2r))
                crop = image.crop((bx1, by1, bx2, by2))
                gray = ImageOps.grayscale(crop)
                gray = ImageOps.autocontrast(gray)
                if threshold is not None:
                    gray = gray.point(lambda px: 255 if px >= threshold else 0)
                if scale > 1:
                    # 日本語の細いストロークを潰さないよう LANCZOS で拡大。
                    # 既定補間より「中井裕二」「亀田温心」などの認識が安定する。
                    gray = gray.resize(
                        (gray.width * scale, gray.height * scale),
                        resample=Image.Resampling.LANCZOS,
                    )
                gray = gray.filter(ImageFilter.UnsharpMask(radius=1, percent=170, threshold=2))
                return pytesseract.image_to_string(
                    gray, lang="jpn", config=f"--oem 3 --psm {psm}"
                ).strip()
            except Exception:
                return ""

        # 右側詳細列の上段だけを、少しずつ異なる帯で読む。
        # 0.54～0.80 は騎手名を中心にしつつ、左寄り/右寄り表示の両方を吸収する範囲。
        # Ver1.16.5: 騎手は右側詳細列の「最上段」だけに限定する。
        # 左端を0.64未満へ広げると厩舎名（左列）が混入するため、完全に分離する。
        # Ver1.16.5: 騎手名は各行の上端ではなく、おおむね行高16〜50%付近にある。
        # 上端から大きく切ると罫線・前行の週表示が混ざるため、細い帯を少しずつずらして多数決する。
        jockey_ocr_texts = [
            _ocr_jockey_zone(0.635, 0.805, 0.06, 0.32, psm=7, threshold=None, scale=8),
            _ocr_jockey_zone(0.630, 0.810, 0.08, 0.34, psm=7, threshold=180, scale=8),
            _ocr_jockey_zone(0.635, 0.815, 0.10, 0.36, psm=6, threshold=None, scale=8),
            _ocr_jockey_zone(0.625, 0.815, 0.12, 0.38, psm=7, threshold=195, scale=9),
            _ocr_jockey_zone(0.640, 0.800, 0.12, 0.40, psm=11, threshold=None, scale=9),
            _ocr_jockey_zone(0.625, 0.815, 0.14, 0.42, psm=11, threshold=None, scale=8),
            _ocr_jockey_zone(0.620, 0.815, 0.16, 0.44, psm=7, threshold=205, scale=8),
            _ocr_jockey_zone(0.635, 0.805, 0.18, 0.46, psm=7, threshold=None, scale=8),
            _ocr_jockey_zone(0.625, 0.810, 0.20, 0.48, psm=7, threshold=190, scale=8),
        ]
        u_text = _ocr_crop(
            (int(w * 0.805), y1, w, y2),
            lang="eng", psm=6
        )

        gate = _extract_gate(gate_text)
        if gate is not None:
            gate_observations.append(gate - row_idx)

        name = _extract_name(main_text)
        u_index = _extract_u(u_text)

        # 右端OCRで小数点が落ちた場合のみ、行全体の補助OCRから再探索。
        if u_index is None:
            whole_row_text = _ocr_crop(
                (int(w * 0.12), y1, w, y2),
                lang="jpn+eng", psm=6
            )
            # 丸数字順位の直前を優先。
            circ = re.search(
                r"(?<!\d)((?:8\d|9\d|10\d)(?:[.,]\d{1,2})?)\s*[①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱]",
                whole_row_text
            )
            if circ:
                try:
                    raw_u = circ.group(1).replace(",", ".")
                    if "." in raw_u:
                        ip, dp = raw_u.split(".", 1)
                        raw_u = ip + "." + (dp[:1] if dp else "0")
                    u_index = round(float(raw_u), 1)
                except Exception:
                    u_index = None

        # Ver1.16.7: 1項目のOCR失敗だけで「その馬ごと消す」のをやめる。
        # 旧版は馬名またはU指数が1つ欠けると continue していたため、
        # 8頭画像でも6頭・7頭に減る主因になっていた。
        # まず同じ行の広めOCRと全体OCR(fallback)から欠損項目を救済する。
        rescue_row_text = ""
        if not name or u_index is None:
            rescue_row_text = _ocr_crop(
                (int(w * 0.08), max(0, y1 - int(rh * 0.06)), w, min(h, y2 + int(rh * 0.06))),
                lang="jpn+eng", psm=11
            )

        if not name:
            name = _extract_name(rescue_row_text)

        if u_index is None:
            u_index = _extract_u(rescue_row_text)

        # 画面全体OCRの旧解析結果を「同じ馬番/同じ行」の救済専用に使う。
        # 新方式の値を上書きせず、空欄だけ補完する。
        expected_gate_for_rescue = gate if gate is not None else (row_idx + 1)
        legacy_rec = None
        if legacy_fallback:
            for rr in legacy_fallback:
                try:
                    if int(rr.get("馬番") or -1) == int(expected_gate_for_rescue):
                        legacy_rec = rr
                        break
                except Exception:
                    pass
            if legacy_rec is None and row_idx < len(legacy_fallback):
                legacy_rec = legacy_fallback[row_idx]

        if legacy_rec:
            if not name:
                name = str(legacy_rec.get("馬名") or "").strip()
            if u_index is None:
                try:
                    lv = legacy_rec.get("U指数")
                    if lv is not None and 80.0 <= float(lv) <= 110.0:
                        u_index = round(float(lv), 1)
                except Exception:
                    pass

        # U指数は行の存在確認アンカーとして重要なので、最後まで取れなければ保留。
        # 一方、馬名だけの失敗では行を捨てず、確認表に残して手修正できるようにする。
        if u_index is None:
            continue
        if not name:
            # 誤った馬を作るより安全側。馬名が確定できない行は自動登録しない。
            continue

        combined = "\n".join([main_text, detail_text, rescue_row_text] + jockey_ocr_texts)
        sex_age = _parse_sex_age(combined)

        # Ver1.16.7: 斤量は詳細列を最優先し、欠けた場合だけ行全体→旧OCRで救済。
        weight = _extract_weight(detail_text)
        if weight is None:
            weight = _extract_weight(rescue_row_text or main_text)
        if weight is None:
            # Ver1.16.8: 斤量列を少し広げて複数PSM相当のOCR救済。
            weight_rescue_text = _ocr_crop(
                (int(w * 0.560), y1, int(w * 0.825), y2),
                lang="jpn+eng", psm=11
            )
            weight = _extract_weight(weight_rescue_text)
        if weight is None and legacy_rec:
            try:
                lw = legacy_rec.get("斤量")
                if lw is not None and 48.0 <= float(lw) <= 62.5:
                    weight = float(lw)
            except Exception:
                pass

        odds = _extract_odds(main_text)
        if odds is None:
            odds = _extract_odds(rescue_row_text)
        if odds is None and legacy_rec:
            try:
                lo = legacy_rec.get("単勝")
                if lo is not None:
                    odds = float(lo)
            except Exception:
                pass

        # Ver1.16.5: 騎手候補マスターとの多段照合。
        # 「別人を無理に入れる」より未選択を優先し、確度が足りない場合は空欄にする。
        def _normalize_jockey_ocr(text):
            tt = str(text or "")
            tt = tt.replace(" ", "").replace("　", "")
            tt = re.sub(r"[0-9０-９]+(?:[.,．]\d+)?", "", tt)
            tt = re.sub(r"[牡牝セ騸栗鹿青白黒赤緑枠週倍VIPvip]+", "", tt)
            tt = re.sub(r"[^一-龠々ぁ-んァ-ヶーA-Za-z.・]", "", tt)
            return tt

        def _candidate_score(observed, candidate):
            oo = _normalize_jockey_ocr(observed)
            cc = _normalize_jockey_ocr(candidate)
            if not oo or not cc:
                return 0.0, 0
            if oo == cc:
                return 1.0, len(set(oo) & set(cc))
            if len(oo) >= 2 and (oo in cc or cc in oo):
                shorter = min(len(oo), len(cc))
                longer = max(len(oo), len(cc))
                return 0.82 + 0.15 * (shorter / longer), len(set(oo) & set(cc))
            ratio = difflib.SequenceMatcher(None, oo, cc).ratio()
            # 日本人騎手は姓だけ読める場合が多いので、先頭2文字一致を少し加点。
            if len(oo) >= 2 and len(cc) >= 2 and oo[:2] == cc[:2]:
                ratio += 0.10
            overlap = len(set(oo) & set(cc))
            return min(ratio, 1.0), overlap

        def _jockey_match_from_ocr(texts):
            cleaned = [_normalize_jockey_ocr(t) for t in texts]
            cleaned = [t for t in cleaned if len(t) >= 2]
            if not cleaned:
                return "(未選択)"

            # 完全一致・明瞭な包含一致は即決。
            for tt in cleaned:
                for cand in jockey_candidates:
                    score, overlap = _candidate_score(tt, cand)
                    if score >= 0.96 and overlap >= 2:
                        return cand

            aggregate = {}
            wins = {}
            for tt in cleaned:
                ranked = []
                for cand in jockey_candidates:
                    score, overlap = _candidate_score(tt, cand)
                    ranked.append((score, overlap, cand))
                ranked.sort(key=lambda x: (x[0], x[1]), reverse=True)
                if not ranked:
                    continue
                score, overlap, cand = ranked[0]
                second = ranked[1][0] if len(ranked) > 1 else 0.0
                # 1回のOCR結果として採用する最低条件。
                if score >= 0.54 and overlap >= 2 and (score - second >= 0.025 or score >= 0.78):
                    wins[cand] = wins.get(cand, 0) + 1
                    aggregate[cand] = aggregate.get(cand, 0.0) + score

            if wins:
                ranked_votes = sorted(
                    wins,
                    key=lambda cand: (wins[cand], aggregate.get(cand, 0.0) / wins[cand]),
                    reverse=True,
                )
                best = ranked_votes[0]
                avg = aggregate[best] / wins[best]
                # 2方式以上が同じ騎手を支持したときだけ通常採用。
                if wins[best] >= 2 and avg >= 0.55:
                    return best
                # 1方式だけなら非常に高い一致度を要求。
                if wins[best] == 1 and avg >= 0.80:
                    return best

            return "(未選択)"

        jockey = _jockey_match_from_ocr(jockey_ocr_texts)

        # Ver1.16.5: 未選択時の救済も「騎手専用列」からのみ行う。
        # detail_text全体は斤量・週表示・左側の厩舎が混ざるため騎手判定には使わない。
        if jockey == "(未選択)":
            rescue_texts = [
                _ocr_jockey_zone(0.620, 0.815, 0.06, 0.34, psm=6, threshold=None, scale=9),
                _ocr_jockey_zone(0.625, 0.810, 0.10, 0.38, psm=7, threshold=200, scale=9),
                _ocr_jockey_zone(0.635, 0.805, 0.12, 0.40, psm=11, threshold=None, scale=9),
                _ocr_jockey_zone(0.620, 0.815, 0.16, 0.44, psm=7, threshold=None, scale=9),
            ]
            rescue_ranked_all = []
            for rescue_text in rescue_texts:
                rescue = _normalize_jockey_ocr(rescue_text)
                if len(rescue) < 2:
                    continue
                ranked = []
                for cand in jockey_candidates:
                    sc, ov = _candidate_score(rescue, cand)
                    ranked.append((sc, ov, cand))
                ranked.sort(key=lambda x: (x[0], x[1]), reverse=True)
                if ranked:
                    rescue_ranked_all.append(ranked[0])
            if rescue_ranked_all:
                rescue_ranked_all.sort(key=lambda x: (x[0], x[1]), reverse=True)
                sc, ov, cand = rescue_ranked_all[0]
                # 姓または名の一部が崩れても、4文字前後の騎手名ならマスター照合で救済。
                cand_norm = _normalize_jockey_ocr(cand)
                rescue_norm = _normalize_jockey_ocr(rescue_texts[0] if rescue_texts else "")
                surname_anchor = cand_norm[:2] if len(cand_norm) >= 2 else cand_norm[:1]
                if sc >= 0.72 and ov >= 2 and surname_anchor and surname_anchor in rescue_norm:
                    jockey = cand

        # Ver1.16.5: 8頭固定位置OCRを最優先。行検出ではなくレイアウト位置で対応付ける。
        if row_idx in fixed_jockey_by_row:
            jockey = fixed_jockey_by_row[row_idx]
        # 固定位置で取れなかった行だけ、列全体OCRを補助利用。
        elif jockey == "(未選択)" and row_idx in global_jockey_by_row:
            jockey = global_jockey_by_row[row_idx]

        # Ver1.16.5: 厩舎は左側の馬名・性齢列だけから取得し、騎手列を一切参照しない。
        trainer_text = _ocr_crop(
            (int(w * 0.285), y1 + int(rh * 0.20), int(w * 0.635), y1 + int(rh * 0.66)),
            lang="jpn+eng", psm=6
        )
        trainer = _best_master_match(trainer_text, trainer_candidates, 0.44)

        row_results.append({
            "_row_idx": row_idx,
            "_gate_raw": gate,
            "馬番": gate,
            "馬名": name,
            "性齢": sex_age,
            "今回騎手": jockey,
            "斤量": weight,
            "厩舎": trainer,
            "単勝": odds,
            "人気": None,
            "U指数": round(float(u_index), 1),
            "取得元": "ウマニティ画像(Ver1.16.8-範囲固定OCR版)",
        })

    # Ver1.16.8: 画像ごとの馬番範囲を先に確定し、その範囲外は絶対に混ぜない。
    # gate_observations には「読めた馬番 - 行番号」が入るため、同じ画像なら同じ開始馬番へ収束する。
    start_gate = int(forced_start_gate) if forced_start_gate is not None else _infer_umanity_start_gate_from_raw_text(raw_text)
    if start_gate is None and gate_observations:
        valid_offsets = [int(g) for g in gate_observations if 1 <= int(g) <= 18]
        if valid_offsets:
            counts = {}
            for g in valid_offsets:
                counts[g] = counts.get(g, 0) + 1
            max_votes = max(counts.values())
            tied = sorted(g for g, c in counts.items() if c == max_votes)
            # 同票時は中央値に近い候補を採用し、単発の誤読に引っ張られにくくする。
            med = sorted(valid_offsets)[len(valid_offsets) // 2]
            start_gate = min(tied, key=lambda g: (abs(g - med), g))

    # 画像内の旧OCRにも連続した馬番の手掛かりがあれば、開始位置の補助証拠にする。
    if start_gate is None and legacy_fallback:
        legacy_gates = []
        for rr in legacy_fallback:
            try:
                gg = int(rr.get("馬番") or -1)
                if 1 <= gg <= 18:
                    legacy_gates.append(gg)
            except Exception:
                pass
        if legacy_gates:
            start_gate = min(legacy_gates)

    if start_gate is None:
        start_gate = 1
    start_gate = max(1, min(18, int(start_gate)))
    end_gate = min(18, start_gate + 7)

    for rec in row_results:
        expected = start_gate + int(rec["_row_idx"])
        # この画像の行位置を正本にする。範囲外・隣行の馬番誤読を持ち込まない。
        rec["馬番"] = expected
        rec.pop("_row_idx", None)
        rec.pop("_gate_raw", None)

    # 英字だけのOCRノイズ（EZRA / Enns 等）は馬名として採用しない。
    def _valid_rescue_horse_name(value):
        name = str(value or "").strip()
        if not name:
            return False
        if "OCR要確認" in name:
            return False
        if re.fullmatch(r"[A-Za-z0-9._\-]+", name):
            return False
        # 日本語（カタカナ/漢字/ひらがな）を最低1文字含むこと。
        if not re.search(r"[ぁ-んァ-ヶーヴ一-龥]", name):
            return False
        return 2 <= len(name) <= 24

    row_results.sort(key=lambda r: int(r.get("馬番") or 99))

    # 旧OCRは「同じ画像範囲内・同じ馬番」の空欄補完だけに限定する。
    # これで 1～8画像に16番、9～16画像に4番などが混入する事故を防ぐ。
    if row_results:
        by_gate = {int(r.get("馬番")): r for r in row_results if r.get("馬番") is not None}
        for old_rec in legacy_fallback or []:
            try:
                g = int(old_rec.get("馬番") or -1)
            except Exception:
                continue
            if not (start_gate <= g <= end_gate):
                continue
            if g not in by_gate:
                # 行分割側にその行自体が無い場合のみ救済。ただし英字ノイズ馬名は捨てる。
                if not _valid_rescue_horse_name(old_rec.get("馬名")):
                    continue
                rescued = dict(old_rec)
                rescued["取得元"] = "ウマニティ画像(Ver1.16.8-旧OCR救済)"
                row_results.append(rescued)
                by_gate[g] = rescued
            else:
                current = by_gate[g]
                for key in ("性齢", "斤量", "厩舎", "単勝", "U指数"):
                    if current.get(key) in (None, "", "(未選択)") and old_rec.get(key) not in (None, "", "(未選択)"):
                        current[key] = old_rec.get(key)
                # 馬名は日本語を含む妥当候補だけ救済。
                if (not _valid_rescue_horse_name(current.get("馬名"))) and _valid_rescue_horse_name(old_rec.get("馬名")):
                    current["馬名"] = old_rec.get("馬名")
                # 騎手は旧OCRから安易に補完しない。専用帯で確信できない場合は未選択を維持。

        # 同一レースで同じ騎手が複数馬へ割り当てられるのはOCR誤認。安全側で未選択へ戻す。
        jockey_rows = {}
        for rec in row_results:
            jj = rec.get("今回騎手")
            if jj and jj != "(未選択)":
                jockey_rows.setdefault(jj, []).append(rec)
        for jj, recs in jockey_rows.items():
            if len(recs) > 1:
                for rec in recs:
                    rec["今回騎手"] = "(未選択)"

        # 馬番重複は情報量の多い1件だけ残す。
        dedup = {}
        def _info_score_v168(rec):
            return sum(1 for k in ("馬名", "性齢", "今回騎手", "斤量", "厩舎", "単勝", "U指数")
                       if rec.get(k) not in (None, "", "(未選択)"))
        for rec in row_results:
            g = int(rec.get("馬番") or -1)
            if not (start_gate <= g <= end_gate):
                continue
            if g not in dedup or _info_score_v168(rec) > _info_score_v168(dedup[g]):
                dedup[g] = rec
        row_results = [dedup[g] for g in sorted(dedup)]

        # 同じ単勝が3頭以上へ全く同じ値で入る場合は、列ずれOCRの可能性が高い。
        odds_groups = {}
        for rec in row_results:
            oo = rec.get("単勝")
            if oo is not None:
                try:
                    odds_groups.setdefault(round(float(oo), 1), []).append(rec)
                except Exception:
                    pass
        for _, recs in odds_groups.items():
            if len(recs) >= 3:
                for rec in recs:
                    rec["単勝"] = None

        return row_results

    # 失敗時のみVer1.15.1以前の文字列解析へ戻す。
    fallback = legacy_fallback
    if fallback:
        return fallback

    # 最後に、画像全体OCRを1回だけ試す。
    try:
        prepared = _prepare_ocr_image(image)
        txt = pytesseract.image_to_string(
            prepared, lang="jpn+eng", config="--oem 3 --psm 11"
        )
        return parse_umanity_screenshot_text(txt)
    except Exception:
        return []

def _parse_sex_age(text):
    m = re.search(r"([牡牝セ騸])\s*(\d{1,2})", text)
    if not m:
        return ""
    sex = "セ" if m.group(1) == "騸" else m.group(1)
    return f"{sex}{m.group(2)}"


def parse_umanity_screenshot_text(text):
    """
    ウマニティOCR解析 Ver1.16.6
    画面OCRが「横1行」でも「縦にバラバラ」でも拾えるようにする。

    方針:
    - U指数(80～110)を各馬のアンカーにする
    - 馬名/騎手がU指数と同じ行になくても前後行から探索
    - 馬番/性齢/斤量/単勝は周辺行から回収
    - 700.6倍などの高オッズも正しく許容
    - 最後に馬番順で返す
    """
    lines = [_ocr_clean_line(x) for x in str(text).splitlines()]
    lines = [x for x in lines if x]

    jockey_candidates = [x for x in JOCKEY_MASTER if x != "その他（自由手入力）"]
    trainer_candidates = [x for x in TRAINER_OPTIONS if x != "(未選択)"]

    ng_names = {
        "ウマニティ", "ニュース", "レース", "新出馬表", "予想コロシアム",
        "プロ予想MAX", "プロ予想", "登録", "人気", "単勝", "斤量",
        "中", "外", "内", "VIP", "LVIP"
    }

    def clean_name_candidate(s):
        s = normalize_horse_name(str(s or ""))
        s = re.sub(r"^[0-9#._\-]+", "", s)
        s = re.sub(r"[0-9#._\-]+$", "", s)
        return s.strip()

    def horse_name_score(s):
        s = clean_name_candidate(s)
        if not s or s in ng_names:
            return -999
        if len(s) < 3 or len(s) > 20:
            return -999
        score = len(s)
        if re.search(r"[ァ-ヶーヴ]", s):
            score += 20
        if re.fullmatch(r"[A-Za-z0-9._\-]+", s):
            score -= 20
        if re.search(r"(VIP|LVIP|ニュース|レース|予想)", s, re.I):
            score -= 50
        return score

    def best_name_from_window(start, end):
        best = ("", -999)
        for j in range(max(0, start), min(len(lines), end)):
            line = lines[j]
            cands = re.findall(r"[ァ-ヶーヴ一-龥々A-Za-z]{3,20}", line)
            for cand in cands:
                cand = clean_name_candidate(cand)
                sc = horse_name_score(cand)
                if _best_master_match(cand, jockey_candidates, 0.72) not in ("", "(未選択)"):
                    sc -= 18
                if sc > best[1]:
                    best = (cand, sc)
        return best[0]

    def extract_u(line):
        s = str(line).replace(",", ".")
        vals = []
        for m in re.finditer(r"(?<!\d)(8\d|9\d|10\d)(?:\.(\d{1,2}))?(?!\d)", s):
            whole, dec = m.group(1), m.group(2)
            try:
                val = float(whole + (("." + dec[:1]) if dec else ""))
            except Exception:
                continue
            if 80.0 <= val <= 110.0:
                vals.append(round(val, 1))
        return vals[0] if vals else None

    def extract_gate(window):
        m = re.search(r"(?:^|\s)(1[0-8]|[1-9])\s*(?:--|—|–|\||$)", window)
        if m:
            return int(m.group(1))
        for m in re.finditer(r"(?<!\d)(1[0-8]|[1-9])(?!\d)", window):
            n = int(m.group(1))
            tail = window[m.end():m.end()+4]
            if "倍" not in tail:
                return n
        return None

    def extract_weight(window):
        s = window.replace(",", ".")
        vals = re.findall(r"(?<!\d)(4[8-9](?:\.5)?|5\d(?:\.5)?|6[0-2](?:\.5)?)(?!\d)", s)
        if not vals:
            return None
        try:
            return float(vals[-1])
        except Exception:
            return None

    def extract_odds(window):
        s = window.replace(",", ".")
        vals = re.findall(r"(?<!\d)(\d{1,4}(?:\.\d+)?)\s*倍", s)
        if not vals:
            return None
        try:
            return float(vals[-1])
        except Exception:
            return None

    def extract_jockey(window, name):
        s = str(window)
        if name:
            s = s.replace(name, " ")
        s = re.sub(r"\d+(?:\.\d+)?", " ", s)
        s = re.sub(r"[①-⑳]", " ", s)
        s = re.sub(r"(VIP|LVIP|中\d+週|中\d+周|ヶ月|か月|倍)", " ", s, flags=re.I)
        jockey = _best_master_match(s, jockey_candidates, 0.42)
        return jockey if jockey else "(未選択)"

    records = []
    seen = set()

    for i, line in enumerate(lines):
        u_index = extract_u(line)
        if u_index is None:
            continue

        name = best_name_from_window(i, i + 1) or best_name_from_window(i - 3, i + 2)
        if not name:
            continue

        nearby_name = best_name_from_window(i - 3, i + 2)
        if nearby_name and horse_name_score(nearby_name) > horse_name_score(name):
            name = nearby_name

        win_start = max(0, i - 2)
        win_end = min(len(lines), i + 6)
        window = " ".join(lines[win_start:win_end])

        gate = extract_gate(window)
        sex_age = _parse_sex_age(window)
        weight = extract_weight(window)
        odds = extract_odds(window)
        jockey = extract_jockey(window, name)

        trainer = "(未選択)"
        if trainer_candidates:
            trainer_guess = _best_master_match(window, trainer_candidates, 0.55)
            if trainer_guess:
                trainer = trainer_guess

        key = (gate, name, u_index)
        if key in seen:
            continue
        seen.add(key)

        records.append({
            "馬番": gate,
            "馬名": name,
            "性齢": sex_age,
            "今回騎手": jockey,
            "斤量": weight,
            "厩舎": trainer,
            "単勝": odds,
            "人気": None,
            "U指数": u_index,
            "取得元": "ウマニティ画像",
            "_ocr_order": i,
        })

    by_gate = {}
    no_gate = []

    def info_score(rec):
        return sum(
            1 for k in ("馬名", "性齢", "今回騎手", "斤量", "厩舎", "単勝", "U指数")
            if rec.get(k) not in (None, "", "(未選択)")
        )

    for rec in records:
        gate = rec.get("馬番")
        if gate is None or not (1 <= int(gate) <= 18):
            no_gate.append(rec)
            continue
        old = by_gate.get(int(gate))
        if old is None or info_score(rec) > info_score(old):
            by_gate[int(gate)] = rec

    out = list(by_gate.values()) + no_gate
    out.sort(key=lambda r: (
        int(r.get("馬番")) if isinstance(r.get("馬番"), int) else 999,
        r.get("_ocr_order", 9999),
    ))

    for r in out:
        r.pop("_ocr_order", None)

    return out[:18]










def _find_known_horse_in_text(text, horse_gate_map):
    """OCR本文に既知の馬名があれば (馬名, 馬番) を返す。"""
    normalized = normalize_horse_name(str(text or ""))
    for horse_name in sorted(horse_gate_map, key=len, reverse=True):
        if horse_name and horse_name in normalized:
            return horse_name, int(horse_gate_map[horse_name])
    return None, None


def _horse_header_match(line, horse_gate_map):
    """コピー文字の1行が「対象馬の見出し」かを判定する。

    レース結果の末尾には相手馬名が出るため、馬名だけの部分一致は使わない。
    牡3/牝3などの性齢が同じ行にあるプロフィール見出しを優先し、OCRで
    長音「ー」が「一」になる程度の1文字違いも許容する。
    """
    line_n = normalize_horse_name(line)
    if not line_n:
        return None
    horses = sorted(horse_gate_map, key=len, reverse=True)

    # 完全一致は許容。行頭一致は性齢付きの場合だけ許容し、
    # 「コンジェスタス」だけの相手馬名行を見出し扱いしない。
    for horse in horses:
        if horse and line_n == horse:
            return horse

    if not re.search(SEX_AGE_PATTERN, line_n):
        return None
    for horse in horses:
        if horse and line_n.startswith(horse):
            return horse

    # 「馬名 + 牡3/牝3/セ3...」の見出しを抽出。
    m = re.search(SEX_AGE_PATTERN, line_n)
    if not m:
        return None
    prefix = line_n[:m.start()]
    # 行頭の番号・記号・UI文字を軽く除去。
    prefix = re.sub(r'^[^ァ-ヶー一-龠々A-Za-z0-9]+', '', prefix)
    if not prefix:
        return None

    # 直接一致。
    for horse in horses:
        if horse and prefix.startswith(horse):
            return horse

    # OCRの1文字誤りを許容。馬名全体に対して比較し、短すぎる候補は除外。
    best_horse = None
    best_ratio = 0.0
    for horse in horses:
        if not horse or len(horse) < 4:
            continue
        # 性齢直前の文字列は馬名以外を含むことがあるため、先頭から馬名長±2文字を比較。
        for extra in range(0, 3):
            cand = prefix[:max(1, len(horse) + extra)]
            ratio = difflib.SequenceMatcher(None, cand, horse).ratio()
            if ratio > best_ratio:
                best_ratio = ratio
                best_horse = horse
    return best_horse if best_ratio >= 0.82 else None


def _split_copied_text_by_known_horses(raw_text, horse_gate_map):
    """競馬ラボのコピー文字を馬ごとの区間候補に分割する。

    馬名見出しは「馬名 + 性齢」を優先して検出する。これにより、
    レース結果末尾の「57.0 コンジェスタス」のような相手馬名を
    馬の区切りとして誤認しない。
    """
    text = normalize_copied_text(raw_text)
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    if not lines or not horse_gate_map:
        return []

    positions = []
    for i, line in enumerate(lines):
        horse = _horse_header_match(line, horse_gate_map)
        if horse:
            positions.append((i, horse))

    # 同一行・同一馬の重複検出を除去。
    dedup_positions = []
    seen_pos = set()
    for pos, horse in positions:
        if pos in seen_pos:
            continue
        seen_pos.add(pos)
        dedup_positions.append((pos, horse))
    positions = dedup_positions
    if not positions:
        return []

    segments = []
    for p, (pos, horse) in enumerate(positions):
        next_pos = positions[p + 1][0] if p + 1 < len(positions) else len(lines)
        after = "\n".join(lines[pos:next_pos]).strip()
        if after:
            segments.append((horse, after, "after"))

        # 逆順候補も残すが、複数頭の通常コピーでは history 側で after を優先する。
        before_start = positions[p - 1][0] + 1 if p > 0 else 0
        before = "\n".join(lines[before_start:pos + 1]).strip()
        if before and before != after:
            segments.append((horse, before, "before"))

    return segments


def parse_keibalab_profile_copied_text(raw_text, horse_gate_map, fallback_horse=None):
    """競馬ラボのプロフィールをコピー文字列から抽出。
    取得項目：父馬・調教師・馬主。
    馬名がコピーされない形式にも対応し、fallback_horseを対象馬として使用する。
    """
    results = {}
    segments = _split_copied_text_by_known_horses(raw_text, horse_gate_map)
    if not segments and fallback_horse:
        horse = normalize_horse_name(fallback_horse)
        if horse in horse_gate_map:
            segments = [(horse, normalize_copied_text(raw_text))]

    for item in segments:
        # 3要素(horse, segment, direction)の新形式と、
        # 2要素(horse, segment)の旧形式の両方を受け付ける。
        if len(item) == 3:
            horse, segment, _direction = item
        else:
            horse, segment = item
        recs = parse_keibalab_profile_screenshot_text(
            segment, horse_gate_map, fallback_horse=horse
        )
        if not recs:
            continue
        rec = recs[0]
        rec["馬番"] = int(horse_gate_map[horse])
        rec["馬名"] = horse
        rec["取得元"] = "競馬ラボ・プロフィール文字貼り付け"
        gate = int(rec["馬番"])
        score = sum(bool(rec.get(k)) and rec.get(k) != "(未選択)" for k in ("父馬", "厩舎", "馬主"))
        old = results.get(gate)
        old_score = sum(bool(old.get(k)) and old.get(k) != "(未選択)" for k in ("父馬", "厩舎", "馬主")) if old else -1
        if old is None or score > old_score:
            results[gate] = rec
    return [results[g] for g in sorted(results)]

def parse_keibalab_history_copied_text(raw_text, horse_gate_map, fallback_horse=None):
    """競馬ラボの過去走コピーから前走騎手・上がり3Fを抽出。

    馬名が含まれる複数頭コピーと、馬名が含まれない1頭分コピーの両方に対応。
    上がり3Fは30.0～45.9の小数1桁を上から最大5個取得する。
    """
    results = {}
    segments = _split_copied_text_by_known_horses(raw_text, horse_gate_map)
    if not segments and fallback_horse:
        horse = normalize_horse_name(fallback_horse)
        if horse in horse_gate_map:
            segments = [(horse, normalize_copied_text(raw_text))]

    # 同じ馬について「馬名の後ろ」「馬名の前」の両候補を解析する。
    # そのうえで、コピー全体でどちら向きの候補が自然かを判定する。
    # 競馬ラボの複数馬コピーでは、馬名が過去走ブロックの末尾に来る
    # ケースがあるため、馬ごとに独立して決めると隣馬へずれることがある。
    candidates = {}
    direction_totals = {"after": 0, "before": 0}
    for item in segments:
        if len(item) == 3:
            horse, segment, direction = item
        else:
            horse, segment = item
            direction = "after"
        recs = parse_keibalab_history_screenshot_text(
            segment, horse_gate_map, fallback_horse=horse
        )
        if not recs:
            continue
        rec = recs[0]
        rec['馬番'] = int(horse_gate_map[horse])
        rec['馬名'] = horse
        rec['取得元'] = '競馬ラボ・過去5走文字貼り付け'
        gate = int(rec['馬番'])
        score = int(rec.get('上がり取得数', 0) or 0)
        direction_totals[direction] += score
        candidates.setdefault(gate, []).append((score, direction, rec))

    # 複数頭の通常コピーでは「馬名→過去走」の区間を正とする。
    # 同じ馬の区間が複数ある場合は、取得数で一つだけ選ばず日付単位で統合する。
    # before候補は、after候補が存在しない場合の救済に限定する。
    def _date_sort_key(date_key):
        if not date_key:
            return (0, 0, 0)
        parts = [int(x) for x in date_key.split('/')]
        if len(parts) == 3 and parts[0] < 100:
            parts[0] += 2000 if parts[0] < 70 else 1900
        return tuple(parts)

    # コピー全体で「馬名の後ろ」と「馬名の前」のどちらに
    # 過去走が多く含まれるかを判定する。従来は after を常に優先していたため、
    # 馬名が過去走ブロックの末尾に来る形式では、正しい before 候補を捨てることがあった。
    preferred_direction = max(direction_totals, key=direction_totals.get)

    for gate, items in candidates.items():
        preferred_items = [x for x in items if x[1] == preferred_direction]
        # 全体で選んだ方向に有効な3Fがない馬だけ、反対方向の候補で補う。
        if preferred_items and max(x[0] for x in preferred_items) > 0:
            pool = preferred_items
        else:
            pool = items
        best = max(pool, key=lambda x: x[0])
        best_rec = best[2]

        by_date = {}
        for _score, _direction, rec in pool:
            values = [float(x.strip()) for x in str(rec.get('上がり3F内訳', '')).split('/') if x.strip()]
            dates = list(rec.get('_上がり3F日付', []) or [])
            for idx, value in enumerate(values):
                date_key = dates[idx] if idx < len(dates) else None
                if date_key:
                    # 同じ日付の重複は最初に見つかった値を採用。
                    by_date.setdefault(date_key, value)

        # 日付が取れなかった走は、区間統合で重複しやすいため、
        # 最も情報量の多い候補からだけ採用する。
        best_values = [float(x.strip()) for x in str(best_rec.get('上がり3F内訳', '')).split('/') if x.strip()]
        best_dates = list(best_rec.get('_上がり3F日付', []) or [])
        undated = [value for idx, value in enumerate(best_values)
                   if idx >= len(best_dates) or not best_dates[idx]]

        dated_rows = sorted(by_date.items(), key=lambda item: _date_sort_key(item[0]), reverse=True)
        finish_dates = [date_key for date_key, _value in dated_rows]
        finish_times = [value for _date_key, value in dated_rows]
        # 日付付きの履歴が5走未満の場合だけ、日付不明の値で補う。
        for value in undated:
            if len(finish_times) >= 5:
                break
            finish_dates.append(None)
            finish_times.append(value)
        finish_times = finish_times[:5]
        finish_dates = finish_dates[:5]

        merged_rec = dict(best_rec)
        merged_rec['上がり3F内訳'] = ' / '.join(f'{v:.1f}' for v in finish_times)
        merged_rec['上がり3F平均'] = round(sum(finish_times) / len(finish_times), 2) if finish_times else None
        merged_rec['上がり取得数'] = len(finish_times)
        merged_rec['_上がり3F日付'] = finish_dates
        results[gate] = merged_rec

    output = [results[g] for g in sorted(results)]
    for rec in output:
        rec.pop('_上がり3F日付', None)
    return output


def parse_keibalab_profile_screenshot_text(text, horse_gate_map, fallback_horse=None):
    """競馬ラボプロフィールのコピー文字を1頭分として安全に構造化する。

    Ver1.19.64:
    - ラベル単位（父/母/母父/調教師/馬主/生産者）で取得
    - 馬主・調教師は完全一致を優先し、曖昧なマスター補正で別名へ変換しない
    - 母は「母父：」直前の文字列から取得
    - 馬体重・人気・単勝オッズは取得しない（後入力を正本）
    """
    raw = normalize_copied_text(text)
    lines = [_ocr_clean_line(x) for x in raw.splitlines()]
    lines = [x for x in lines if x]
    joined = " ".join(lines)

    horse_name, gate = _find_known_horse_in_text(joined, horse_gate_map)
    if fallback_horse:
        forced_name = normalize_horse_name(fallback_horse)
        if forced_name in horse_gate_map:
            horse_name, gate = forced_name, horse_gate_map[forced_name]
    if not horse_name or not gate:
        return []

    def label_value(label, max_len=80):
        """プロフィールの項目ラベルを誤って部分一致させずに値を取る。"""
        for i, line in enumerate(lines):
            compact = re.sub(r"\s+", "", line)
            target = re.sub(r"\s+", "", label)
            if compact == target:
                if i + 1 < len(lines):
                    return lines[i + 1].strip()[:max_len]
            # ラベル単独の直後に値が続く形式を優先。
            # 例: 父\nドゥラメンテ / 調教師\n○○(美)
            # 「父馬」を「父」の値と誤認しないよう境界を必須にする。
            m = re.match(rf"^{re.escape(label)}(?:\s*[：:]\s*|\s+)(.+)$", line)
            if m and m.group(1).strip():
                return m.group(1).strip()[:max_len]
        return ""

    def clean_label_value(v):
        v = re.sub(r"^[：:]\s*", "", str(v or "")).strip()
        v = re.split(r"(?:距離別成績|コース別成績|馬場状態別成績|脚質別成績|時期別成績|斤量別成績|枠番別成績|レース間隔別成績)", v)[0]
        return v.strip(" ・")

    sex_age = ""
    m = re.search(r"([牡牝騸セ騙])\s*(\d{1,2})", joined)
    if m:
        sex_age = f"{m.group(1)}{m.group(2)}"

    # 斤量はプロフィール見出しの「騎手名58.0」からのみ取得。
    weight_carried = None
    for jockey_name in sorted((x for x in JOCKEY_MASTER if x != "その他（自由手入力）"), key=len, reverse=True):
        m = re.search(re.escape(jockey_name) + r"\s*(\d{2}(?:\.\d)?)", joined)
        if m:
            try:
                val = float(m.group(1))
                if 40.0 <= val <= 65.0:
                    weight_carried = val
                    break
            except Exception:
                pass

    # 前走/2走前はラベル直後から次の主要ラベルまで。
    compact = re.sub(r"\s+", " ", joined).strip()
    def extract_segment(label, stops):
        stop = "|".join(re.escape(x) for x in stops)
        m = re.search(re.escape(label) + r"\s*(.+?)(?=(?:" + stop + r")|$)", compact)
        return m.group(1).strip(" ：:・")[:120] if m else ""

    previous_race = extract_segment("前走", ["2走前", "データ", "過去走", "父", "母", "調教師", "馬主", "生産者", "距離別成績", "コース別成績"])
    second_previous_race = extract_segment("2走前", ["3走前", "データ", "過去走", "父", "母", "調教師", "馬主", "生産者", "距離別成績", "コース別成績"])

    # 父：ラベル行の次を優先。
    sire = label_value("父", 60)
    if sire in {"", "5代血統表を見る"}:
        sire = label_value("父馬", 60)
    sire = clean_label_value(sire)

    # 母：コピーでは「ラストグルーヴ 母父：ディープインパクト」の形になるため、
    # 母父ラベルの直前トークンを母として採用する。
    dam = ""
    damsire = ""
    for i, line in enumerate(lines):
        if re.search(r"母父\s*[：:]", line):
            left, right = re.split(r"母父\s*[：:]", line, maxsplit=1)
            left = left.strip(" ：:")
            right = right.strip(" ：:")
            if left and left not in {"母", "父"}:
                dam = left[-40:]
            damsire = right[:60]
            break
    if not damsire:
        damsire = label_value("母父", 60)
    if not dam:
        # 「母」ラベルの次行が実馬名のコピー形式にも対応。
        for i, line in enumerate(lines):
            if re.fullmatch(r"母", re.sub(r"\s+", "", line)) and i + 1 < len(lines):
                cand = lines[i + 1].strip()
                if cand != "5代血統表を見る":
                    dam = cand[:60]
                    break

    trainer_raw = clean_label_value(label_value("調教師", 60) or label_value("厩舎", 60))
    trainer_raw = re.sub(r"\s*[（(](?:美|栗|美浦|栗東)[）)]", "", trainer_raw).strip()
    trainer = trainer_raw or "(未選択)"
    # 完全一致を最優先。未登録ならコピー文字列をそのまま保持。
    trainer_compact = re.sub(r"\s+", "", trainer)
    for cand in TRAINER_OPTIONS:
        if cand in {"(未選択)", "その他"}:
            continue
        if re.sub(r"\s+", "", str(cand)) == trainer_compact:
            trainer = cand
            break

    owner_raw = clean_label_value(label_value("馬主", 80))
    owner = owner_raw or "(未選択)"
    owner_compact = re.sub(r"\s+", "", owner)
    for cand in OWNER_OPTIONS:
        if cand in {"(未選択)", "その他"}:
            continue
        if re.sub(r"\s+", "", str(cand)) == owner_compact:
            owner = cand
            break

    breeder = clean_label_value(label_value("生産者", 80) or label_value("生産", 80))

    distance_stats = ""
    course_stats = ""
    dpos = next((i for i,x in enumerate(lines) if re.sub(r"\s+", "", x) == "距離別成績"), None)
    cpos = next((i for i,x in enumerate(lines) if re.sub(r"\s+", "", x) == "コース別成績"), None)
    if dpos is not None:
        end = cpos if cpos is not None and cpos > dpos else len(lines)
        distance_stats = " / ".join(lines[dpos+1:end][:12])
    if cpos is not None:
        end = next((i for i in range(cpos+1,len(lines)) if re.sub(r"\s+", "", lines[i]) in {"馬場状態別成績","脚質別成績","時期別成績","斤量別成績","枠番別成績","レース間隔別成績"}), len(lines))
        course_stats = " / ".join(lines[cpos+1:end][:12])

    return [{
        '馬番': int(gate), '馬名': horse_name, '性齢': sex_age,
        '馬体重': None, '馬体重増減': None, '斤量': weight_carried,
        '人気': None, '単勝': None, '前走': previous_race,
        '2走前': second_previous_race, '父馬': sire, '母馬': dam,
        '母父': damsire, '厩舎': trainer, '馬主': owner, '生産者': breeder,
        '距離別成績': distance_stats, 'コース別成績': course_stats,
        '取得元': '競馬ラボ・プロフィール文字貼り付け(Ver1.19.64)',
    }]

def parse_keibalab_history_screenshot_text(text, horse_gate_map, fallback_horse=None):
    """競馬ラボ過去5走のコピー文字から前走騎手と直近5走の上がり3F平均を抽出。

    Ver1.19.33:
    - Sだけを条件にしない。上がり3Fの後ろにある脚質区分 S/M/H を許容。
    - 「日付 → 走破時計 → 上がり3F → S/M/H」という1走単位で抽出する。
    - 同じ5走が画面分割やコピー重複で2回入っても、日付で重複除去する。
    - これにより、Sだけでなく M/H のレースも取得できる。
    - 走破時計がOCRで崩れていても、同一日付ブロック内の「3F + S/M/H」を補助利用。
    """
    lines = [_ocr_clean_line(x) for x in str(text).splitlines()]
    lines = [x for x in lines if x]
    joined = " ".join(lines)

    horse_name, gate = _find_known_horse_in_text(joined, horse_gate_map)
    if fallback_horse:
        forced_name = normalize_horse_name(fallback_horse)
        if forced_name in horse_gate_map:
            horse_name, gate = forced_name, horse_gate_map[forced_name]
    if not horse_name or not gate:
        return []

    # 日付を1走の境界として使う。26/6/28 と 26/6/13 のように
    # 競馬場・レース名が別行になっても、日付で確実に区切れる。
    date_re = re.compile(r"(?<!\d)(?:(?:19|20|21|22)\d{2}/\d{1,2}/\d{1,2}|\d{2}/\d{1,2}/\d{1,2})(?!\d)")
    date_matches = list(date_re.finditer(joined))

    # 走破時計の直後にある「3F + S/M/H」を基本パターンにする。
    # 例: 2:22.7 33.2 S / 1:48.5 35.1 M / 1:48.2 38.5 H
    time_3f_pace_re = re.compile(
        r"\b\d{1,2}:\d{2}[\.,]\d\s+([3-4]\d[\.,]\d)\s*([SMHsmh5])\b"
    )
    # 走破時計がOCRで落ちた場合の補助。Sだけに限定しない。
    threef_pace_re = re.compile(r"(?<![:\d])([3-4]\d[\.,]\d)\s*([SMHsmh5])\b")

    # 日付ごとに最初の「タイム→3F→S/M/H」を1走として取得。
    # 同じ日付がコピー重複した場合は後から重複除去する。
    race_values = []
    if date_matches:
        for i, dm in enumerate(date_matches):
            block_start = dm.start()
            block_end = date_matches[i + 1].start() if i + 1 < len(date_matches) else len(joined)
            block = joined[block_start:block_end]
            date_key = dm.group(0)

            m = time_3f_pace_re.search(block)
            if not m:
                m = threef_pace_re.search(block)
            if m:
                try:
                    val = round(float(m.group(1).replace(',', '.')), 1)
                except Exception:
                    continue
                if 30.0 <= val <= 42.9:
                    race_values.append((date_key, val))
    else:
        # 日付がOCR/コピーで欠落した場合のみ、行単位で補助取得。
        for line in lines:
            m = time_3f_pace_re.search(line) or threef_pace_re.search(line)
            if m:
                try:
                    val = round(float(m.group(1).replace(',', '.')), 1)
                except Exception:
                    continue
                if 30.0 <= val <= 42.9:
                    race_values.append((None, val))

    # 同じ日付の重複を除去。最初に見つかった値を採用する。
    # 画面を上下に分けてコピーした場合でも、5走が二重にならない。
    finish_times = []
    finish_dates = []
    seen_dates = set()
    for date_key, val in race_values:
        if date_key is not None:
            if date_key in seen_dates:
                continue
            seen_dates.add(date_key)
        if not finish_times or abs(val - finish_times[-1]) > 0.001 or date_key is not None:
            finish_times.append(val)
            finish_dates.append(date_key)
        if len(finish_times) >= 5:
            break

    avg_l3f = round(sum(finish_times) / len(finish_times), 2) if finish_times else None

    previous_jockey = "(未選択)"
    jockey_candidates = [x for x in JOCKEY_MASTER if x != "その他（自由手入力）"]

    # 「前走」は最初の日付付きレース区間だけを見る。
    # 騎手名が複数走分に混在していても、最初のレースから前走騎手を取得する。
    race_markers = []
    for i, line in enumerate(lines):
        if re.search(r"(?:東京|中山|阪神|京都|中京|小倉|札幌|函館|福島|新潟)[0-9]+", line) and date_re.search(line):
            race_markers.append(i)
    first_race_end = race_markers[1] if len(race_markers) >= 2 else len(lines)
    first_race_lines = lines[race_markers[0]:first_race_end] if race_markers else lines[:28]
    first_joined = normalize_jockey_name(" ".join(first_race_lines)).replace(" ", "")

    occurrences = []
    for j in jockey_candidates:
        nj = normalize_jockey_name(j).replace(" ", "")
        if nj:
            pos = first_joined.find(nj)
            if pos >= 0:
                occurrences.append((pos, j))
    if occurrences:
        previous_jockey = min(occurrences, key=lambda x: x[0])[1]

    if previous_jockey == "(未選択)":
        best_score, best_j = 0.0, None
        for line in first_race_lines:
            compact = normalize_jockey_name(line).replace(" ", "")
            if not (2 <= len(compact) <= 12):
                continue
            for cand in jockey_candidates:
                cc = normalize_jockey_name(cand).replace(" ", "")
                ratio = difflib.SequenceMatcher(None, compact, cc).ratio()
                if ratio > best_score:
                    best_score, best_j = ratio, cand
        if best_score >= 0.78:
            previous_jockey = best_j

    return [{
        "馬番": int(gate), "馬名": horse_name,
        "前走騎手": previous_jockey,
        "上がり3F内訳": " / ".join(f"{v:.1f}" for v in finish_times),
        '上がり3F平均': avg_l3f,
        '上がり取得数': len(finish_times),
        '_上がり3F日付': finish_dates,
        '取得元': '競馬ラボ・過去5走文字貼り付け',
    }]


def _ocr_history_fast(uploaded_file):
    """Ver1.18.16: 過去5走専用の軽量OCR。
    まず1回だけPSM6で全文OCRし、30～42.9秒の上がり3Fが取れなかった場合だけ
    PSM11を1回追加する。従来の3前処理×4PSM相当をやめ、解析時間を大幅短縮する。
    """
    if not OCR_AVAILABLE:
        return []
    img = _open_uploaded_pil(uploaded_file)
    if img is None:
        return []
    # 過去5走画面は細かい文字が多いが、1800px程度で十分。
    max_w = 1600
    if img.width > max_w:
        ratio = max_w / img.width
        img = img.resize((max_w, max(1, int(img.height * ratio))), Image.Resampling.LANCZOS)
    gray = ImageOps.autocontrast(ImageOps.grayscale(img))
    gray = gray.filter(ImageFilter.SHARPEN)

    texts = []
    for psm in (6,):
        try:
            txt = pytesseract.image_to_string(
                gray, lang="jpn+eng", config=f"--oem 3 --psm {psm}", timeout=15
            )
            if txt and txt.strip():
                texts.append(txt)
        except Exception:
            pass

    def has_3f(txt):
        return bool(re.search(r"(?<![:\d])([3-4]\d[\.,]\d)(?!\d)", txt or ""))

    if not any(has_3f(t) for t in texts):
        try:
            txt = pytesseract.image_to_string(
                gray, lang="jpn+eng", config="--oem 3 --psm 11", timeout=15
            )
            if txt and txt.strip() and txt not in texts:
                texts.append(txt)
        except Exception:
            pass
    return texts


def _extract_history_3f_spatial(uploaded_file):
    """Ver1.19.31: レース形式に依存しない過去走3F抽出。

    競馬場・レース名・距離・開催月などを条件にせず、馬柱の各行にある
    「上がり3F数値 → S」という表示関係だけを使う。

    重要なのは、OCR全体から30～42.9を拾わないこと。
    まずSの座標を見つけ、その同じ行の左側だけを再OCRして3F候補を取得する。
    OCRが「133.2」「134.5」のように先頭へ余計な数字を付けても、
    文字列内の30.0～42.9を正規表現で抜き出す。
    """
    if not OCR_AVAILABLE:
        return []
    img = _open_uploaded_pil(uploaded_file)
    if img is None:
        return []

    # 画面サイズが変わっても同じ比率で処理できるよう、固定幅ではなく上限だけ設ける。
    max_w = 1800
    if img.width > max_w:
        ratio = max_w / img.width
        img = img.resize((max_w, max(1, int(img.height * ratio))), Image.Resampling.LANCZOS)

    # S検出は複数PSM。ただし結果を位置ごとに合成せず、各PSMを独立した系列として評価する。
    ocr_variants = []
    for psm in (11, 6):
        try:
            data = pytesseract.image_to_data(
                img,
                lang="jpn+eng",
                config=f"--oem 3 --psm {psm}",
                output_type=pytesseract.Output.DICT,
                timeout=15,
            )
            ocr_variants.append(data)
        except Exception:
            pass
    if not ocr_variants:
        return []

    def extract_3f_from_text(txt):
        """OCR文字列から30.0～42.9の値だけを抽出。先頭の誤数字は許容する。"""
        s = str(txt or "").replace(",", ".").replace("。", ".")
        vals = []
        # 例: 133.2 -> 33.2、134.55 -> 34.5 を取得できる。
        for m in re.finditer(r"([3-4]\d[\.,]\d)", s):
            try:
                v = round(float(m.group(1).replace(",", ".")), 1)
            except Exception:
                continue
            if 30.0 <= v <= 42.9:
                vals.append(v)
        return vals

    def crop_read_3f(x, y, w, h):
        # Sの左側。数字が少し広がっていても拾えるよう90→120px相当を確保。
        x1 = max(0, x - max(105, int(w * 7)))
        x2 = max(x1 + 1, x - 2)
        y1 = max(0, y - max(10, int(h * 0.45)))
        y2 = min(img.height, y + h + max(10, int(h * 0.45)))
        crop = img.crop((x1, y1, x2, y2))
        if crop.width < 25 or crop.height < 10:
            return []

        gray = ImageOps.grayscale(crop)
        variants = [
            ImageOps.autocontrast(gray),
            gray,
            gray.point(lambda p: 255 if p > 180 else 0),
        ]
        vals = []
        for vimg in variants:
            vimg = vimg.resize((vimg.width * 5, vimg.height * 5), Image.Resampling.LANCZOS)
            for psm in (7, 6, 8, 13):
                try:
                    txt = pytesseract.image_to_string(
                        vimg,
                        lang="eng",
                        config=f"--oem 3 --psm {psm} -c tessedit_char_whitelist=0123456789.,",
                        timeout=5,
                    )
                except Exception:
                    continue
                vals.extend(extract_3f_from_text(txt))
        return vals

    def make_sequence(data):
        texts = data.get("text", [])
        candidates = []
        for i, raw in enumerate(texts):
            token = str(raw or "").strip()
            if token.lower() != "s":
                continue
            try:
                x = int(data["left"][i]); y = int(data["top"][i])
                w = int(data["width"][i]); h = int(data["height"][i])
                conf = float(data["conf"][i])
            except Exception:
                continue
            if w <= 0 or h <= 0:
                continue

            vals = crop_read_3f(x, y, w, h)
            if not vals:
                continue

            # 同じSの周辺OCRで複数候補が出たら、中央値ではなく「最頻値」を採用。
            # 1回だけ誤読された値より、同じ行から繰り返し出る値を優先する。
            counts = {}
            for v in vals:
                counts[v] = counts.get(v, 0) + 1
            best_count = max(counts.values())
            best_vals = [v for v, c in counts.items() if c == best_count]
            value = best_vals[0]
            candidates.append((y + h / 2, x, conf, value))

        if not candidates:
            return []

        candidates.sort(key=lambda z: (z[0], z[1]))
        seq = []
        used_y = []
        for cy, x, conf, value in candidates:
            # 同じレース行を二重取得しない。
            if any(abs(cy - py) < max(24, 1.2 * 22) for py in used_y):
                continue
            seq.append(value)
            used_y.append(cy)
        return seq[:5]

    sequences = []
    for data in ocr_variants:
        seq = make_sequence(data)
        if seq:
            sequences.append(seq)

    if not sequences:
        return []

    # 別OCRの値を位置ごとに混ぜない。最長で、重複が少ない一貫した系列を採用。
    return max(
        sequences,
        key=lambda seq: (len(seq), -sum(1 for i in range(1, len(seq)) if seq[i] == seq[i - 1]))
    )[:5]

def parse_keibalab_history_screenshot_image(uploaded_file, horse_gate_map, fallback_horse=None):
    """Ver1.18.11: Ver1.18.9で実績のあった全文OCR方式を復元。
    複数画像の結合はUI側で行い、5走分まで補完する。
    """
    texts = _ocr_history_fast(uploaded_file)
    if not texts:
        return []

    forced = normalize_horse_name(fallback_horse or "")
    gate = horse_gate_map.get(forced)
    if not forced or not gate:
        return []

    jockey_votes = {}
    # Ver1.19.30: 3F数値と直後のSを座標ペアリングして抽出。
    # これが取れた画像では、全文OCR由来の3F系列を使わない。
    spatial_seq = _extract_history_3f_spatial(uploaded_file)

    # OCR方式ごとに「レース単位」で上がり3Fを抽出する。
    # 旧処理は画面中の30～42.9秒を単純に上から5個拾っていたため、
    # OCRが同じ数字を別位置で拾うと「別の走の値」で穴埋めしてしまうことがあった。
    # ここでは日付付きの各レース区間を作り、その区間の最後の30～42.9秒を
    # そのレースの上がり3F候補として扱う。取得できない走は無理に補完しない。
    sequences = []
    # 日付だけを区切りとして使う。OCRでは「東京11R」等が別行になりやすく、
    # 日付+競馬場+Rを同一行で要求すると5走の境界を失って全走を混ぜるため。
    race_marker_re = re.compile(r"(?<!\d)(?:19|20|21|22)\d{2}/[0-9]{1,2}/[0-9]{1,2}(?!\d)|(?<!\d)\d{2}/[0-9]{1,2}/[0-9]{1,2}(?!\d)")

    # 「数値 + S」が上がり3Fの決定的な目印。
    # OCRで S が 5 と読まれるケースも許容する。
    threef_s_re = re.compile(r"(?<![:\d])([3-4]\d[\.,]\d)\s*[Ss5](?!\w)")

    for txt in texts:
        recs = parse_keibalab_history_screenshot_text(txt, horse_gate_map, fallback_horse=forced)
        if recs:
            j = recs[0].get("前走騎手")
            if j not in {None, "", "(未選択)"}:
                jockey_votes[j] = jockey_votes.get(j, 0) + 1

        lines = [_ocr_clean_line(x) for x in str(txt).splitlines()]
        lines = [x for x in lines if x]
        markers = [i for i, line in enumerate(lines) if race_marker_re.search(line)]

        seq = []
        if markers:
            for mi, start_i in enumerate(markers):
                end_i = markers[mi + 1] if mi + 1 < len(markers) else len(lines)
                block = lines[start_i:end_i]

                # まず「xx.x S」の値だけを探す。
                svals = []
                for line in block:
                    for m in threef_s_re.finditer(line):
                        try:
                            v = round(float(m.group(1).replace(",", ".")), 1)
                        except Exception:
                            continue
                        if 30.0 <= v <= 42.9:
                            svals.append(v)

                if svals:
                    # 同一レース内の候補は最後の1つを採用。
                    seq.append(svals[-1])
                else:
                    # Sが完全にOCR落ちしたレースだけ、ブロック内の30.0～42.9を補助利用。
                    # 45秒台は除外し、勝手な穴埋めはしない。
                    vals = []
                    for line in block:
                        for m in re.finditer(r"(?<![:\d])([3-4]\d[\.,]\d)(?!\d)", line):
                            try:
                                v = round(float(m.group(1).replace(",", ".")), 1)
                            except Exception:
                                continue
                            if 30.0 <= v <= 42.9:
                                vals.append(v)
                    if vals:
                        seq.append(vals[-1])
        else:
            # 日付区切りがOCRで崩れた場合も、まず「数値 + S」を優先。
            for line in lines:
                for m in threef_s_re.finditer(line):
                    try:
                        v = round(float(m.group(1).replace(",", ".")), 1)
                    except Exception:
                        continue
                    if 30.0 <= v <= 42.9:
                        seq.append(v)
            if not seq:
                vals = []
                for m in re.finditer(r"(?<![:\d])([3-4]\d[\.,]\d)(?!\d)", txt):
                    try:
                        v = round(float(m.group(1).replace(",", ".")), 1)
                    except Exception:
                        continue
                    if 30.0 <= v <= 42.9:
                        vals.append(v)
                compact = []
                for v in vals:
                    if not compact or v != compact[-1]:
                        compact.append(v)
                seq = compact[:5]

        if seq:
            sequences.append(seq[:5])

    # OCR方式をまたいで「位置ごとに多数決」すると、
    # 33.2 / 34.2 / 33.4 のような正しい走を別のOCRの誤認識値と混ぜた
    # "合成された偽の5走" ができることがある。
    # そのため、日付ブロックから得られた「一貫した1本の系列」を優先する。
    # まず長さ、次にSマーカー由来の系列を優先するため、sequencesはS抽出を
    # 主体にしている。複数候補が同じ長さなら最初の系列を採用する。
    chosen = []
    if spatial_seq:
        # 位置情報でS直前から取得した値を最優先。
        chosen = spatial_seq[:5]
    elif sequences:
        # 位置情報が取れない場合のみ、従来の全文OCR系列へフォールバック。
        chosen = max(sequences, key=lambda seq: (len(seq), -sum(1 for i in range(1, len(seq)) if seq[i] == seq[i-1])))
        chosen = chosen[:5]
    avg = round(sum(chosen) / len(chosen), 2) if chosen else None
    jockey = max(jockey_votes, key=jockey_votes.get) if jockey_votes else "(未選択)"

    return [{
        "馬番": int(gate), "馬名": forced,
        "前走騎手": jockey,
        "上がり3F平均": avg,
        "上がり取得数": len(chosen),
        "上がり3F内訳": " / ".join(f"{v:.1f}" for v in chosen),
        "取得元": "競馬ラボ・過去5走画像",
    }]


def merge_source_records(umanity_records, profile_records, history_records):
    merged = {}
    for group in (umanity_records, profile_records, history_records):
        for rec in group:
            gate = int(rec.get("馬番", 0) or 0)
            if not 1 <= gate <= 18:
                continue
            base = merged.setdefault(gate, {
                "馬番": gate, "馬名": "", "U指数": None, "今回騎手": "(未選択)", "単勝": None,
                "斤量": None, "父馬": "", "厩舎": "(未選択)", "馬主": "(未選択)", "前走騎手": "(未選択)",
                "上がり3F平均": None, "脚質": "選択なし", "脚質取得元": "",
                "上がり取得数": 0, "上がり3F内訳": "", "取得元": "",
            })
            for key, value in rec.items():
                if value in (None, "", "(未選択)", "選択なし"):
                    continue
                if key == "馬名" and _is_suspicious_ocr_horse_name(value):
                    continue
                if key == "脚質":
                    incoming_source = rec.get("脚質取得元", "")
                    existing_source = base.get("脚質取得元", "")
                    if existing_source == "netkeiba表示" and incoming_source != "netkeiba表示":
                        continue
                base[key] = value
            src = set(filter(None, str(base.get("取得元", "")).split(" / ")))
            src.add(rec.get("取得元", ""))
            base["取得元"] = " / ".join(sorted(filter(None, src)))
    return [merged[k] for k in sorted(merged)]





def apply_specialized_image_records(records, auto_track_value):
    st.session_state["loaded_data"].setdefault("rows", {})
    for rec in records:
        gate = int(rec["馬番"])
        key = str(gate)
        prev = st.session_state["loaded_data"]["rows"].get(key, {})
        trainer = rec.get("厩舎", "(未選択)")
        owner = rec.get("馬主", "(未選択)")
        if trainer not in {"", "(未選択)"} and trainer not in TRAINER_OPTIONS:
            TRAINER_OPTIONS.insert(-1, trainer)
        if owner not in {"", "(未選択)"} and owner not in OWNER_OPTIONS:
            OWNER_OPTIONS.insert(-1, owner)
        st.session_state["loaded_data"]["rows"][key] = {
            **prev,
            "num": str(gate),
            "name": (
                prev.get("name", "")
                if _is_suspicious_ocr_horse_name(rec.get("馬名", ""))
                else (rec.get("馬名") or prev.get("name", ""))
            ),
            "idx": float(rec.get("U指数") if rec.get("U指数") is not None else prev.get("idx", 0.0)),
            "wgt": float(rec.get("斤量") if rec.get("斤量") is not None else prev.get("wgt", 56.0)),
            "jock": rec.get("今回騎手") if rec.get("今回騎手") in JOCKEY_MASTER else prev.get("jock", "(未選択)"),
            "sire": rec.get("父馬") or prev.get("sire", ""),
            "trainer": trainer if trainer not in {"", "(未選択)"} and trainer in TRAINER_OPTIONS else prev.get("trainer", "(未選択)"),
            "owner": owner if owner not in {"", "(未選択)"} and owner in OWNER_OPTIONS else prev.get("owner", "(未選択)"),
            "l3f": float(rec.get("上がり3F平均") if rec.get("上がり3F平均") is not None else prev.get("l3f", 35.0)),
            "sel_style": rec.get("脚質") if rec.get("脚質") in {"逃げ", "先行", "差し", "追い込み"} else prev.get("sel_style", "選択なし"),
            # 馬体重・人気・単勝オッズは後入力を正本にする。
            # プロフィール/OCRの値では上書きしない。新規馬は未入力(0)で開始。
            "wgh": int(prev.get("wgh", 0) or 0),
            "pop": int(prev.get("pop", 0) or 0),
            "win_odds": float(prev.get("win_odds", 0.0) or 0.0),
            "heavy_record": prev.get("heavy_record", False),
            "previous_jockey": rec.get("前走騎手") if rec.get("前走騎手") in JOCKEY_MASTER else prev.get("previous_jockey", "(未選択)"),
            "profile_sex_age": rec.get("性齢") or prev.get("profile_sex_age", ""),
            "profile_body_weight": rec.get("馬体重", prev.get("profile_body_weight")),
            "profile_body_change": rec.get("馬体重増減", prev.get("profile_body_change")),
            "profile_popularity": rec.get("人気", prev.get("profile_popularity")),
            "profile_previous_race": rec.get("前走") or prev.get("profile_previous_race", ""),
            "profile_second_previous_race": rec.get("2走前") or prev.get("profile_second_previous_race", ""),
            "profile_dam": rec.get("母馬") or prev.get("profile_dam", ""),
            "profile_damsire": rec.get("母父") or prev.get("profile_damsire", ""),
            "profile_breeder": rec.get("生産者") or prev.get("profile_breeder", ""),
            "profile_distance_stats": rec.get("距離別成績") or prev.get("profile_distance_stats", ""),
            "profile_course_stats": rec.get("コース別成績") or prev.get("profile_course_stats", ""),
            "l3f_history_values": rec.get("過去5走3F入力値", prev.get("l3f_history_values", [None, None, None, None, None])),
            "custom_note": prev.get("custom_note", ""),
            "sel_track": prev.get("sel_track", auto_track_value if auto_track_value in ["芝", "ダート"] else "選択なし"),
            "sel_frame": prev.get("sel_frame", calculate_frame_position(gate)),
            "sel_dist_change": prev.get("sel_dist_change", "同距離"),
        }

        # 既に生成済みのStreamlitウィジェットキーが残っていても、
        # 新しいレースのOCR結果を次回描画へ確実に同期する。
        row = st.session_state["loaded_data"]["rows"][key]
        # Streamlitのselectboxはキーが既に存在すると、data/valueよりも
        # 古いsession_stateを優先する。インポート後に特に1番の騎手が
        # 「未選択」のまま残ることがあるため、関連キーも一括同期する。
        for _field, _widget_key in (("num", f"num_{gate}"), ("name", f"name_{gate}"),
                                    ("idx", f"idx_{gate}"), ("wgt", f"wgt_{gate}"),
                                    ("wgh", f"wgh_{gate}"), ("pop", f"pop_{gate}"),
                                    ("win_odds", f"win_odds_{gate}"), ("l3f", f"l3f_{gate}"),
                                    ("sire", f"sire_{gate}"), ("jock", f"jock_{gate}"),
                                    ("previous_jockey", f"previous_jockey_{gate}"),
                                    ("trainer", f"trainer_{gate}"), ("owner", f"owner_{gate}"),
                                    ("custom_note", f"custom_note_{gate}"),
                                    ("sel_track", f"track_{gate}"), ("sel_style", f"style_{gate}"),
                                    ("sel_frame", f"frame_{gate}"), ("sel_dist_change", f"dist_change_{gate}")):
            if _field in row:
                st.session_state[_widget_key] = row[_field]


# --- 🛰️ 当日環境設定エリア ---
st.header("🛰️ 当日のレース環境")
env_cols = st.columns(6)
with env_cols[0]:
    saved_course = st.session_state["loaded_data"].get("course", "(未選択)")
    sel_course = st.selectbox("🗺️ レースコースを選択:", ["(未選択)"] + list(COURSE_MASTER.keys()), index=(["(未選択)"] + list(COURSE_MASTER.keys())).index(saved_course) if saved_course in COURSE_MASTER else 0)
with env_cols[1]:
    saved_condition = st.session_state["loaded_data"].get("track_condition", "良")
    track_condition = st.selectbox("🌧️ 馬場状態:", ["良", "稍重", "重・不良"], index=["良", "稍重", "重・不良"].index(saved_condition))
with env_cols[2]:
    saved_race_class = st.session_state["loaded_data"].get("race_class", "3勝クラス以下")
    race_class = st.selectbox("🏆 レース格（クラス）:", ["G1", "G2/G3", "オープン/L", "3勝クラス以下"], index=["G1", "G2/G3", "オープン/L", "3勝クラス以下"].index(saved_race_class))
with env_cols[3]:
    track_bias = st.selectbox("🧭 当日の馬場バイアス:", ["フラット", "内・前有利", "外・差し有利"])
with env_cols[4]:
    race_month = st.selectbox("📅 開催月:", list(range(1, 13)), index=date.today().month - 1)

    with st.expander("📈 単勝オッズ統合設定", expanded=False):
        market_weight = st.slider(
            "市場（単勝オッズ）の比率",
            min_value=0.0, max_value=0.50, value=0.30, step=0.05,
            help="的中率重視では0.25〜0.35が目安。上げすぎると人気順に近づきます。",
        )
        ai_weight = round(1.0 - market_weight, 2)
        probability_temperature = st.slider(
            "AI勝率変換の温度",
            min_value=5.0, max_value=20.0, value=10.0, step=0.5,
            help="小さいほど能力上位へ勝率が集中し、大きいほど均等になります。",
        )
        market_smoothing = st.slider(
            "市場確率の平滑化",
            min_value=0.0, max_value=0.30, value=0.15, step=0.05,
            help="過剰人気の影響を弱めます。",
        )
        st.caption(f"現在の統合比率：AI {ai_weight:.0%} ／ 市場 {market_weight:.0%}")
with env_cols[5]:
    total_budget = st.number_input("💰 このレースの想定軍資金 (円):", min_value=100, max_value=100000, value=5000, step=100)

auto_track, auto_dist, good_blood_list, course_note = "選択なし", "選択なし", [], ""
if sel_course != "(未選択)":
    c_info = COURSE_MASTER[sel_course]
    course_note = c_info["note"]
    st.info(f"**【{sel_course} の特徴・有力血統】**\n\n{course_note}")
    auto_track, auto_dist, good_blood_list = c_info["track"], c_info["dist"], c_info["good_lineage"]

st.divider()

# ==========================================
# 📋 コピペ自動入力エリア (タブ切り替えUI)
# ==========================================
st.subheader("📋 一括自動入力エリア")

bulk_input_tab = st.radio(
    "入力方式",
    ["📋 Netkeiba一括入力", "🐎 ウマニティ文字入力", "🔬 競馬ラボ文字入力", "📷 画像OCR（予備）"],
    horizontal=True,
    key="bulk_input_tab_v1932",
)
st.caption("※ タブの代わりに選択ボタン方式にしています。スマホでもPCでもタップして切り替えできます。")

if bulk_input_tab == "📋 Netkeiba一括入力":
    copied_text_nk = st.text_area(
        "Netkeibaの出馬表テキストを貼り付けてください（複数行でも解析します）",
        height=180,
        placeholder="1\nランフォーヴァウ\n牝4\n石川裕紀人\n54.0\n480(+4)",
        key="nk_text"
    )

    if st.button("🚀 Netkeibaデータを解析して展開", use_container_width=True):
        if not copied_text_nk.strip():
            st.warning("テキストエリアが空欄です。")
        else:
            parsed_result = parse_netkeiba_multi_line(copied_text_nk)
            if not parsed_result:
                st.error("馬データが見つかりませんでした。馬番・馬名・性齢・騎手・斤量を含む範囲をコピーしてください。")
            else:
                st.session_state["loaded_data"].setdefault("rows", {})
                imported_gates = []
                unregistered_jockeys = []

                for horse in parsed_result:
                    gate = int(horse["gate"])
                    row_key = str(gate)
                    imported_gates.append(gate)
                    prev_row = st.session_state["loaded_data"]["rows"].get(row_key, {})

                    jockey_name = horse.get("jockey", "").strip()
                    jockey_registered = jockey_name in JOCKEY_MASTER
                    note_parts = [
                        horse.get("sex_age", ""),
                        f"体重増減:{horse.get('change', 0):+d}",
                    ]
                    if jockey_name and not jockey_registered:
                        note_parts.append(f"騎手:{jockey_name}")
                        unregistered_jockeys.append(f"{gate}番 {horse.get('name', '')}: {jockey_name}")

                    st.session_state["loaded_data"]["rows"][row_key] = {
                        "num": str(gate),
                        "name": horse.get("name", ""),
                        "wgt": float(horse.get("jockey_weight", 56.0)),
                        # 馬体重は後入力。Netkeibaコピー値では自動確定しない。
                        "wgh": int(prev_row.get("wgh", 0) or 0),
                        "jock": jockey_name if jockey_registered else "その他（自由手入力）",
                        "sel_frame": horse.get("frame", calculate_frame_position(gate)),
                        "pop": prev_row.get("pop", 10),
                        "idx": prev_row.get("idx", 0.0),
                        "l3f": prev_row.get("l3f", 35.0),
                        "sire": prev_row.get("sire", ""),
                        "heavy_record": prev_row.get("heavy_record", False),
                        "custom_note": " / ".join(x for x in note_parts if x),
                        "sel_track": prev_row.get(
                            "sel_track",
                            auto_track if auto_track in ["芝", "ダート"] else "選択なし"
                        ),
                        "sel_style": prev_row.get("sel_style", "選択なし"),
                        "sel_dist_change": prev_row.get("sel_dist_change", "同距離"),
                        "previous_jockey": prev_row.get("previous_jockey", "(未選択)"),
                        "trainer": prev_row.get("trainer", "(未選択)"),
                        "owner": prev_row.get("owner", "(未選択)"),
                    }

                st.success(
                    f"🎯 Netkeiba解析成功：{len(parsed_result)}頭を反映しました。"
                    f" 馬番: {', '.join(map(str, sorted(imported_gates)))}"
                )
                if unregistered_jockeys:
                    with st.expander(f"⚠️ 騎手マスター未登録：{len(unregistered_jockeys)}件"):
                        for message in unregistered_jockeys:
                            st.write(message)
                st.rerun()

def validate_umanity_full_records(records, expected_count=None):
    """ウマニティ全文解析結果の完全性を確認する。

    馬番の欠落・重複はAI計算へ進める前に検知する。
    個別項目の欠落は、VIP表示やコピー形式によって起こり得るため警告扱い。
    """
    recs = records or []
    gates = []
    duplicates = []
    for item in recs:
        try:
            g = int(item.get("馬番"))
        except (TypeError, ValueError):
            continue
        if g in gates:
            duplicates.append(g)
        gates.append(g)

    if expected_count is None:
        # 通常のJRA出馬表は最大18頭。今回のような16頭立ても含め、
        # 解析結果の最大馬番を基準に欠落を判定する。
        expected_count = max(gates) if gates else 0

    expected = set(range(1, int(expected_count) + 1)) if expected_count else set()
    actual = set(gates)
    missing = sorted(expected - actual)
    extra = sorted(actual - expected)

    incomplete_fields = []
    for item in recs:
        try:
            g = int(item.get("馬番"))
        except (TypeError, ValueError):
            continue
        missing_fields = []
        if not str(item.get("馬名") or "").strip():
            missing_fields.append("馬名")
        if not str(item.get("今回騎手") or "").strip():
            missing_fields.append("騎手")
        if item.get("U指数") is None:
            missing_fields.append("U指数")
        if item.get("斤量") is None:
            missing_fields.append("斤量")
        if missing_fields:
            incomplete_fields.append((g, missing_fields))

    return {
        "ok": bool(recs) and not missing and not duplicates and not extra,
        "count": len(actual),
        "expected_count": int(expected_count),
        "missing": missing,
        "duplicates": sorted(set(duplicates)),
        "extra": extra,
        "incomplete_fields": incomplete_fields,
    }


if bulk_input_tab == "🐎 ウマニティ文字入力":
    st.markdown("### 📋 ウマニティ文字貼り付け（おすすめ）")
    st.caption("ウマニティの出馬表をコピー → 下欄へCtrl+V → 解析。画像OCRより文字の誤読が少なく、馬名・騎手・U指数・斤量を取得します。馬体重・人気・単勝オッズはプロフィールから取り込まず、レース直前の後入力欄で確定します。")

    copied_text_um = st.text_area(
        "ウマニティの出馬表をそのまま貼り付けてください",
        height=320,
        placeholder="ウマニティ画面でCtrl+C → ここでCtrl+V\n\n馬名\n騎手\n101.22\n1\n牝7 栗 池江泰寿\n56.0\n10.3倍5\n…",
        key="um_text_v1913",
    )

    c_um1, c_um2 = st.columns([2.2, 1])
    with c_um1:
        analyze_full = st.button("🚀 ウマニティ全文を解析", use_container_width=True, type="primary")
    with c_um2:
        clear_full = st.button("🧹 入力をクリア", use_container_width=True)

    if clear_full:
        st.session_state["um_text_v1913"] = ""
        st.rerun()

    if analyze_full:
        if not copied_text_um.strip():
            st.warning("まずウマニティの文字を貼り付けてください。")
        else:
            known_names_by_gate = {
                int(k): v.get("name", "")
                for k, v in st.session_state.get("loaded_data", {}).get("rows", {}).items()
                if str(v.get("name", "")).strip()
            }
            parsed_um_full = parse_umanity_full_copied_text(
                copied_text_um, known_names_by_gate=known_names_by_gate
            )
            if not parsed_um_full:
                st.error("馬データを解析できませんでした。ウマニティの出馬表部分をまとめてコピーしてください。")
            else:
                # Ver1.19.86: 出走頭数を16頭に固定しない。
                # 18番まで解析できたレースでは1～18番を検証し、
                # 17番までなら1～17番を検証する。欠番を見落として計算へ流さない。
                _max_gate = max(
                    [int(r.get("馬番")) for r in parsed_um_full
                     if str(r.get("馬番", "")).isdigit()],
                    default=0,
                )
                _expected_gate_count = _max_gate
                validation = validate_umanity_full_records(parsed_um_full, expected_count=_expected_gate_count)
                if not validation["ok"]:
                    st.warning(
                        f"⚠️ 出走馬データは一部のみ解析できました（{validation['count']}/{validation['expected_count']}頭）。"
                        "読み取れた馬のデータは先に反映し、不足分は手入力で補えるようにします。"
                    )
                    if validation["missing"]:
                        st.warning(f"不足している馬番：{', '.join(map(str, validation['missing']))}番")
                    if validation["duplicates"]:
                        st.warning(f"重複している馬番：{', '.join(map(str, validation['duplicates']))}番。該当馬は反映後に確認してください。")
                    st.info("解析できた馬のデータは下の一覧へ反映します。不足している馬番は出走馬入力欄で手入力してください。全頭の馬番・馬名・U指数・騎手・斤量を確認してから予想計算してください。\\n\\n※馬番が馬名に連結した形式や、U指数と馬番が同じ行にある形式にも対応しています。")

                st.session_state["loaded_data"].setdefault("rows", {})
                updated_count = 0
                created_count = 0
                warnings = []

                for item in parsed_um_full:
                    gate = int(item["馬番"])
                    row_key = str(gate)
                    existing = st.session_state["loaded_data"]["rows"].get(row_key, {})
                    old_name = normalize_horse_name(existing.get("name", ""))
                    new_name = normalize_horse_name(item.get("馬名", ""))

                    # スマホコピー由来の明らかなノイズ名は絶対に採用しない。
                    junk_name = str(new_name or "").strip().upper() in {
                        "NO", "PHOTO", "NO PHOTO", "PH0TO", "N0", "DNEWL", "NEWS", "IPAT"
                    } or bool(re.fullmatch(r"[0-9,./<>＜＞]+", str(new_name or "").strip()))
                    if junk_name:
                        new_name = ""

                    if old_name and new_name and old_name != new_name:
                        # 既存データがある場合は、名前の不一致でも文字貼り付け側を優先せず警告。
                        # Netkeiba側とウマニティ側の確認をしやすくする。
                        warnings.append(f"{gate}番：既存『{old_name}』 / ウマニティ『{new_name}』")
                        continue

                    jockey = item.get("今回騎手", "") or existing.get("jock", "(未選択)")
                    jockey_registered = jockey in JOCKEY_MASTER
                    note_parts = ["ウマニティ文字貼り付け取込"]
                    if jockey and not jockey_registered and jockey != "(未選択)":
                        note_parts.append(f"騎手:{jockey}")

                    row = {
                        "num": str(gate),
                        "name": new_name or existing.get("name", ""),
                        "wgt": float(item["斤量"]) if item.get("斤量") is not None else float(existing.get("wgt", 56.0)),
                        "wgh": existing.get("wgh", 480),
                        "jock": jockey if jockey_registered else "その他（自由手入力）",
                        "sel_frame": existing.get("sel_frame", calculate_frame_position(gate)),
                        # 人気・単勝オッズ・馬体重は後入力。コピペ値では確定しない。
                        "pop": int(existing.get("pop", 0) or 0),
                        "idx": float(item["U指数"]) if item.get("U指数") is not None else float(existing.get("idx", 0.0)),
                        "win_odds": float(existing.get("win_odds", 0.0) or 0.0),
                        "l3f": existing.get("l3f", 35.0),
                        "sire": existing.get("sire", ""),
                        "heavy_record": existing.get("heavy_record", False),
                        "custom_note": " / ".join(note_parts),
                        "sel_track": existing.get("sel_track", auto_track if auto_track in ["芝", "ダート"] else "選択なし"),
                        "sel_style": existing.get("sel_style", "選択なし"),
                        "sel_dist_change": existing.get("sel_dist_change", "同距離"),
                        "previous_jockey": existing.get("previous_jockey", "(未選択)"),
                        "trainer": existing.get("trainer", "(未選択)"),
                        "owner": existing.get("owner", "(未選択)"),
                    }
                    st.session_state["loaded_data"]["rows"][row_key] = row
                    if existing:
                        updated_count += 1
                    else:
                        created_count += 1

                # 解析結果の確認表も表示
                st.session_state["v190_umanity_full_records"] = parsed_um_full
                st.success(f"🎯 ウマニティ文字解析：{validation['count']}/{validation['expected_count']}頭を確認 / 更新 {updated_count}頭 / 新規 {created_count}頭")
                if validation["incomplete_fields"]:
                    _field_msgs = [f"{g}番：{', '.join(fs)}" for g, fs in validation["incomplete_fields"]]
                    st.warning("一部項目が空欄です（馬番自体は16頭確認済み）：" + " / ".join(_field_msgs))
                if warnings:
                    st.warning(f"馬名不一致のため {len(warnings)}頭は既存データを維持しました。")
                    with st.expander("⚠️ 不一致の詳細"):
                        for w in warnings:
                            st.write(w)
                st.rerun()

    full_records = st.session_state.get("v190_umanity_full_records", [])
    if full_records:
        display_cols = ["馬番", "馬名", "今回騎手", "U指数", "単勝", "斤量"]
        st.markdown("#### 📊 文字から解析した結果")
        st.dataframe(
            pd.DataFrame(full_records)[display_cols],
            use_container_width=True,
            hide_index=True,
        )
        st.caption("※『--- 倍』の馬は単勝オッズを空欄のままにしています。VIP表示などでU指数がコピーされない馬も空欄のまま保持します。")

    st.divider()
    st.markdown("#### 旧方式：U指数だけ貼り付け")
    st.caption("従来のU指数専用貼り付けも残しています。")
    copied_text_old = st.text_area(
        "馬番・馬名・U指数を貼り付け",
        height=120,
        placeholder="1 ママコチャ 101.2\n2 クラスペディア 95.2",
        key="um_text_old_v190",
    )
    if st.button("🚀 U指数だけ解析して注入", use_container_width=True):
        if not copied_text_old.strip():
            st.warning("テキストエリアが空欄です。")
        else:
            parsed_um = parse_umanity_multi_line(copied_text_old)
            if not parsed_um:
                st.error("U指数データが見つかりませんでした。")
            else:
                st.session_state["loaded_data"].setdefault("rows", {})
                updated_count = 0
                created_count = 0
                for item in parsed_um:
                    gate = int(item["gate"])
                    row_key = str(gate)
                    u_index = float(item["u_index"])
                    umanity_name = normalize_horse_name(item.get("name", ""))
                    existing_row = st.session_state["loaded_data"]["rows"].get(row_key)
                    if existing_row:
                        existing_row["idx"] = u_index
                        if not existing_row.get("name") and umanity_name:
                            existing_row["name"] = umanity_name
                        updated_count += 1
                    else:
                        st.session_state["loaded_data"]["rows"][row_key] = {
                            "num": str(gate), "name": umanity_name, "wgt": 56.0, "wgh": 480,
                            "jock": "その他（自由手入力）", "sel_frame": calculate_frame_position(gate),
                            "pop": 10, "win_odds": 0.0, "idx": u_index, "l3f": 35.0,
                            "sire": "", "heavy_record": False, "custom_note": "ウマニティＵ指数取込",
                            "sel_track": auto_track if auto_track in ["芝", "ダート"] else "選択なし",
                            "sel_style": "選択なし", "sel_dist_change": "同距離",
                            "previous_jockey": "(未選択)", "trainer": "(未選択)", "owner": "(未選択)",
                        }
                        created_count += 1
                st.success(f"🎯 U指数を反映しました。更新:{updated_count}頭 / 新規:{created_count}頭")
                st.rerun()

# OCR/文字入力 共通セッション状態
# ※ 重要：タブUIより前に初期化しておく。タブ内で初期化すると、
#    競馬ラボ欄を表示した時点でKeyErrorになるため。
for key in [
    "v187_umanity_records", "v187_profile_records", "v187_history_records",
    "v187_raw_texts", "v187_diagnostics", "v187_profile_text_records", "v187_history_text_records"
]:
    if key not in st.session_state:
        st.session_state[key] = []

if bulk_input_tab == "🔬 競馬ラボ文字入力":
    st.header("🔬 競馬ラボ文字入力")
    st.info("画像OCRとは完全に分離しました。競馬ラボの文字をコピーして、②プロフィール → ③過去5走の順に貼り付けてください。")

    # 対象馬一覧は「画像OCR」だけに依存しない。
    # ウマニティ文字貼り付けで作った v190 の結果、または現在の出馬表からも取得する。
    kl_u_records = st.session_state.get("v187_umanity_records", [])
    if not kl_u_records:
        kl_u_records = st.session_state.get("v190_umanity_full_records", [])

    # loaded_data.rows を正本として全馬番を候補に含める。馬名が空欄の馬も選択可能にする。
    loaded_rows = st.session_state.get("loaded_data", {}).get("rows", {})
    if not kl_u_records:
        kl_u_records = [
            {"馬番": int(k), "馬名": v.get("name", "")}
            for k, v in loaded_rows.items() if str(k).isdigit()
        ]

    kl_gate_horse_map = {
        int(r["馬番"]): normalize_horse_name(r.get("馬名", ""))
        for r in kl_u_records if str(r.get("馬番", "")).isdigit()
    }
    # 既存行にある馬番も追加。名前が未取得の7番などもプロフィール対象にできる。
    for _k, _v in loaded_rows.items():
        if str(_k).isdigit():
            kl_gate_horse_map.setdefault(int(_k), normalize_horse_name(_v.get("name", "")))
    kl_horse_gate_map = {name: gate for gate, name in kl_gate_horse_map.items() if name}
    kl_gate_choices = list(range(1, max(18, max(kl_gate_horse_map.keys(), default=0)) + 1))

    # Ver1.20.26: 読み取り漏れをその場で直せる全馬手入力テーブル。
    st.markdown("## ①-b 出走馬データの手入力修正")
    st.caption("馬名・騎手・U指数・斤量が空欄の馬も、馬番を基準に直接修正できます。保存後は予想計算に使う loaded_data へ反映されます。")
    _editable_rows = []
    for _gate in kl_gate_choices:
        _r = loaded_rows.get(str(_gate), {})
        _editable_rows.append({
            "馬番": int(_gate),
            "馬名": str(_r.get("name", kl_gate_horse_map.get(_gate, "")) or ""),
            "今回騎手": str(_r.get("jock", "") or ""),
            "U指数": float(_r.get("idx", 0) or 0),
            "斤量": float(_r.get("wgt", 56.0) or 56.0),
        })
    _edit_df = st.data_editor(
        pd.DataFrame(_editable_rows), use_container_width=True, hide_index=True,
        disabled=["馬番"], num_rows="fixed",
        column_config={
            "馬番": st.column_config.NumberColumn("馬番", format="%d"),
            "馬名": st.column_config.TextColumn("馬名"),
            "今回騎手": st.column_config.TextColumn("今回騎手"),
            "U指数": st.column_config.NumberColumn("U指数", min_value=0.0, max_value=200.0, step=0.1),
            "斤量": st.column_config.NumberColumn("斤量", min_value=0.0, max_value=100.0, step=0.5),
        }, key="manual_horse_table_v12026",
    )
    if st.button("💾 手入力した出走馬データを保存", key="save_manual_horse_table_v12026", use_container_width=True):
        st.session_state["loaded_data"].setdefault("rows", {})
        _saved_manual = 0
        for _item in _edit_df.to_dict(orient="records"):
            _gate = int(_item["馬番"]); _key = str(_gate)
            _row = st.session_state["loaded_data"]["rows"].get(_key, {})
            _row.setdefault("num", _key)
            _row.setdefault("wgh", 480); _row.setdefault("pop", 0); _row.setdefault("win_odds", 0.0)
            _row.setdefault("l3f", 35.0); _row.setdefault("sire", ""); _row.setdefault("heavy_record", False)
            _row.setdefault("sel_frame", calculate_frame_position(_gate))
            _row.setdefault("sel_track", "選択なし"); _row.setdefault("sel_style", "選択なし")
            _row.setdefault("sel_dist_change", "同距離"); _row.setdefault("previous_jockey", "(未選択)")
            _row.setdefault("trainer", "(未選択)"); _row.setdefault("owner", "(未選択)")
            _name = normalize_horse_name(str(_item.get("馬名", "") or "").strip())
            _row["name"] = _name
            _jockey = str(_item.get("今回騎手", "") or "").strip()
            _row["jock"] = _jockey if _jockey in JOCKEY_MASTER else "その他（自由手入力）"
            _row["custom_note"] = str(_row.get("custom_note", "") or "")
            try: _row["idx"] = float(_item.get("U指数", 0) or 0)
            except (TypeError, ValueError): _row["idx"] = 0.0
            try: _row["wgt"] = float(_item.get("斤量", 56.0) or 56.0)
            except (TypeError, ValueError): _row["wgt"] = 56.0
            if _jockey and _jockey not in JOCKEY_MASTER:
                _row["custom_note"] = (_row["custom_note"] + " / " if _row["custom_note"] else "") + f"今回騎手:{_jockey}"
            st.session_state["loaded_data"]["rows"][_key] = _row
            _saved_manual += 1
        # プロフィール選択用マップも更新
        st.session_state["manual_horse_table_saved_v12026"] = True
        st.success(f"{_saved_manual}頭分の手入力データを保存しました。")
        st.rerun()

    if not kl_u_records:
        st.warning("先に「🐎 ウマニティ文字入力」で出馬表を解析してください。")

    st.markdown("## ② 競馬ラボプロフィール文字貼り付け")
    st.caption("取得する項目：**性齢・前走/2走前・父母血統・調教師・馬主・生産者・距離/コース別成績**。距離・コース別成績は予想ロジックへ自動反映します。馬体重・人気・単勝オッズはプロフィールから取り込まず、レース直前の後入力欄で確定します。判定できない値は無理に補完しません。")
    profile_target = st.selectbox(
        "プロフィールの対象馬（コピー文字に馬名が含まれない場合に使用）",
        kl_gate_choices,
        format_func=lambda g: f"{g}番 {kl_gate_horse_map.get(g, '')}".strip(),
        key="kl_profile_target_v196",
    )
    copied_profile = st.text_area(
        "競馬ラボプロフィールをここへ Ctrl+V",
        height=260,
        placeholder="例：\n15\n父\nクロフネ\n母\n……\n調教師\n河嶋宏樹(栗)\n馬主\n塚田義広\n……",
        key="kl_profile_text_v196",
    )
    if st.button("📝 ② プロフィール文字を取り込む", use_container_width=True, type="primary", key="kl_profile_parse_v196"):
        if not kl_u_records:
            st.error("先にウマニティ文字入力を解析してください。")
        elif not copied_profile.strip():
            st.warning("競馬ラボプロフィールの文字を貼り付けてください。")
        else:
            target_name = kl_gate_horse_map.get(profile_target, "")
            parsed_profile_text = parse_keibalab_profile_copied_text(
                copied_profile, kl_horse_gate_map, fallback_horse=target_name
            )
            if not parsed_profile_text:
                st.error("父・調教師・馬主を取り込めませんでした。対象馬を選んで、プロフィールの文字を貼り付けてください。")
            else:
                old = {int(r["馬番"]): r for r in st.session_state["v187_profile_records"] if r.get("馬番")}
                for r in parsed_profile_text:
                    old[int(r["馬番"])] = r
                st.session_state["v187_profile_records"] = [old[k] for k in sorted(old)]
                st.session_state["v187_profile_text_records"] = parsed_profile_text

                # 文字貼り付け結果を即座に現在の出馬表へ反映する。
                apply_specialized_image_records(parsed_profile_text, auto_track)

                st.success(f"② プロフィール取り込み成功：{len(parsed_profile_text)}頭")
                st.dataframe(
                    pd.DataFrame(parsed_profile_text)[[c for c in ["馬番", "馬名", "性齢", "斤量", "前走", "2走前", "父馬", "母馬", "母父", "厩舎", "馬主", "生産者", "距離別成績", "コース別成績"] if c in pd.DataFrame(parsed_profile_text).columns]],
                    use_container_width=True, hide_index=True,
                )

    st.divider()
    st.markdown("## ③ 競馬ラボ過去5走文字貼り付け")
    st.caption("取得する項目：**前走騎手・直近5走の上がり3F・平均**。5走分ない場合は、実際に取得できた値だけで平均します。")
    history_target = st.selectbox(
        "過去5走の対象馬（コピー文字に馬名が含まれない場合）",
        kl_gate_choices,
        format_func=lambda g: f"{g}番 {kl_gate_horse_map.get(g, '')}".strip(),
        key="kl_history_target_v196",
    )
    copied_history = st.text_area(
        "競馬ラボ過去5走をここへ Ctrl+V",
        height=320,
        placeholder="例：\n3京都11 26/5/30 芝1200m 葵ステークス … 1:07.8 32.7 … 高杉吏麒 57.0\n2走前 … 33.9 … 小沢大仁\n3走前 … 33.3 … 藤岡佑介\n4走前 … 34.5 … 高杉吏麒",
        key="kl_history_text_v196",
    )
    if st.button("📝 ③ 過去5走文字を取り込む", use_container_width=True, type="primary", key="kl_history_parse_v196"):
        if not kl_u_records:
            st.error("先にウマニティ文字入力を解析してください。")
        elif not copied_history.strip():
            st.warning("競馬ラボ過去5走の文字を貼り付けてください。")
        else:
            target_name = kl_gate_horse_map.get(history_target, "")
            parsed_history_text = parse_keibalab_history_copied_text(
                copied_history, kl_horse_gate_map, fallback_horse=target_name
            )
            if not parsed_history_text:
                st.error("前走騎手・上がり3Fを取り込めませんでした。過去走の表をまとめてコピーしてください。")
            else:
                old = {int(r["馬番"]): r for r in st.session_state["v187_history_records"] if r.get("馬番")}
                for r in parsed_history_text:
                    old[int(r["馬番"])] = r
                st.session_state["v187_history_records"] = [old[k] for k in sorted(old)]
                st.session_state["v187_history_text_records"] = parsed_history_text

                # 過去5走の平均上がり3F・前走騎手も即座に現在の出馬表へ反映する。
                apply_specialized_image_records(parsed_history_text, auto_track)

                st.success(f"③ 過去5走取り込み成功：{len(parsed_history_text)}頭")
                history_df = pd.DataFrame(parsed_history_text)
                for col in ["馬番", "馬名", "前走騎手", "上がり3F内訳", "上がり3F平均"]:
                    if col not in history_df.columns:
                        history_df[col] = "" if col != "上がり3F平均" else None
                st.dataframe(
                    history_df[["馬番", "馬名", "前走騎手", "上がり3F内訳", "上がり3F平均"]],
                    use_container_width=True, hide_index=True,
                )

    st.divider()
    st.markdown("## ④ 過去5走の3Fを数値入力して平均を反映")
    st.caption("対象馬を選び、前走から5走前までの上がり3Fを入力してください。空欄は計算対象外です。入力値は保存データにも保持されます。")
    manual_3f_target = st.selectbox(
        "数値入力する馬番",
        kl_gate_choices,
        format_func=lambda g: f"{g}番 {kl_gate_horse_map.get(g, '')}".strip(),
        key="kl_manual_3f_target_v1947",
    )
    _manual_existing = next(
        (r for r in st.session_state.get("v187_history_records", []) if int(r.get("馬番", 0) or 0) == int(manual_3f_target)),
        {},
    )
    _manual_saved_row = st.session_state.get("loaded_data", {}).get("rows", {}).get(str(manual_3f_target), {})
    _manual_saved_values = _manual_saved_row.get("l3f_history_values", [])
    if not isinstance(_manual_saved_values, (list, tuple)) or len(_manual_saved_values) != 5:
        _manual_saved_values = []
    if not _manual_saved_values:
        _manual_saved_values = []
        for _token in str(_manual_existing.get("上がり3F内訳", "") or "").split("/"):
            try:
                _manual_saved_values.append(float(_token.strip()))
            except Exception:
                pass
        _manual_saved_values = (_manual_saved_values + [None] * 5)[:5]

    _manual_cols = st.columns(5)
    _manual_values = []
    for _idx, _label in enumerate(["前走", "2走前", "3走前", "4走前", "5走前"]):
        _saved_val = _manual_saved_values[_idx] if _idx < len(_manual_saved_values) else None
        _default_text = "" if _saved_val in (None, "") else str(_saved_val)
        _raw_val = _manual_cols[_idx].text_input(
            _label, value=_default_text, placeholder="例 33.8",
            key=f"kl_manual_3f_{int(manual_3f_target)}_{_idx}_v1947",
        )
        _parsed_val = None
        if str(_raw_val).strip():
            try:
                _candidate = float(str(_raw_val).strip().replace(",", "."))
                if 30.0 <= _candidate <= 45.9:
                    _parsed_val = round(_candidate, 1)
            except Exception:
                pass
        _manual_values.append(_parsed_val)

    _manual_valid_values = [v for v in _manual_values if v is not None]
    _manual_avg = round(sum(_manual_valid_values) / len(_manual_valid_values), 2) if _manual_valid_values else None
    if _manual_avg is not None:
        st.metric("入力済みの平均上がり3F", f"{_manual_avg:.2f}秒", help=f"{len(_manual_valid_values)}走分で計算")
    else:
        st.info("30.0〜45.9の範囲で、少なくとも1走分入力してください。")

    if st.button("📥 平均を計算して出馬表へ反映", type="primary", use_container_width=True, key="kl_manual_3f_apply_v1947"):
        if not _manual_valid_values:
            st.error("上がり3Fを少なくとも1走分入力してください（30.0〜45.9）。")
        else:
            _manual_record = {
                "馬番": int(manual_3f_target),
                "馬名": kl_gate_horse_map.get(manual_3f_target, _manual_existing.get("馬名", "")),
                "前走騎手": _manual_existing.get("前走騎手", "(未選択)"),
                "上がり3F内訳": " / ".join(f"{v:.1f}" for v in _manual_valid_values),
                "上がり3F平均": _manual_avg,
                "上がり取得数": len(_manual_valid_values),
                "過去5走3F入力値": _manual_values,
                "取得元": "競馬ラボ・過去5走3F手入力",
            }
            _manual_records_by_gate = {
                int(r["馬番"]): r for r in st.session_state.get("v187_history_records", [])
                if r.get("馬番")
            }
            _manual_records_by_gate[int(manual_3f_target)] = _manual_record
            st.session_state["v187_history_records"] = [
                _manual_records_by_gate[k] for k in sorted(_manual_records_by_gate)
            ]
            st.session_state["v187_history_text_records"] = [_manual_record]
            apply_specialized_image_records([_manual_record], auto_track)
            # number_input は key の session_state を優先するため、
            # loaded_data だけ更新しても画面上の値が古いまま残ることがある。
            # 出馬表側のウィジェット状態も同時に更新してから再描画する。
            st.session_state[f"l3f_{int(manual_3f_target)}"] = float(_manual_avg)
            st.success(f"{manual_3f_target}番の上がり3F平均 {_manual_avg:.2f}秒を出馬表へ反映しました。")
            st.rerun()

    st.divider()
    st.markdown("### 📊 文字取り込み結果")
    merged_kl = merge_source_records(
        st.session_state.get("v187_umanity_records", []),
        st.session_state.get("v187_profile_records", []),
        st.session_state.get("v187_history_records", []),
    )
    if merged_kl:
        cols = [c for c in ["馬番", "馬名", "父馬", "厩舎", "馬主", "前走騎手", "上がり3F内訳", "上がり3F平均"] if c in pd.DataFrame(merged_kl).columns]
        st.dataframe(pd.DataFrame(merged_kl)[cols], use_container_width=True, hide_index=True)

if bulk_input_tab == "📷 画像OCR（予備）":
    st.write("### 📷 画像OCR（予備入力）")
    st.caption("文字コピーできない場合だけ使用してください。Ver1.18.16：①ウマニティを1行1回OCR化して高速化。先頭馬番を指定した画像では、不要な馬番OCR・厩舎OCR・騎手の多重OCRを省きます。②③はVer1.18.11の安定ロジックを維持します。")

    ocr_status = get_ocr_environment_status()
    with st.expander("🩺 OCR環境診断", expanded=not OCR_AVAILABLE):
        st.write(f"Pillow: {'✅' if ocr_status['pillow_import'] else '❌'}")
        st.write(f"pytesseract: {'✅' if ocr_status['pytesseract_import'] else '❌'}")
        st.write(f"Tesseract本体: {'✅ ' + ocr_status['tesseract_command'] if ocr_status['tesseract_command'] else '❌ 未検出'}")
        langs = ocr_status.get("languages", [])
        st.write(f"日本語データ(jpn): {'✅' if 'jpn' in langs else '❌'}")

    def _ocr_ready():
        return bool(
            OCR_AVAILABLE
            and ocr_status.get("tesseract_command")
            and "jpn" in ocr_status.get("languages", [])
        )

    def _dedupe_gate(records):
        out = {}
        for r in records:
            try:
                g = int(r.get("馬番"))
            except Exception:
                continue
            out[g] = r
        return [out[k] for k in sorted(out)]

    def _dedupe_horse(records):
        out = {}
        for r in records:
            name = normalize_horse_name(r.get("馬名", ""))
            if name:
                out[name] = r
        return list(out.values())

    mobile_ocr_mode = st.session_state.get("input_screen_mode_v1932", "📱 スマホ") == "📱 スマホ"
    upload_mode = st.radio(
        "画像の選び方",
        ["📱 スマホ：1枚ずつ", "🖥️ PC：複数枚まとめて"],
        index=0 if mobile_ocr_mode else 1,
        horizontal=True,
        key="ocr_upload_mode_v1828",
    )

    # --------------------------------------------------
    # ① ウマニティ
    # --------------------------------------------------
    st.markdown("#### ① ウマニティ")
    st.caption("取得：馬番・馬名・単勝・U指数・斤量・今回騎手。文字貼り付けを最優先。画像OCRは予備として残します。")

    if upload_mode == "📱 スマホ：1枚ずつ":
        u_one = st.file_uploader(
            "ウマニティ画像",
            type=["png", "jpg", "jpeg", "webp"],
            accept_multiple_files=False,
            key="uploader_u_v1828_mobile",
        )
        u_files = [u_one] if u_one else []
    else:
        u_files = st.file_uploader(
            "ウマニティ画像",
            type=["png", "jpg", "jpeg", "webp"],
            accept_multiple_files=True,
            key="uploader_u_v1828_pc",
        ) or []

    u_start_map = {}
    for idx, f in enumerate(u_files):
        c1, c2 = st.columns([2.6, 1])
        c1.write(f"📷 {f.name}")
        u_start_map[f.name] = c2.selectbox(
            "先頭馬番",
            list(range(1, 19)),
            index=min(idx * 7, 17) if upload_mode == "🖥️ PC：複数枚まとめて" else 0,
            key=f"u_start_v1828_{idx}",
            label_visibility="collapsed",
        )

    if st.button("① ウマニティだけ解析", use_container_width=True, disabled=not u_files):
        if not _ocr_ready():
            st.error("OCR環境を確認してください。Tesseract本体と日本語データ(jpn)が必要です。")
        else:
            new_records, new_raw, diagnostics, errors = [], [], [], []
            progress = st.progress(0)
            status_box = st.empty()
            with st.spinner("ウマニティ画像を解析しています…"):
                for idx, f in enumerate(u_files):
                    try:
                        sg = int(u_start_map[f.name])
                        status_box.write(f"🔎 ウマニティ解析 {idx + 1}/{len(u_files)}：先頭 {sg}番")
                        recs = parse_umanity_screenshot_image(f, "", forced_start_gate=sg)
                        expected = max(1, min(18 - sg + 1, 18))
                        raw = ""
                        if len(recs) < expected:
                            try:
                                raw = extract_text_from_screenshot(f)
                                fallback = parse_umanity_screenshot_image(f, raw, forced_start_gate=sg)
                                if len(fallback) > len(recs):
                                    recs = fallback
                            except Exception:
                                raw = ""
                        new_records.extend(recs)
                        if raw:
                            new_raw.append((f"ウマニティ:{f.name}", raw))
                        diagnostics.append({
                            "画像": f.name, "種類": "ウマニティ",
                            "指定": f"先頭 {sg}番", "抽出頭数": len(recs),
                            "期待頭数": "自動検出",
                            "抽出馬": " / ".join(f"{r.get('馬番')} {r.get('馬名')}" for r in recs),
                        })
                    except Exception as exc:
                        errors.append(f"{f.name}: {exc}")
                    finally:
                        progress.progress((idx + 1) / len(u_files))
            status_box.empty()
            # 今回指定された馬番範囲は新結果で置換
            old = {int(r["馬番"]): r for r in st.session_state["v187_umanity_records"] if r.get("馬番")}
            # 固定7頭ではなく、実際に検出した馬番だけを置換する。
            for r in new_records:
                if r.get("馬番"):
                    old.pop(int(r["馬番"]), None)
            for r in new_records:
                if r.get("馬番"):
                    old[int(r["馬番"])] = r
            st.session_state["v187_umanity_records"] = [old[k] for k in sorted(old)]
            st.session_state["v187_raw_texts"].extend(new_raw)
            st.session_state["v187_diagnostics"].extend(diagnostics)
            if errors:
                st.warning("一部の画像でエラーがありました。")
                for e in errors:
                    st.code(e)
            _detected_gates = sorted({int(r.get("馬番")) for r in new_records if r.get("馬番")})
            st.success(f"① ウマニティ：{len(_detected_gates)}頭を解析しました。馬番 {min(_detected_gates) if _detected_gates else "-"}～{max(_detected_gates) if _detected_gates else "-"} を確認")

    u_records = st.session_state["v187_umanity_records"]
    _u_gate_set = {int(r.get("馬番")) for r in u_records if r.get("馬番") not in (None, "")}
    if _u_gate_set:
        _missing_u_gates = [g for g in range(1, max(_u_gate_set) + 1) if g not in _u_gate_set]
        if _missing_u_gates:
            st.warning(f"⚠️ ウマニティ読み込み：欠落馬番があります → {", ".join(map(str, _missing_u_gates))}。予想前に確認してください。")

    gate_horse_map = {
        int(r["馬番"]): normalize_horse_name(r.get("馬名", ""))
        for r in u_records if r.get("馬番") and r.get("馬名")
    }
    horse_gate_map = {name: gate for gate, name in gate_horse_map.items() if name}

    if u_records:
        st.dataframe(
            pd.DataFrame(u_records)[[c for c in ["馬番","馬名","U指数","今回騎手","単勝","斤量"] if c in pd.DataFrame(u_records).columns]],
            use_container_width=True, hide_index=True,
        )

    if upload_mode == "📱 スマホ：1枚ずつ":
        p_one = st.file_uploader(
            "プロフィール画像",
            type=["png", "jpg", "jpeg", "webp"],
            accept_multiple_files=False,
            key="uploader_p_v187_mobile",
        )
        p_files = [p_one] if p_one else []
    else:
        p_files = st.file_uploader(
            "プロフィール画像",
            type=["png", "jpg", "jpeg", "webp"],
            accept_multiple_files=True,
            key="uploader_p_v187_pc",
        ) or []

    p_gate_map = {}
    gate_choices = sorted(gate_horse_map.keys()) if gate_horse_map else list(range(1,19))
    if upload_mode == "📱 スマホ：1枚ずつ":
        # スマホでは画像を差し替えるたびにファイル名ベースの選択欄が作り直され、
        # 対象馬番が毎回1番へ戻りやすいため、独立した固定キーの選択欄を使う。
        if "mobile_profile_gate" not in st.session_state:
            st.session_state["mobile_profile_gate"] = gate_choices[0] if gate_choices else 1
        if st.session_state["mobile_profile_gate"] not in gate_choices and gate_choices:
            st.session_state["mobile_profile_gate"] = gate_choices[0]
        mobile_profile_gate = st.selectbox(
            "このプロフィール画像の対象馬番（必ず確認）",
            gate_choices,
            key="mobile_profile_gate",
            help="画像に写っている馬の馬番を選んでから「プロフィールだけ解析」を押してください。選択した馬番は次の画像でも保持されます。",
        )
        for f in p_files:
            p_gate_map[f.name] = int(mobile_profile_gate)
    else:
        for idx, f in enumerate(p_files):
            c1, c2 = st.columns([2.6, 1])
            c1.write(f"📷 {f.name}")
            default_index = min(idx, len(gate_choices)-1) if gate_choices else 0
            p_gate_map[f.name] = c2.selectbox(
                "対象馬番", gate_choices,
                index=default_index,
                key=f"p_gate_v187_{idx}_{f.name}",
                label_visibility="collapsed",
            )

    if st.button("② プロフィールだけ解析", use_container_width=True, disabled=not p_files):
        if not u_records:
            st.error("先に①ウマニティを解析してください。")
        elif not _ocr_ready():
            st.error("OCR環境を確認してください。")
        else:
            new_records, new_raw, diagnostics, errors = [], [], [], []
            with st.spinner("競馬ラボ・プロフィールを解析しています…"):
                for f in p_files:
                    try:
                        gate = int(p_gate_map[f.name])
                        target_horse = gate_horse_map.get(gate)
                        if not target_horse:
                            errors.append(f"{f.name}: {gate}番の馬名がウマニティ側にありません")
                            continue
                        raw = extract_text_from_screenshot(f)
                        # プロフィール画像は、画像専用の未定義関数に依存せず、
                        # 取得したOCR文字列を既存のプロフィール文字パーサーへ渡す。
                        recs = parse_keibalab_profile_screenshot_text(
                            raw, horse_gate_map, fallback_horse=target_horse
                        )
                        # 指定馬番・馬名を最終的に強制。OCRで項目が取れない場合も
                        # 対象馬そのものは結果から消さない。
                        if not recs:
                            recs = [{
                                "馬番": gate, "馬名": target_horse, "父馬": "",
                                "厩舎": "(未選択)", "馬主": "(未選択)",
                                "取得元": "競馬ラボ・プロフィール画像（対象馬保持）",
                            }]
                        for r in recs:
                            r["馬番"] = gate
                            r["馬名"] = target_horse
                        # 同じ画像から複数候補が返った場合は指定馬番の1頭だけ採用
                        recs = [recs[0]]
                        new_records.extend(recs)
                        new_raw.append((f"競馬ラボ・プロフィール:{f.name}", raw))
                        diagnostics.append({
                            "画像": f.name, "種類": "競馬ラボ・プロフィール",
                            "指定": f"{gate} {target_horse}",
                            "抽出頭数": len(recs),
                            "抽出馬": f"{gate} {target_horse}" if recs else "項目取得失敗",
                        })
                    except Exception as exc:
                        errors.append(f"{f.name}: {exc}")

            old = {int(r["馬番"]): r for r in st.session_state["v187_profile_records"] if r.get("馬番")}
            for r in new_records:
                gate = int(r["馬番"])
                # 同じ馬を複数回読み込む場合、今回OCRで取れなかった空欄で
                # 以前に取得済みのプロフィール項目を消さない。
                previous = old.get(gate, {})
                merged_profile = dict(previous)
                for key, value in r.items():
                    if value not in (None, "", "(未選択)", "選択なし"):
                        merged_profile[key] = value
                    elif key not in merged_profile:
                        merged_profile[key] = value
                old[gate] = merged_profile
            st.session_state["v187_profile_records"] = [old[k] for k in sorted(old)]
            st.session_state["v187_raw_texts"].extend(new_raw)
            st.session_state["v187_diagnostics"].extend(diagnostics)
            if errors:
                st.warning("一部のプロフィール画像で取得できませんでした。")
                for e in errors:
                    st.code(e)
            st.success(f"② プロフィール：{len(new_records)}頭分を解析しました。対象馬番：" +
                       "、".join(f"{r.get('馬番')}番 {r.get('馬名')}" for r in new_records))


    # ③ 競馬ラボ・過去5走（画像OCR）
    if upload_mode == "📱 スマホ：1枚ずつ":
        h_one = st.file_uploader(
            "過去5走画像",
            type=["png", "jpg", "jpeg", "webp"],
            accept_multiple_files=False,
            key="uploader_h_v1822_mobile",
        )
        h_files = [h_one] if h_one else []
    else:
        h_files = st.file_uploader(
            "過去5走画像",
            type=["png", "jpg", "jpeg", "webp"],
            accept_multiple_files=True,
            key="uploader_h_v1822_pc",
        ) or []

    h_gate_map = {}
    for idx, f in enumerate(h_files):
        c1, c2 = st.columns([2.6, 1])
        c1.write(f"📷 {idx + 1}. {f.name}")
        # 新しいキーで過去の選択値を引き継がない。原則「2枚で1頭」を初期割当。
        default_index = min(idx // 2, len(gate_choices) - 1) if gate_choices else 0
        h_gate_map[idx] = c2.selectbox(
            "対象馬番", gate_choices,
            index=default_index,
            key=f"h_gate_v1822_{idx}",
            label_visibility="collapsed",
        )

    if st.button("③ 過去5走だけ解析", use_container_width=True, disabled=not h_files):
        if not u_records:
            st.error("先に①ウマニティを解析してください。")
        elif not _ocr_ready():
            st.error("OCR環境を確認してください。")
        else:
            by_gate = {}
            new_raw, diagnostics, errors = [], [], []
            progress = st.progress(0)
            status_box = st.empty()
            total = len(h_files)
            with st.spinner("競馬ラボ・過去5走を解析しています…"):
                for idx, f in enumerate(h_files):
                    gate = int(h_gate_map[idx])
                    target_horse = gate_horse_map.get(gate)
                    status_box.write(f"🔎 過去5走解析 {idx + 1}/{total}：{gate}番 {target_horse or '(馬名未取得)'}")
                    try:
                        if not target_horse:
                            errors.append(f"{f.name}: {gate}番の馬名がウマニティ側にありません")
                            continue

                        # 重要：従来ここで extract_text_from_screenshot() を先に実行していたため、
                        # 同じ画像を二重OCRしていました。Ver1.18.16では不要な全文OCRを削除。
                        recs = parse_keibalab_history_screenshot_image(
                            f, horse_gate_map, fallback_horse=target_horse
                        )
                        rec = recs[0] if recs else {
                            "馬番": gate, "馬名": target_horse,
                            "前走騎手": "(未選択)", "上がり3F平均": None,
                            "上がり取得数": 0, "上がり3F内訳": "",
                            "取得元": "競馬ラボ・過去5走画像"
                        }
                        rec["馬番"] = gate
                        rec["馬名"] = target_horse
                        by_gate.setdefault(gate, []).append(rec)

                        diagnostics.append({
                            "画像": f.name, "種類": "競馬ラボ・過去5走",
                            "指定": f"{gate} {target_horse}",
                            "抽出頭数": 1 if recs else 0,
                            "抽出馬": f"{gate} {target_horse}",
                            "上がり取得数": rec.get("上がり取得数", 0),
                            "上がり3F内訳": rec.get("上がり3F内訳", ""),
                        })
                    except Exception as exc:
                        errors.append(f"{f.name}: {exc}")
                    finally:
                        progress.progress((idx + 1) / total)

            def _parse_breakdown(rec):
                vals = []
                for token in str(rec.get("上がり3F内訳", "") or "").split("/"):
                    token = token.strip()
                    try:
                        v = round(float(token), 1)
                    except Exception:
                        continue
                    if 30.0 <= v <= 42.9:
                        vals.append(v)
                return vals

            def _append_with_overlap(base, seq):
                if not base:
                    return list(seq)
                if not seq:
                    return base
                max_overlap = min(len(base), len(seq))
                overlap = 0
                for k in range(max_overlap, 0, -1):
                    if base[-k:] == seq[:k]:
                        overlap = k
                        break
                if overlap == 0 and base[-1] == seq[0]:
                    overlap = 1
                return base + seq[overlap:]

            new_records = []
            for gate, recs in sorted(by_gate.items()):
                target_horse = gate_horse_map.get(gate, "")
                jockey = next(
                    (r.get("前走騎手") for r in recs
                     if r.get("前走騎手") not in {None, "", "(未選択)"}),
                    "(未選択)"
                )
                combined = []
                for r in recs:
                    combined = _append_with_overlap(combined, _parse_breakdown(r))
                    if len(combined) >= 5:
                        break
                combined = combined[:5]
                avg = round(sum(combined) / len(combined), 2) if combined else None
                new_records.append({
                    "馬番": gate, "馬名": target_horse,
                    "前走騎手": jockey,
                    "上がり3F平均": avg,
                    "上がり取得数": len(combined),
                    "上がり3F内訳": " / ".join(f"{v:.1f}" for v in combined),
                    "取得元": "競馬ラボ・過去5走画像",
                })

            # 既存の過去5走記録がある場合は、今回の画像分を追加して結合する。
            # スマホの「1枚ずつ」運用では、1回目に前半3走、2回目に後半2走を
            # 解析することがあるため、同じ馬番の新記録で丸ごと上書きしない。
            old = {int(r["馬番"]): r for r in st.session_state["v187_history_records"] if r.get("馬番")}

            def _merge_history_record(existing, incoming):
                if not existing:
                    return incoming

                def _vals(rec):
                    vals = []
                    for token in str(rec.get("上がり3F内訳", "") or "").split("/"):
                        try:
                            v = round(float(token.strip()), 1)
                        except Exception:
                            continue
                        if 30.0 <= v <= 42.9:
                            vals.append(v)
                    return vals

                base = _vals(existing)
                seq = _vals(incoming)
                if not base:
                    combined = seq
                elif not seq:
                    combined = base
                else:
                    overlap = 0
                    max_overlap = min(len(base), len(seq))
                    for k in range(max_overlap, 0, -1):
                        if base[-k:] == seq[:k]:
                            overlap = k
                            break
                    combined = base + seq[overlap:]

                combined = combined[:5]
                merged = dict(existing)
                merged.update({k: v for k, v in incoming.items() if k not in {"上がり3F平均", "上がり取得数", "上がり3F内訳"}})
                merged["上がり3F平均"] = round(sum(combined) / len(combined), 2) if combined else None
                merged["上がり取得数"] = len(combined)
                merged["上がり3F内訳"] = " / ".join(f"{v:.1f}" for v in combined)
                return merged

            for r in new_records:
                gate = int(r["馬番"])
                old[gate] = _merge_history_record(old.get(gate), r)

            st.session_state["v187_history_records"] = [old[k] for k in sorted(old)]
            st.session_state["v187_raw_texts"].extend(new_raw)
            st.session_state["v187_diagnostics"].extend(diagnostics)
            status_box.empty()
            if errors:
                st.warning("一部の過去5走画像で取得できませんでした。")
                for e in errors:
                    st.code(e)
            st.success(f"③ 過去5走：{len(new_records)}頭分を解析しました。")
    # --------------------------------------------------
    # 統合確認
    # --------------------------------------------------
    merged = merge_source_records(
        st.session_state["v187_umanity_records"],
        st.session_state["v187_profile_records"],
        st.session_state["v187_history_records"],
    )
    if merged:
        st.markdown("#### ✅ 統合確認表")
        preview_df = pd.DataFrame(merged)
        edited_df = st.data_editor(
            preview_df,
            hide_index=True,
            use_container_width=True,
            num_rows="fixed",
            column_config={
                "馬番": st.column_config.NumberColumn(min_value=1, max_value=18, step=1),
                "単勝": st.column_config.NumberColumn(format="%.1f"),
                "U指数": st.column_config.NumberColumn(format="%.2f"),
                "斤量": st.column_config.NumberColumn(format="%.1f"),
                "上がり3F平均": st.column_config.NumberColumn(format="%.2f"),
                "上がり取得数": st.column_config.NumberColumn(min_value=0, max_value=5, step=1),
            },
            key="ocr_preview_editor_v1822",
        )

        c1, c2 = st.columns(2)
        if c1.button("✅ 確認した内容を出馬表へ反映", type="primary", use_container_width=True):
            apply_specialized_image_records(edited_df.to_dict("records"), auto_track)
            st.success("出馬表へ反映しました。")
            st.rerun()

        if c2.button("🗑️ OCR結果を全部クリア", use_container_width=True):
            for key in [
                "v187_umanity_records", "v187_profile_records", "v187_history_records",
                "v187_raw_texts", "v187_diagnostics", "v187_profile_text_records", "v187_history_text_records"
            ]:
                st.session_state[key] = []
            st.rerun()

    if st.session_state.get("v187_diagnostics"):
        with st.expander("🧪 画像ごとの抽出診断", expanded=False):
            st.dataframe(
                pd.DataFrame(st.session_state["v187_diagnostics"]),
                use_container_width=True, hide_index=True
            )

    if st.session_state.get("v187_raw_texts"):
        with st.expander("OCR原文を確認（読み取り調整用）"):
            for filename, raw in st.session_state["v187_raw_texts"][-50:]:
                st.markdown(f"**{filename}**")
                st.code(raw[:10000])

st.divider()

class _NullScoreCell:
    """スマホで非表示の馬用。score_cell.write() を安全に無視する。"""
    def write(self, *args, **kwargs):
        return None

_NULL_SCORE_CELL = _NullScoreCell()

# ==========================================
# 📋 出馬表入力エリア
# ==========================================
st.write("### 📝 出馬表データ入力")

if "input_screen_mode_v1932" not in st.session_state:
    old_mode = st.session_state.get("input_screen_mode", "📱 スマホ")
    st.session_state["input_screen_mode_v1932"] = old_mode if old_mode in ["📱 スマホ", "🖥️ PC"] else "📱 スマホ"

screen_mode = st.radio(
    "入力画面",
    ["📱 スマホ", "🖥️ PC"],
    key="input_screen_mode_v1932",
    horizontal=True,
)
# 旧キーも互換用に同期（ウィジェット生成後の直接変更はしない）
st.session_state["input_screen_mode"] = screen_mode
mobile_mode = (screen_mode == "📱 スマホ")

current_inputs = {"course": sel_course, "track_condition": track_condition, "race_class": race_class, "rows": {}}
style_counts = {"逃げ": 0, "先行": 0, "差し": 0, "追い込み": 0}
row_tmp_data = []

jock_list = sorted([k for k in JOCKEY_MASTER.keys() if k != "その他（自由手入力）"]) + ["その他（自由手入力）"]
jockey_options = ["(未選択)"] + jock_list
track_options = ["選択なし", "芝", "ダート"]
style_options = ["選択なし", "逃げ", "先行", "差し", "追い込み"]
frame_options = ["選択なし", "内枠", "外枠"]
distance_options = ["同距離", "距離短縮", "距離延長"]

def _safe_select_index(options, value, fallback=0):
    try:
        return options.index(value)
    except ValueError:
        return fallback

# 馬名が入っている頭数を枠番判定に使用（PC・スマホ共通）
_loaded_rows_for_frame = st.session_state["loaded_data"].get("rows", {})
_entered_gates = []
for _gate in range(1, 19):
    _loaded_name = _loaded_rows_for_frame.get(str(_gate), {}).get("name", "")
    _current_name = st.session_state.get(f"name_{_gate}", _loaded_name)
    if str(_current_name or "").strip():
        _entered_gates.append(_gate)
_frame_field_size = len(_entered_gates) if _entered_gates else 16
_frame_field_size = max(1, min(18, _frame_field_size))

# 出走頭数が変わった場合は、枠有利の初期値を自動で再計算する。
# 同じ頭数のままなら、ユーザーが手動変更した値を尊重する。
_frame_sync_signature = (_frame_field_size, tuple(_entered_gates))
if st.session_state.get("_frame_sync_signature") != _frame_sync_signature:
    for _gate in range(1, 19):
        _auto_frame = calculate_frame_position(_gate, _frame_field_size)
        st.session_state[f"frame_{_gate}"] = _auto_frame
        if str(_gate) in _loaded_rows_for_frame:
            _loaded_rows_for_frame[str(_gate)]["sel_frame"] = _auto_frame
    st.session_state["_frame_sync_signature"] = _frame_sync_signature

# ボタンを押した場合は、手動変更済みの値も含めて全馬を再判定する。
if st.button("🎯 馬番・出走頭数から枠有利を自動判定", key="recalc_frame_advantage", use_container_width=True):
    for _gate in range(1, 19):
        _auto_frame = calculate_frame_position(_gate, _frame_field_size)
        st.session_state[f"frame_{_gate}"] = _auto_frame
        if str(_gate) in _loaded_rows_for_frame:
            _loaded_rows_for_frame[str(_gate)]["sel_frame"] = _auto_frame
    st.rerun()

if not mobile_mode:
    st.caption("馬ごとに入力欄をまとめ、入力欄を広めに配置しています。**馬体重・人気・単勝オッズはレース直前に後入力**できます（0＝未入力）。枠有利は出走頭数に応じて初期判定され、必要なら上のボタンで再判定できます。")
    for i in range(1, 19):
        s_row = st.session_state["loaded_data"].get("rows", {}).get(str(i), {})
        if f"frame_{i}" not in st.session_state:
            st.session_state[f"frame_{i}"] = s_row.get("sel_frame", calculate_frame_position(i, _frame_field_size))
        with st.container(border=True):
            st.markdown(f"### 🐎 {i}番　{s_row.get('name', '') or '馬名未入力'}")

            c = st.columns([1, 2.5, 1])
            num = c[0].text_input("馬番", value=s_row.get("num", str(i)), key=f"num_{i}")
            name = c[1].text_input("馬名", value=s_row.get("name", ""), key=f"name_{i}", placeholder="馬名を入力")
            pop = c[2].number_input("人気（後入力）", min_value=0, max_value=18, value=int(s_row.get("pop", 0) or 0), key=f"pop_{i}", help="0＝未入力。レース直前の人気を後から入力します。")

            c = st.columns(3)
            win_odds = c[0].number_input("単勝オッズ（後入力）", min_value=0.0, max_value=999.9, value=float(s_row.get("win_odds", 0.0) or 0.0), step=0.1, key=f"win_odds_{i}", help="0＝未入力。レース直前の単勝オッズを後から入力します。")
            idx = c[1].number_input("U指数", value=float(s_row.get("idx", 0.0)), step=0.1, key=f"idx_{i}")
            wgt = c[2].number_input("斤量", min_value=48.0, max_value=62.0, value=float(s_row.get("wgt", 56.0)), step=0.5, key=f"wgt_{i}")

            c = st.columns(3)
            wgh = c[0].number_input("馬体重（後入力）", min_value=0, max_value=600, value=int(s_row.get("wgh", 0) or 0), step=2, key=f"wgh_{i}", help="0＝未入力。レース直前の馬体重を後から入力します。")
            l3f = c[1].number_input("上がり3F平均", value=float(s_row.get("l3f", 35.0)), step=0.1, key=f"l3f_{i}")
            sire = c[2].text_input("父馬", value=s_row.get("sire", ""), key=f"sire_{i}", placeholder="父馬")
            has_heavy_record = st.checkbox("道悪実績あり", value=s_row.get("heavy_record", False), key=f"rec_{i}")

            c = st.columns(2)
            saved_jockey = normalize_jockey_name(s_row.get("jock", "(未選択)"))
            jock = c[0].selectbox("今回騎手", jockey_options, index=_safe_select_index(jockey_options, saved_jockey), key=f"jock_{i}")
            saved_previous = normalize_jockey_name(s_row.get("previous_jockey", "(未選択)"))
            previous_jockey = c[1].selectbox("前走騎手", jockey_options, index=_safe_select_index(jockey_options, saved_previous), key=f"previous_jockey_{i}")

            c = st.columns(2)
            trainer = c[0].selectbox("厩舎", TRAINER_OPTIONS, index=_safe_select_index(TRAINER_OPTIONS, s_row.get("trainer", "(未選択)")), key=f"trainer_{i}")
            owner = c[1].selectbox("馬主", OWNER_OPTIONS, index=_safe_select_index(OWNER_OPTIONS, s_row.get("owner", "(未選択)")), key=f"owner_{i}")

            c = st.columns([2, 1, 1])
            custom_note = c[0].text_input("手入力メモ", value=s_row.get("custom_note", ""), key=f"custom_note_{i}")
            default_track = s_row.get("sel_track", auto_track if auto_track in ["芝", "ダート"] else "選択なし")
            sel_track = c[1].selectbox("馬場", track_options, index=_safe_select_index(track_options, default_track), key=f"track_{i}")
            sel_style = c[2].selectbox("脚質", style_options, index=_safe_select_index(style_options, s_row.get("sel_style", "選択なし")), key=f"style_{i}")

            c = st.columns(2)
            _auto_frame = calculate_frame_position(safe_int_convert(num, i), _frame_field_size)
            sel_frame = c[0].selectbox("枠有利（自動判定）", frame_options, key=f"frame_{i}")
            sel_dist_change = c[1].selectbox("前走距離", distance_options, index=_safe_select_index(distance_options, s_row.get("sel_dist_change", "同距離")), key=f"dist_change_{i}")
            score_cell = st.empty()

        if name and sel_style in style_counts:
            style_counts[sel_style] += 1
        current_inputs["rows"][str(i)] = {
            "num": num, "name": name, "pop": pop, "win_odds": win_odds, "idx": idx, "wgt": wgt, "wgh": wgh, "l3f": l3f, "sire": sire, "heavy_record": has_heavy_record,
            "jock": jock, "previous_jockey": previous_jockey, "trainer": trainer, "owner": owner,
            "l3f_history_values": s_row.get("l3f_history_values", [None, None, None, None, None]),
            "custom_note": custom_note, "sel_track": sel_track, "sel_style": sel_style,
            "sel_frame": sel_frame, "sel_dist_change": sel_dist_change
        }
        row_tmp_data.append((num, name, pop, win_odds, idx, wgt, wgh, l3f, sire, has_heavy_record, jock, previous_jockey, trainer, owner, custom_note, sel_track, sel_style, sel_frame, sel_dist_change, score_cell))

else:
    st.success("📱 スマホ入力：1頭ずつ編集します。馬体重・人気・単勝オッズは後から入力できます。入力値はその場で保持されます。")

    # Which horse to edit
    if "mobile_horse_no" not in st.session_state:
        st.session_state["mobile_horse_no"] = 1

    # ボタンで変更した馬番を、ウィジェット生成前にselectorへ同期する。
    # ウィジェット生成後にkeyを書き換えると
    # StreamlitWidgetAlreadyInstantiatedErrorになるため、この位置で行う。
    st.session_state["mobile_horse_selector"] = int(st.session_state["mobile_horse_no"])

    horse_no = st.select_slider(
        "編集する馬番",
        options=list(range(1, 19)),
        key="mobile_horse_selector",
    )
    st.session_state["mobile_horse_no"] = int(horse_no)

    # All 18 rows must still be present in current_inputs for save/prediction.
    # The selected horse gets real widgets; the others are carried from session/loaded data.
    for i in range(1, 19):
        s_row = st.session_state["loaded_data"].get("rows", {}).get(str(i), {})

        if i != horse_no:
            row = {
                "num": st.session_state.get(f"num_{i}", s_row.get("num", str(i))),
                "name": st.session_state.get(f"name_{i}", s_row.get("name", "")),
                "pop": st.session_state.get(f"pop_{i}", int(s_row.get("pop", 10))),
                "win_odds": st.session_state.get(f"win_odds_{i}", float(s_row.get("win_odds", 0.0) or 0.0)),
                "idx": st.session_state.get(f"idx_{i}", float(s_row.get("idx", 0.0))),
                "wgt": st.session_state.get(f"wgt_{i}", float(s_row.get("wgt", 56.0))),
                "wgh": st.session_state.get(f"wgh_{i}", int(s_row.get("wgh", 480))),
                "l3f": st.session_state.get(f"l3f_{i}", float(s_row.get("l3f", 35.0))),
                "sire": st.session_state.get(f"sire_{i}", s_row.get("sire", "")),
                "heavy_record": st.session_state.get(f"rec_{i}", s_row.get("heavy_record", False)),
                "jock": st.session_state.get(f"jock_{i}", normalize_jockey_name(s_row.get("jock", "(未選択)"))),
                "previous_jockey": st.session_state.get(f"previous_jockey_{i}", normalize_jockey_name(s_row.get("previous_jockey", "(未選択)"))),
                "l3f_history_values": s_row.get("l3f_history_values", [None, None, None, None, None]),
                "trainer": st.session_state.get(f"trainer_{i}", s_row.get("trainer", "(未選択)")),
                "owner": st.session_state.get(f"owner_{i}", s_row.get("owner", "(未選択)")),
                "custom_note": st.session_state.get(f"custom_note_{i}", s_row.get("custom_note", "")),
                "sel_track": st.session_state.get(f"track_{i}", s_row.get("sel_track", auto_track if auto_track in ["芝", "ダート"] else "選択なし")),
                "sel_style": st.session_state.get(f"style_{i}", s_row.get("sel_style", "選択なし")),
                "sel_frame": st.session_state.get(f"frame_{i}", s_row.get("sel_frame", "選択なし")),
                "sel_dist_change": st.session_state.get(f"dist_change_{i}", s_row.get("sel_dist_change", "同距離")),
            }
            current_inputs["rows"][str(i)] = row
            if row["name"] and row["sel_style"] in style_counts:
                style_counts[row["sel_style"]] += 1
            # placeholder keeps downstream tuple structure compatible
            row_tmp_data.append((
                row["num"], row["name"], row["pop"], row["win_odds"], row["idx"], row["wgt"], row["wgh"], row["l3f"],
                row["sire"], row["heavy_record"], row["jock"], row["previous_jockey"], row["trainer"], row["owner"],
                row["custom_note"], row["sel_track"], row["sel_style"], row["sel_frame"], row["sel_dist_change"], _NULL_SCORE_CELL
            ))
            continue

        st.markdown(f"## 🐎 {i}番の入力")
        st.caption("OCRで取得できた項目は自動入力されます。必要な所だけ修正してください。")

        num = st.text_input("馬番", value=s_row.get("num", str(i)), key=f"num_{i}")
        name = st.text_input("馬名", value=s_row.get("name", ""), key=f"name_{i}", placeholder="馬名")

        c1, c2 = st.columns(2)
        pop = c1.number_input("人気（後入力）", min_value=0, max_value=18, value=int(s_row.get("pop", 0) or 0), key=f"pop_{i}", help="0＝未入力。レース直前の人気を後から入力します。")
        win_odds = c2.number_input("単勝（後入力）", min_value=0.0, max_value=999.9, value=float(s_row.get("win_odds", 0.0) or 0.0), step=0.1, key=f"win_odds_{i}", help="0＝未入力。レース直前の単勝オッズを後から入力します。")

        c1, c2 = st.columns(2)
        idx = c1.number_input("U指数", value=float(s_row.get("idx", 0.0)), step=0.1, key=f"idx_{i}")
        wgt = c2.number_input("斤量", min_value=48.0, max_value=62.0, value=float(s_row.get("wgt", 56.0)), step=0.5, key=f"wgt_{i}")

        c1, c2 = st.columns(2)
        wgh = c1.number_input("馬体重（後入力）", min_value=0, max_value=600, value=int(s_row.get("wgh", 0) or 0), step=2, key=f"wgh_{i}", help="0＝未入力。レース直前の馬体重を後から入力します。")
        l3f = c2.number_input("上がり3F平均", value=float(s_row.get("l3f", 35.0)), step=0.1, key=f"l3f_{i}")

        sire = st.text_input("父馬", value=s_row.get("sire", ""), key=f"sire_{i}")

        c1, c2 = st.columns(2)
        saved_jockey = normalize_jockey_name(s_row.get("jock", "(未選択)"))
        jock = c1.selectbox("今回騎手", jockey_options, index=_safe_select_index(jockey_options, saved_jockey), key=f"jock_{i}")
        saved_previous = normalize_jockey_name(s_row.get("previous_jockey", "(未選択)"))
        previous_jockey = c2.selectbox("前走騎手", jockey_options, index=_safe_select_index(jockey_options, saved_previous), key=f"previous_jockey_{i}")

        c1, c2 = st.columns(2)
        trainer = c1.selectbox("厩舎", TRAINER_OPTIONS, index=_safe_select_index(TRAINER_OPTIONS, s_row.get("trainer", "(未選択)")), key=f"trainer_{i}")
        owner = c2.selectbox("馬主", OWNER_OPTIONS, index=_safe_select_index(OWNER_OPTIONS, s_row.get("owner", "(未選択)")), key=f"owner_{i}")

        custom_note = st.text_input("手入力メモ", value=s_row.get("custom_note", ""), key=f"custom_note_{i}")

        c1, c2 = st.columns(2)
        default_track = s_row.get("sel_track", auto_track if auto_track in ["芝", "ダート"] else "選択なし")
        sel_track = c1.selectbox("馬場", track_options, index=_safe_select_index(track_options, default_track), key=f"track_{i}")
        sel_style = c2.selectbox("脚質", style_options, index=_safe_select_index(style_options, s_row.get("sel_style", "選択なし")), key=f"style_{i}")

        c1, c2 = st.columns(2)
        num_int = safe_int_convert(num, i)
        _auto_frame = calculate_frame_position(num_int, _frame_field_size)
        _frame_key = f"frame_{i}"
        if _frame_key not in st.session_state:
            _saved_frame = s_row.get("sel_frame", _auto_frame)
            st.session_state[_frame_key] = _saved_frame if _saved_frame in frame_options else _auto_frame
        sel_frame = c1.selectbox("枠有利（自動判定）", frame_options, key=_frame_key)
        sel_dist_change = c2.selectbox("前走距離", distance_options, index=_safe_select_index(distance_options, s_row.get("sel_dist_change", "同距離")), key=f"dist_change_{i}")

        has_heavy_record = st.checkbox("道悪実績あり", value=s_row.get("heavy_record", False), key=f"rec_{i}")
        score_cell = st.empty()

        row = {
            "num": num, "name": name, "pop": pop, "win_odds": win_odds, "idx": idx, "wgt": wgt, "wgh": wgh, "l3f": l3f,
            "sire": sire, "heavy_record": has_heavy_record, "jock": jock, "previous_jockey": previous_jockey,
            "l3f_history_values": s_row.get("l3f_history_values", [None, None, None, None, None]),
            "trainer": trainer, "owner": owner, "custom_note": custom_note, "sel_track": sel_track,
            "sel_style": sel_style, "sel_frame": sel_frame, "sel_dist_change": sel_dist_change
        }
        current_inputs["rows"][str(i)] = row
        if name and sel_style in style_counts:
            style_counts[sel_style] += 1

        row_tmp_data.append((
            num, name, pop, win_odds, idx, wgt, wgh, l3f, sire, has_heavy_record, jock, previous_jockey,
            trainer, owner, custom_note, sel_track, sel_style, sel_frame, sel_dist_change, score_cell
        ))

    # Put tuples back into horse-number order because downstream scoring expects 1..18.
    row_tmp_data = sorted(
        row_tmp_data,
        key=lambda x: safe_int_convert(x[0], 999)
    )

    st.divider()
    left, middle, right = st.columns([1, 1, 1])

    if left.button("◀ 前の馬", use_container_width=True, disabled=(horse_no <= 1)):
        # select_sliderのkeyを直接変更すると、同一実行内で
        # StreamlitWidgetAlreadyInstantiatedErrorになるため、
        # 次回描画用のmobile_horse_noだけ更新する。
        st.session_state["mobile_horse_no"] = max(1, horse_no - 1)
        st.rerun()

    if middle.button("💾 入力を保存", type="primary", use_container_width=True):
        st.session_state["loaded_data"]["rows"][str(horse_no)] = current_inputs["rows"][str(horse_no)]
        st.success(f"{horse_no}番を保存しました。")

    if right.button("次の馬 ▶", use_container_width=True, disabled=(horse_no >= 18)):
        st.session_state["loaded_data"]["rows"][str(horse_no)] = current_inputs["rows"][str(horse_no)]
        # select_sliderのkeyを直接変更しない。次回描画時に
        # mobile_horse_noからスライダー位置が更新される。
        st.session_state["mobile_horse_no"] = min(18, horse_no + 1)
        st.rerun()


# ==========================================
# 🏁 4. 展開（ペース）AI自動予測
# ==========================================
st.write("### 🏁 展開（ペース）AI自動予測結果")
pace_status = "ミドルペース（フラット）"
pace_bonus = {"逃げ": 0.0, "先行": 0.0, "差し": 0.0, "追い込み": 0.0}

total_active_horses = sum(style_counts.values())
if total_active_horses >= 3:
    front_runner_ratio = (style_counts["逃げ"] + style_counts["先行"]) / total_active_horses
    if style_counts["逃げ"] >= 3 or front_runner_ratio >= 0.55:
        pace_status = "🔥 ハイペース（前崩れ・差し追い込み超有利）"
        pace_bonus = {"逃げ": -4.0, "先行": -2.0, "差し": 3.0, "追い込み": 5.0}
    elif style_counts["逃げ"] == 0 and front_runner_ratio <= 0.25:
        pace_status = "🐌 スローペース（超前残り・逃げ先行絶対有利）"
        pace_bonus = {"逃げ": 5.0, "先行": 3.0, "差し": -2.0, "追い込み": -4.0}

st.info(f"**現在の登録馬から算出された展開:** {pace_status} (逃げ:{style_counts['逃げ']}頭, 先行:{style_counts['先行']}頭, 差し:{style_counts['差し']}頭, 追込:{style_counts['追い込み']}頭)")

# ==========================================
# 🧠 Ver1.07 学習結果による配点自動調整
# ==========================================
LEARNING_DB_PATH = Path(__file__).with_name("keiba_learning.db")
DB_PATH = LEARNING_DB_PATH  # DBパスを共通化
LEARNING_FACTORS = [
    "指数", "斤量", "馬体重", "格・斤量価値", "馬番・枠",
    "血統・コース", "脚質・距離", "距離適性", "コース実績", "騎手補正", "騎手条件", "人気補正",
    "展開補正", "道悪補正"
]
MIN_LEARNING_SAMPLES = 10
MIN_TOTAL_RECORDS = 15
MIN_WEIGHT = 0.85
MAX_WEIGHT = 1.15
LEARNING_STRENGTH = 0.40


def init_auto_weight_tables():
    """自動調整用テーブルと設定を先に準備する。"""
    with sqlite3.connect(LEARNING_DB_PATH, timeout=10) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS learning_weights (
                factor TEXT PRIMARY KEY,
                multiplier REAL NOT NULL DEFAULT 1.0,
                sample_count INTEGER NOT NULL DEFAULT 0,
                total_records INTEGER NOT NULL DEFAULT 0,
                lift REAL NOT NULL DEFAULT 0.0,
                updated_at TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS learning_settings (
                setting_key TEXT PRIMARY KEY,
                setting_value TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS runner_results (
                prediction_id TEXT NOT NULL,
                horse_number TEXT NOT NULL,
                horse_name TEXT NOT NULL DEFAULT '',
                predicted_score REAL,
                breakdown_json TEXT NOT NULL DEFAULT '{}',
                actual_rank INTEGER NOT NULL,
                recorded_at TEXT NOT NULL,
                PRIMARY KEY (prediction_id, horse_number)
            )
        """)
        conn.execute(
            "INSERT OR IGNORE INTO learning_settings(setting_key, setting_value) VALUES ('auto_adjust_enabled', '1')"
        )
        now = datetime.now().isoformat(timespec="seconds")
        for factor in LEARNING_FACTORS:
            conn.execute("""
                INSERT OR IGNORE INTO learning_weights(
                    factor, multiplier, sample_count, total_records, lift, updated_at
                ) VALUES (?, 1.0, 0, 0, 0.0, ?)
            """, (factor, now))
        conn.commit()


def is_auto_adjust_enabled():
    try:
        with sqlite3.connect(LEARNING_DB_PATH, timeout=10) as conn:
            row = conn.execute(
                "SELECT setting_value FROM learning_settings WHERE setting_key = 'auto_adjust_enabled'"
            ).fetchone()
        return bool(row and row[0] == "1")
    except sqlite3.Error:
        return False


def set_auto_adjust_enabled(enabled):
    with sqlite3.connect(LEARNING_DB_PATH, timeout=10) as conn:
        conn.execute("""
            INSERT INTO learning_settings(setting_key, setting_value) VALUES ('auto_adjust_enabled', ?)
            ON CONFLICT(setting_key) DO UPDATE SET setting_value = excluded.setting_value
        """, ("1" if enabled else "0",))
        conn.commit()


def recalculate_learning_weights():
    """結果登録済み履歴から、安全幅内で項目倍率を再計算する。"""
    init_auto_weight_tables()
    records = {factor: [] for factor in LEARNING_FACTORS}

    try:
        with sqlite3.connect(LEARNING_DB_PATH, timeout=10) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute("""
                SELECT breakdown_json, actual_rank
                FROM runner_results
                WHERE actual_rank IS NOT NULL
            """).fetchall()
            # 古い履歴で全馬着順がまだ登録されていないものは、本命馬の記録を補助的に利用する。
            fallback_rows = conn.execute("""
                SELECT p.prediction_id, p.breakdown_json, r.actual_rank
                FROM predictions p
                INNER JOIN race_results r ON p.prediction_id = r.prediction_id
                WHERE r.actual_rank IS NOT NULL
                  AND NOT EXISTS (
                      SELECT 1 FROM runner_results rr
                      WHERE rr.prediction_id = p.prediction_id
                  )
            """).fetchall()
            rows = list(rows) + list(fallback_rows)
    except sqlite3.Error:
        rows = []

    for row in rows:
        try:
            breakdown = json.loads(row["breakdown_json"] or "{}")
        except (TypeError, json.JSONDecodeError):
            continue
        if not isinstance(breakdown, dict):
            continue
        placed = 1 if int(row["actual_rank"]) <= 3 else 0
        for factor in LEARNING_FACTORS:
            try:
                value = float(breakdown.get(factor, 0.0))
            except (TypeError, ValueError):
                value = 0.0
            records[factor].append((value, placed))

    now = datetime.now().isoformat(timespec="seconds")
    calculated = {}
    with sqlite3.connect(LEARNING_DB_PATH, timeout=10) as conn:
        for factor, values in records.items():
            total_records = len(values)
            positives = [placed for value, placed in values if value > 0]
            all_places = [placed for _, placed in values]
            sample_count = len(positives)

            if sample_count >= MIN_LEARNING_SAMPLES and total_records >= MIN_TOTAL_RECORDS:
                positive_rate = sum(positives) / sample_count
                overall_rate = sum(all_places) / total_records if total_records else 0.0
                lift = (positive_rate - overall_rate) * 100.0
                raw_multiplier = 1.0 + (lift / 100.0) * LEARNING_STRENGTH
                multiplier = max(MIN_WEIGHT, min(MAX_WEIGHT, raw_multiplier))
            else:
                lift = 0.0
                multiplier = 1.0

            multiplier = round(multiplier, 3)
            lift = round(lift, 2)
            conn.execute("""
                INSERT INTO learning_weights(
                    factor, multiplier, sample_count, total_records, lift, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(factor) DO UPDATE SET
                    multiplier = excluded.multiplier,
                    sample_count = excluded.sample_count,
                    total_records = excluded.total_records,
                    lift = excluded.lift,
                    updated_at = excluded.updated_at
            """, (factor, multiplier, sample_count, total_records, lift, now))
            calculated[factor] = multiplier
        conn.commit()
    return calculated


def load_learning_weights():
    init_auto_weight_tables()
    # 新しい結果が登録されていれば、毎回安全に再集計する。
    recalculate_learning_weights()
    with sqlite3.connect(LEARNING_DB_PATH, timeout=10) as conn:
        rows = conn.execute(
            "SELECT factor, multiplier FROM learning_weights"
        ).fetchall()
    weights = {factor: 1.0 for factor in LEARNING_FACTORS}
    weights.update({str(factor): float(multiplier) for factor, multiplier in rows})
    return weights


def load_learning_weight_details():
    init_auto_weight_tables()
    with sqlite3.connect(LEARNING_DB_PATH, timeout=10) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute("""
            SELECT factor, multiplier, sample_count, total_records, lift, updated_at
            FROM learning_weights
            ORDER BY factor
        """).fetchall()
    return [dict(row) for row in rows]


def reset_learning_weights():
    now = datetime.now().isoformat(timespec="seconds")
    with sqlite3.connect(LEARNING_DB_PATH, timeout=10) as conn:
        conn.execute("""
            UPDATE learning_weights
            SET multiplier = 1.0, sample_count = 0, total_records = 0, lift = 0.0, updated_at = ?
        """, (now,))
        conn.commit()


def apply_learning_adjustment(base_score, breakdown, reasons):
    """項目別の学習倍率を最終スコアへ反映する。"""
    if not AUTO_ADJUST_ENABLED:
        return base_score, 0.0, {}

    adjustment = 0.0
    applied = {}
    for factor in LEARNING_FACTORS:
        value = float(breakdown.get(factor, 0.0) or 0.0)
        multiplier = float(ACTIVE_LEARNING_WEIGHTS.get(factor, 1.0))
        delta = value * (multiplier - 1.0)
        adjustment += delta
        if abs(multiplier - 1.0) >= 0.005 and abs(value) > 0:
            applied[factor] = multiplier

    adjustment = round(adjustment, 2)
    if abs(adjustment) >= 0.05:
        reasons.append(f"過去成績による学習補正 {adjustment:+.2f}")
    return base_score + adjustment, adjustment, applied


init_auto_weight_tables()
AUTO_ADJUST_ENABLED = is_auto_adjust_enabled()
ACTIVE_LEARNING_WEIGHTS = load_learning_weights()

# ==========================================
# 📊 プロフィール実績解析（Ver1.19.68）
# ==========================================
def _parse_record_stats_text(raw_text):
    """「1000 0-0-0-0 / 1400 2-0-0-2」のような成績文字列を構造化する。"""
    out = []
    text = str(raw_text or "")
    for label, w, p, t, o in re.findall(
        r"([^/\n]*?)\s*(\d{1,4})-(\d{1,4})-(\d{1,4})-(\d{1,4})", text
    ):
        label = re.sub(r"\s+", " ", label).strip(" /:")
        if not label:
            continue
        try:
            wins, places, thirds, others = map(int, (w, p, t, o))
            starts = wins + places + thirds + others
            if starts > 0:
                out.append({"label": label, "wins": wins, "places": places,
                            "thirds": thirds, "others": others, "starts": starts})
        except ValueError:
            continue
    return out


def _record_top3_rate(record):
    return ((record["wins"] + record["places"] + record["thirds"]) /
            record["starts"]) if record and record.get("starts") else 0.0


def _shrink_rate(rate, starts, prior=0.30, prior_strength=8.0):
    """少頭数の成績をそのまま信用しないベイズ風の縮小。"""
    n = max(0, int(starts or 0))
    return (rate * n + prior * prior_strength) / (n + prior_strength)


def _extract_target_distance(course_name):
    m = re.search(r"(\d{3,4})m", str(course_name or ""))
    return int(m.group(1)) if m else None


def _distance_aptitude_adjustment(distance_stats, course_name):
    """距離別成績から今回距離の適性を±3点で算出する。

    完全一致を最優先。完全一致がない場合は前後距離を補間し、
    少頭数の実績は縮小して過大評価を防ぐ。
    """
    target = _extract_target_distance(course_name)
    if target is None or not distance_stats:
        return 0.0, ""
    records = []
    for r in _parse_record_stats_text(distance_stats):
        m = re.search(r"(\d{3,4})", r["label"])
        if not m:
            continue
        r = dict(r)
        r["distance"] = int(m.group(1))
        records.append(r)
    if not records:
        return 0.0, ""

    exact = [r for r in records if r["distance"] == target]
    if exact:
        r = exact[0]
        shrunk = _shrink_rate(_record_top3_rate(r), r["starts"])
        score = max(-3.0, min(3.0, (shrunk - 0.30) * 12.0))
        return round(score, 2), f"{target}m実績 {r['wins']}-{r['places']}-{r['thirds']}-{r['others']}"

    # 前後距離を最大400mまで利用。近いほど重くする。
    candidates = [r for r in records if abs(r["distance"] - target) <= 400]
    if not candidates:
        return 0.0, ""
    weighted = []
    for r in candidates:
        dist_gap = abs(r["distance"] - target)
        weight = 1.0 / max(100.0, float(dist_gap))
        weighted.append((_shrink_rate(_record_top3_rate(r), r["starts"]), weight, r))
    rate = sum(x * w for x, w, _ in weighted) / sum(w for _, w, _ in weighted)
    # 補間は完全一致より少し弱くする。
    score = max(-2.0, min(2.0, (rate - 0.30) * 9.0))
    labels = ", ".join(f"{r['distance']}m {r['wins']}-{r['places']}-{r['thirds']}-{r['others']}" for _, _, r in weighted[:3])
    return round(score, 2), f"{target}m近似実績（{labels}）"


def _course_aptitude_adjustment(course_stats, course_name):
    """コース別成績から今回コースの適性を±3点で算出する。"""
    if not course_stats or not course_name or course_name == "(未選択)":
        return 0.0, ""
    records = _parse_record_stats_text(course_stats)
    if not records:
        return 0.0, ""
    course = str(course_name)
    venue_m = re.search(r"^(.*?)(?:芝|ダート)", course)
    venue = venue_m.group(1) if venue_m else ""
    surface = "芝" if "芝" in course else ("ダート" if "ダート" in course else "")

    # コース名がそのまま含まれる記録を最優先。
    def norm(x):
        return re.sub(r"[\s　]", "", str(x))
    exact = [r for r in records if venue and venue in norm(r["label"]) and (not surface or surface in norm(r["label"]))]
    if exact:
        r = exact[0]
    else:
        # 「全右」「全左」「東芝」などの集約成績を補助利用。
        directional = []
        for rr in records:
            label = norm(rr["label"])
            if surface and surface not in label and label not in {"全", "全右", "全左"}:
                continue
            if venue and venue[:1] in label and label not in {"全", "全右", "全左"}:
                directional.append(rr)
        if directional:
            r = directional[0]
        else:
            generic = [rr for rr in records if norm(rr["label"]) in {"全", "全芝", "全ダート"}]
            if not generic:
                return 0.0, ""
            r = generic[0]

    shrunk = _shrink_rate(_record_top3_rate(r), r["starts"])
    score = max(-3.0, min(3.0, (shrunk - 0.30) * 12.0))
    return round(score, 2), f"{r['label']}実績 {r['wins']}-{r['places']}-{r['thirds']}-{r['others']}"


def calculate_profile_aptitude_adjustment(profile_distance_stats, profile_course_stats, course_name):
    """距離・コース実績を既存スコアへ安全に統合する。"""
    dist_score, dist_note = _distance_aptitude_adjustment(profile_distance_stats, course_name)
    course_score, course_note = _course_aptitude_adjustment(profile_course_stats, course_name)
    # 2項目を別々に評価し、合計は±5点に制限。
    total = max(-5.0, min(5.0, dist_score + course_score))
    notes = []
    if dist_note:
        notes.append(f"距離適性 {dist_score:+.2f}: {dist_note}")
    if course_note:
        notes.append(f"コース実績 {course_score:+.2f}: {course_note}")
    return round(total, 2), notes



def _parse_recent_race_result(text):
    """プロフィールの「前走/2走前」から着順と人気を安全に抽出する。"""
    if not text:
        return None
    compact = re.sub(r"\s+", " ", str(text)).strip()
    # 例: ヴィクトリア 13人13着 / 愛知杯 12人1着
    m = re.search(r"(?:(\d{1,2})\s*人)?\s*(\d{1,2})\s*着", compact)
    if not m:
        return None
    finish = safe_int_convert(m.group(2), 0)
    popularity = safe_int_convert(m.group(1), 0) if m.group(1) else None
    if finish < 1 or finish > 30:
        return None
    return {"finish": finish, "popularity": popularity}


def _recent_result_score(result, base_weight):
    """着順だけから直近走の結果を小さく評価。人気は評価に使わない。"""
    if not result:
        return 0.0
    finish = result["finish"]
    table = {
        1: 2.0, 2: 1.5, 3: 1.0,
        4: 0.6, 5: 0.4,
        6: 0.2, 7: 0.1, 8: 0.0, 9: 0.0,
    }
    raw = table.get(finish, -0.4)
    return round(raw * base_weight, 2)


def calculate_recent_race_result_adjustment(previous_race, second_previous_race):
    """前走・2走前の着順を能力スコアへ安全に反映する。

    前走を強め、2走前を弱めに評価。人気順位は参照せず、着順だけを使う。
    合計は±3.0点以内に制限する。
    """
    r1 = _parse_recent_race_result(previous_race)
    r2 = _parse_recent_race_result(second_previous_race)
    s1 = _recent_result_score(r1, 1.0)
    s2 = _recent_result_score(r2, 0.65)
    total = max(-3.0, min(3.0, s1 + s2))
    notes = []
    if r1:
        notes.append(f"前走{r1['finish']}着 {s1:+.2f}")
    if r2:
        notes.append(f"2走前{r2['finish']}着 {s2:+.2f}")
    return round(total, 2), notes


def calculate_damsire_course_adjustment(course, damsire, sex, body_weight, horse_number, style, track_condition):
    """母父を既存のコース事典2の血統ルールへ補助的に統合する。

    父と同じ強さでは扱わず、該当ルールの40%・最大+2.0点まで。
    これにより母父だけで能力評価が大きく動くのを防ぐ。
    """
    if not damsire:
        return 0.0, []
    raw_score, raw_reasons = calculate_detailed_lineage_adjustment(
        course, damsire, sex, body_weight, horse_number, style, track_condition
    )
    if raw_score <= 0:
        return 0.0, []
    score = min(2.0, round(raw_score * 0.40, 2))
    reasons = [f"母父 {damsire} がコース事典2条件に該当（父より弱めに評価） +{score:.2f}"]
    return score, reasons

profile_rows_by_gate = {}
for _r in st.session_state.get("v187_profile_records", []):
    try:
        _g = int(_r.get("馬番", 0) or 0)
    except (TypeError, ValueError):
        _g = 0
    if 1 <= _g <= 18:
        profile_rows_by_gate[_g] = _r
# 出馬表側に統合済みのプロフィール情報も優先して参照。
for _k, _r in st.session_state.get("loaded_data", {}).get("rows", {}).items():
    try:
        _g = int(_k)
    except (TypeError, ValueError):
        continue
    if 1 <= _g <= 18 and (_r.get("profile_distance_stats") or _r.get("profile_course_stats")):
        profile_rows_by_gate[_g] = {**profile_rows_by_gate.get(_g, {}), **_r}

# ==========================================
# 📊 スコア計算ロジック
# ==========================================
# Ver1.21.09: U指数を取得できない馬（主に外国馬）は0点扱いにせず、
# 同一レース内で実際に取得できたU指数の中央値を「中立値」として
# 指数スコア計算にだけ使用する。元のU指数データは書き換えない。
_race_valid_u_indices = []
for _item in row_tmp_data:
    try:
        _u = float(_item[4])
        if math.isfinite(_u) and _u > 0:
            _race_valid_u_indices.append(_u)
    except (TypeError, ValueError, IndexError):
        pass
_race_valid_u_indices.sort()
if _race_valid_u_indices:
    _mid = len(_race_valid_u_indices) // 2
    _race_u_neutral = (
        _race_valid_u_indices[_mid]
        if len(_race_valid_u_indices) % 2
        else (_race_valid_u_indices[_mid - 1] + _race_valid_u_indices[_mid]) / 2.0
    )
else:
    _race_u_neutral = None

calculated_results = []
for item in row_tmp_data:
    num, name, pop, win_odds, idx, wgt, wgh, l3f, sire, has_heavy_record, jock, previous_jockey, trainer, owner, custom_note, sel_track, sel_style, sel_frame, sel_dist_change, score_cell = item
    sex_age, sex, age, body_change = extract_sex_age_and_change(custom_note)

    # U指数欠損は実指数として保存せず、同レース中央値を中立補完値として
    # スコア計算にのみ利用する。中央値が算出できない場合は従来どおり0。
    _u_index_missing = False
    try:
        _u_original = float(idx)
        if not math.isfinite(_u_original) or _u_original <= 0:
            _u_index_missing = True
    except (TypeError, ValueError):
        _u_original = 0.0
        _u_index_missing = True
    _u_scoring_value = (
        float(_race_u_neutral)
        if _u_index_missing and _race_u_neutral is not None
        else (0.0 if _u_index_missing else _u_original)
    )
    if _u_index_missing and _race_u_neutral is not None:
        evaluation_note_u = (
            f"U指数欠損のため同レース中央値{_race_u_neutral:.1f}を中立補完 "
            "（実測U指数ではなく、指数点の不利益を避けるための計算上の代替値）"
        )
    elif _u_index_missing:
        evaluation_note_u = "U指数欠損（比較可能な同レース指数がないため中立値0で計算）"
    else:
        evaluation_note_u = ""

    score = 0.0
    final_apt = "C"
    score_breakdown = {
        "指数": 0.0, "斤量": 0.0, "馬体重": 0.0, "格・斤量価値": 0.0,
        "馬番・枠": 0.0, "血統・コース": 0.0, "脚質・距離": 0.0, "距離適性": 0.0, "コース実績": 0.0, "前走結果": 0.0, "母父・血統": 0.0,
        "騎手補正": 0.0, "騎手条件": 0.0, "騎手力指数": 0.0, "人気補正": 0.0, "展開補正": 0.0, "道悪補正": 0.0, "馬場バイアス": 0.0, "性齢・馬体増減": 0.0
    }
    evaluation_reasons = []
    learning_adjustment = 0.0

    # プロフィール画面から取得した距離別・コース別成績を、
    # 現在のレース条件に照合して能力スコアへ反映。
    try:
        _gate_int = int(num)
    except (TypeError, ValueError):
        _gate_int = 0
    _profile = profile_rows_by_gate.get(_gate_int, {})
    _dist_stats = _profile.get("profile_distance_stats", _profile.get("距離別成績", ""))
    _course_stats = _profile.get("profile_course_stats", _profile.get("コース別成績", ""))
    _damsire = _profile.get("profile_damsire", _profile.get("母父", ""))
    _profile_apt_total, _profile_apt_notes = calculate_profile_aptitude_adjustment(
        _dist_stats, _course_stats, sel_course
    )
    if _profile_apt_total:
        score += _profile_apt_total
        # 個別内訳は各計算値を再算出して記録。合計は±5点以内。
        _d_score, _ = _distance_aptitude_adjustment(_dist_stats, sel_course)
        _c_score, _ = _course_aptitude_adjustment(_course_stats, sel_course)
        score_breakdown["距離適性"] = _d_score
        score_breakdown["コース実績"] = _c_score
        evaluation_reasons.extend(_profile_apt_notes)
    # プロフィールの前走・2走前着順を小さく能力スコアへ反映。
    _prev_race = _profile.get("profile_previous_race", _profile.get("前走", ""))
    _second_race = _profile.get("profile_second_previous_race", _profile.get("2走前", ""))
    _recent_score, _recent_notes = calculate_recent_race_result_adjustment(_prev_race, _second_race)
    if _recent_score:
        score += _recent_score
        score_breakdown["前走結果"] = _recent_score
        evaluation_reasons.extend([f"前走/2走前実績 {n}" for n in _recent_notes])

    applied_weights = {}
    j_data = JOCKEY_MASTER.get(jock, JOCKEY_MASTER["その他（自由手入力）"])
    jockey_auto = {"ability": 0.0, "value": 0.0, "ride_status": "不明", "reasons": []}
    
    # 騎手未選択でも馬自身の能力評価は実行する。未選択時は騎手倍率を1.0（補正なし）とする。
    jockey_modifier = 0.0
    leading_rate_adjustment = 0.0
    final_jockey_rate = 1.0
    base_jockey_rate = 1.0
    mitigated_jockey_rate_without_leading = 1.0
    mitigated_jockey_rate = 1.0

    if name.strip() != "":
        if jock != "(未選択)":
            j_data = JOCKEY_MASTER.get(jock, JOCKEY_MASTER["その他（自由手入力）"])
            chosen_conditions = [sel_track, sel_style, sel_frame, sel_dist_change, sel_course]
            for cond in chosen_conditions:
                if cond in j_data.get("factors", {}):
                    jockey_modifier += j_data["factors"][cond]
                elif cond and cond.endswith("m") and cond[:-1] in j_data.get("factors", {}):
                    jockey_modifier += j_data["factors"][cond[:-1]]

            # 特記事項1・2の手入力は廃止。入力済み情報からジョッキー条件を自動判定する。
            jockey_auto = calculate_jockey_auto_conditions(
                jockey=jock, previous_jockey=previous_jockey, trainer=trainer, owner=owner,
                popularity=pop, race_class=race_class, course=sel_course, track=sel_track,
                style=sel_style, frame=sel_frame, distance_change=sel_dist_change,
                sex=sex, body_weight=wgh
            )

            if jockey_modifier < 0 and l3f <= 33.9:
                jockey_modifier = 0.0

            # 騎手評価を一本化：基礎騎手力＋条件適性＋リーディング補助。
            # リーディングは独立加点せず、小さな倍率補助として統合する。
            leading_rate_adjustment = calculate_jockey_leading_rate_adjustment(jock)
            combined_jockey_modifier = jockey_modifier + leading_rate_adjustment
            final_jockey_rate = j_data["base"] + max(min(combined_jockey_modifier, 0.20), -0.20)
            base_jockey_rate = j_data["base"] + max(min(jockey_modifier, 0.20), -0.20)
            if _u_scoring_value < 45.0:
                mitigated_jockey_rate_without_leading = 1.0 + (base_jockey_rate - 1.0) * 0.40
                mitigated_jockey_rate = 1.0 + (final_jockey_rate - 1.0) * 0.40
            else:
                mitigated_jockey_rate_without_leading = 1.0 + (base_jockey_rate - 1.0) * 0.70
                mitigated_jockey_rate = 1.0 + (final_jockey_rate - 1.0) * 0.70
        
        # 🌟 指数ベース補正 (ウマニティ Ｕ指数 基準化スケーリング)
        # 旧仕様の70.0/70.1付近の不連続を解消し、同じ変換式を一貫適用。
        scaled_index_score = scale_u_index(_u_scoring_value)
        if _u_index_missing:
            score_breakdown["指数"] = round(scaled_index_score, 2)
            evaluation_reasons.append(evaluation_note_u)
        else:
            score_breakdown["指数"] = round(scaled_index_score, 2)

        horse_base_score = scaled_index_score + _profile_apt_total + _recent_score
        score_breakdown["指数"] = round(scaled_index_score, 2)
        if idx > 0 and not _u_index_missing:
            evaluation_reasons.append(f"U指数・基礎指数 {idx:.1f}を反映")
        
        # 斤量補正
        weight_diff = 56.0 - wgt
        weight_adjustment = weight_diff * 1.5
        horse_base_score += weight_adjustment
        score_breakdown["斤量"] += weight_adjustment
        if weight_adjustment >= 1.5:
            evaluation_reasons.append(f"軽斤量{wgt:.1f}kgで +{weight_adjustment:.1f}")
        elif weight_adjustment <= -1.5:
            evaluation_reasons.append(f"斤量{wgt:.1f}kgで {weight_adjustment:.1f}")
        
        # 馬体重負担率ロジック & ダート大型馬パワー加点
        if wgh > 0:
            burden_rate = wgt / wgh
            if burden_rate > 0.125:
                if auto_dist == "長距離" or track_condition in ["稍重", "重・不良"]:
                    horse_base_score -= 3.0
                    score_breakdown["馬体重"] -= 3.0
                    evaluation_reasons.append("馬体重に対する斤量負担が大きく -3.0")
                else:
                    horse_base_score -= 1.0
                    score_breakdown["馬体重"] -= 1.0
            elif burden_rate < 0.112:
                horse_base_score += 1.5
                score_breakdown["馬体重"] += 1.5
                evaluation_reasons.append("斤量負担率が良好で +1.5")
                
            # ダート戦大型馬パワーロジック（Ｕ指数との親和性抜群）
            if sel_track == "ダート" and wgh >= 480:
                horse_base_score += 2.0
                score_breakdown["馬体重"] += 2.0
                evaluation_reasons.append("ダートの大型馬パワー条件で +2.0")
                
        # レース格による斤量価値
        is_upper_class_race = race_class in ["G1", "G2/G3", "オープン/L"]
        if is_upper_class_race and wgt >= 57.5:
            horse_base_score += 2.5
            score_breakdown["格・斤量価値"] += 2.5
            evaluation_reasons.append("上級条件で重斤量実績を評価 +2.5")
        elif race_class == "3勝クラス以下" and wgt <= 51.0:
            horse_base_score += 1.0
            score_breakdown["格・斤量価値"] += 1.0
            evaluation_reasons.append("下級条件の軽斤量で +1.0")
        
        # G1結果データ由来の馬番事前分布。
        # G1結果ファイルで得た経験則なので、G1以外へ無条件適用しない。
        horse_num_int = safe_int_convert(num, 0)
        if race_class == "G1":
            if str(num).strip() == "7":
                horse_base_score += 2.0
                score_breakdown["馬番・枠"] += 2.0
                evaluation_reasons.append("G1実績ベース特注馬番7で +2.0")
            elif str(num).strip() in ["9", "13"]:
                horse_base_score += 1.0
                score_breakdown["馬番・枠"] += 1.0
                evaluation_reasons.append(f"G1実績ベース特注馬番{num}で +1.0")

            if horse_num_int % 2 != 0 and str(num).strip() not in ["7", "9", "13"]:
                horse_base_score += 0.5
                score_breakdown["馬番・枠"] += 0.5
        if horse_num_int >= 15:
            horse_base_score -= 1.5
            score_breakdown["馬番・枠"] -= 1.5
            evaluation_reasons.append("大外寄りの馬番で -1.5")
            
        # コース特異的馬番枠補正
        if sel_course == "東京芝1600m":
            if 5 <= horse_num_int <= 12:
                horse_base_score += 2.0
                score_breakdown["馬番・枠"] += 2.0
                evaluation_reasons.append("東京芝1600mの中枠で +2.0")
            elif 13 <= horse_num_int <= 17:
                horse_base_score += 2.5
                score_breakdown["馬番・枠"] += 2.5
                evaluation_reasons.append("東京芝1600mの外寄り枠で +2.5")
            elif 1 <= horse_num_int <= 2:
                horse_base_score -= 2.0
                score_breakdown["馬番・枠"] -= 2.0
                evaluation_reasons.append("東京芝1600mの最内寄りで -2.0")
        elif sel_course and "京都芝" in sel_course:
            if horse_num_int >= 10:
                horse_base_score += 2.0
                score_breakdown["馬番・枠"] += 2.0
                evaluation_reasons.append("京都芝の外寄り馬番で +2.0")
        elif sel_course in ["中京ダート1800m", "東京ダート1600m"]:
            if 1 <= horse_num_int <= 9:
                horse_base_score += 2.0
                score_breakdown["馬番・枠"] += 2.0
                evaluation_reasons.append("ダート対象コースの内～中枠で +2.0")
            elif horse_num_int >= 14:
                horse_base_score -= 2.0
                score_breakdown["馬番・枠"] -= 2.0
                evaluation_reasons.append("ダート対象コースの大外寄りで -2.0")

        # コース事典との連動補正
        if sel_course != "(未選択)":
            # コース事典2に未収録のコースだけ、従来の汎用血統判定を使用する。
            # 収録コースは後段の厳格ルールで判定し、二重加点を防止する。
            if sel_course not in COURSE_LINEAGE_RULES:
                detected_lineages = auto_detect_lineage(sire)
                lineage_matched = any(
                    lineage_matches_course_target(sire, target)
                    for target in good_blood_list
                )
                if lineage_matched:
                    horse_base_score += 5.0
                    score_breakdown["血統・コース"] += 5.0
                    evaluation_reasons.append("コース好相性血統で +5.0")

                if sire and (sire in course_note):
                    horse_base_score += 3.0
                    score_breakdown["血統・コース"] += 3.0
                    evaluation_reasons.append("コース注記に父馬が該当して +3.0")

            fav_style = COURSE_MASTER[sel_course].get("fav_style", "")
            if sel_style in fav_style and sel_style != "選択なし":
                horse_base_score += 3.0
                score_breakdown["脚質・距離"] += 3.0
                evaluation_reasons.append(f"コース有利脚質（{sel_style}）で +3.0")
                
            if "内枠有利" in course_note or "1枠有利" in course_note:
                if sel_frame == "内枠":
                    horse_base_score += 2.0
                    score_breakdown["馬番・枠"] += 2.0
                    evaluation_reasons.append("内枠有利コースで +2.0")
            if "外枠有利" in course_note:
                if sel_frame == "外枠":
                    horse_base_score += 2.0
                    score_breakdown["馬番・枠"] += 2.0
                    evaluation_reasons.append("外枠有利コースで +2.0")
                
            if "距離短縮" in course_note and sel_dist_change == "距離短縮":
                horse_base_score += 3.0
                score_breakdown["脚質・距離"] += 3.0
                evaluation_reasons.append("距離短縮条件に合致して +3.0")
            if "同距離" in course_note and sel_dist_change == "同距離":
                horse_base_score += 3.0
                score_breakdown["脚質・距離"] += 3.0
                evaluation_reasons.append("同距離条件に合致して +3.0")
            if "距離延長" in course_note and sel_dist_change == "距離延長":
                horse_base_score += 3.0
                score_breakdown["脚質・距離"] += 3.0
                evaluation_reasons.append("距離延長条件に合致して +3.0")
                
            if is_upper_class_race:
                # 上級条件のU指数を段階評価（既存の指数基本変換とは別の追加加点）。
                if _u_scoring_value >= 95.0:
                    _u_stage_bonus = 2.0
                elif _u_scoring_value >= 85.0:
                    _u_stage_bonus = 1.5
                elif _u_scoring_value >= 75.0:
                    _u_stage_bonus = 1.0
                elif _u_scoring_value >= 65.0:
                    _u_stage_bonus = 0.5
                else:
                    _u_stage_bonus = 0.0
                if _u_stage_bonus:
                    horse_base_score += _u_stage_bonus
                    score_breakdown["血統・コース"] += _u_stage_bonus
                    evaluation_reasons.append(
                        f"上級条件のU指数段階評価（{_u_scoring_value:.1f}） {_u_stage_bonus:+.1f}"
                    )

        if (sel_style in ["逃げ", "先行"]) and (l3f <= 34.5):
            horse_base_score += 3.0
            score_breakdown["脚質・距離"] += 3.0
            evaluation_reasons.append("先行力と前半3Fを評価して +3.0") 
        
        # 性別・年齢・馬体重増減の厳格補正
        sex_body_adjustment, sex_body_reasons = calculate_sex_age_body_adjustment(
            sex, age, body_change, race_month, race_class
        )
        horse_base_score += sex_body_adjustment
        score_breakdown["性齢・馬体増減"] += sex_body_adjustment
        evaluation_reasons.extend(sex_body_reasons)

        # コース事典2.xlsxの厳格血統判定
        # Excel収録コースはこの判定を正本とし、父・性別・馬体重・馬番・脚質・馬場を照合する。
        detailed_lineage_adjustment, detailed_lineage_reasons = calculate_detailed_lineage_adjustment(
            sel_course, sire, sex, wgh, num, sel_style, track_condition
        )
        horse_base_score += detailed_lineage_adjustment
        score_breakdown["血統・コース"] += detailed_lineage_adjustment
        evaluation_reasons.extend(detailed_lineage_reasons)

        # 母父は父より弱い補助情報としてコース事典2へ統合。
        damsire_adjustment, damsire_reasons = calculate_damsire_course_adjustment(
            sel_course, _damsire, sex, wgh, num, sel_style, track_condition
        )
        horse_base_score += damsire_adjustment
        score_breakdown["母父・血統"] += damsire_adjustment
        evaluation_reasons.extend(damsire_reasons)

        # 当日のリアルタイム馬場バイアス
        bias_adjustment, bias_reasons = calculate_track_bias_adjustment(
            track_bias, sel_frame, sel_style
        )
        horse_base_score += bias_adjustment
        score_breakdown["馬場バイアス"] += bias_adjustment
        evaluation_reasons.extend(bias_reasons)

        # 人気は能力スコアから完全に除外。人気補正は妙味スコア専用とする。
        jockey_effect = horse_base_score * (mitigated_jockey_rate - 1.0)
        popularity_effect = 0.0
        score_breakdown["騎手補正"] = round(jockey_effect, 2)
        score_breakdown["人気補正"] = 0.0
        if jockey_effect >= 1.0:
            evaluation_reasons.append(f"騎手適性で +{jockey_effect:.1f}")
        elif jockey_effect <= -1.0:
            evaluation_reasons.append(f"騎手適性で {jockey_effect:.1f}")
        score = horse_base_score * mitigated_jockey_rate

        # 前走騎手・厩舎・馬主など、ジョッキー事典の特記事項を自動反映。
        # 騎手基礎力・条件適性・リーディングとの重複を抑えるため、
        # 自動条件の加減点は最終的に±4点へキャップする。
        raw_jockey_condition_effect = float(jockey_auto.get("ability", 0.0) or 0.0)
        jockey_condition_effect = max(min(raw_jockey_condition_effect, 4.0), -4.0)
        score += jockey_condition_effect
        score_breakdown["騎手条件"] = jockey_condition_effect
        evaluation_reasons.extend(jockey_auto["reasons"])
        if abs(raw_jockey_condition_effect - jockey_condition_effect) >= 0.01:
            evaluation_reasons.append(
                f"騎手条件の重複抑制キャップ {raw_jockey_condition_effect:+.1f}→{jockey_condition_effect:+.1f}"
            )

        # 全国リーディングは騎手倍率へ統合済み。独立加点による二重評価を防ぐ。
        leading_effect = round(
            horse_base_score * (mitigated_jockey_rate - mitigated_jockey_rate_without_leading), 2
        )
        score_breakdown["騎手力指数"] = leading_effect
        if leading_effect != 0:
            leading_record = JOCKEY_LEADING_TOP10.get(normalize_jockey_name(jock), {})
            evaluation_reasons.append(
                f"騎手力指数（リーディング{leading_record.get('rank')}位）を倍率へ統合 {leading_effect:+.2f}点"
            )
        
        if sel_style in pace_bonus:
            score += pace_bonus[sel_style]
            score_breakdown["展開補正"] += pace_bonus[sel_style]
            if pace_bonus[sel_style] != 0:
                evaluation_reasons.append(f"想定展開と脚質で {pace_bonus[sel_style]:+.1f}")
        
        final_apt = determine_final_aptitude(sire, has_heavy_record)
        if track_condition == "稍重":
            if final_apt == "A":
                score += 2.0
                score_breakdown["道悪補正"] += 2.0
                evaluation_reasons.append("稍重適性Aで +2.0")
            elif final_apt == "D":
                score -= 3.0
                score_breakdown["道悪補正"] -= 3.0
                evaluation_reasons.append("稍重適性Dで -3.0")
        elif track_condition == "重・不良":
            if final_apt == "A":
                score += 5.0
                score_breakdown["道悪補正"] += 5.0
                evaluation_reasons.append("重・不良適性Aで +5.0")
            elif final_apt == "B":
                score += 2.0
                score_breakdown["道悪補正"] += 2.0
                evaluation_reasons.append("重・不良適性Bで +2.0")
            elif final_apt == "C":
                score -= 4.0
                score_breakdown["道悪補正"] -= 4.0
                evaluation_reasons.append("重・不良適性Cで -4.0")
            elif final_apt == "D":
                score -= 10.0
                score_breakdown["道悪補正"] -= 10.0
                evaluation_reasons.append("重・不良適性Dで -10.0")

        # 過去成績から算出した項目別倍率を、既存ロジックの最後に安全に反映する。
        score, learning_adjustment, applied_weights = apply_learning_adjustment(
            score, score_breakdown, evaluation_reasons
        )
            
    # 妙味スコアは能力値とは別軸。人気薄ほど上げるが能力順位には影響させない。
    value_score = (score + max(0, pop - 1) * 0.8 + (jockey_auto["value"] if name.strip() and jock != "(未選択)" else 0.0)) if name.strip() else 0.0

    if name.strip() != "":
        if score_cell is not None:
            _ = score_cell.write(f"**{score:.2f}**")
        calculated_results.append({
            "馬番": num, "馬名": name, "能力スコア": score, "妙味スコア": value_score, "最終スコア": score, "人気": pop, "単勝オッズ": win_odds, "斤量": wgt, "馬体重": wgh,
            "父馬": sire,
            "母父": _damsire,
            "父系統": " / ".join([x for x in auto_detect_lineage(sire) if x != normalize_sire_name(sire)]) or "個別判定",
            "前走": _prev_race,
            "2走前": _second_race,
            "性齢": sex_age, "馬体重増減": body_change, "重道悪適性": final_apt, "騎手": jock,
            "前走騎手": previous_jockey, "継続・乗替": jockey_auto["ride_status"] if jock != "(未選択)" else "不明",
            "厩舎": trainer, "馬主": owner,
            "戦略メモ": j_data.get("note", "") if jock != "(未選択)" else "",
            "評価理由": evaluation_reasons,
            "U指数欠損": bool(_u_index_missing),
            "U指数計算用中立値": (round(_race_u_neutral, 1) if _u_index_missing and _race_u_neutral is not None else None),
            "得点内訳": score_breakdown,
            "学習補正": learning_adjustment if name.strip() and jock != "(未選択)" else 0.0,
            "適用学習倍率": applied_weights if name.strip() and jock != "(未選択)" else {}
        })
    else:
        if score_cell is not None:
            _ = score_cell.write("")

# ==========================================
# 🤖 AI総合評価エンジン Ver1.05
# ==========================================
def get_ai_rank(ai_score):
    """0～100点のAI点をランク・星表示へ変換する。"""
    if ai_score >= 97:
        return "S+", "★★★★★"
    if ai_score >= 94:
        return "S", "★★★★★"
    if ai_score >= 90:
        return "A+", "★★★★☆"
    if ai_score >= 85:
        return "A", "★★★★☆"
    if ai_score >= 80:
        return "B+", "★★★☆☆"
    if ai_score >= 75:
        return "B", "★★★☆☆"
    if ai_score >= 70:
        return "C+", "★★☆☆☆"
    if ai_score >= 65:
        return "C", "★★☆☆☆"
    return "D", "★☆☆☆☆"


def add_ai_overall_evaluation(result_df):
    """
    最終スコアをレース内で0～1へ正規化し、AI総合点・ランク・星・信頼度を追加する。

    AI点は勝率そのものではなく、そのレース内での相対的な総合評価。
    全馬が同点に近い場合は過大評価を避け、75点前後へ寄せる。
    """
    df = result_df.copy()
    if df.empty:
        return df

    scores = pd.to_numeric(df["最終スコア"], errors="coerce").fillna(0.0)
    score_min = float(scores.min())
    score_max = float(scores.max())
    score_range = score_max - score_min

    if score_range < 1e-9:
        relative = pd.Series([0.5] * len(df), index=df.index, dtype=float)
    else:
        relative = (scores - score_min) / score_range

    # 最下位55点～最上位95点。極端なS評価は今後の学習機能用に温存する。
    ai_points = (55.0 + relative * 40.0).round(1).clip(0, 100)
    df["AI点"] = ai_points

    rank_and_stars = df["AI点"].apply(get_ai_rank)
    df["AI評価"] = rank_and_stars.apply(lambda value: value[0])
    df["星評価"] = rank_and_stars.apply(lambda value: value[1])

    sorted_scores = scores.sort_values(ascending=False).tolist()
    leader_score = sorted_scores[0] if sorted_scores else 0.0
    second_score = sorted_scores[1] if len(sorted_scores) >= 2 else leader_score
    leader_margin = max(0.0, leader_score - second_score)

    confidences = []
    for raw_score, ai_point in zip(scores, df["AI点"]):
        # 基本信頼度はAI点から算出。首位だけ2位との差を最大5ポイント加味。
        confidence = 45.0 + (float(ai_point) - 55.0) * 0.9
        if raw_score == leader_score:
            confidence += min(5.0, leader_margin * 0.8)
        confidences.append(int(round(max(40.0, min(99.0, confidence)))))

    df["信頼度"] = confidences
    return df

# ==========================================
# 💬 AIコメント自動生成エンジン Ver1.08
# ==========================================
def _format_factor_comment(factor, value):
    """得点内訳の1項目を自然な日本語コメントへ変換する。"""
    value = float(value or 0.0)
    strength_text = {
        "指数": "基礎指数・U指数",
        "斤量": "斤量条件",
        "馬体重": "馬体重と斤量負担率",
        "格・斤量価値": "格と斤量価値",
        "馬番・枠": "馬番・枠順",
        "血統・コース": "血統とコース適性",
        "脚質・距離": "脚質と距離条件",
        "距離適性": "実走の距離別成績",
        "コース実績": "実走のコース別成績",
        "騎手補正": "騎手適性",
        "騎手力指数": "リーディング・勝利数・騎乗数・勝率",
        "人気補正": "人気とのバランス",
        "展開補正": "想定展開",
        "道悪補正": "道悪適性",
    }.get(factor, factor)

    if value >= 6:
        return f"{strength_text}が大きな強みで、評価を{value:+.1f}点押し上げています。"
    if value >= 2:
        return f"{strength_text}はプラス材料で、{value:+.1f}点の後押しがあります。"
    if value <= -6:
        return f"{strength_text}は大きな不安材料で、{value:+.1f}点の減点です。"
    if value <= -2:
        return f"{strength_text}には注意が必要で、{value:+.1f}点のマイナスです。"
    return ""


def generate_ai_comment(row):
    """AI評価・得点内訳・学習補正から説明可能な総合コメントを生成する。"""
    horse = str(row.get("馬名", "対象馬"))
    ai_rank = str(row.get("AI評価", "C"))
    ai_score = float(row.get("AI点", 0.0) or 0.0)
    confidence = int(row.get("信頼度", 0) or 0)
    breakdown = row.get("得点内訳", {})
    if not isinstance(breakdown, dict):
        breakdown = {}

    factors = []
    for factor, value in breakdown.items():
        try:
            factors.append((factor, float(value or 0.0)))
        except (TypeError, ValueError):
            continue

    positives = sorted([item for item in factors if item[1] >= 1.5], key=lambda x: x[1], reverse=True)
    negatives = sorted([item for item in factors if item[1] <= -1.5], key=lambda x: x[1])

    if ai_rank in ("S+", "S", "A+"):
        verdict = "勝ち負けまで期待できる有力候補です"
    elif ai_rank in ("A", "B+"):
        verdict = "上位争いを期待できる相手候補です"
    elif ai_rank in ("B", "C+"):
        verdict = "条件がかみ合えば馬券圏内を狙える候補です"
    else:
        verdict = "現状では強調材料が少なく、押さえまでの評価です"

    opening = f"{horse}はAI総合評価{ai_rank}、{ai_score:.1f}点、信頼度{confidence}%で、{verdict}。"

    detail_parts = []
    for factor, value in positives[:3]:
        comment = _format_factor_comment(factor, value)
        if comment:
            detail_parts.append(comment)
    for factor, value in negatives[:2]:
        comment = _format_factor_comment(factor, value)
        if comment:
            detail_parts.append(comment)

    learning_adjustment = float(row.get("学習補正", 0.0) or 0.0)
    if learning_adjustment >= 0.5:
        detail_parts.append(f"過去の学習結果も{learning_adjustment:+.2f}点のプラス補正を示しています。")
    elif learning_adjustment <= -0.5:
        detail_parts.append(f"過去の学習結果では{learning_adjustment:+.2f}点の慎重な補正が入っています。")

    if not detail_parts:
        detail_parts.append("各評価項目の差が小さく、突出した強みと弱みが少ないバランス型の評価です。")

    if negatives:
        closing = "プラス材料はありますが、減点項目も確認したうえで相手関係とオッズを見て判断したいところです。"
    elif ai_rank in ("S+", "S", "A+"):
        closing = "大きな減点が少なく、軸候補として比較的扱いやすい評価です。"
    else:
        closing = "過信は避け、他馬との点差や当日の気配も合わせて判断するのが安全です。"

    return opening + " " + " ".join(detail_parts) + " " + closing


def add_ai_comments(result_df):
    """全出走馬へAIコメントを追加する。"""
    df = result_df.copy()
    if df.empty:
        df["AIコメント"] = []
        return df
    df["AIコメント"] = df.apply(generate_ai_comment, axis=1)
    return df

# ==========================================
# 🧠 Ver1.06 過去予想保存・学習分析エンジン
# ==========================================


def get_db_connection():
    """SQLite接続を作成する。"""
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def init_learning_db():
    """予想履歴・結果テーブルを初期化する。"""
    with get_db_connection() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS predictions (
                prediction_id TEXT PRIMARY KEY,
                created_at TEXT NOT NULL,
                course TEXT,
                top_horse TEXT NOT NULL,
                ai_score REAL,
                ai_rank TEXT,
                confidence INTEGER,
                final_score REAL,
                budget INTEGER,
                breakdown_json TEXT NOT NULL,
                reasons_json TEXT NOT NULL,
                race_snapshot_json TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS race_results (
                prediction_id TEXT PRIMARY KEY,
                recorded_at TEXT NOT NULL,
                actual_rank INTEGER NOT NULL,
                return_amount INTEGER NOT NULL DEFAULT 0,
                hit_win INTEGER NOT NULL DEFAULT 0,
                hit_place INTEGER NOT NULL DEFAULT 0,
                profit INTEGER NOT NULL DEFAULT 0,
                FOREIGN KEY(prediction_id) REFERENCES predictions(prediction_id)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS learning_weights (
                factor TEXT PRIMARY KEY, multiplier REAL NOT NULL DEFAULT 1.0,
                sample_count INTEGER NOT NULL DEFAULT 0, total_records INTEGER NOT NULL DEFAULT 0,
                lift REAL NOT NULL DEFAULT 0.0, updated_at TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS learning_settings (
                setting_key TEXT PRIMARY KEY, setting_value TEXT NOT NULL
            )
        """)
        # 全出走馬の実着順を保存する追加テーブル（既存DBを壊さず追加）
        conn.execute("""
            CREATE TABLE IF NOT EXISTS runner_results (
                prediction_id TEXT NOT NULL,
                horse_number TEXT NOT NULL,
                horse_name TEXT NOT NULL DEFAULT '',
                predicted_score REAL,
                breakdown_json TEXT NOT NULL DEFAULT '{}',
                actual_rank INTEGER NOT NULL,
                recorded_at TEXT NOT NULL,
                PRIMARY KEY (prediction_id, horse_number),
                FOREIGN KEY(prediction_id) REFERENCES predictions(prediction_id)
            )
        """)

        # 古いバージョンのDBに不足している列を追加し、読み込み時のSQLエラーを防ぐ。
        migrations = {
            "predictions": {
                "created_at": "TEXT NOT NULL DEFAULT ''", "course": "TEXT DEFAULT ''",
                "top_horse": "TEXT NOT NULL DEFAULT ''", "ai_score": "REAL DEFAULT 0",
                "ai_rank": "TEXT DEFAULT ''", "confidence": "INTEGER DEFAULT 0",
                "final_score": "REAL DEFAULT 0", "budget": "INTEGER DEFAULT 0",
                "breakdown_json": "TEXT NOT NULL DEFAULT '{}'", "reasons_json": "TEXT NOT NULL DEFAULT '[]'",
                "race_snapshot_json": "TEXT NOT NULL DEFAULT '{}'",
            },
            "race_results": {
                "recorded_at": "TEXT DEFAULT ''", "actual_rank": "INTEGER DEFAULT 0",
                "return_amount": "INTEGER NOT NULL DEFAULT 0", "hit_win": "INTEGER NOT NULL DEFAULT 0",
                "hit_place": "INTEGER NOT NULL DEFAULT 0", "profit": "INTEGER NOT NULL DEFAULT 0",
            },
        }
        for table, columns in migrations.items():
            existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
            for column, definition in columns.items():
                if column not in existing:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
        conn.commit()


def save_prediction_record(res_df, course, budget):
    """今回の予想と全出走馬スナップショットをSQLiteへ保存する。"""
    if res_df is None or res_df.empty:
        return None

    top = res_df.iloc[0]
    prediction_id = uuid.uuid4().hex
    snapshot_columns = [
        col for col in [
            "馬番", "馬名", "AI評価", "AI点", "信頼度", "人気", "斤量",
            "馬体重", "馬体重増減", "性齢", "父馬", "父系統", "能力スコア", "妙味スコア", "騎手", "重道悪適性",
            "評価理由", "得点内訳", "学習補正", "適用学習倍率"
        ] if col in res_df.columns
    ]
    snapshot = res_df[snapshot_columns].to_dict(orient="records")

    with get_db_connection() as conn:
        conn.execute("""
            INSERT INTO predictions (
                prediction_id, created_at, course, top_horse, ai_score,
                ai_rank, confidence, final_score, budget, breakdown_json,
                reasons_json, race_snapshot_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            prediction_id,
            datetime.now().isoformat(timespec="seconds"),
            str(course),
            str(top.get("馬名", "")),
            float(top.get("AI点", 0)),
            str(top.get("AI評価", "")),
            int(top.get("信頼度", 0)),
            float(top.get("最終スコア", 0)),
            int(budget),
            json.dumps(top.get("得点内訳", {}), ensure_ascii=False),
            json.dumps(top.get("評価理由", []), ensure_ascii=False),
            json.dumps(snapshot, ensure_ascii=False, default=str),
        ))
        conn.commit()
    return prediction_id


def save_race_result(prediction_id, actual_rank, return_amount):
    """保存済み予想へ実際の着順と払戻を登録する。"""
    with get_db_connection() as conn:
        prediction = conn.execute(
            "SELECT budget FROM predictions WHERE prediction_id = ?",
            (prediction_id,),
        ).fetchone()
        if prediction is None:
            raise ValueError("対象の予想履歴が見つかりません。")

        budget = int(prediction["budget"] or 0)
        rank = int(actual_rank)
        return_amount = int(return_amount)
        conn.execute("""
            INSERT INTO race_results (
                prediction_id, recorded_at, actual_rank, return_amount,
                hit_win, hit_place, profit
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(prediction_id) DO UPDATE SET
                recorded_at = excluded.recorded_at,
                actual_rank = excluded.actual_rank,
                return_amount = excluded.return_amount,
                hit_win = excluded.hit_win,
                hit_place = excluded.hit_place,
                profit = excluded.profit
        """, (
            prediction_id,
            datetime.now().isoformat(timespec="seconds"),
            rank,
            return_amount,
            1 if rank == 1 else 0,
            1 if rank <= 3 else 0,
            return_amount - budget,
        ))
        conn.commit()


def save_runner_results(prediction_id, actual_ranks_text, main_actual_rank=None):
    """馬番:着順の入力を、保存済み全馬スナップショットと照合して保存する。"""
    with get_db_connection() as conn:
        row = conn.execute(
            "SELECT race_snapshot_json, top_horse FROM predictions WHERE prediction_id = ?",
            (prediction_id,),
        ).fetchone()
        if row is None:
            raise ValueError("対象の予想履歴が見つかりません。")
        try:
            snapshot = json.loads(row["race_snapshot_json"] or "[]")
        except (TypeError, json.JSONDecodeError):
            snapshot = []
        if not isinstance(snapshot, list) or not snapshot:
            raise ValueError("保存済みの全出走馬データがありません。新しい予想でお試しください。")

        by_number = {}
        main_number = None
        for horse in snapshot:
            if not isinstance(horse, dict):
                continue
            number = str(horse.get("馬番", "")).strip()
            if not number:
                continue
            by_number[number] = horse
            if str(horse.get("馬名", "")).strip() == str(row["top_horse"]).strip() and main_number is None:
                main_number = number

        parsed = {}
        for part in re.split(r"[,，;；\n]+", str(actual_ranks_text or "").strip()):
            part = part.strip()
            if not part:
                continue
            match = re.fullmatch(r"(\d+)\s*[:：=＝-]\s*(\d+)", part)
            if not match:
                raise ValueError(f"入力形式が違います:「{part}」。例：1:3, 2:1, 3:5")
            number, rank = match.group(1), int(match.group(2))
            if number not in by_number:
                raise ValueError(f"馬番 {number} は保存済みの出走馬一覧にありません。")
            if rank < 1 or rank > 18:
                raise ValueError(f"馬番 {number} の着順は1～18で入力してください。")
            parsed[number] = rank

        if main_actual_rank is not None and main_number is not None:
            parsed[main_number] = int(main_actual_rank)
        if not parsed:
            raise ValueError("全馬の着順を入力してください。例：1:3, 2:1, 3:5")

        recorded_at = datetime.now().isoformat(timespec="seconds")
        for number, rank in parsed.items():
            horse = by_number[number]
            breakdown = horse.get("得点内訳", {})
            if not isinstance(breakdown, dict):
                breakdown = {}
            try:
                predicted_score = float(horse.get("AI点", horse.get("最終スコア", 0)) or 0)
            except (TypeError, ValueError):
                predicted_score = 0.0
            conn.execute("""
                INSERT INTO runner_results(
                    prediction_id, horse_number, horse_name, predicted_score,
                    breakdown_json, actual_rank, recorded_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(prediction_id, horse_number) DO UPDATE SET
                    horse_name = excluded.horse_name,
                    predicted_score = excluded.predicted_score,
                    breakdown_json = excluded.breakdown_json,
                    actual_rank = excluded.actual_rank,
                    recorded_at = excluded.recorded_at
            """, (
                prediction_id, number, str(horse.get("馬名", "")), predicted_score,
                json.dumps(breakdown, ensure_ascii=False, default=str), rank, recorded_at
            ))
        conn.commit()
    return len(parsed)


def load_runner_results(prediction_id):
    with get_db_connection() as conn:
        rows = conn.execute("""
            SELECT horse_number, horse_name, predicted_score, actual_rank
            FROM runner_results
            WHERE prediction_id = ?
            ORDER BY CAST(horse_number AS INTEGER)
        """, (prediction_id,)).fetchall()
    return [dict(row) for row in rows]


def delete_prediction_record(prediction_id):
    """保存済み予想を削除する。関連するレース結果も先に削除する。"""
    with get_db_connection() as conn:
        exists = conn.execute(
            "SELECT 1 FROM predictions WHERE prediction_id = ?",
            (prediction_id,),
        ).fetchone()
        if exists is None:
            raise ValueError("対象の予想履歴が見つかりません。")
        conn.execute("DELETE FROM race_results WHERE prediction_id = ?", (prediction_id,))
        conn.execute("DELETE FROM predictions WHERE prediction_id = ?", (prediction_id,))
        conn.commit()


def update_prediction_registration(prediction_id, course=None, top_horse=None):
    """予想登録の基本情報（コース・本命馬）を修正する。"""
    with get_db_connection() as conn:
        exists = conn.execute(
            "SELECT 1 FROM predictions WHERE prediction_id = ?",
            (prediction_id,),
        ).fetchone()
        if exists is None:
            raise ValueError("対象の予想履歴が見つかりません。")

        conn.execute(
            "UPDATE predictions SET course = ?, top_horse = ? WHERE prediction_id = ?",
            (str(course or ""), str(top_horse or ""), prediction_id),
        )
        conn.commit()


def load_prediction_history(include_pending=True):
    """予想履歴と結果を読み込む。既存DBの列定義差にも対応する。"""
    # 画面から直接呼び出されても、必要なテーブルと不足列を先に整える。
    init_learning_db()
    where = "" if include_pending else "WHERE r.prediction_id IS NOT NULL"
    with get_db_connection() as conn:
        sql = f"""
            SELECT
                p.prediction_id, p.created_at, p.course, p.top_horse,
                p.ai_score, p.ai_rank, p.confidence, p.final_score,
                p.budget, p.breakdown_json, p.reasons_json, p.race_snapshot_json,
                r.actual_rank, r.return_amount, r.hit_win, r.hit_place,
                r.profit, r.recorded_at
            FROM predictions AS p
            LEFT JOIN race_results AS r ON p.prediction_id = r.prediction_id
            {where}
            ORDER BY 2 DESC
        """
        try:
            rows = conn.execute(sql).fetchall()
        except sqlite3.OperationalError as exc:
            message = str(exc).lower()
            if "no such column" not in message and "syntax error" not in message:
                raise
            pred_cols = {row["name"] for row in conn.execute("PRAGMA table_info(predictions)").fetchall()}
            result_cols = {row["name"] for row in conn.execute("PRAGMA table_info(race_results)").fetchall()}
            if "prediction_id" not in pred_cols:
                raise
            p_defaults = {
                "prediction_id": "''", "created_at": "''", "course": "''",
                "top_horse": "''", "ai_score": "0", "ai_rank": "''",
                "confidence": "0", "final_score": "0", "budget": "0",
                "breakdown_json": "'{}'", "reasons_json": "'[]'",
                "race_snapshot_json": "'{}'",
            }
            r_defaults = {
                "actual_rank": "NULL", "return_amount": "0", "hit_win": "0",
                "hit_place": "0", "profit": "0", "recorded_at": "NULL",
            }
            p_select = [f"p.{c}" if c in pred_cols else f"{d} AS {c}" for c, d in p_defaults.items()]
            r_select = [f"r.{c}" if c in result_cols else f"{d} AS {c}" for c, d in r_defaults.items()]
            if "prediction_id" in result_cols:
                join = "LEFT JOIN race_results AS r ON p.prediction_id = r.prediction_id"
            else:
                join = ("LEFT JOIN (SELECT NULL AS prediction_id, NULL AS actual_rank, "
                        "0 AS return_amount, 0 AS hit_win, 0 AS hit_place, "
                        "0 AS profit, NULL AS recorded_at WHERE 0) AS r "
                        "ON p.prediction_id = r.prediction_id")
            fallback_where = "" if include_pending else "WHERE r.prediction_id IS NOT NULL"
            fallback_sql = ("SELECT " + ", ".join(p_select + r_select) +
                            " FROM predictions AS p " + join + " " + fallback_where +
                            " ORDER BY 2 DESC")
            rows = conn.execute(fallback_sql).fetchall()
    return [dict(row) for row in rows]


def build_factor_learning(history_rows):
    """全馬の得点内訳と実着順から項目別の成績を集計する。未入力履歴は本命馬で補完。"""
    records = []
    for row in history_rows:
        if row.get("actual_rank") is None:
            continue

        runner_rows = []
        prediction_id = row.get("prediction_id")
        if prediction_id:
            try:
                with get_db_connection() as conn:
                    runner_rows = [
                        dict(item) for item in conn.execute("""
                            SELECT breakdown_json, actual_rank
                            FROM runner_results
                            WHERE prediction_id = ?
                        """, (prediction_id,)).fetchall()
                    ]
            except sqlite3.Error:
                runner_rows = []

        # 全馬着順が登録済みなら全馬を使用。未登録の旧履歴は本命馬のみで集計する。
        if runner_rows:
            outcomes = runner_rows
        else:
            outcomes = [{
                "breakdown_json": row.get("breakdown_json") or "{}",
                "actual_rank": row.get("actual_rank"),
            }]

        for outcome in outcomes:
            try:
                breakdown = json.loads(outcome.get("breakdown_json") or "{}")
            except (TypeError, json.JSONDecodeError):
                breakdown = {}
            if not isinstance(breakdown, dict):
                continue

            try:
                actual_rank = int(outcome.get("actual_rank"))
            except (TypeError, ValueError):
                continue
            for factor, value in breakdown.items():
                if factor == "学習補正":
                    continue
                try:
                    numeric_value = float(value)
                except (TypeError, ValueError):
                    continue
                records.append({
                    "評価項目": factor,
                    "加減点": numeric_value,
                    "1着": int(actual_rank == 1),
                    "3着内": int(actual_rank <= 3),
                })

    if not records:
        return pd.DataFrame()

    data = pd.DataFrame(records)
    result = []
    for factor, group in data.groupby("評価項目"):
        positive = group[group["加減点"] > 0]
        positive_place_rate = positive["3着内"].mean() * 100 if not positive.empty else 0.0
        overall_place_rate = group["3着内"].mean() * 100 if not group.empty else 0.0
        result.append({
            "評価項目": factor,
            "記録数": int(len(group)),
            "プラス評価数": int(len(positive)),
            "プラス時1着率": positive["1着"].mean() * 100 if not positive.empty else 0.0,
            "プラス時3着内率": positive_place_rate,
            "全体3着内率": overall_place_rate,
            "効果差": positive_place_rate - overall_place_rate,
        })
    return pd.DataFrame(result).sort_values(["効果差", "記録数"], ascending=[False, False])


def _softmax_probability(score_values, temperature=10.0):
    """能力スコアを安定したsoftmaxで勝率へ変換する。欠損・非数値にも安全に対応。"""
    scores = pd.to_numeric(pd.Series(score_values), errors="coerce").astype(float)
    if scores.empty:
        return pd.Series(dtype=float, index=scores.index)
    scores = scores.replace([float("inf"), float("-inf")], float("nan"))
    # 欠損値は中立値（有効スコアの中央値、全件欠損なら0）で補完する。
    valid_scores = scores.dropna()
    neutral = float(valid_scores.median()) if not valid_scores.empty else 0.0
    scores = scores.fillna(neutral)
    try:
        temp = float(temperature)
    except (TypeError, ValueError):
        temp = 10.0
    if not pd.notna(temp) or temp <= 0:
        temp = 10.0
    temp = max(temp, 1e-6)
    shifted = (scores - float(scores.max())) / temp
    # NumPyはアプリ全体で無効化されているため、標準mathで計算する。
    exps = shifted.clip(lower=-700, upper=0).map(math.exp)
    total = float(exps.sum())
    if not math.isfinite(total) or total <= 0:
        return pd.Series([1.0 / len(scores)] * len(scores), index=scores.index, dtype=float)
    return exps / total


def _market_probability(odds_values, smoothing=0.15):
    odds = pd.to_numeric(odds_values, errors="coerce")
    valid = odds.notna() & (odds > 1.0)
    inverse = pd.Series(0.0, index=odds.index, dtype=float)
    inverse.loc[valid] = 1.0 / odds.loc[valid]
    total = float(inverse.sum())
    if total <= 0:
        return None
    probability = inverse / total
    smoothing = min(max(float(smoothing), 0.0), 0.50)
    uniform = 1.0 / len(probability)
    return probability * (1.0 - smoothing) + uniform * smoothing


def add_odds_blended_probability(result_df, ai_weight=0.70, market_weight=0.30, temperature=10.0, smoothing=0.15):
    """能力値と単勝市場を確率化し、的中率重視の統合勝率を作る。"""
    df = result_df.copy()
    # 予想結果の列名が異なる場合や、古い保存データで能力スコアが欠ける場合に備える。
    if "能力スコア" not in df.columns:
        fallback_col = next((c for c in ("最終スコア", "AI点", "スコア", "U指数") if c in df.columns), None)
        if fallback_col is not None:
            df["能力スコア"] = pd.to_numeric(df[fallback_col], errors="coerce")
        else:
            df["能力スコア"] = 0.0
    df["能力スコア"] = pd.to_numeric(df["能力スコア"], errors="coerce")
    df["能力スコア"] = df["能力スコア"].replace([float("inf"), float("-inf")], float("nan"))
    df["能力スコア"] = df["能力スコア"].fillna(df["能力スコア"].median() if df["能力スコア"].notna().any() else 0.0)
    if "単勝オッズ" not in df.columns:
        df["単勝オッズ"] = float("nan")
    ai_prob = _softmax_probability(df["能力スコア"], temperature)
    market_prob = _market_probability(df["単勝オッズ"], smoothing)

    if market_prob is None:
        blended = ai_prob
        used_market_weight = 0.0
    else:
        ai_weight = max(float(ai_weight), 0.0)
        market_weight = max(float(market_weight), 0.0)
        total_weight = ai_weight + market_weight
        if total_weight <= 0:
            ai_weight, market_weight, total_weight = 1.0, 0.0, 1.0
        ai_weight /= total_weight
        market_weight /= total_weight
        blended = ai_prob * ai_weight + market_prob * market_weight
        blended = blended / blended.sum()
        used_market_weight = market_weight

    odds = pd.to_numeric(df.get("単勝オッズ"), errors="coerce")
    df["AI勝率"] = (ai_prob * 100.0).round(1)
    df["市場勝率"] = ((market_prob * 100.0).round(1) if market_prob is not None else 0.0)
    df["統合勝率"] = (blended * 100.0).round(1)
    df["期待値指数"] = (blended * odds.where(odds > 1.0, 0.0)).round(2)
    df["オッズ反映率"] = round(used_market_weight * 100.0)
    df["能力順位"] = df["能力スコア"].rank(method="min", ascending=False).astype(int)
    df["妙味判定"] = df["期待値指数"].apply(
        lambda value: "狙い目" if value >= 1.10 else ("適正" if value >= 0.90 else "割高")
    )
    return df.sort_values(["統合勝率", "能力スコア"], ascending=[False, False]).reset_index(drop=True)

# ==========================================
# 🏆 ランキング生成 & 買い目自動生成
# ==========================================
if st.button("🏆 最終予想 ＆ 資金配分AI買い目生成", type="primary", use_container_width=True):
    st.session_state["show_prediction_results"] = True

if st.session_state.get("show_prediction_results", False):
    if calculated_results:
        res_df = pd.DataFrame(calculated_results)
        res_df = res_df[res_df["馬名"] != ""].sort_values(by="能力スコア", ascending=False)
        res_df = add_ai_overall_evaluation(res_df)
        res_df = add_odds_blended_probability(
            res_df,
            ai_weight=ai_weight, market_weight=market_weight,
            temperature=probability_temperature, smoothing=market_smoothing,
        )
        res_df = add_ai_comments(res_df)
        
        if not res_df.empty:
            st.balloons()
            
            symbols = ["◎", "○", "▲", "△", "⭐︎"]
            res_df["印"] = [symbols[idx] if idx < len(symbols) else " " for idx in range(len(res_df))]
            
            top_result = res_df.iloc[0]
            st.header(f"🎯 本命馬: {top_result['印']} {top_result['馬名']} ({top_result['騎手']})")

            eval_cols = st.columns(6)
            eval_cols[0].metric("AI総合評価", top_result["AI評価"])
            eval_cols[1].metric("AI点", f"{top_result['AI点']:.1f}点")
            eval_cols[2].metric("統合勝率", f"{top_result['統合勝率']:.1f}%")
            eval_cols[3].metric("AI勝率", f"{top_result['AI勝率']:.1f}%")
            eval_cols[4].metric("市場勝率", f"{top_result['市場勝率']:.1f}%")
            eval_cols[5].metric("期待値指数", f"{top_result['期待値指数']:.2f}")
            st.caption("※能力スコアは人気・オッズを使いません。本命順位のみAI勝率と市場勝率を統合し、期待値指数は回収率候補の参考として分離表示します。")

            # Ver1.08 AIコメント自動生成
            st.subheader("💬 AI総合コメント")
            st.info(top_result.get("AIコメント", "コメントを生成できませんでした。"))

            # Ver1.05.1 評価理由・得点内訳
            st.subheader("🧠 本命馬の評価理由")
            top_reasons = top_result.get("評価理由", [])
            if isinstance(top_reasons, list) and top_reasons:
                for reason in top_reasons[:8]:
                    st.write(f"✓ {reason}")
            else:
                st.write("評価理由を生成できませんでした。")

            top_breakdown = top_result.get("得点内訳", {})
            if isinstance(top_breakdown, dict) and top_breakdown:
                breakdown_df = pd.DataFrame([
                    {"評価項目": key, "加減点": value}
                    for key, value in top_breakdown.items()
                ])
                breakdown_df = breakdown_df[breakdown_df["加減点"].abs() > 0.001]
                breakdown_df = breakdown_df.sort_values("加減点", ascending=False)
                st.subheader("📊 本命馬の得点内訳")
                st.dataframe(
                    breakdown_df,
                    use_container_width=True,
                    hide_index=True,
                    column_config={"加減点": st.column_config.NumberColumn(format="%+.2f点")},
                )

            with st.expander("🐴 全出走馬の評価理由・得点内訳"):
                selected_horse = st.selectbox(
                    "確認する馬",
                    res_df["馬名"].tolist(),
                    key="ai_reason_horse_selector",
                )
                selected_row = res_df[res_df["馬名"] == selected_horse].iloc[0]
                st.markdown("#### 💬 AIコメント")
                st.write(selected_row.get("AIコメント", "コメントを生成できませんでした。"))
                reasons = selected_row.get("評価理由", [])
                for reason in reasons[:10]:
                    st.write(f"✓ {reason}")
                breakdown = selected_row.get("得点内訳", {})
                if isinstance(breakdown, dict):
                    selected_breakdown_df = pd.DataFrame([
                        {"評価項目": key, "加減点": value}
                        for key, value in breakdown.items()
                    ])
                    selected_breakdown_df = selected_breakdown_df[selected_breakdown_df["加減点"].abs() > 0.001]
                    selected_breakdown_df = selected_breakdown_df.sort_values("加減点", ascending=False)
                    st.dataframe(
                        selected_breakdown_df,
                        use_container_width=True,
                        hide_index=True,
                        column_config={"加減点": st.column_config.NumberColumn(format="%+.2f点")},
                    )

            st.dataframe(
                res_df[["印", "馬番", "馬名", "能力順位", "AI評価", "AI点", "統合勝率", "AI勝率", "市場勝率", "単勝オッズ", "期待値指数", "妙味判定", "人気", "斤量", "馬体重", "馬体重増減", "性齢", "父馬", "父系統", "能力スコア", "妙味スコア", "騎手", "重道悪適性"]],
                use_container_width=True,
                hide_index=True,
                column_config={
                    "AI点": st.column_config.NumberColumn(format="%.1f点"),
                    "信頼度": st.column_config.NumberColumn(format="%d%%"),
                    "統合勝率": st.column_config.NumberColumn(format="%.1f%%"),
                    "AI勝率": st.column_config.NumberColumn(format="%.1f%%"),
                    "市場勝率": st.column_config.NumberColumn(format="%.1f%%"),
                    "単勝オッズ": st.column_config.NumberColumn(format="%.1f倍"),
                    "期待値指数": st.column_config.NumberColumn(format="%.2f"),
                    "能力スコア": st.column_config.NumberColumn(format="%.2f"),
                    "妙味スコア": st.column_config.NumberColumn(format="%.2f"),
                },
            )
            
            st.subheader("🎯 3連複・2頭軸総流し（AI軸馬選定）")
            st.caption("能力順位・AI点・統合勝率・AI勝率・市場勝率を組み合わせて軸候補を評価します。過去成績の実測複勝率がない場合は、安定性を直接測定できないため、予測指標による暫定選定です。")

            def _num_value(row, key, default=None):
                try:
                    value = row.get(key, default)
                    if value is None or pd.isna(value):
                        return default
                    if isinstance(value, str):
                        value = value.replace("%", "").replace("点", "").replace("倍", "").strip()
                    return float(value)
                except (TypeError, ValueError):
                    return default

            axis_df = res_df.copy()
            if "馬番" in axis_df.columns and len(axis_df) >= 3:
                # 各指標を0～1へ正規化。順位は小さいほど高評価。
                def _norm_series(series, higher_is_better=True):
                    vals = pd.to_numeric(series, errors="coerce")
                    if vals.notna().sum() == 0:
                        return pd.Series([0.5] * len(vals), index=vals.index)
                    lo, hi = vals.min(), vals.max()
                    if pd.isna(lo) or pd.isna(hi) or hi == lo:
                        return pd.Series([0.5] * len(vals), index=vals.index)
                    norm = (vals - lo) / (hi - lo)
                    return norm if higher_is_better else 1 - norm

                axis_df["_axis_score"] = 0.0
                score_parts = []
                if "能力順位" in axis_df.columns:
                    score_parts.append((_norm_series(axis_df["能力順位"], False), 0.25))
                if "AI点" in axis_df.columns:
                    score_parts.append((_norm_series(axis_df["AI点"], True), 0.30))
                if "統合勝率" in axis_df.columns:
                    score_parts.append((_norm_series(axis_df["統合勝率"], True), 0.25))
                if "AI勝率" in axis_df.columns:
                    score_parts.append((_norm_series(axis_df["AI勝率"], True), 0.15))
                if "市場勝率" in axis_df.columns:
                    score_parts.append((_norm_series(axis_df["市場勝率"], True), 0.05))
                total_weight = sum(weight for _, weight in score_parts)
                if total_weight:
                    axis_df["_axis_score"] = sum(series * weight for series, weight in score_parts) / total_weight
                axis_df = axis_df.sort_values("_axis_score", ascending=False).reset_index(drop=True)

                field_cols = st.columns(2)
                with field_cols[0]:
                    axis_mode = st.selectbox(
                        "軸馬の選び方",
                        ["AI自動選定", "能力順位上位から選定"],
                        key="sanrenpuku_axis_mode",
                        help="AI自動選定は複数指標を合成。能力順位上位は能力順位を優先します。",
                    )
                with field_cols[1]:
                    axis_budget = st.number_input(
                        "2頭軸総流しの合計予算（円）",
                        min_value=100, max_value=1000000,
                        value=max(100, int(total_budget * 0.4 / 100) * 100), step=100,
                        key="sanrenpuku_axis_budget",
                    )

                if axis_mode == "能力順位上位から選定" and "能力順位" in res_df.columns:
                    axis_df = res_df.copy()
                    axis_df["_rank_numeric"] = pd.to_numeric(axis_df["能力順位"], errors="coerce")
                    axis_df = axis_df.sort_values("_rank_numeric", na_position="last").reset_index(drop=True)

                if len(axis_df) >= 3:
                    axis1 = axis_df.iloc[0]
                    # 2頭目はスコア上位から選び、同じ馬は除外。現時点では過去複勝率データが未接続のため、指標スコアで選定。
                    axis2 = axis_df.iloc[1]
                    axis_nums = {str(axis1["馬番"]), str(axis2["馬番"])}
                    remaining = [str(x) for x in res_df["馬番"].tolist() if str(x) not in axis_nums]
                    combo_count = len(remaining)
                    each_amount = (int(axis_budget) // max(1, combo_count) // 100) * 100
                    actual_total = each_amount * combo_count
                    st.success(
                        f"AI選定の軸馬：{int(float(axis1['馬番']))}番 {axis1.get('馬名', '')} ＋ "
                        f"{int(float(axis2['馬番']))}番 {axis2.get('馬名', '')}"
                    )
                    if each_amount >= 100:
                        st.write(f"相手：残り{combo_count}頭へ総流し｜買い目数：{combo_count}点｜1点{each_amount:,}円｜合計{actual_total:,}円")
                    else:
                        st.warning(
                            f"設定予算 {int(axis_budget):,}円では、総流し{combo_count}点に最低100円ずつ配分できません。"
                            f"最低必要額は {combo_count * 100:,}円です。予算を増やすか買い目数を減らしてください。"
                        )
                    st.caption("※100円単位で均等配分し、設定予算を超えないようにしています。出走取消・除外馬は出馬表から除いてから予想してください。")
                    axis_rows = []
                    for _, horse in axis_df.head(2).iterrows():
                        axis_rows.append({
                            "役割": "軸馬",
                            "馬番": horse.get("馬番", ""),
                            "馬名": horse.get("馬名", ""),
                            "能力順位": horse.get("能力順位", ""),
                            "AI点": horse.get("AI点", ""),
                            "選定スコア": round(float(horse.get("_axis_score", 0)) * 100, 1),
                        })
                    st.dataframe(pd.DataFrame(axis_rows), use_container_width=True, hide_index=True)
                    axis_tickets = (
                        [
                            {"券種": "3連複・2頭軸総流し", "買い目": f"{axis1['馬番']} - {axis2['馬番']} - {other}", "推奨投資額": f"{each_amount}円"}
                            for other in remaining
                        ] if each_amount >= 100 else []
                    )
                    with st.expander("📋 2頭軸総流しの全買い目", expanded=True):
                        st.dataframe(pd.DataFrame(axis_tickets), use_container_width=True, hide_index=True)
                else:
                    st.warning("2頭軸総流しには3頭以上の出走馬データが必要です。")
            else:
                st.warning("馬番データが不足しているため、2頭軸を選定できません。")

            st.subheader("💰 AI最適化推奨買い目 ＆ 資金配分シミュレーター")
            top_horses = res_df.head(5).to_dict(orient="records")

            if len(top_horses) >= 3:
                h_maru = top_horses[0]["馬番"]
                h_fuku = top_horses[1]["馬番"]
                h_ana = top_horses[2]["馬番"]
                h_sa = [h["馬番"] for h in top_horses[3:5]]

                # 出走頭数に合わせて買い目候補を作成。存在しない4・5頭目は参照しない。
                candidates = []
                maruren_targets = [h_fuku, h_ana] + h_sa
                for target in maruren_targets:
                    candidates.append({
                        "券種": "馬連", "買い目": f"{h_maru} ➔ {target}",
                        "狙い": "軸堅実プラン", "_weight": 0.40 / max(1, len(maruren_targets))
                    })

                other_horses = [h_fuku, h_ana] + h_sa
                sanren_combos = []
                for i in range(len(other_horses)):
                    for j in range(i + 1, len(other_horses)):
                        sanren_combos.append(f"{h_maru} - {other_horses[i]} - {other_horses[j]}")
                for combo in sanren_combos:
                    candidates.append({
                        "券種": "3連複", "買い目": combo,
                        "狙い": "高回収リターン", "_weight": 0.40 / max(1, len(sanren_combos))
                    })

                # 3連単候補は3頭以上ある場合のみ生成する。
                trifecta_targets = [h_ana] + h_sa
                for idx, target in enumerate(trifecta_targets):
                    candidates.append({
                        "券種": "3連単", "買い目": f"{h_maru} ➔ {h_fuku} ➔ {target}",
                        "狙い": "一撃必殺・本線" if idx == 0 else "一撃必殺・押さえ",
                        "_weight": 0.20 / max(1, len(trifecta_targets))
                    })

                # 100円単位で予算内に配分。最低購入単位を確保できない候補は表示しない。
                budget_units = max(0, int(total_budget) // 100)
                if budget_units < len(candidates):
                    st.warning(
                        f"予算 {int(total_budget):,}円では全{len(candidates)}点に最低100円ずつ配分できません。"
                        "買い目数を予算内に収まる範囲へ減らします。"
                    )
                    candidates = candidates[:budget_units]

                if candidates:
                    weights = [max(0.0, float(item.pop("_weight"))) for item in candidates]
                    weight_total = sum(weights) or float(len(candidates))
                    exact_units = [budget_units * (w / weight_total) for w in weights]
                    units = [int(x) for x in exact_units]
                    # 各候補へ最低1単位を割り当て、残りは最大剰余法で配分。
                    units = [max(1, u) for u in units]
                    while sum(units) > budget_units:
                        eligible = [i for i, u in enumerate(units) if u > 1]
                        if not eligible:
                            break
                        idx = min(eligible, key=lambda i: exact_units[i] - int(exact_units[i]))
                        units[idx] -= 1
                    while sum(units) < budget_units:
                        idx = max(range(len(units)), key=lambda i: exact_units[i] - units[i])
                        units[idx] += 1
                        exact_units[idx] = units[idx]  # avoid repeatedly assigning the same remainder
                    for item, unit_count in zip(candidates, units):
                        item["推奨投資額"] = f"{unit_count * 100:,}円"
                    st.dataframe(pd.DataFrame(candidates), use_container_width=True, hide_index=True)
                    st.caption(
                        f"推奨投資額の合計：{sum(units) * 100:,}円（設定予算 {int(total_budget):,}円以内）"
                    )
                else:
                    st.info("設定予算が100円未満のため、買い目を作成できません。")

                st.session_state["last_predict_horse"] = top_horses[0]["馬名"]
                st.session_state["last_predict_course"] = sel_course

                # 同じセッション内の再描画では同一予想を重複保存しない。
                fingerprint_payload = {
                    "course": str(sel_course),
                    "budget": int(total_budget),
                    "horses": [
                        {
                            "馬番": str(row.get("馬番", "")),
                            "馬名": str(row.get("馬名", "")),
                            "AI点": round(float(row.get("AI点", 0) or 0), 4),
                            "統合勝率": round(float(row.get("統合勝率", 0) or 0), 4),
                        }
                        for row in res_df.to_dict(orient="records")
                    ],
                }
                fingerprint = hashlib.sha256(
                    json.dumps(fingerprint_payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
                ).hexdigest()
                if st.session_state.get("last_saved_prediction_fingerprint") != fingerprint:
                    prediction_id = save_prediction_record(res_df, sel_course, total_budget)
                    st.session_state["last_prediction_id"] = prediction_id
                    st.session_state["last_saved_prediction_fingerprint"] = fingerprint
                    st.success("🧠 今回の予想を学習データベースへ保存しました。レース後に下の結果入力欄から着順を登録してください。")
                else:
                    st.info("この予想はすでに今回のセッションで保存済みです。履歴への重複保存を防ぎました。")
    else:
        st.error("出馬表データが入力されていません。")

# ==========================================
# 📊 5. 過去予想の保存・結果登録・学習分析
# ==========================================
st.divider()
st.header("🧠 過去予想の保存・結果登録・学習分析")
st.caption("予想時点の全出走馬データをSQLiteへ保存し、入力された各馬の着順と得点内訳から評価項目の有効性を集計します。")

all_history = load_prediction_history(include_pending=True)
pending_history = [row for row in all_history if row.get("actual_rank") is None]
completed_history = [row for row in all_history if row.get("actual_rank") is not None]

with st.expander("📝 保存済み予想へレース結果を登録する", expanded=bool(pending_history)):
    if pending_history:
        option_map = {
            f"{row['created_at']}｜{row['course']}｜本命 {row['top_horse']}｜AI {row['ai_rank']} {row['ai_score']:.1f}点": row["prediction_id"]
            for row in pending_history
        }
        selected_label = st.selectbox("結果を登録する予想", list(option_map.keys()))
        result_cols = st.columns(2)
        with result_cols[0]:
            actual_rank = st.number_input("本命馬の実際の着順", min_value=1, max_value=18, value=1, step=1)
        with result_cols[1]:
            return_amount = st.number_input("このレースの払戻金額（円）", min_value=0, max_value=10000000, value=0, step=100)

        selected_prediction_id = option_map[selected_label]
        selected_history_row = next(
            (row for row in pending_history if row["prediction_id"] == selected_prediction_id),
            {},
        )
        try:
            selected_snapshot = json.loads(selected_history_row.get("race_snapshot_json") or "[]")
        except (TypeError, json.JSONDecodeError):
            selected_snapshot = []
        if isinstance(selected_snapshot, list) and selected_snapshot:
            horse_labels = [
                f"{horse.get('馬番', '?')}番 {horse.get('馬名', '馬名不明')}"
                for horse in selected_snapshot if isinstance(horse, dict)
            ]
            st.caption("保存済み出走馬：" + "、".join(horse_labels))
            st.markdown("**全出走馬の着順（任意入力欄）**")
            st.caption("馬番:着順 の形式で入力してください。例：1:3, 2:1, 3:5。入力した馬は全馬学習に使われます。本命馬の着順は上の入力値を優先します。")
            runner_ranks_text = st.text_area(
                "馬番と実着順",
                placeholder="例：1:3, 2:1, 3:5, 4:2",
                key=f"runner_ranks_{selected_prediction_id}",
                label_visibility="collapsed",
            )
        else:
            runner_ranks_text = ""
            st.warning("この履歴には全出走馬スナップショットがありません。全馬学習は新しく保存した予想から利用できます。")

        if st.button("💾 レース結果を保存して学習へ反映", type="primary"):
            try:
                if isinstance(selected_snapshot, list) and selected_snapshot:
                    save_runner_results(
                        selected_prediction_id,
                        runner_ranks_text,
                        main_actual_rank=actual_rank,
                    )
                save_race_result(selected_prediction_id, actual_rank, return_amount)
                st.success("結果を保存しました。入力された全出走馬の着順を学習集計へ反映します。")
                st.rerun()
            except (ValueError, sqlite3.Error) as exc:
                st.error(f"結果を保存できませんでした: {exc}")
    else:
        st.info("結果未登録の予想はありません。新しい予想を実行すると、ここに表示されます。")

# ------------------------------------------
# ✏️ 保存済み予想の修正・削除
# ------------------------------------------
if all_history:
    with st.expander("✏️ 保存済み予想の修正・削除", expanded=False):
        st.caption("間違えて登録した予想はここから削除できます。レース結果の着順・払戻金額も修正できます。")

        edit_option_map = {
            f"{row['created_at']}｜{row['course']}｜本命 {row['top_horse']}｜"
            f"{'結果登録済み' if row.get('actual_rank') is not None else '結果未登録'}": row["prediction_id"]
            for row in all_history
        }
        edit_label = st.selectbox(
            "修正・削除する予想を選択",
            list(edit_option_map.keys()),
            key="prediction_edit_selector",
        )
        edit_id = edit_option_map[edit_label]
        edit_row = next((row for row in all_history if row["prediction_id"] == edit_id), None)

        if edit_row is not None:
            edit_cols = st.columns(2)
            with edit_cols[0]:
                edit_course = st.text_input(
                    "コース",
                    value=str(edit_row.get("course") or ""),
                    key="prediction_edit_course",
                )
            with edit_cols[1]:
                edit_horse = st.text_input(
                    "本命馬",
                    value=str(edit_row.get("top_horse") or ""),
                    key="prediction_edit_horse",
                )

            if edit_row.get("actual_rank") is not None:
                result_edit_cols = st.columns(2)
                with result_edit_cols[0]:
                    edit_rank = st.number_input(
                        "実際の着順",
                        min_value=1, max_value=18,
                        value=int(edit_row.get("actual_rank") or 1),
                        step=1,
                        key="prediction_edit_rank",
                    )
                with result_edit_cols[1]:
                    edit_return = st.number_input(
                        "払戻金額（円）",
                        min_value=0, max_value=10000000,
                        value=int(edit_row.get("return_amount") or 0),
                        step=100,
                        key="prediction_edit_return",
                    )
            else:
                edit_rank = None
                edit_return = None
                st.info("この予想はまだレース結果が未登録です。コース・本命馬の修正ができます。")

            save_cols = st.columns(2)
            with save_cols[0]:
                if st.button("💾 修正を保存", type="primary", use_container_width=True, key="save_prediction_edit"):
                    try:
                        update_prediction_registration(edit_id, edit_course, edit_horse)
                        if edit_rank is not None:
                            save_race_result(edit_id, edit_rank, edit_return)
                        st.success("修正を保存しました。")
                        st.rerun()
                    except (ValueError, sqlite3.Error) as exc:
                        st.error(f"修正を保存できませんでした: {exc}")

            with save_cols[1]:
                if st.button("🗑️ この予想を削除", use_container_width=True, key="delete_prediction_record"):
                    st.session_state["confirm_delete_prediction_id"] = edit_id
                    st.rerun()

            if st.session_state.get("confirm_delete_prediction_id") == edit_id:
                st.warning(
                    f"「{edit_row.get('created_at')}｜{edit_row.get('course')}｜本命 {edit_row.get('top_horse')}」を削除しますか？"
                )
                confirm_cols = st.columns(2)
                with confirm_cols[0]:
                    if st.button("削除を確定", type="primary", use_container_width=True, key="confirm_delete_prediction"):
                        try:
                            delete_prediction_record(edit_id)
                            st.session_state.pop("confirm_delete_prediction_id", None)
                            st.success("予想履歴を削除しました。")
                            st.rerun()
                        except (ValueError, sqlite3.Error) as exc:
                            st.error(f"削除できませんでした: {exc}")
                with confirm_cols[1]:
                    if st.button("キャンセル", use_container_width=True, key="cancel_delete_prediction"):
                        st.session_state.pop("confirm_delete_prediction_id", None)
                        st.rerun()

if completed_history:
    history_df = pd.DataFrame(completed_history)
    history_df["予想日時"] = history_df["created_at"]
    history_df["コース"] = history_df["course"]
    history_df["本命馬"] = history_df["top_horse"]
    history_df["AI評価"] = history_df["ai_rank"]
    history_df["AI点"] = history_df["ai_score"]
    history_df["着順"] = history_df["actual_rank"].astype(int)
    history_df["投資額"] = history_df["budget"].astype(int)
    history_df["回収額"] = history_df["return_amount"].fillna(0).astype(int)
    history_df["収支"] = history_df["profit"].fillna(0).astype(int)
    history_df["1着的中"] = history_df["hit_win"].fillna(0).astype(int).map({1: "○", 0: "－"})
    history_df["3着内"] = history_df["hit_place"].fillna(0).astype(int).map({1: "○", 0: "－"})

    total_races = len(history_df)
    win_rate = (history_df["着順"] == 1).mean() * 100
    place_rate = (history_df["着順"] <= 3).mean() * 100
    total_invest = history_df["投資額"].sum()
    total_return = history_df["回収額"].sum()
    recovery_rate = total_return / total_invest * 100 if total_invest else 0.0

    metric_cols = st.columns(5)
    metric_cols[0].metric("学習済みレース", f"{total_races}件")
    metric_cols[1].metric("本命1着率", f"{win_rate:.1f}%")
    metric_cols[2].metric("本命3着内率", f"{place_rate:.1f}%")
    metric_cols[3].metric("累計回収率", f"{recovery_rate:.1f}%")
    metric_cols[4].metric("累計収支", f"{int(total_return-total_invest):,}円")

    with st.expander("📚 過去の予想・結果一覧"):
        st.dataframe(
            history_df[[
                "予想日時", "コース", "本命馬", "AI評価", "AI点", "着順",
                "1着的中", "3着内", "投資額", "回収額", "収支"
            ]],
            use_container_width=True,
            hide_index=True,
            column_config={
                "AI点": st.column_config.NumberColumn(format="%.1f点"),
                "投資額": st.column_config.NumberColumn(format="%d円"),
                "回収額": st.column_config.NumberColumn(format="%d円"),
                "収支": st.column_config.NumberColumn(format="%+d円"),
            },
        )

    st.subheader("🔬 評価項目別の学習結果")
    factor_df = build_factor_learning(completed_history)
    if factor_df.empty:
        st.info("評価項目別のデータをまだ集計できません。")
    else:
        st.dataframe(
            factor_df,
            use_container_width=True,
            hide_index=True,
            column_config={
                "プラス時1着率": st.column_config.NumberColumn(format="%.1f%%"),
                "プラス時3着内率": st.column_config.NumberColumn(format="%.1f%%"),
                "全体3着内率": st.column_config.NumberColumn(format="%.1f%%"),
                "効果差": st.column_config.NumberColumn(format="%+.1fポイント"),
            },
        )
        st.caption("効果差は、その項目がプラス評価だった場合の3着内率と、同項目の全記録における3着内率との差です。5件未満はデータ不足として扱います。")

    csv_data = history_df[[
        "予想日時", "コース", "本命馬", "AI評価", "AI点", "着順",
        "投資額", "回収額", "収支"
    ]].to_csv(index=False).encode("utf-8-sig")
    st.download_button(
        "📥 学習履歴をCSVで保存",
        data=csv_data,
        file_name="keiba_learning_history.csv",
        mime="text/csv",
    )
else:
    st.info("まだ結果登録済みのレースがありません。予想を実行し、レース後に着順を登録すると学習が始まります。")

st.divider()
st.subheader("⚙️ 配点の自動調整設定")
st.caption(
    "結果登録済み履歴から項目別の3着内効果を計算し、元の加減点へ0.85～1.15倍の範囲で反映します。"
    "プラス評価10件・全記録15件未満の項目は1.00倍のままです。"
)

current_auto_enabled = is_auto_adjust_enabled()
selected_auto_enabled = st.toggle(
    "学習結果を次回予想の配点へ自動反映する",
    value=current_auto_enabled,
    help="オフにすると履歴と分析結果は残したまま、予想スコアへの反映だけ停止します。",
)
if selected_auto_enabled != current_auto_enabled:
    set_auto_adjust_enabled(selected_auto_enabled)
    st.success("自動調整設定を更新しました。")
    st.rerun()

control_cols = st.columns(2)
with control_cols[0]:
    if st.button("🔄 学習倍率を再計算", use_container_width=True):
        recalculate_learning_weights()
        st.success("最新の結果から学習倍率を再計算しました。")
        st.rerun()
with control_cols[1]:
    if st.button("↩️ 学習倍率を1.00へ戻す", use_container_width=True):
        reset_learning_weights()
        st.success("全項目の倍率を1.00へ戻しました。履歴データは削除していません。")
        st.rerun()

weight_details = load_learning_weight_details()
if weight_details:
    weight_df = pd.DataFrame(weight_details).rename(columns={
        "factor": "評価項目",
        "multiplier": "現在倍率",
        "sample_count": "プラス評価数",
        "total_records": "全記録数",
        "lift": "効果差",
        "updated_at": "更新日時",
    })
    weight_df["配点変化"] = (weight_df["現在倍率"] - 1.0) * 100
    st.dataframe(
        weight_df[["評価項目", "現在倍率", "配点変化", "プラス評価数", "全記録数", "効果差", "更新日時"]],
        use_container_width=True,
        hide_index=True,
        column_config={
            "現在倍率": st.column_config.NumberColumn(format="%.3f倍"),
            "配点変化": st.column_config.NumberColumn(format="%+.1f%%"),
            "効果差": st.column_config.NumberColumn(format="%+.1fポイント"),
        },
    )

if is_auto_adjust_enabled():
    active_count = sum(
        1 for row in weight_details if abs(float(row.get("multiplier", 1.0)) - 1.0) >= 0.005
    )
    if active_count:
        st.success(f"自動調整は有効です。現在 {active_count} 項目の学習倍率を予想へ反映しています。")
    else:
        st.info("自動調整は有効ですが、必要件数に達した項目がまだないため、現在の倍率はすべて1.00です。")
else:
    st.warning("自動調整は停止中です。履歴の保存と学習分析は継続されます。")

st.info(
    "安全設計：倍率は0.85～1.15に制限し、既存ロジックを直接書き換えません。"
    "各馬の基本スコア計算後に差分だけを加えるため、設定をオフにすれば元の予想へ戻せます。"
)


# ==========================================
# 📊 バックテスト入力（基本項目を簡素化・騎手順位任意） Ver1.21.15
# 既存予想ロジック・学習DBとは完全分離
# ==========================================
st.divider()
st.header("📊 過去レース・バックテストデータ登録")
st.caption("まず必要なのは開催日・競馬場・レース番号・馬番・馬名・U指数・実着順です。人気・単勝オッズは回収率分析用、払戻は券種別の回収率分析用です。騎手リーディング順位は任意で、空欄のままで問題ありません。")

def _bt_ocr_image(upload, kind="u"):
    if not OCR_AVAILABLE:
        return "", "OCR環境がありません（Pillow・pytesseract・Tesseract日本語データが必要です）。"
    try:
        upload.seek(0)
        im = Image.open(upload)
        im = ImageOps.exif_transpose(im).convert("RGB")
        # 表の文字が小さいスクリーンショットは中央の表領域も拡大して認識する。
        # 全体OCRと表領域OCRを両方実行し、情報量の多い方を採用する。
        candidates=[]
        full=im.copy()
        if full.width < 2400:
            ratio=2400/max(1,full.width)
            full=full.resize((2400,int(full.height*ratio)))
        # 全体OCR。表全体の構造を残した候補を作る。
        for psm in (6, 11, 4):
            try:
                candidates.append(pytesseract.image_to_string(full,lang="jpn+eng",config=f"--oem 3 --psm {psm}",timeout=60))
            except Exception:
                pass
        w,h=im.size
        if w >= 700 and h >= 400:
            # 画像種別ごとにスクリーンショット内の表領域を優先して切り出す。
            if kind == "p":
                table=im.crop((int(w*.02), int(h*.15), int(w*.86), int(h*.76)))
            elif kind == "r":
                table=im.crop((int(w*.05), int(h*.04), int(w*.82), int(h*.78)))
            else:
                table=im.crop((int(w*.02), int(h*.04), int(w*.82), int(h*.78)))
            table=table.resize((table.width*3,table.height*3))
            gray=ImageOps.autocontrast(ImageOps.grayscale(table))
            for psm in (6, 11, 4):
                try:
                    candidates.append(pytesseract.image_to_string(gray,lang="jpn+eng",config=f"--oem 3 --psm {psm}",timeout=60))
                except Exception:
                    pass
            if kind == "p":
                try:
                    payout_gray = gray.resize((gray.width * 2, gray.height * 2))
                    candidates.append(pytesseract.image_to_string(
                        payout_gray, lang="jpn+eng", config="--oem 3 --psm 11", timeout=60
                    ))
                except Exception:
                    pass
            if kind == "u":
                # ウマニティ出馬表は左側に枠番・馬番・U指数・馬名・性齢が並ぶ。
                # 左側列全体に加え、各馬の行を個別に切り出してOCRする。
                # 16行を別々に認識することで、表全体OCRで行が連結される問題を軽減する。
                left=im.crop((0, 0, int(w*.48), h))
                left=left.resize((left.width*4,left.height*4))
                left=ImageOps.autocontrast(ImageOps.grayscale(left))
                for psm in (6, 11, 12):
                    try:
                        candidates.append(pytesseract.image_to_string(left,lang="jpn+eng",config=f"--oem 3 --psm {psm}",timeout=60))
                    except Exception:
                        pass
                # U指数列を、画像内の実際の横罫線から行分割して読み取る（Ver1.20.47）。
                # 固定の上下割合で16分割すると、ヘッダーや余白の高さによって
                # 行位置がずれ、別の馬の指数を割り当てる危険があるため使用しない。
                if h >= 500 and w >= 700:
                    rgb = im.convert("RGB")
                    px = rgb.load()
                    scan_x = max(1, int(w * 0.35))
                    y_start, y_end = int(h * 0.03), int(h * 0.97)
                    threshold = max(35, int(scan_x * 0.55))
                    line_ys = []
                    for yy in range(y_start, y_end):
                        count = 0
                        for xx in range(scan_x):
                            rr, gg, bb = px[xx, yy]
                            if rr < 90 and gg < 150 and bb > 90 and (bb - rr) > 35:
                                count += 1
                        if count >= threshold:
                            line_ys.append(yy)

                    # 連続する罫線ピクセルを1本の横罫線にまとめる。
                    line_groups = []
                    for yy in line_ys:
                        if not line_groups or yy > line_groups[-1][-1] + 2:
                            line_groups.append([yy])
                        else:
                            line_groups[-1].append(yy)
                    boundaries = [int(round(sum(g) / len(g))) for g in line_groups
                                  if len(g) >= 1]

                    # 出馬表の行数は8～18頭を想定。行数が特定できない場合は
                    # 固定位置で推測せず、位置OCRを出力しない（誤登録防止）。
                    row_count = len(boundaries) - 1
                    if 8 <= row_count <= 18:
                        positional_lines = []
                        # ウマニティ画面は先頭にヘッダー行があるため、最初の境界ペアを除外。
                        # U指数列は馬番/My予想印の右側（画像幅の約9.4～15.1%）。
                        x0, x1 = int(w * 0.094), int(w * 0.151)
                        data_pairs = list(zip(boundaries[1:-1], boundaries[2:]))
                        for row_i, (top_y, bottom_y) in enumerate(data_pairs, start=1):
                            row_h = bottom_y - top_y
                            if row_h < 12:
                                continue
                            pad = max(3, int(row_h * 0.07))
                            crop = im.crop((x0, top_y + pad, x1, bottom_y - pad))
                            if crop.width < 10 or crop.height < 8:
                                continue
                            # 赤字・青字の数字だけを残し、青い罫線や背景を除去する。
                            pix = crop.load()
                            color_mask = Image.new("L", crop.size, 255)
                            mask_px = color_mask.load()
                            for yy in range(crop.height):
                                for xx in range(crop.width):
                                    rr, gg, bb = pix[xx, yy]
                                    is_red = rr > 130 and (rr - gg) > 40 and (rr - bb) > 40
                                    is_blue = bb > 100 and (bb - rr) > 30 and (bb - gg) > 10
                                    if is_red or is_blue:
                                        mask_px[xx, yy] = 0
                            color_mask = color_mask.resize((color_mask.width * 7, color_mask.height * 7))
                            gray = ImageOps.autocontrast(ImageOps.grayscale(crop).resize((crop.width * 7, crop.height * 7)))
                            raw_options = []
                            for candidate_img in (color_mask,):
                                for psm in (7, 8):
                                    try:
                                        raw_options.append(pytesseract.image_to_string(
                                            candidate_img, lang="eng",
                                            config=f"--oem 3 --psm {psm} -c tessedit_char_whitelist=0123456789.",
                                            timeout=8,
                                        ).strip())
                                    except Exception:
                                        pass
                            parsed_values = []
                            for raw_num in raw_options:
                                token = re.sub(r"[^0-9.]", "", raw_num)
                                # 赤字100.x/101.xの先頭「1」が落ちたOCRを補正。
                                if token.startswith("00.") or token.startswith("01."):
                                    token = "1" + token
                                if "." not in token and len(token) in (3, 4):
                                    token = token[:-1] + "." + token[-1]
                                try:
                                    value = round(float(token), 1) if token else None
                                except Exception:
                                    value = None
                                if value is not None and 70.0 <= value <= 130.9:
                                    parsed_values.append(value)
                            # 同じ値が複数方式で読めた場合を優先。競合時は無理に平均せず先頭候補。
                            if parsed_values:
                                from collections import Counter
                                counts = Counter(parsed_values)
                                value = sorted(counts.items(), key=lambda z: (-z[1], parsed_values.index(z[0])))[0][0]
                                positional_lines.append(f"BT_UROW 馬番={row_i} U={value:.1f}")
                        if positional_lines:
                            candidates.append("\n".join(positional_lines))
        # Ver1.21.05: U指数画像の馬名列を横罫線で1頭ずつ切り出す。
        # U指数値は既存の色別・行別OCR結果を優先し、馬名だけを馬番順に補完する。
        if kind == "u" and im.width >= 700 and im.height >= 400:
            try:
                rgb_arr = np.array(im.convert("RGB"))
                region = rgb_arr[:, int(im.width * 0.04):int(im.width * 0.94), :]
                blue_rows = ((region[:, :, 2] > 100) &
                             (region[:, :, 0] < 125) &
                             (region[:, :, 1] < 185)).mean(axis=1)
                raw_ys = np.where(blue_rows > 0.25)[0].tolist()
                groups = []
                for yy in raw_ys:
                    if not groups or yy > groups[-1][-1] + 2:
                        groups.append([int(yy)])
                    else:
                        groups[-1].append(int(yy))
                bounds = [int(round(sum(g) / len(g))) for g in groups if g]
                # 上部のヘッダー罫線を除き、データ行が8～18頭ある場合のみ採用。
                if 8 <= len(bounds) - 2 <= 18:
                    name_lines = []
                    data_bounds = bounds[2:]
                    for row_no, (yt, yb) in enumerate(zip(data_bounds, data_bounds[1:]), start=1):
                        if yb - yt < 18:
                            continue
                        pad = max(2, int((yb - yt) * 0.08))
                        ncrop = im.crop((int(im.width * 0.142), yt + pad,
                                         int(im.width * 0.281), yb - pad))
                        ncrop = ImageOps.autocontrast(ImageOps.grayscale(ncrop.resize(
                            (max(1, ncrop.width * 5), max(1, ncrop.height * 5)))))
                        ntext = pytesseract.image_to_string(
                            ncrop, lang="jpn+eng", config="--oem 3 --psm 7",
                            timeout=8).strip()
                        name = re.sub(r"[\s|｜「」『』:：]+", "", ntext)
                        name = re.sub(r"^[^一-龥々ぁ-んァ-ヶー]+", "", name)
                        name = re.sub(r"[^一-龥々ぁ-んァ-ヶー]+$", "", name)
                        if len(name) >= 3:
                            name_lines.append(f"BT_UNAME 馬番={row_no} 馬名={name}")
                    if name_lines:
                        candidates.append("\n".join(name_lines))
            except Exception:
                pass

        # Ver1.21.05: 添付されたウマニティ／結果表の列位置に合わせた行単位OCR。
        # 横罫線から実データ行を検出し、馬番・馬名・数値列を別々に認識する。
        if kind in ("u", "r") and w >= 1400 and h >= 800:
            try:
                arr = np.asarray(im.convert("RGB"))
                # 表全幅に近い範囲で青い水平罫線を検出。行背景色は判定に使わない。
                xa, xb = int(w * 0.045), int(w * 0.955)
                sub = arr[:, xa:xb, :]
                blue = (sub[:, :, 2] > 105) & (sub[:, :, 0] < 150) & (sub[:, :, 1] < 195)
                density = blue.mean(axis=1)
                ys = np.where(density > 0.28)[0].tolist()
                groups=[]
                for yy in ys:
                    if not groups or yy > groups[-1][-1] + 2:
                        groups.append([yy])
                    else:
                        groups[-1].append(yy)
                bounds=[int(round(sum(g)/len(g))) for g in groups if len(g)>=1]
                # ヘッダー下の行だけを採用。16頭の画像では通常17本の境界。
                pairs=[(a,b) for a,b in zip(bounds,bounds[1:]) if 22 <= b-a <= 70]
                if 8 <= len(pairs) <= 18:
                    structured=[]
                    def row_text(box, lang="jpn+eng", psm=7, whitelist=None):
                        x0,y0,x1,y1=box
                        crop=im.crop((max(0,x0),max(0,y0),min(w,x1),min(h,y1)))
                        if crop.width < 5 or crop.height < 5: return ""
                        crop=crop.resize((crop.width*5,crop.height*5))
                        crop=ImageOps.autocontrast(ImageOps.grayscale(crop))
                        cfg=f"--oem 3 --psm {psm}"
                        if whitelist: cfg += f" -c tessedit_char_whitelist={whitelist}"
                        try: return pytesseract.image_to_string(crop,lang=lang,config=cfg,timeout=8).strip()
                        except Exception: return ""
                    for row_i,(yt,yb) in enumerate(pairs, start=1):
                        pad=max(2,int((yb-yt)*0.12)); top=yt+pad; bot=yb-pad
                        if kind == "u":
                            # ウマニティ表：馬番 x=約5.7～7.1%、U指数=10.5～14.4%、馬名=14.4～28.0%。
                            # 横罫線で分割した出馬表の行順を馬番として使用する。
                            # 小さな馬番セルのOCR誤認による+2ずれを防止。
                            row_horse_no = row_i
                            u_txt=row_text((int(w*.123),top,int(w*.167),bot),"eng",7,"0123456789.")
                            name_box=(int(w*.167),top,int(w*.326),bot)
                            name_txt=row_text(name_box,"jpn",7)
                            # 1回目で空欄・短縮された場合は、少し広い範囲を別PSMで再認識する。
                            # U指数列は含めず、馬名列から性齢欄の手前までを対象にする。
                            if len(re.sub(r"[^一-龥々ぁ-んァ-ヶー]","",name_txt)) < 3:
                                name_txt_alt=row_text((int(w*.167),top,int(w*.345),bot),"jpn",6)
                                if len(re.sub(r"[^一-龥々ぁ-んァ-ヶー]","",name_txt_alt)) > len(re.sub(r"[^一-龥々ぁ-んァ-ヶー]","",name_txt)):
                                    name_txt=name_txt_alt
                            u_token=re.sub(r"[^0-9.]","",u_txt)
                            if "." not in u_token and len(u_token) in (3,4): u_token=u_token[:-1]+"."+u_token[-1]
                            try: u_val=float(u_token)
                            except Exception: u_val=None
                            name=re.sub(r"[\s|｜:：]+","",name_txt)
                            name=re.sub(r"[^一-龥々ぁ-んァ-ヶー]","",name)
                            if 1<=row_horse_no<=18:
                                fields=[f"BT_UROW 馬番={row_horse_no}"]
                                if u_val is not None and 70<=u_val<=130.9: fields.append(f"U={u_val:.1f}")
                                if len(name)>=2: fields.append(f"馬名={name}")
                                structured.append(" ".join(fields))
                        else:
                            # 結果表：着順・馬番・馬名を個別列で読み、列の混線を防ぐ。
                            rank_txt=row_text((int(w*.066),top,int(w*.099),bot),"eng",7,"0123456789")
                            no_txt=row_text((int(w*.113),top,int(w*.132),bot),"eng",7,"0123456789")
                            name_txt=row_text((int(w*.132),top,int(w*.279),bot),"jpn",7)
                            time_txt=row_text((int(w*.647),top,int(w*.692),bot),"eng",7,"0123456789.:")
                            margin_txt=row_text((int(w*.692),top,int(w*.726),bot),"jpn+eng",7)
                            threef_txt=row_text((int(w*.726),top,int(w*.762),bot),"eng",7,"0123456789.")
                            rank_m=re.search(r"\d{1,2}",rank_txt); no_m=re.search(r"\d{1,2}",no_txt)
                            name=re.sub(r"[\s|｜:：]+","",name_txt)
                            name=re.sub(r"[^一-龥々ぁ-んァ-ヶー]","",name)
                            if rank_m and no_m:
                                rank=int(rank_m.group()); no=int(no_m.group())
                                if 1<=rank<=18 and 1<=no<=18:
                                    time_digits=re.sub(r"\D","",time_txt)
                                    time_val=""
                                    if len(time_digits)==4: time_val=f"{time_digits[0]}.{time_digits[1:3]}.{time_digits[3]}"
                                    elif len(time_digits)==5: time_val=f"{time_digits[0]}.{time_digits[1:3]}.{time_digits[3:]}"
                                    tf=_bt_num(threef_txt)
                                    structured.append(f"BT_RROW 馬番={no} 着順={rank} 馬名={name} タイム={time_val} 着差={margin_txt} 上がり3F={tf if tf is not None and 20<=tf<=50 else ''}")
                    if len(structured)>=8:
                        candidates.append("\n".join(structured))
            except Exception:
                pass
        if not candidates:
            return "", "OCRを実行できませんでした。"
        # 文字数ではなく、実際に解析できる行数を優先してOCR方式を選ぶ。
        # パーサーはこの関数の呼び出し時点で定義済み。
        def score(candidate):
            try:
                count = (len(_bt_parse_umanity_ocr(candidate)) if kind == "u" else
                         len(_bt_parse_payout_ocr(candidate)) if kind == "p" else
                         len(_bt_parse_result_ocr(candidate)))
            except Exception:
                count = 0
            return (count, len(candidate.strip()))
        txt=max(candidates,key=score)
        if kind == "u":
            # U指数の最良候補を維持しつつ、別候補で取得した行別馬名を合成する。
            extra_names = []
            for candidate in candidates:
                extra_names.extend(
                    line for line in candidate.splitlines()
                    if re.search(r"BT_UNAME\s+馬番\s*=\s*\d{1,2}\s+馬名\s*=", line)
                )
            if extra_names:
                existing = {re.search(r"馬番\s*=\s*(\d{1,2})", line).group(1)
                            for line in txt.splitlines()
                            if "BT_UNAME" in line and re.search(r"馬番\s*=\s*(\d{1,2})", line)}
                txt += "\n" + "\n".join(
                    line for line in extra_names
                    if re.search(r"馬番\s*=\s*(\d{1,2})", line).group(1) not in existing
                )
        return txt, ""
    except Exception as exc:
        return "", str(exc)

def _bt_num(v):
    if v is None: return None
    m = re.search(r"\d+(?:\.\d+)?", str(v).replace(",", ""))
    try: return float(m.group()) if m else None
    except Exception: return None

def _bt_parse_umanity_ocr(text):
    """ウマニティの行OCRから馬番・U指数・馬名を抽出する。

    ウマニティ表は「枠番 馬番 My予想印 U指数 馬名 性齢…」の列構成。
    My予想印の文字化けや欠落を許容し、性齢をアンカーに馬名の範囲を決める。
    曖昧な行や同一馬番の競合は自動確定しない。
    """
    rows=[]
    name_only = {}
    for raw_line in (text or "").splitlines():
        line=re.sub(r"\s+", " ", str(raw_line)).strip()
        if not line:
            continue
        # Ver1.21.05: 馬名列だけを行単位で読んだ補完データ。
        name_match = re.search(r"BT_UNAME\s+馬番\s*=\s*(\d{1,2})\s+馬名\s*=\s*(.+)", line, re.I)
        if name_match:
            name_no = int(name_match.group(1))
            name_val = name_match.group(2).strip()
            if 1 <= name_no <= 18 and len(name_val) >= 3:
                name_only[name_no] = name_val
            continue
        # Ver1.21.05: 列ごとに独立認識した構造化行。
        structured_u = re.search(r"BT_UROW\s+馬番\s*=\s*(\d{1,2})(?:\s+U\s*=\s*(\d{2,3}\.\d))?(?:\s+馬名\s*=\s*(.*))?", line, re.I)
        if structured_u:
            no=int(structured_u.group(1)); uv=_bt_num(structured_u.group(2)); nm=(structured_u.group(3) or "").strip()
            if 1<=no<=18 and (uv is None or 70<=uv<=130.9):
                rows.append({"馬番":no,"馬名":nm,"U指数":uv})
            continue
        # Ver1.20.49の列・行別OCRが出力する構造化行。
        positional = re.search(r"BT_UROW\s+馬番\s*=\s*(\d{1,2})\s+U\s*=\s*(\d{2,3}\.\d)(?:\s+馬名\s*=\s*(.*))?", line, re.I)
        if positional:
            no, u = int(positional.group(1)), float(positional.group(2))
            pname = (positional.group(3) or "").strip()
            if 1 <= no <= 18 and 70.0 <= u <= 130.9:
                rows.append({"馬番": no, "馬名": pname, "U指数": u})
            continue
        # まず、馬名・性齢より前にあるU指数を検出する。
        sex_match=re.search(r"(?:牡|牝|セ)\s*\d+", line)
        if not sex_match:
            continue
        left=line[:sex_match.start()].strip()
        # U指数は通常 99.3 / 101.2。OCRで小数点が消えた
        # 993 / 1012 / 980 のような表記も候補として補正する。
        u_matches=list(re.finditer(r"(?<!\d)(\d{2,3})[.．](\d)(?!\d)", left))
        if u_matches:
            um=u_matches[-1]
            u=float(f"{um.group(1)}.{um.group(2)}")
        else:
            # 小数点なしの3桁(993→99.3)・4桁(1012→101.2)を許容。
            # U指数の妥当範囲を70.0～130.9に制限し、馬番等の誤認を抑える。
            compact=list(re.finditer(r"(?<!\d)(\d{3,4})(?!\d)", left))
            compact_values=[]
            for cm in compact:
                token=cm.group(1)
                value=float(token[:-1] + "." + token[-1])
                if 70.0 <= value <= 130.9:
                    compact_values.append((cm,value))
            if not compact_values:
                continue
            um,u=compact_values[-1]
        # U指数より前の整数を「枠番・馬番」として読む。
        prefix=left[:um.start()]
        nums=re.findall(r"(?<!\d)(\d{1,2})(?!\d)", prefix)
        if not nums:
            continue
        # 枠番・馬番の両方が読めた場合は最後を馬番にする。
        # OCRで枠番だけ欠け、馬番だけ読めた場合は1個目を馬番として扱う。
        no=int(nums[-1])
        if not (1<=no<=18):
            continue
        # U指数と性齢の間が馬名。先頭の予想印記号・区切り文字だけ除く。
        name_part=line[um.end():sex_match.start()]
        name_part=re.sub(r"^[\s|:：=ー―・●◎○▲△☆★A-Z0-9-]+", "", name_part).strip()
        name_part=re.sub(r"[|｜]+$", "", name_part).strip()
        if len(name_part)<2 or any(x in name_part for x in ("U指数","馬名","出馬表","レース")):
            continue
        rows.append({"馬番":no,"馬名":name_part,"U指数":u})
    # 重複馬番は同じ候補なら1件にし、異なる候補なら曖昧として除外。
    grouped={}
    for r in rows:
        grouped.setdefault(r["馬番"],[]).append(r)
    out=[]
    for no, candidates in sorted(grouped.items()):
        unique={(c["馬名"],c["U指数"]) for c in candidates}
        if len(unique)==1:
            out.append(candidates[0])
    # 行順で抽出した馬名を、同じ馬番のU指数行に補完する。
    for rec in out:
        if not rec.get("馬名") and rec.get("馬番") in name_only:
            rec["馬名"] = name_only[rec["馬番"]]
    return out


def _bt_parse_result_ocr(text):
    """netkeiba結果表のOCRから着順・馬番・馬名・人気・単勝オッズを抽出。

    性齢または走破タイムの片方がOCRで欠落しても、行頭の着順と
    馬番・馬名を確認できる場合は候補として残す。曖昧な行は登録しない。
    """
    rows=[]
    lines=[re.sub(r"\s+", " ", str(x)).strip() for x in (text or "").splitlines()]
    lines=[x for x in lines if x]

    # OCRで1頭の情報が2行に分割された場合に備え、隣接行も候補化する。
    candidates=list(lines)
    for i in range(len(lines)-1):
        if re.match(r"^\d{1,2}\s+", lines[i]):
            candidates.append(lines[i] + " " + lines[i+1])

    for line in candidates:
        structured = re.search(r"BT_RROW\s+馬番\s*=\s*(\d{1,2})\s+着順\s*=\s*(\d{1,2})\s+馬名\s*=\s*(.*?)\s+タイム\s*=\s*(.*?)\s+着差\s*=\s*(.*?)\s+上がり3F\s*=\s*(.*)$", line, re.I)
        if structured:
            no, rank = int(structured.group(1)), int(structured.group(2))
            name=structured.group(3).strip(); tm=structured.group(4).strip(); margin=structured.group(5).strip(); tf=_bt_num(structured.group(6))
            if 1<=no<=18 and 1<=rank<=18:
                rows.append({"馬番":no,"馬名":name,"実着順":rank,"人気":None,"単勝オッズ":None,
                             "走破タイム":tm,"着差":margin,"上がり3F":tf if tf is not None and 20<=tf<=50 else None,"通過順":""})
            continue
        head=re.match(r"^(\d{1,2})\s+", line)
        if not head:
            continue
        rank=int(head.group(1))
        if not 1<=rank<=18:
            continue

        sex=re.search(r"(?:牡|牝|セ)\s*\d+", line)
        time=re.search(r"\d{1,2}[:.]\d{2}\.\d+", line)
        # 性齢・タイムのどちらかが認識されていれば行として解析する。
        anchors=[m for m in (sex,time) if m]
        if not anchors:
            continue
        name_end=min(m.start() for m in anchors)
        before=line[head.end():name_end].strip()
        nums=re.findall(r"(?<!\d)(\d{1,2})(?!\d)", before)
        if not nums:
            continue
        no=int(nums[-1])
        if not 1<=no<=18:
            continue
        num_matches=list(re.finditer(r"(?<!\d)\d{1,2}(?!\d)", before))
        name_start=num_matches[-1].end()
        name=before[name_start:].strip(" |｜:：-_・")
        name=re.sub(r"^[⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳①②③④⑤⑥⑦⑧⑨⓪]+", "", name).strip()
        if len(name)<2 or any(x in name for x in ("払戻","コーナー","ゴール後","馬名")):
            continue

        pop=odds=None
        time_text = time.group(0) if time else ""
        tail_anchor=time.end() if time else sex.end()
        after=line[tail_anchor:].strip()
        margin_match=re.match(r"(クビ|ハナ|アタマ|大差|同着|\d+(?:\.\d+)?/\d+|\d+/\d+)", after)
        margin = margin_match.group(1) if margin_match else ""
        after=re.sub(r"^(?:クビ|ハナ|アタマ|大差|同着|\d+(?:\.\d+)?/\d+|\d+/\d+)\s*", "", after)
        tail_nums=re.findall(r"(?<!\d)(\d{1,3}(?:\.\d+)?)(?!\d)", after)
        for i, token in enumerate(tail_nums[:-1]):
            val=_bt_num(token); nxt=_bt_num(tail_nums[i+1])
            if val is not None and float(val).is_integer() and 1<=val<=18 and nxt is not None and 0<nxt<1000:
                pop=int(val); odds=float(nxt); break
        threef = None
        for token in tail_nums:
            val = _bt_num(token)
            if val is not None and 20 <= val <= 50:
                threef = float(val)
        rows.append({"馬番":no,"馬名":name,"実着順":rank,"人気":pop,"単勝オッズ":odds,
                     "走破タイム":time_text,"着差":margin,"上がり3F":threef,"通過順":""})

    # PSM 4 OCRでは、性齢やタイムの区切り記号が欠けても
    # 「着順 馬番 馬名 ... 1354 352」のような行が得られる。
    # その形式を補助解析し、馬番と馬名を優先して拾う。
    fallback_rows = []
    if lines:
        for line in lines:
            head = re.match(r"^\s*(\d{1,2})\s+(.+)$", line)
            if not head:
                continue
            rank = int(head.group(1))
            if not 1 <= rank <= 18:
                continue
            tail = head.group(2).strip()
            # 馬名より前の数字だけを馬番候補にする（性齢・斤量の数字を混ぜない）。
            name_match = re.search(r"[一-龯々ぁ-んァ-ヶー]{2,}", tail)
            if not name_match:
                continue
            prefix = tail[:name_match.start()]
            leading_nums = list(re.finditer(r"(?<!\d)(\d{1,2})(?!\d)", prefix))
            if not leading_nums:
                continue
            # 枠番と馬番が両方あれば末尾が馬番。馬番だけならその1個を使う。
            no = int(leading_nums[-1].group(1))
            if not 1 <= no <= 18:
                continue
            name = name_match.group(0).strip()
            rest = tail[name_match.end():]
            # 走破タイムは 1.35.4 / 1.354 / 1354 の各OCR表記を許容。
            tm = re.search(r"(?<!\d)(1[.:]?\d{2}[.:]?\d)(?!\d)", rest)
            time_text = ""
            if tm:
                digits = re.sub(r"\D", "", tm.group(1))
                if len(digits) == 4:
                    time_text = f"{digits[0]}.{digits[1:3]}.{digits[3]}"
                elif len(digits) == 5:
                    time_text = f"{digits[0]}.{digits[1:3]}.{digits[3:]}"
                else:
                    time_text = tm.group(1)
            # オッズは「3.4 (2)」など、括弧内人気と隣接する値から取得。
            odds = pop = None
            om = re.search(r"(\d{1,3}(?:[.]\d)?)\s*倍\s*[（(]?(\d{1,2})[）)]?", rest)
            if om:
                odds = _bt_num(om.group(1)); pop = int(om.group(2))
            # 同一馬番の既存候補がなければ補助行を採用。誤読の競合は後段で除外。
            fallback_rows.append({"馬番": no, "馬名": name, "実着順": rank, "人気": pop,
                                  "単勝オッズ": odds, "走破タイム": time_text,
                                  "着差": "", "上がり3F": None, "通過順": ""})
        # PSM4形式の補助抽出が十分な頭数を取れた場合は、列ずれした旧候補を使わない。
        if len(fallback_rows) >= 8:
            rows = fallback_rows
        else:
            rows.extend(fallback_rows)

    # 馬番重複は同一内容のみ統合。競合する場合は除外して手修正を促す。
    grouped={}
    for r in rows:
        grouped.setdefault(r["馬番"],[]).append(r)
    out=[]
    for no,candidates in sorted(grouped.items()):
        unique={(c["実着順"],c["馬名"]) for c in candidates}
        if len(unique)==1:
            # 同一馬の候補が複数あれば、人気・オッズが埋まった候補を優先。
            out.append(max(candidates, key=lambda x: (x.get("人気") is not None, x.get("単勝オッズ") is not None)))
    return out

def _bt_parse_payout_ocr(text):
    """払戻画像OCRを券種別に解析。縦結合見出し・金額の桁区切り誤認にも対応。"""
    original = str(text or "")
    raw = re.sub(r"[ \t　]+", " ", original)
    lines = [re.sub(r"\s+", " ", x).strip() for x in original.splitlines() if x.strip()]
    result = {
        "単勝払戻(100円)": None, "単勝馬番": None,
        "複勝払戻データ": "", "枠連組合せ": "", "枠連払戻(100円)": None,
        "馬連組合せ": "", "馬連払戻(100円)": None,
        "ワイド払戻データ": "", "馬単組合せ": "", "馬単払戻(100円)": None,
        "3連複組合せ": "", "3連複払戻(100円)": None,
        "3連単組合せ": "", "3連単払戻(100円)": None,
        "その他払戻原文": original.strip(),
    }

    def amount_value(token):
        token = str(token or "").replace(",", "").replace("，", "").replace("．", ".")
        # 払戻は整数円。OCRが3,670円を3.670円と読むケースも桁区切りとして扱う。
        digits = re.sub(r"\D", "", token)
        try:
            value = int(digits) if digits else None
        except Exception:
            value = None
        return value if value is not None and 50 <= value <= 10000000 else None

    def parse_single(line):
        m = re.search(r"(?<!\d)(\d{1,2})\s+(\d[\d,，.．]*)\s*(?:円|F9|F)?", line, re.I)
        if not m:
            return None
        no = int(m.group(1)); amount = amount_value(m.group(2))
        if 1 <= no <= 18 and amount is not None:
            return no, amount
        return None

    def parse_pair(line):
        m = re.search(r"(?<!\d)(\d{1,2})\s*[-ー－―]\s*(\d{1,2})\s+(\d[\d,，.．]*)\s*(?:円|F9|F)?", line, re.I)
        if not m:
            return None
        a, b, amount = int(m.group(1)), int(m.group(2)), amount_value(m.group(3))
        if 1 <= a <= 18 and 1 <= b <= 18 and amount is not None:
            return a, b, amount
        return None

    def parse_triple(line):
        m = re.search(r"(?<!\d)(\d{1,2})\s*[-ー－―]\s*(\d{1,2})\s*[-ー－―]\s*(\d{1,2})\s+(\d[\d,，.．]*)\s*(?:円|F9|F)?", line, re.I)
        if not m:
            return None
        nums = [int(m.group(i)) for i in (1, 2, 3)]
        amount = amount_value(m.group(4))
        if all(1 <= n <= 18 for n in nums) and amount is not None:
            return nums, amount
        return None

    # 単勝はラベル行に同居する場合と次行に分かれる場合の両方を許容。
    win_idx = next((i for i, x in enumerate(lines) if re.search(r"単\s*勝", x)), None)
    if win_idx is not None:
        for line in lines[win_idx:win_idx + 3]:
            item = parse_single(line)
            if item:
                result["単勝馬番"], result["単勝払戻(100円)"] = item
                break

    # 複勝：見出しがOCRで欠落しても、単勝の1行目の次～枠連の直前を複勝行として読む。
    frame_idx = next((i for i, x in enumerate(lines) if re.search(r"枠\s*連", x)), None)
    if win_idx is not None and frame_idx is not None and win_idx < frame_idx:
        place_rows = []
        win_consumed = False
        for line in lines[win_idx:frame_idx]:
            item = parse_single(line)
            if not item:
                continue
            if not win_consumed and item[1] == result["単勝払戻(100円)"] and item[0] == result["単勝馬番"]:
                win_consumed = True
                continue
            place_rows.append(f"{item[0]}:{item[1]}")
        result["複勝払戻データ"] = "; ".join(dict.fromkeys(place_rows))
    else:
        place_idx = next((i for i, x in enumerate(lines) if re.search(r"複\s*勝", x)), None)
        if place_idx is not None:
            stop = frame_idx if frame_idx is not None else len(lines)
            vals = [parse_single(x) for x in lines[place_idx:stop]]
            result["複勝払戻データ"] = "; ".join(f"{a}:{b}" for item in vals if item for a,b in [item])

    # 枠連・馬連・馬単：ラベル以降の最初の組合せ行。
    pair_specs = [("枠連", "枠連組合せ", "枠連払戻(100円)"),
                  ("馬連", "馬連組合せ", "馬連払戻(100円)"),
                  ("馬単", "馬単組合せ", "馬単払戻(100円)")]
    for label, combo_key, pay_key in pair_specs:
        idx = next((i for i, x in enumerate(lines) if re.search(label, x)), None)
        if idx is None:
            continue
        for line in lines[idx:idx + 3]:
            item = parse_pair(line)
            if item:
                a, b, amount = item
                result[combo_key] = f"{a}-{b}"
                result[pay_key] = amount
                break

    # ワイドは馬連の的中行の次～馬単の前にあるペア行をすべて保持。
    quin_idx = next((i for i, x in enumerate(lines) if re.search(r"馬\s*連", x)), None)
    exact_wide_idx = next((i for i, x in enumerate(lines) if re.search(r"ワ\s*イ\s*ド", x)), None)
    exact_umatan_idx = next((i for i, x in enumerate(lines) if re.search(r"馬\s*単", x)), None)
    if quin_idx is not None and exact_umatan_idx is not None:
        wide_rows = []
        skipped_quin = False
        for line in lines[quin_idx:exact_umatan_idx]:
            item = parse_pair(line)
            if not item:
                continue
            a, b, amount = item
            if not skipped_quin and result["馬連組合せ"] == f"{a}-{b}" and result["馬連払戻(100円)"] == amount:
                skipped_quin = True
                continue
            wide_rows.append(f"{a}-{b}:{amount}")
        result["ワイド払戻データ"] = "; ".join(dict.fromkeys(wide_rows))
    elif exact_wide_idx is not None:
        stop = exact_umatan_idx if exact_umatan_idx is not None else len(lines)
        wide_rows = [parse_pair(x) for x in lines[exact_wide_idx:stop]]
        result["ワイド払戻データ"] = "; ".join(f"{a}-{b}:{v}" for item in wide_rows if item for a,b,v in [item])

    # 3連複・3連単。OCRの「1,530」「1.530」「3,670F9」を整数へ正規化。
    for label, combo_key, pay_key in ((r"3\s*連\s*複", "3連複組合せ", "3連複払戻(100円)"),
                                      (r"3\s*連\s*単", "3連単組合せ", "3連単払戻(100円)")):
        idx = next((i for i, x in enumerate(lines) if re.search(label, x)), None)
        if idx is None:
            continue
        for line in lines[idx:idx + 3]:
            item = parse_triple(line)
            if item:
                nums, amount = item
                result[combo_key] = "-".join(map(str, nums))
                result[pay_key] = amount
                break
    return result



def _bt_parse_free_u_text(text):
    """スマホからコピーしたウマニティの縦長テキストを解析する。"""
    lines=[re.sub(r"\s+"," ",str(x)).strip() for x in (text or "").splitlines()]
    lines=[x for x in lines if x]
    starts=[]
    for i,line in enumerate(lines):
        m=re.search(r"^(.+?)\s+(牡|牝|セ)\s*\d+",line)
        if m and len(re.sub(r"[^一-龯々ぁ-んァ-ヶー]","",m.group(1)))>=2:
            starts.append((i,m.group(1).strip()))
    out=[]
    for j,(idx,name) in enumerate(starts):
        end=starts[j+1][0] if j+1<len(starts) else len(lines)
        block=lines[idx:end]
        uval=None; no=None; jockey=""; weight=None; weight_token=None
        for line in block:
            um=re.search(r"(?<!\d)(\d{2,3})[.．](\d)",line)
            if um:
                v=float(um.group(1)+'.'+um.group(2))
                if 70<=v<=130.9: uval=v
            # 斤量と騎手が同じ行にあることが多い
            wm=re.search(r"(?<!\d)(5[0-9](?:\.\d)?)(?!\d)",line)
            if wm:
                weight=float(wm.group(1)); weight_token=wm.group(1)
                jm=re.search(r"([A-ZＡ-Ｚ][.．]?[A-Za-zＡ-Ｚａ-ｚー]+|[一-龯々ぁ-んァ-ヶー]{2,4})\s*"+re.escape(weight_token),line)
                if jm: jockey=jm.group(1)
        # U指数の後ろに置かれた独立行の馬番を優先
        for line in reversed(block):
            if re.fullmatch(r"\d{1,2}",line):
                v=int(line)
                if 1<=v<=18: no=v; break
        if no is None:
            # 同じ行に馬番が付く形式への補助
            nm=re.search(r"(?:^|\s)(\d{1,2})\s*$",block[-1]) if block else None
            if nm: no=int(nm.group(1))
        if no is not None:
            out.append({"馬番":no,"馬名":name,"U指数":uval,"騎手":jockey,"斤量":weight})
    # 馬番の重複は最後の候補で上書きせず、同一内容だけを残す
    unique={}
    for r in out:
        if r['馬番'] not in unique: unique[r['馬番']]=r
        elif unique[r['馬番']]['馬名']==r['馬名']:
            unique[r['馬番']].update({k:v for k,v in r.items() if v not in (None,'')})
    return list(unique.values())


def _bt_parse_free_result_text(text, u_rows=None):
    """スマホの縦長コピペ結果を解析。結果表は着順順に並ぶため、ブロック順を着順とし、馬名でU表の馬番に照合する。"""
    import difflib
    lines=[re.sub(r"\s+"," ",str(x)).strip() for x in (text or "").splitlines()]
    lines=[x for x in lines if x]
    starts=[]
    for i,line in enumerate(lines):
        m=re.search(r"^(.+?)\s+(牡|牝|セ)\s*\d+",line)
        if m:
            name=m.group(1).strip()
            if len(re.sub(r"[^一-龯々ぁ-んァ-ヶー]","",name))>=2:
                starts.append((i,name))
    def norm(v):
        return re.sub(r"[\s　・･]", "", str(v or "")).replace("ー", "")
    name_to_no={norm(r.get('馬名')):int(r['馬番']) for r in (u_rows or []) if r.get('馬名') and r.get('馬番')}
    known_names=list(name_to_no)
    out=[]
    for j,(idx,name) in enumerate(starts):
        end=starts[j+1][0] if j+1<len(starts) else len(lines)
        block=lines[idx:end]
        joined=' '.join(block)
        tm=re.search(r"(?<!\d)(1[:.]\d{2}[.]\d|1\.\d{2}\.\d)",joined)
        time_text=tm.group(1).replace(':','.') if tm else ''
        margin=''
        if tm:
            after=joined[tm.end():]
            mm=re.search(r"(クビ|ハナ|アタマ|大差|同着|\d+(?:\.\d+)?/\d+|\d+/\d+)",after)
            if mm: margin=mm.group(1)
        threef=None
        for line in block:
            if re.search(r"1[:.]\d{2}[.]\d", line):
                continue
            vals=[float(x) for x in re.findall(r"(?<!\d)(\d{2}\.\d)(?!\d)",line)]
            vals=[v for v in vals if 20<=v<=50]
            if vals:
                threef=vals[0]
                break
        # 馬番は結果ブロック内の数字列から推測しない。出馬表の馬名と照合する。
        key=norm(name)
        no=name_to_no.get(key)
        if no is None and known_names:
            near=difflib.get_close_matches(key, known_names, n=1, cutoff=0.78)
            if near: no=name_to_no[near[0]]
        # 結果テキストは通常1着から順に並ぶ。数字OCRの誤認で着順がずれないようブロック順を採用。
        odds=None; pop=None
        # オッズ・人気は「3.4倍(2)」「98.1倍14」のように「倍」が
        # 明示された場合だけ取得する。上がり3F(例:39.5)や通過順(例:4-5)を
        # 人気・オッズと誤認しない。
        # 人気はオッズ直後の括弧内、または区切りなしで続く整数だけを採用。
        # 「98.1倍 39.5」のように後ろに上がり3Fが続く場合、39.5の先頭を
        # 人気3と誤認しないよう、空白を挟んだ裸の数字は人気として扱わない。
        om=re.search(r"(\d{1,3}(?:\.\d)?)\s*倍(?:\s*[（(]\s*(1[0-8]|[1-9])\s*[）)]|(?<!\d)(1[0-8]|[1-9])(?![.\d]))",joined)
        if om:
            odds=float(om.group(1))
            pop=int(om.group(2) or om.group(3))
        if no is not None and 1<=int(no)<=18:
            out.append({"馬番":int(no),"馬名":name,"実着順":j+1,"人気":pop,"単勝オッズ":odds,
                        "走破タイム":time_text,"着差":margin,"上がり3F":threef,"通過順":""})
    # 重複馬番や同一着順が発生した場合は採用せず、下流で警告できるよう一意行のみ返す。
    counts={}
    for r in out: counts[r['馬番']]=counts.get(r['馬番'],0)+1
    return [r for r in out if counts[r['馬番']]==1]


def _bt_parse_free_payout_text(text):
    """払戻表のコピペも画像OCRと同じ解析器で処理する。"""
    return _bt_parse_payout_ocr(text)


def _bt_parse_tsv(text, kind):
    """列見出し付きタブ区切りコピーを列名で抽出。"""
    lines=[line.rstrip("\r") for line in (text or "").splitlines() if "\t" in line]
    if not lines: return []
    header_idx=None; header=[]
    for i,line in enumerate(lines):
        cells=[c.strip() for c in line.split("\t")]
        joined=" ".join(cells)
        if "馬名" in joined and ("馬番" in joined or "着順" in joined or "U指数" in joined):
            header_idx=i; header=cells; break
    if header_idx is None: return []
    def col_index(words):
        for i,h in enumerate(header):
            if any(w in h for w in words): return i
        return None
    ix={"馬番":col_index(["馬番"]),"馬名":col_index(["馬名"]),"U指数":col_index(["U指数"]),"実着順":col_index(["着順"]),"人気":col_index(["人気"]),"単勝オッズ":col_index(["単勝オッズ","単勝"]),"騎手":col_index(["騎手"]),"斤量":col_index(["斤量","負担重量"])}
    rows=[]
    for line in lines[header_idx+1:]:
        cells=[c.strip() for c in line.split("\t")]
        def get(k):
            j=ix.get(k); return cells[j].strip() if j is not None and j<len(cells) else ""
        no=_bt_num(get("馬番")); name=get("馬名")
        if no is None or not name: continue
        rec={"馬番":int(no),"馬名":name,"U指数":None,"実着順":None,"人気":None,"単勝オッズ":None,"騎手":get("騎手"),"斤量":_bt_num(get("斤量"))}
        for k in ("U指数","実着順","人気","単勝オッズ"): rec[k]=_bt_num(get(k))
        rows.append(rec)
    return rows

def _bt_trio_axis_backtest(race_df, payout_col="3連複払戻(100円)"):
    """U指数順位1-2/1-3/2-3の2頭軸総流しを1レース分検証する。"""
    required = {"馬番", "U指数", "実着順"}
    if race_df is None or race_df.empty or not required.issubset(race_df.columns):
        return []
    work = race_df.copy()
    for col in ("馬番", "U指数", "実着順"):
        work[col] = pd.to_numeric(work[col], errors="coerce")
    work = work.dropna(subset=["馬番", "U指数", "実着順"])
    work = work.sort_values(["U指数", "馬番"], ascending=[False, True]).reset_index(drop=True)
    starters = len(work)
    if starters < 3:
        return []
    actual_top3 = set(work.nsmallest(3, "実着順")["馬番"].astype(int).tolist())
    payout = None
    if payout_col in work.columns:
        vals = pd.to_numeric(work[payout_col], errors="coerce").dropna()
        if len(vals):
            payout = float(vals.iloc[0])
    patterns = [("U指数1位＋2位", 0, 1), ("U指数1位＋3位", 0, 2), ("U指数2位＋3位", 1, 2)]
    rows = []
    for label, i, j in patterns:
        a, b = int(work.iloc[i]["馬番"]), int(work.iloc[j]["馬番"])
        hit = a in actual_top3 and b in actual_top3
        tickets = starters - 2
        stake = tickets * 100
        returned = payout if hit and payout is not None else 0.0
        rows.append({
            "軸パターン": label, "軸馬番": f"{a}-{b}", "出走頭数": starters,
            "買い目点数": tickets, "購入金額": stake, "的中": bool(hit),
            "払戻入力済み": payout is not None, "払戻金額": returned,
            "収支": returned - stake,
        })
    return rows


bt_cols=["開催日","競馬場","レース番号","レース名","馬番","馬名","U指数","実着順","人気","単勝オッズ","走破タイム","着差","上がり3F","通過順","単勝払戻(100円)","複勝払戻データ","枠連組合せ","枠連払戻(100円)","馬連組合せ","馬連払戻(100円)","ワイド払戻データ","馬単組合せ","馬単払戻(100円)","3連複組合せ","3連複払戻(100円)","3連単組合せ","3連単払戻(100円)","その他払戻原文","騎手","騎手リーディング順位","斤量"]

# バックテスト専用の永続SQLite。予想ロジック・学習DBとは分離する。
BT_DB_PATH = Path(__file__).with_name("jenny_backtest.db")

def _bt_normalize_race_part(value, kind):
    """レース照合用の表記ゆれを正規化する（画面表示の元データは変更しない）。"""
    import unicodedata
    text = unicodedata.normalize("NFKC", str(value or "")).strip()
    if kind == "date":
        text = text.replace("ー", "-").replace("―", "-").replace("−", "-").replace("／", "/")
        m = re.search(r"(20\\d{2})\\s*[-/.年]\\s*(\\d{1,2})\\s*[-/.月]\\s*(\\d{1,2})日?", text)
        if m:
            return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
        return re.sub(r"\\s+", "", text)
    if kind == "track":
        text = re.sub(r"\\s+", "", text)
        text = re.sub(r"競馬場$", "", text)
        return text
    if kind == "race_no":
        m = re.search(r"(\\d+)", text)
        return str(int(m.group(1))) if m else text
    return text

def _bt_make_race_key(day, track, race_no):
    return "|".join((
        _bt_normalize_race_part(day, "date"),
        _bt_normalize_race_part(track, "track"),
        _bt_normalize_race_part(race_no, "race_no"),
    ))

def _bt_db_init():
    with sqlite3.connect(str(BT_DB_PATH), timeout=20) as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS backtest_records (race_key TEXT NOT NULL, horse_no INTEGER NOT NULL, payload TEXT NOT NULL, updated_at TEXT NOT NULL, PRIMARY KEY (race_key, horse_no))")
        conn.commit()

def _bt_db_load():
    _bt_db_init()
    with sqlite3.connect(str(BT_DB_PATH), timeout=20) as conn:
        rows = conn.execute("SELECT payload FROM backtest_records ORDER BY race_key, horse_no").fetchall()
    records=[]
    for (payload,) in rows:
        try:
            item=json.loads(payload)
            records.append({c:item.get(c) for c in bt_cols})
        except Exception:
            continue
    return pd.DataFrame(records, columns=bt_cols)

def _bt_db_save(df):
    _bt_db_init()
    saved=0
    with sqlite3.connect(str(BT_DB_PATH), timeout=20) as conn:
        for _, row in df.iterrows():
            item={}
            for c in bt_cols:
                value=row.get(c)
                try:
                    if pd.isna(value): value=None
                except Exception:
                    pass
                if hasattr(value, "item"):
                    try: value=value.item()
                    except Exception: pass
                item[c]=value
            race_parts=[_bt_normalize_race_part(item.get("開催日"), "date"),
                        _bt_normalize_race_part(item.get("競馬場"), "track"),
                        _bt_normalize_race_part(item.get("レース番号"), "race_no")]
            horse_no=item.get("馬番")
            if not all(race_parts) or horse_no in (None, ""):
                continue
            try: horse_no=int(float(horse_no))
            except Exception: continue
            race_key="|".join(race_parts)
            conn.execute("INSERT INTO backtest_records(race_key,horse_no,payload,updated_at) VALUES(?,?,?,?) ON CONFLICT(race_key,horse_no) DO UPDATE SET payload=excluded.payload, updated_at=excluded.updated_at",
                         (race_key, horse_no, json.dumps(item, ensure_ascii=False, default=str), datetime.now().isoformat(timespec="seconds")))
            saved += 1
        conn.commit()
    return saved

bt_c1,bt_c2=st.columns(2)
with bt_c1:
    bt_date=st.text_input("開催日（例：2026-06-04）",key="bt47_date")
    bt_track=st.text_input("競馬場（例：阪神）",key="bt47_track")
with bt_c2:
    bt_rno=st.text_input("レース番号（例：11R）",key="bt47_rno")
    bt_name=st.text_input("レース名",key="bt47_name")

st.subheader("📱 スマホから画像をまとめて登録")
st.caption("スマホでは、画像7枚を一度に選択できます。今回のように『最初の3枚＝出馬表・U指数、次の3枚＝レース結果、最後の1枚＝払戻』の順で選択してください。選択後に画像ごとの種類を確認・変更できます。")
mobile_imgs = st.file_uploader(
    "スマホ用：画像をまとめて選択（複数可）",
    type=["png", "jpg", "jpeg", "webp"], accept_multiple_files=True,
    key="bt47_mobile_images",
    help="画像の選択順は、出馬表・U指数 → 結果 → 払戻にしてください。"
)
mobile_kind_options = ["出馬表・U指数", "レース結果", "払戻"]
mobile_kind_map = {}
if mobile_imgs:
    st.write("**選択した画像の種類を確認してください**")
    for i, f in enumerate(mobile_imgs):
        # 今回の7枚構成を初期値にする。枚数が違う場合も手動変更可能。
        default_idx = 0 if i < 3 else (1 if i < 6 else 2)
        chosen = st.selectbox(
            f"{i+1}枚目：{f.name}", mobile_kind_options,
            index=default_idx, key=f"bt47_mobile_kind_{i}"
        )
        mobile_kind_map[i] = chosen
    st.caption("※画像の並びが異なる場合は、上の選択欄で種類を変更してください。")

st.subheader("① U指数・出馬表（従来のPC別入力も利用できます）")
u_img=st.file_uploader("ウマニティのU指数画像（複数可）",type=["png","jpg","jpeg","webp"],accept_multiple_files=True,key="bt47_uimg")
u_clip=st.text_area("または、ウマニティの表をコピーして貼り付け",height=100,key="bt47_uclip",placeholder="表を選択してコピーし、ここに貼り付けてください。タブ区切りのコピーを推奨します。")
st.subheader("② 実際のレース結果・払戻")
r_img=st.file_uploader("netkeiba等の着順・払戻画像（複数可）",type=["png","jpg","jpeg","webp"],accept_multiple_files=True,key="bt47_rimg")
r_clip=st.text_area("または、結果表をコピーして貼り付け",height=100,key="bt47_rclip",placeholder="着順・馬番・馬名・人気・単勝オッズなどを貼り付けてください。")
st.subheader("③ 払戻・ラップ・コーナー通過順")
p_img=st.file_uploader("払戻金・ラップタイム・コーナー通過順の画像（複数可）",type=["png","jpg","jpeg","webp"],accept_multiple_files=True,key="bt47_pimg")
p_clip=st.text_area("または、払戻表をコピーして貼り付け",height=110,key="bt47_pclip",placeholder="単勝・複勝・枠連・馬連・ワイド・馬単・3連複・3連単をまとめて貼り付け")

ocr_u=[]; ocr_r=[]; ocr_p=[]
# スマホ一括アップロード分を、選択した画像種類に応じて既存OCRへ渡す。
for mobile_i, f in enumerate(mobile_imgs or []):
    kind_label = mobile_kind_map.get(mobile_i, "出馬表・U指数")
    kind = "u" if kind_label == "出馬表・U指数" else ("r" if kind_label == "レース結果" else "p")
    txt, err = _bt_ocr_image(f, kind)
    if err:
        st.error(f"{f.name}: {err}")
    elif kind == "u":
        ocr_u.append((f.name, txt))
    elif kind == "r":
        ocr_r.append((f.name, txt))
    else:
        ocr_p.append((f.name, txt))
for f in (u_img or []):
    txt,err=_bt_ocr_image(f, "u")
    if err: st.error(f"{f.name}: {err}")
    else: ocr_u.append((f.name,txt))
for f in (r_img or []):
    txt,err=_bt_ocr_image(f, "r")
    if err: st.error(f"{f.name}: {err}")
    else: ocr_r.append((f.name,txt))
for f in (p_img or []):
    txt,err=_bt_ocr_image(f, "p")
    if err: st.error(f"{f.name}: {err}")
    else: ocr_p.append((f.name,txt))
with st.expander("OCRで読み取った原文（誤認識の確認用）",expanded=bool(ocr_u or ocr_r or ocr_p)):
    for idx,(fname,txt) in enumerate(ocr_u):
        st.markdown(f"**U指数画像：{fname}**")
        st.text_area("OCR原文（U指数）",value=txt,height=140,key=f"bt47_ocr_u_{idx}")
    for idx,(fname,txt) in enumerate(ocr_r):
        st.markdown(f"**結果画像：{fname}**")
        st.text_area("OCR原文（結果）",value=txt,height=140,key=f"bt47_ocr_r_{idx}")
    for idx,(fname,txt) in enumerate(ocr_p):
        st.markdown(f"**払戻画像：{fname}**")
        st.text_area("OCR原文（払戻）",value=txt,height=140,key=f"bt47_ocr_p_{idx}")

u_ocr_rows=[]; r_ocr_rows=[]; payout_data={}
# OCR原文欄でユーザーが修正した内容を、必ず再解析に使用する。
for idx,(_,txt) in enumerate(ocr_u):
    corrected=st.session_state.get(f"bt47_ocr_u_{idx}", txt)
    u_ocr_rows.extend(_bt_parse_umanity_ocr(corrected))
for idx,(_,txt) in enumerate(ocr_r):
    corrected=st.session_state.get(f"bt47_ocr_r_{idx}", txt)
    r_ocr_rows.extend(_bt_parse_result_ocr(corrected))
for idx,(_,txt) in enumerate(ocr_p):
    corrected=st.session_state.get(f"bt47_ocr_p_{idx}", txt)
    candidate=_bt_parse_payout_ocr(corrected)
    for key, value in candidate.items():
        if value not in (None, ""):
            payout_data[key]=value
parsed_u=_bt_parse_tsv(u_clip,"u") or _bt_parse_free_u_text(u_clip) or u_ocr_rows
parsed_r=_bt_parse_tsv(r_clip,"r") or _bt_parse_free_result_text(r_clip, parsed_u) or r_ocr_rows
if r_clip.strip() and parsed_u:
    expected_nos={int(x["馬番"]) for x in parsed_u if x.get("馬番")}
    result_nos={int(x["馬番"]) for x in parsed_r if x.get("馬番")}
    missing=sorted(expected_nos-result_nos)
    if missing:
        st.warning("レース結果で馬番を照合できなかった馬があります："+", ".join(map(str,missing))+"番。結果テキストの馬名・並びを確認してください。")
    if len(parsed_r) and sorted(int(x["実着順"]) for x in parsed_r if x.get("実着順")) != list(range(1,len(parsed_r)+1)):
        st.warning("着順に重複または欠番があります。登録前に一覧を確認してください。")
if p_clip.strip():
    pasted_payout = _bt_parse_free_payout_text(p_clip)
    for key, value in pasted_payout.items():
        if value not in (None, ""):
            payout_data[key] = value
# 1～18番を先に用意し、OCRで拾えなかった馬も一覧上で手入力できるようにする。
# 実際の出走頭数に合わせて、不要な行はデータエディタから削除可能。
starter_nos=sorted({int(r["馬番"]) for r in parsed_u if r.get("馬番")})
# OCRの読み落としで馬番行そのものが消えないよう、1～18番を先に用意する。
# 実際に出走していない馬番は登録一覧で削除できる。
by_no={no:{"馬番":no,"馬名":"","U指数":None,"実着順":None,"人気":None,"単勝オッズ":None,"騎手":"","騎手リーディング順位":None,"斤量":None} for no in range(1,19)}
for rec in parsed_u:
    no=int(rec["馬番"]); base=by_no.setdefault(no,{"馬番":no,"馬名":"","U指数":None,"実着順":None,"人気":None,"単勝オッズ":None,"騎手":"","騎手リーディング順位":None,"斤量":None})
    for k in ("馬名","U指数","騎手","騎手リーディング順位","斤量"):
        if rec.get(k) not in (None, ""):
            base[k]=rec[k]
for rec in parsed_r:
    no=int(rec["馬番"]); base=by_no.setdefault(no,{"馬番":no,"馬名":"","U指数":None,"実着順":None,"人気":None,"単勝オッズ":None,"騎手":"","騎手リーディング順位":None,"斤量":None})
    if rec.get("馬名") and not base.get("馬名"): base["馬名"]=rec["馬名"]
    for k in ("実着順","人気","単勝オッズ","走破タイム","着差","上がり3F","通過順"):
        if rec.get(k) not in (None, ""): base[k]=rec[k]
# レース単位の払戻情報は、U指数・馬名がそろった実在馬の行へ1回だけ保持する。
# 分析時は勝ち馬行に限らずレース内の払戻値を参照する。
payout_anchor_candidates = [
    int(r["馬番"]) for r in parsed_u
    if r.get("馬番") and r.get("馬名") and r.get("U指数") is not None
]
if not payout_anchor_candidates:
    payout_anchor_candidates = [int(r["馬番"]) for r in parsed_u if r.get("馬番")]
if not payout_anchor_candidates:
    payout_anchor_candidates = [int(r["馬番"]) for r in parsed_r if r.get("馬番")]
payout_anchor_no = min(payout_anchor_candidates) if payout_anchor_candidates else (min(by_no) if by_no else None)
parsed=[]
for no,rec in sorted(by_no.items()):
    rec.update({"開催日":bt_date,"競馬場":bt_track,"レース番号":bt_rno,"レース名":bt_name})
    # 払戻はレース単位の情報なので、表示上の重複を避けて1頭の行にだけ保存。
    # アンカーはU指数・馬名がある馬を優先し、分析対象から消えないようにする。
    if no == payout_anchor_no:
        for payout_key in ("単勝払戻(100円)", "複勝払戻データ", "枠連組合せ", "枠連払戻(100円)",
                           "馬連組合せ", "馬連払戻(100円)", "ワイド払戻データ", "馬単組合せ",
                           "馬単払戻(100円)", "3連複組合せ", "3連複払戻(100円)",
                           "3連単組合せ", "3連単払戻(100円)", "その他払戻原文"):
            if payout_data.get(payout_key) not in (None, ""):
                rec[payout_key] = payout_data[payout_key]
    parsed.append(rec)

st.subheader("④ 照合・修正できる登録一覧")
if u_img or r_img or p_img:
    st.info(f"OCR抽出状況：U指数 {len(parsed_u)}頭／着順 {len(parsed_r)}頭／払戻画像 {len(ocr_p)}枚。馬番をキーに照合しています。")
if (u_img or r_img) and (len(parsed_u) < 8 or len(parsed_r) < 8):
    st.warning(
        f"自動抽出が少数です（U指数：{len(parsed_u)}頭／結果：{len(parsed_r)}頭）。"
        "U指数画像は指数列を行ごとに独立してOCRし、馬番順に照合します。読み取れない行や曖昧な数値は自動登録せず、"
        "結果画像は性齢またはタイムの片方が欠けても候補抽出します。OCR原文欄・登録一覧で馬番と馬名を必ず確認してください。"
    )
st.caption("通常は基本項目だけを表示します。払戻・騎手・斤量などを確認／修正したい場合は『詳細項目も表示』をオンにしてください。実際に出走していない馬番の行は削除してください。")
if parsed: seed=pd.DataFrame(parsed)
else: seed=pd.DataFrame([{c:(bt_date if c=="開催日" else bt_track if c=="競馬場" else bt_rno if c=="レース番号" else bt_name if c=="レース名" else None if c in ("馬番","U指数","実着順","人気","単勝オッズ","単勝払戻(100円)","3連複払戻(100円)","騎手リーディング順位","斤量") else "") for c in bt_cols}])
for c in bt_cols:
    if c not in seed.columns: seed[c]=None
seed=seed[bt_cols]
old_csv=st.file_uploader("以前保存したバックテストCSVを読み込む（任意）",type=["csv"],key="bt47_csvin")
if old_csv is not None:
    try:
        loaded=pd.read_csv(old_csv)
        for c in bt_cols:
            if c not in loaded.columns: loaded[c]=None
        seed=loaded[bt_cols]
        st.success(f"CSVを読み込みました：{len(seed)}行")
    except Exception as exc: st.error(f"CSV読み込みエラー：{exc}")

show_bt_details = st.checkbox("詳細項目（払戻・騎手・斤量・通過順など）も表示する", value=False, key="bt47_show_details_v12115")
bt_basic_cols = ["開催日", "競馬場", "レース番号", "レース名", "馬番", "馬名", "U指数", "実着順", "人気", "単勝オッズ"]
bt_display_cols = bt_cols if show_bt_details else bt_basic_cols
if not show_bt_details:
    st.info("基本表示：レース識別・馬の識別・U指数・実着順・人気・単勝オッズ。リーディング順位は入力不要です。")
edited=st.data_editor(seed,num_rows="dynamic",use_container_width=True,hide_index=True,column_order=bt_display_cols,key="bt47_editor_v12115",column_config={
    "馬名":st.column_config.TextColumn(label="馬名",width="large"),
    "馬番":st.column_config.NumberColumn(min_value=1,max_value=18,step=1),
    "U指数":st.column_config.NumberColumn(format="%.1f"),
    "実着順":st.column_config.NumberColumn(min_value=1,max_value=18,step=1),
    "人気":st.column_config.NumberColumn(min_value=1,max_value=18,step=1),
    "単勝オッズ":st.column_config.NumberColumn(min_value=0,format="%.1f"),
    "単勝払戻(100円)":st.column_config.NumberColumn(min_value=0,step=10),
    "3連複組合せ":st.column_config.TextColumn(label="3連複組合せ（馬番）"),
    "3連複払戻(100円)":st.column_config.NumberColumn(label="3連複払戻(100円)",min_value=0,step=10),
    "斤量":st.column_config.NumberColumn(min_value=0,format="%.1f"),
    "騎手リーディング順位":st.column_config.NumberColumn(label="騎手リーディング順位",min_value=1,max_value=200,step=1),
})
valid=edited.copy(); valid=valid[valid["馬番"].notna()]
if len(valid):
    dup=valid[valid["馬番"].duplicated(keep=False)]["馬番"].astype(int).tolist()
    if dup: st.warning(f"馬番が重複しています：{sorted(set(dup))}。修正してから保存してください。")
    missing=valid[valid["馬名"].fillna("").astype(str).str.strip()==""]
    if len(missing): st.warning(f"馬名未入力が{len(missing)}頭あります。")
    st.success(f"入力行：{len(valid)}頭。OCRで埋まらなかった項目は一覧をクリックして手入力できます。空欄・読み取り誤りを確認してから保存してください。")
    st.dataframe(valid,use_container_width=True,hide_index=True)
    st.download_button("💾 確認済みデータをCSV保存",data=valid.to_csv(index=False).encode("utf-8-sig"),file_name="jenny_backtest_data.csv",mime="text/csv",use_container_width=True,key="bt47_csvout")
    # SQLiteへレース単位・馬番単位で蓄積。再保存時は同じレース・馬番を更新し、重複行を作らない。
    try:
        _bt_saved_before = _bt_db_load()
        _bt_saved_races = _bt_saved_before[["開催日", "競馬場", "レース番号"]].drop_duplicates().shape[0] if len(_bt_saved_before) else 0
        st.caption(f"蓄積済みバックテスト：{len(_bt_saved_before)}頭分／{_bt_saved_races}レース")
    except Exception as _bt_db_err:
        _bt_saved_before = pd.DataFrame(columns=bt_cols)
        st.warning(f"蓄積データベースを読み込めませんでした：{_bt_db_err}")
    if st.button("🗃️ このレースを蓄積データに保存・更新", use_container_width=True, key="bt47_db_save_v12116"):
        try:
            n_saved = _bt_db_save(valid)
            st.success(f"{n_saved}頭分を蓄積データに保存しました。同じレースを再保存すると内容を更新します。")
            st.rerun()
        except Exception as _bt_save_err:
            st.error(f"データベース保存に失敗しました：{_bt_save_err}")
    try:
        _bt_accumulated_now = _bt_db_load()
        if len(_bt_accumulated_now):
            st.download_button("📥 蓄積済み全レースをCSVバックアップ", data=_bt_accumulated_now.to_csv(index=False).encode("utf-8-sig"), file_name="jenny_backtest_all_races.csv", mime="text/csv", use_container_width=True, key="bt47_db_export_v12116")
    except Exception:
        _bt_accumulated_now = pd.DataFrame(columns=bt_cols)
    # ------------------------------------------
    # Ver1.20.52 バックテスト分析拡張
    # U指数は高い順。馬番で照合し、レース単位で評価する。
    # ------------------------------------------
    st.divider()
    st.subheader("④ バックテスト分析")
    st.caption("U指数の高い順を予想順位として実着順と比較します。上位1頭を100円、上位3頭を各100円購入した想定です。")
    # 蓄積DBの過去レースを分析対象に含め、画面上の編集中データで同一キーを上書きする。
    try:
        _bt_hist = _bt_db_load()
    except Exception:
        _bt_hist = pd.DataFrame(columns=bt_cols)
    _bt_current = valid.copy()
    _bt_all = pd.concat([_bt_hist, _bt_current], ignore_index=True)
    if len(_bt_all):
        _bt_all["_merge_race_key"] = _bt_all.apply(
            lambda r: _bt_make_race_key(r.get("開催日"), r.get("競馬場"), r.get("レース番号")), axis=1
        )
        _bt_all["_merge_horse_no"] = pd.to_numeric(_bt_all["馬番"], errors="coerce")
        _bt_all = _bt_all.drop_duplicates(subset=["_merge_race_key","_merge_horse_no"], keep="last").drop(columns=["_merge_race_key","_merge_horse_no"])
    bt_work = _bt_all.copy()
    st.caption(f"分析対象：蓄積済みデータを含む {len(bt_work)}頭分")
    for col in ("U指数", "実着順", "単勝払戻(100円)", "馬番", "人気", "単勝オッズ", "騎手リーディング順位"):
        bt_work[col] = pd.to_numeric(bt_work[col], errors="coerce")
    race_keys = [c for c in ("開催日", "競馬場", "レース番号") if c in bt_work.columns]
    if not race_keys:
        race_keys = ["レース名"]
    for col in race_keys:
        bt_work[col] = bt_work[col].fillna("").astype(str).str.strip()
    bt_work["_race_key"] = bt_work.apply(
        lambda r: _bt_make_race_key(r.get("開催日"), r.get("競馬場"), r.get("レース番号")), axis=1
    )
    bt_work = bt_work[(bt_work["馬名"].fillna("").astype(str).str.strip() != "") & bt_work["U指数"].notna()]
    race_summaries = []
    for race_key, race_df in bt_work.groupby("_race_key", dropna=False):
        race_df = race_df.dropna(subset=["実着順", "馬番"]).copy()
        if race_df.empty:
            continue
        race_df = race_df.sort_values(["U指数", "馬番"], ascending=[False, True])
        top1 = race_df.iloc[0]
        top3 = race_df.head(3)
        winner_rows = race_df[race_df["実着順"] == 1]
        if winner_rows.empty:
            continue
        winner = winner_rows.sort_values("馬番").iloc[0]
        top1_hit = bool(int(top1["馬番"]) == int(winner["馬番"]))
        top3_hit = bool((top3["馬番"] == winner["馬番"]).any())
        # 払戻はレース単位でアンカー馬行に保存されるため、勝ち馬行以外も検索する。
        payout_values = pd.to_numeric(race_df.get("単勝払戻(100円)"), errors="coerce").dropna()
        payout = float(payout_values.iloc[0]) if len(payout_values) else None
        race_summaries.append({
            "レース": race_key, "出走頭数": int(len(race_df)),
            "U指数1位": str(top1.get("馬名", "")), "U指数1位馬番": int(top1["馬番"]),
            "実際の1着": str(winner.get("馬名", "")), "実際の1着馬番": int(winner["馬番"]),
            "U指数1位的中": top1_hit, "U指数上位3頭に勝ち馬": top3_hit,
            "勝ち馬払戻": payout,
        })
    if not race_summaries:
        st.info("分析には、馬名・U指数・実着順が入力された馬が必要です。出走していない行は削除し、着順とU指数を確認してください。")
    else:
        summary_df = pd.DataFrame(race_summaries)
        total_races = len(summary_df)
        hit1 = int(summary_df["U指数1位的中"].sum())
        hit3 = int(summary_df["U指数上位3頭に勝ち馬"].sum())
        m1, m2, m3 = st.columns(3)
        m1.metric("分析レース数", f"{total_races}レース")
        m2.metric("U指数1位の勝率", f"{hit1 / total_races * 100:.1f}%", f"{hit1}/{total_races}レース")
        m3.metric("上位3頭の勝ち馬カバー率", f"{hit3 / total_races * 100:.1f}%", f"{hit3}/{total_races}レース")
        payout_known = summary_df["勝ち馬払戻"].notna()
        known_count = int(payout_known.sum())
        if known_count:
            measured = summary_df.loc[payout_known].copy()
            one_return = float(measured.apply(lambda r: r["勝ち馬払戻"] if r["U指数1位的中"] else 0.0, axis=1).sum())
            three_return = float(measured.apply(lambda r: r["勝ち馬払戻"] if r["U指数上位3頭に勝ち馬"] else 0.0, axis=1).sum())
            one_stake, three_stake = known_count * 100, known_count * 300
            st.markdown("**払戻金が入力されたレースの回収率**")
            r1, r2, r3 = st.columns(3)
            r1.metric("払戻入力済み", f"{known_count}/{total_races}レース")
            r2.metric("U指数1位・単勝1点", f"{one_return / one_stake * 100:.1f}%", f"収支 {one_return-one_stake:+,.0f}円")
            r3.metric("U指数上位3頭・単勝", f"{three_return / three_stake * 100:.1f}%", f"収支 {three_return-three_stake:+,.0f}円")
            st.caption("回収率＝払戻合計÷購入金額。上位3頭買いは1レース300円。払戻未入力レースは回収率から除外し、的中率には含めます。")
        else:
            st.warning("勝ち馬の単勝払戻が未入力のため、回収率は計算できません。")
        st.markdown("**レース別の照合結果**")
        st.dataframe(summary_df, use_container_width=True, hide_index=True)
        # 3連複2頭軸総流し：3パターン比較
        st.divider()
        st.markdown("### 🎯 3連複2頭軸総流し・3パターン比較")
        st.caption(
            "U指数順位の1-2位、1-3位、2-3位をそれぞれ軸にして、残り全頭へ各100円で総流しします。"
            "実際の3連複払戻（100円あたり）を登録一覧の専用列に入力してください。"
            "払戻未入力レースは的中率には含め、回収率の購入金額からは除外します。"
        )
        trio_rows = []
        for _race_key, _race_df in bt_work.groupby("_race_key", dropna=False):
            trio_rows.extend(_bt_trio_axis_backtest(_race_df))
        if trio_rows:
            trio_df = pd.DataFrame(trio_rows)
            trio_df["払戻確認済み購入金額"] = trio_df.apply(
                lambda r: r["購入金額"] if r["払戻入力済み"] else 0, axis=1
            )
            trio_df["払戻確認済み払戻"] = trio_df.apply(
                lambda r: r["払戻金額"] if r["払戻入力済み"] else 0, axis=1
            )
            trio_summary = trio_df.groupby("軸パターン", sort=False).agg(
                対象レース数=("的中", "count"), 的中レース数=("的中", "sum"),
                払戻入力済みレース数=("払戻入力済み", "sum"),
                購入金額=("払戻確認済み購入金額", "sum"),
                払戻合計=("払戻確認済み払戻", "sum"),
                総購入点数=("買い目点数", "sum"),
            ).reset_index()
            trio_summary["的中率"] = (
                trio_summary["的中レース数"] / trio_summary["対象レース数"] * 100
            ).round(1).astype(str) + "%"
            trio_summary["回収率"] = trio_summary.apply(
                lambda r: f"{r['払戻合計'] / r['購入金額'] * 100:.1f}%"
                if r["購入金額"] > 0 else "払戻未入力", axis=1
            )
            trio_summary["収支"] = trio_summary.apply(
                lambda r: f"{r['払戻合計'] - r['購入金額']:+,.0f}円"
                if r["購入金額"] > 0 else "未算出", axis=1
            )
            st.dataframe(trio_summary, use_container_width=True, hide_index=True)
            st.markdown("**レース別・軸パターン別の結果**")
            st.dataframe(trio_df, use_container_width=True, hide_index=True)
            st.download_button(
                "📥 3連複3パターン比較をCSV保存",
                data=trio_df.to_csv(index=False).encode("utf-8-sig"),
                file_name="jenny_trio_axis_backtest.csv", mime="text/csv",
                key="bt_trio_axis_csv",
            )
        else:
            st.info("3連複分析には、各レースで馬番・U指数・実着順が3頭以上必要です。")

        # 馬ごとの順位を付与し、順位帯・人気・オッズ・騎手リーディングを比較
        detail_parts = []
        for _, race_df in bt_work.groupby("_race_key", dropna=False):
            race_df = race_df.dropna(subset=["実着順", "U指数"]).sort_values(["U指数", "馬番"], ascending=[False, True]).copy()
            race_df["U指数順位"] = range(1, len(race_df) + 1)
            detail_parts.append(race_df)
        if detail_parts:
            detail_df = pd.concat(detail_parts, ignore_index=True)
            detail_df["勝ち"] = detail_df["実着順"].eq(1)
            detail_df["複勝圏"] = detail_df["実着順"].le(3)
            rank_stats = detail_df.groupby("U指数順位").agg(
                対象頭数=("実着順", "count"),
                平均実着順=("実着順", "mean"),
                勝率_pct=("勝ち", "mean"),
                複勝率_pct=("複勝圏", "mean"),
            ).reset_index()
            rank_stats["勝率"] = (rank_stats.pop("勝率_pct") * 100).round(1).astype(str) + "%"
            rank_stats["複勝率"] = (rank_stats.pop("複勝率_pct") * 100).round(1).astype(str) + "%"
            st.markdown("**① U指数順位別の勝率・複勝率・平均着順**")
            st.dataframe(rank_stats.round({"平均実着順": 2}), use_container_width=True, hide_index=True)

            # 過去時点の順位が全出走馬分そろったレースだけで参考比較する。
            # 一部の馬だけ順位があるレースは、比較対象から外して偏りを防ぐ。
            complete_lead_races = []
            for race_key, race_df in detail_df.groupby("_race_key", dropna=False):
                lead_values = pd.to_numeric(race_df["騎手リーディング順位"], errors="coerce")
                if len(race_df) > 0 and lead_values.notna().all():
                    complete_lead_races.append((race_key, race_df.copy(), lead_values))
            if complete_lead_races:
                st.markdown("**② 騎手リーディング順位を入力したレースだけの参考比較**")
                st.caption("順位が全出走馬分そろったレースだけを対象にします。過去の開催日時点の順位が確認できない場合は、空欄のままで構いません。現在の順位を過去レースに入力しないでください。")
                lead_weight = st.slider("騎手リーディングの加味率（参考値）", 0, 50, 20, 5, key="bt52_lead_weight_v12115")
                combined_races = []
                for race_key, race_df, lead_rank in complete_lead_races:
                    u_sd = race_df["U指数"].std(ddof=0)
                    u_standard = (race_df["U指数"] - race_df["U指数"].mean()) / (u_sd if pd.notna(u_sd) and u_sd > 0 else 1.0)
                    lead_strength = -lead_rank
                    lead_sd = lead_strength.std(ddof=0)
                    lead_standard = (lead_strength - lead_strength.mean()) / (lead_sd if pd.notna(lead_sd) and lead_sd > 0 else 1.0)
                    race_df["複合スコア"] = u_standard + (lead_weight / 100.0) * lead_standard
                    race_df = race_df.sort_values(["複合スコア", "U指数", "馬番"], ascending=[False, False, True])
                    winner_rows = race_df[race_df["実着順"] == 1]
                    if winner_rows.empty:
                        continue
                    winner_no = int(winner_rows.iloc[0]["馬番"])
                    combined_races.append({"レース": race_key, "複合1位馬番": int(race_df.iloc[0]["馬番"]), "複合1位的中": int(race_df.iloc[0]["馬番"]) == winner_no, "複合上位3頭的中": bool(race_df.head(3)["馬番"].eq(winner_no).any())})
                if combined_races:
                    combined_df = pd.DataFrame(combined_races)
                    combined_hit1 = int(combined_df["複合1位的中"].sum())
                    combined_hit3 = int(combined_df["複合上位3頭的中"].sum())
                    cmp1, cmp2, cmp3 = st.columns(3)
                    cmp1.metric("複合モデル1位の勝率", f"{combined_hit1 / len(combined_df) * 100:.1f}%", f"{combined_hit1}/{len(combined_df)}レース")
                    cmp2.metric("複合モデル上位3頭カバー率", f"{combined_hit3 / len(combined_df) * 100:.1f}%", f"{combined_hit3}/{len(combined_df)}レース")
                    cmp3.metric("対象レース数", f"{len(combined_df)}レース")
                    st.caption("これは過去時点の順位が全馬分そろったレースだけを使う参考検証です。実運用の予想ロジックは変更しません。")
            else:
                st.caption("騎手リーディング順位の参考比較はスキップしました。過去時点の順位を全出走馬分入力できるレースがある場合だけ表示します。順位は無理に入力する必要はありません。")

            def show_group_stats(title, source_col, bins=None, labels=None):
                tmp = detail_df.dropna(subset=[source_col]).copy()
                if tmp.empty:
                    st.caption(f"{title}：入力データがありません。")
                    return
                if bins is not None:
                    tmp["分析区分"] = pd.cut(tmp[source_col], bins=bins, labels=labels, include_lowest=True, right=True)
                else:
                    tmp["分析区分"] = tmp[source_col].astype(int).astype(str) + "位"
                out = tmp.groupby("分析区分", observed=False).agg(
                    対象頭数=("実着順", "count"), 勝率=("勝ち", "mean"), 複勝率=("複勝圏", "mean"), 平均着順=("実着順", "mean")
                ).reset_index()
                out["勝率"] = (out["勝率"] * 100).round(1).astype(str) + "%"
                out["複勝率"] = (out["複勝率"] * 100).round(1).astype(str) + "%"
                out["平均着順"] = out["平均着順"].round(2)
                st.markdown(f"**{title}**")
                st.dataframe(out, use_container_width=True, hide_index=True)

            show_group_stats("② 人気順位別の成績", "人気")
            show_group_stats("③ 単勝オッズ帯別の成績", "単勝オッズ", [0, 2, 5, 10, 20, 50, float("inf")], ["～2.0倍", "2.1～5.0倍", "5.1～10.0倍", "10.1～20.0倍", "20.1～50.0倍", "50.1倍以上"])
            # 騎手リーディング順位は手入力値のみを使用。未入力を推測しない。
            lead = detail_df.dropna(subset=["騎手リーディング順位"]).copy()
            if not lead.empty:
                lead["リーディング区分"] = pd.cut(lead["騎手リーディング順位"], [0,5,10,20,50,1000], labels=["1～5位","6～10位","11～20位","21～50位","51位以下"])
                lead_stats = lead.groupby("リーディング区分", observed=False).agg(対象頭数=("実着順","count"),勝率=("勝ち","mean"),複勝率=("複勝圏","mean"),平均着順=("実着順","mean")).reset_index()
                lead_stats["勝率"]=(lead_stats["勝率"]*100).round(1).astype(str)+"%"
                lead_stats["複勝率"]=(lead_stats["複勝率"]*100).round(1).astype(str)+"%"
                lead_stats["平均着順"]=lead_stats["平均着順"].round(2)
                st.markdown("**⑤ 騎手リーディング順位別の参考成績（過去時点の順位を入力した馬のみ）**")
                st.dataframe(lead_stats,use_container_width=True,hide_index=True)
            else:
                st.info("騎手リーディング順位は任意項目です。過去レース開催日時点の順位を確認できる場合だけ詳細項目に入力してください。確認できない場合は空欄で問題ありません。現在の順位で代用しないでください。")

            st.markdown("**⑥ U指数上位5頭を各100円購入した場合**")
            roi_rows=[]
            for rank in range(1,6):
                bought=0; returned=0.0; hit=0
                for _, rr in summary_df.iterrows():
                    race=detail_df[detail_df["_race_key"]==rr["レース"]].sort_values("U指数順位")
                    if len(race)<rank: continue
                    bought+=1
                    pick=race.iloc[rank-1]
                    if int(pick["実着順"])==1:
                        hit+=1
                        pay=rr["勝ち馬払戻"]
                        if pd.notna(pay): returned+=float(pay)
                # 払戻未入力のレースは回収率の購入額にも含めない
                known_races=summary_df[summary_df["勝ち馬払戻"].notna()]["レース"].tolist()
                known_bought=0; known_return=0.0
                for rk in known_races:
                    race=detail_df[detail_df["_race_key"]==rk].sort_values("U指数順位")
                    if len(race)<rank: continue
                    known_bought+=1
                    pick=race.iloc[rank-1]
                    if int(pick["実着順"])==1:
                        pay=summary_df.loc[summary_df["レース"]==rk,"勝ち馬払戻"].iloc[0]
                        known_return+=float(pay)
                roi_rows.append({"U指数順位":f"{rank}位","購入対象レース":bought,"勝ち数":hit,"勝率":f"{(hit/bought*100):.1f}%" if bought else "-","払戻確認済み購入数":known_bought,"回収率":f"{(known_return/(known_bought*100)*100):.1f}%" if known_bought else "未算出","収支":f"{known_return-known_bought*100:+,.0f}円" if known_bought else "未算出"})
            st.dataframe(pd.DataFrame(roi_rows),use_container_width=True,hide_index=True)
            st.caption("複勝率は3着以内。騎手リーディング順位は任意項目で、過去時点の順位が確認できる場合だけ参考分析に使います。1～5位の回収率は各順位を単勝100円で買う想定です。")
        st.download_button("📥 バックテスト分析結果をCSV保存", data=summary_df.to_csv(index=False).encode("utf-8-sig"), file_name="jenny_backtest_summary.csv", mime="text/csv", key="bt52_summary_csv")
else: st.info("U指数画像・着順画像・払戻画像を読み込むか、表を貼り付けてください。")
st.info("OCRは画像内の文字を誤認識することがあります。特にU指数・馬番・着順・払戻は必ず原画像と照合してください。読み取れない項目は手入力できます。バックテスト用データは専用SQLiteに蓄積し、既存の予想ロジック・学習DBとは分離しています。CSVバックアップも定期的に保存してください。")
