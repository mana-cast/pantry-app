"""
Flet版 パントリー在庫管理アプリ (Android APK対応)
- 在庫一覧 / 入庫 / 出庫 / 買い物リスト / 入出庫履歴
- 誤操作防止の「数量調整」専用ダイアログ付き（複数JAN個別調整対応）
- SUPABASE_URL / SUPABASE_KEY を設定するだけで Supabase クラウドDB と連携
"""

from datetime import datetime
import json
from pathlib import Path
from typing import Optional
import urllib.parse
import flet as ft

# Supabase 連携用ライブラリ（未インストールでもローカルモードで起動可能）
try:
    from supabase import create_client, Client
    SUPABASE_AVAILABLE = True
except Exception:
    SUPABASE_AVAILABLE = False
    Client = object

# ==========================================
# Supabase 接続設定（後からここを書き換えるだけ！）
# ==========================================
SUPABASE_URL = ""  # 例: "https://yutlblyrbtakxptllxkb.supabase.co"
SUPABASE_KEY = ""  # 例: "eyJhbGciOiJIUzI1NiIsInR5cCI6..."


# ==========================================
# 端末内設定保存ヘルパー（Flet 0.x / 1.x 両対応）
# ==========================================
SETTINGS_FILE = Path.home() / ".pantry_app_settings.json"


def load_local_settings() -> dict:
    try:
        if SETTINGS_FILE.exists():
            return json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    except Exception:
        pass
    return {}


def save_local_settings(data: dict) -> None:
    try:
        SETTINGS_FILE.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


# Flet 1.x では ElevatedButton が Button に名称変更されたための互換ヘルパー
ElevatedBtn = getattr(ft, "Button", getattr(ft, "ElevatedButton", None))

# WebView内で動かすバーコードスキャナーHTML (html5-qrcode)
BARCODE_SCANNER_HTML = """<!DOCTYPE html>
<html lang="ja">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0, user-scalable=no" />
  <script src="https://unpkg.com/html5-qrcode"></script>
  <style>
    body { margin: 0; font-family: sans-serif; background: #111; color: #fff; text-align: center; }
    #reader { width: 100%; max-width: 360px; margin: 12px auto; }
    #msg { font-size: 13px; color: #d1d5db; padding: 8px; }
  </style>
</head>
<body>
  <div id="reader"></div>
  <div id="msg">バーコードをかざしてください...</div>
  <script>
    const qr = new Html5Qrcode("reader");
    qr.start(
      { facingMode: "environment" },
      { fps: 10, qrbox: { width: 220, height: 120 } },
      (decodedText) => {
        document.getElementById("msg").textContent = "読み取り成功: " + decodedText;
        qr.stop().catch(() => {});
        // 読み取ったJANコードをURLスキーム/タイトルでアプリ側へ通知
        window.location.href = "pantry://scan?jan=" + encodeURIComponent(decodedText);
      },
      () => {}
    ).catch((err) => {
      document.getElementById("msg").textContent = "カメラを起動できませんでした: " + err;
    });
  </script>
</body>
</html>
"""


def create_supabase_client() -> Optional["Client"]:
    """URLとKEYが設定されていれば Supabase クライアントを返す。"""
    if not SUPABASE_AVAILABLE or not SUPABASE_URL.strip() or not SUPABASE_KEY.strip():
        return None
    try:
        return create_client(SUPABASE_URL.strip(), SUPABASE_KEY.strip())
    except Exception:
        return None


# ==========================================
# データ管理クラス（Supabase / ローカル 自動切替）
# ==========================================
class PantryStore:
    def __init__(self) -> None:
        self.sb = create_supabase_client()
        self.use_supabase = self.sb is not None

        # ローカル動作確認用の初期サンプルデータ
        self.products: list[dict] = [
            {"JAN_CODE": "4902105281772", "HINMEI": "カップ麺", "KOSUU": 1, "MIN_KOSUU": 0, "UPDATED_AT": "2024/10/13 12:00"},
            {"JAN_CODE": "4902885011286", "HINMEI": "カップ麺", "KOSUU": 1, "MIN_KOSUU": 0, "UPDATED_AT": "2024/10/13 12:00"},
            {"JAN_CODE": "4902105286326", "HINMEI": "カップ麺", "KOSUU": 1, "MIN_KOSUU": 0, "UPDATED_AT": "2024/10/13 12:00"},
            {"JAN_CODE": "4902757137403", "HINMEI": "ちびさく", "KOSUU": 1, "MIN_KOSUU": 0, "UPDATED_AT": "2024/10/13 12:00"},
            {"JAN_CODE": "4901422153205", "HINMEI": "サランラップ", "KOSUU": 1, "MIN_KOSUU": 0, "UPDATED_AT": "2024/10/13 12:00"},
            {"JAN_CODE": "4589998964793", "HINMEI": "アルミホイル", "KOSUU": 1, "MIN_KOSUU": 0, "UPDATED_AT": "2024/10/13 12:00"},
        ]
        self.inbound: list[dict] = [
            {"ID": 1, "JAN_CODE": "4902105281772", "HINMEI": "カップ麺", "KOSUU": 1, "DATE": "2024/10/13"},
            {"ID": 2, "JAN_CODE": "4902885011286", "HINMEI": "カップ麺", "KOSUU": 1, "DATE": "2024/10/13"},
        ]
        self.outbound: list[dict] = []
        self.memos: list[dict] = [
            {"ID": 1, "ITEM_NAME": "牛乳", "KOSUU": 1, "NOTE": "", "IS_DONE": 0, "CREATED_AT": "2024/10/13"}
        ]
        self._next_id = 10

    def _now_str(self) -> str:
        return datetime.now().strftime("%Y/%m/%d %H:%M")

    def _today_str(self) -> str:
        return datetime.now().strftime("%Y/%m/%d")

    def configure_supabase(self, url: str, key: str) -> tuple[bool, str]:
        """実行時に Supabase 接続情報を設定・切り替えする。"""
        clean_url = url.strip()
        clean_key = key.strip()
        if not clean_url or not clean_key:
            self.sb = None
            self.use_supabase = False
            return True, "ローカルモードに切り替えました。"
        if not SUPABASE_AVAILABLE:
            return False, "supabase ライブラリがインストールされていません。"
        try:
            client = create_client(clean_url, clean_key)
            client.table("products").select("JAN_CODE").limit(1).execute()
            self.sb = client
            self.use_supabase = True
            return True, "Supabase に接続しました！"
        except Exception as e:
            return False, f"接続に失敗しました: {e}"

    def get_products(self) -> list[dict]:
        if self.use_supabase and self.sb:
            res = self.sb.table("products").select("*").execute()
            return sorted(res.data or [], key=lambda x: str(x.get("HINMEI", "")))
        return sorted(self.products, key=lambda x: x["HINMEI"])

    def find_product(self, jan_code: str) -> Optional[dict]:
        jan = jan_code.strip()
        if not jan:
            return None
        if self.use_supabase and self.sb:
            res = self.sb.table("products").select("*").eq("JAN_CODE", jan).execute()
            return res.data[0] if res.data else None
        for p in self.products:
            if p["JAN_CODE"] == jan:
                return p
        return None

    def record_inbound(self, jan_code: str, hinmei: str, kosuu: int, date_str: str) -> None:
        jan = jan_code.strip()
        name = hinmei.strip()
        qty = max(1, int(kosuu))
        now_s = self._now_str()

        if self.use_supabase and self.sb:
            self.sb.table("inbound").insert({
                "JAN_CODE": jan,
                "HINMEI": name,
                "KOSUU": qty,
                "DATE": date_str,
            }).execute()
            existing = self.find_product(jan)
            if existing:
                self.sb.table("products").update({
                    "HINMEI": name,
                    "KOSUU": int(existing["KOSUU"]) + qty,
                    "UPDATED_AT": now_s,
                }).eq("JAN_CODE", jan).execute()
            else:
                self.sb.table("products").insert({
                    "JAN_CODE": jan,
                    "HINMEI": name,
                    "KOSUU": qty,
                    "MIN_KOSUU": 0,
                    "UPDATED_AT": now_s,
                }).execute()
            return

        self._next_id += 1
        self.inbound.insert(0, {"ID": self._next_id, "JAN_CODE": jan, "HINMEI": name, "KOSUU": qty, "DATE": date_str})
        existing = self.find_product(jan)
        if existing:
            existing["HINMEI"] = name
            existing["KOSUU"] += qty
            existing["UPDATED_AT"] = now_s
        else:
            self.products.append({
                "JAN_CODE": jan,
                "HINMEI": name,
                "KOSUU": qty,
                "MIN_KOSUU": 0,
                "UPDATED_AT": now_s,
            })

    def record_outbound(self, jan_code: str, kosuu: int, date_str: str) -> tuple[bool, str]:
        jan = jan_code.strip()
        qty = max(1, int(kosuu))
        product = self.find_product(jan)
        if not product:
            return False, f"JANコード「{jan}」は登録されていません。"
        current = int(product["KOSUU"])
        name = str(product["HINMEI"])
        if qty > current:
            return False, f"「{name}」の在庫が不足しています（現在庫: {current}個）。"

        new_qty = current - qty
        now_s = self._now_str()

        if self.use_supabase and self.sb:
            self.sb.table("outbound").insert({
                "JAN_CODE": jan,
                "HINMEI": name,
                "KOSUU": qty,
                "DATE": date_str,
            }).execute()
            self.sb.table("products").update({
                "KOSUU": new_qty,
                "UPDATED_AT": now_s,
            }).eq("JAN_CODE", jan).execute()
            return True, f"「{name}」を {qty} 個出庫しました（残り: {new_qty}個）。"

        self._next_id += 1
        self.outbound.insert(0, {"ID": self._next_id, "JAN_CODE": jan, "HINMEI": name, "KOSUU": qty, "DATE": date_str})
        product["KOSUU"] = new_qty
        product["UPDATED_AT"] = now_s
        return True, f"「{name}」を {qty} 個出庫しました（残り: {new_qty}個）。"

    def update_quantity(self, jan_code: str, new_qty: int, new_min_qty: Optional[int] = None) -> None:
        qty = max(0, int(new_qty))
        now_s = self._now_str()
        update_data = {"KOSUU": qty, "UPDATED_AT": now_s}
        if new_min_qty is not None:
            # -1 は「買い物リストに自動表示しない」
            update_data["MIN_KOSUU"] = -1 if int(new_min_qty) < 0 else int(new_min_qty)
        if self.use_supabase and self.sb:
            self.sb.table("products").update(update_data).eq("JAN_CODE", jan_code).execute()
            return
        product = self.find_product(jan_code)
        if product:
            product["KOSUU"] = qty
            if new_min_qty is not None:
                product["MIN_KOSUU"] = update_data["MIN_KOSUU"]
            product["UPDATED_AT"] = now_s

    def delete_product(self, jan_code: str) -> None:
        """在庫0のJANコードを非表示（productsテーブルから削除）にする。"""
        if self.use_supabase and self.sb:
            self.sb.table("products").delete().eq("JAN_CODE", jan_code).execute()
            return
        self.products = [p for p in self.products if str(p.get("JAN_CODE", "")) != jan_code]

    def get_inbound(self) -> list[dict]:
        if self.use_supabase and self.sb:
            res = self.sb.table("inbound").select("*").execute()
            return sorted(res.data or [], key=lambda x: int(x.get("ID", 0)), reverse=True)
        return self.inbound

    def get_outbound(self) -> list[dict]:
        if self.use_supabase and self.sb:
            res = self.sb.table("outbound").select("*").execute()
            return sorted(res.data or [], key=lambda x: int(x.get("ID", 0)), reverse=True)
        return self.outbound

    def get_memos(self) -> list[dict]:
        if self.use_supabase and self.sb:
            res = self.sb.table("shopping_memo").select("*").execute()
            return sorted(res.data or [], key=lambda x: (int(x.get("IS_DONE", 0)), -int(x.get("ID", 0))))
        return sorted(self.memos, key=lambda x: (x["IS_DONE"], -x["ID"]))

    def add_memo(self, item_name: str, kosuu: int = 1) -> None:
        name = item_name.strip()
        if not name:
            return
        qty = max(1, int(kosuu))
        if self.use_supabase and self.sb:
            self.sb.table("shopping_memo").insert({
                "ITEM_NAME": name,
                "KOSUU": qty,
                "NOTE": "",
                "IS_DONE": 0,
                "CREATED_AT": self._today_str(),
            }).execute()
            return
        self._next_id += 1
        self.memos.insert(0, {"ID": self._next_id, "ITEM_NAME": name, "KOSUU": qty, "NOTE": "", "IS_DONE": 0, "CREATED_AT": self._today_str()})

    def toggle_memo(self, memo_id: int, is_done: bool) -> None:
        if self.use_supabase and self.sb:
            self.sb.table("shopping_memo").update({"IS_DONE": 1 if is_done else 0}).eq("ID", memo_id).execute()
            return
        for m in self.memos:
            if m["ID"] == memo_id:
                m["IS_DONE"] = 1 if is_done else 0
                break

    def delete_memo(self, memo_id: int) -> None:
        if self.use_supabase and self.sb:
            self.sb.table("shopping_memo").delete().eq("ID", memo_id).execute()
            return
        self.memos = [m for m in self.memos if m["ID"] != memo_id]


# ==========================================
# Flet UI メインアプリ
# ==========================================
def main(page: ft.Page) -> None:
    page.title = "パントリー在庫管理"
    page.theme_mode = ft.ThemeMode.LIGHT
    page.padding = 0
    page.bgcolor = ft.Colors.GREY_50

    store = PantryStore()
    current_tab = 0
    content_area = ft.Container(expand=True, padding=16)

    # Flet 1.x 対応: client_storage を使わずにローカルJSONファイルから読み込み
    local_cfg = load_local_settings()
    saved_url = local_cfg.get("supabase_url") or SUPABASE_URL
    saved_key = local_cfg.get("supabase_key") or SUPABASE_KEY
    if saved_url and saved_key and not store.use_supabase:
        store.configure_supabase(str(saved_url), str(saved_key))

    def show_snack(message: str, is_error: bool = False) -> None:
        snack = ft.SnackBar(
            content=ft.Text(message, color=ft.Colors.WHITE),
            bgcolor=ft.Colors.RED_600 if is_error else ft.Colors.GREEN_700,
        )
        page.overlay.append(snack)
        snack.open = True
        page.update()

    status_badge_text = ft.Text(
        "⚡ Supabase" if store.use_supabase else "💻 ローカル",
        size=11,
        color=ft.Colors.WHITE,
        weight=ft.FontWeight.BOLD,
    )
    status_badge = ft.Container(
        content=status_badge_text,
        bgcolor=ft.Colors.GREEN_600 if store.use_supabase else ft.Colors.BLUE_GREY_500,
        padding=ft.Padding.symmetric(horizontal=12, vertical=6) if hasattr(ft, "Padding") else ft.padding.symmetric(horizontal=12, vertical=6),
        border_radius=14,
        margin=ft.Margin.only(right=12) if hasattr(ft, "Margin") else ft.margin.only(right=12),
        ink=True,
    )

    def refresh_status_badge() -> None:
        status_badge_text.value = "⚡ Supabase" if store.use_supabase else "💻 ローカル"
        status_badge.bgcolor = ft.Colors.GREEN_600 if store.use_supabase else ft.Colors.BLUE_GREY_500

    def open_supabase_settings(_e=None) -> None:
        cfg = load_local_settings()
        cur_url = cfg.get("supabase_url") or SUPABASE_URL
        cur_key = cfg.get("supabase_key") or SUPABASE_KEY
        url_field = ft.TextField(
            label="Project URL",
            hint_text="https://xxxx.supabase.co",
            value=str(cur_url) if cur_url else "",
            border_radius=12,
        )
        key_field = ft.TextField(
            label="anon public key",
            value=str(cur_key) if cur_key else "",
            password=True,
            can_reveal_password=True,
            border_radius=12,
        )

        def close_dlg(_ev=None) -> None:
            dlg.open = False
            page.update()

        def save_and_connect(_ev) -> None:
            u = (url_field.value or "").strip()
            k = (key_field.value or "").strip()
            if not u or not k:
                show_snack("URLとキーの両方を入力してください", is_error=True)
                return
            ok, msg = store.configure_supabase(u, k)
            if ok:
                save_local_settings({"supabase_url": u, "supabase_key": k})
                refresh_status_badge()
                dlg.open = False
                render_tab()
            show_snack(msg, is_error=not ok)

        def disconnect_to_local(_ev) -> None:
            store.configure_supabase("", "")
            save_local_settings({})
            refresh_status_badge()
            dlg.open = False
            render_tab()
            show_snack("ローカルモードに切り替えました")

        dlg = ft.AlertDialog(
            modal=True,
            title=ft.Text("⚡ Supabase 接続設定"),
            content=ft.Column(
                tight=True,
                spacing=10,
                controls=[
                    ft.Text("SupabaseのProject URLとanon public keyを入力してください。端末内に保存されます。", size=12, color=ft.Colors.GREY_700),
                    url_field,
                    key_field,
                ],
            ),
            actions=[
                ft.TextButton("ローカルに戻す", on_click=disconnect_to_local),
                ft.TextButton("閉じる", on_click=close_dlg),
                ElevatedBtn(
                    "接続して保存",
                    bgcolor=ft.Colors.GREEN_600,
                    color=ft.Colors.WHITE,
                    on_click=save_and_connect,
                ),
            ],
        )
        page.overlay.append(dlg)
        dlg.open = True
        page.update()

    status_badge.on_click = open_supabase_settings
    refresh_status_badge()

    page.appbar = ft.AppBar(
        title=ft.Text("🥫 パントリー在庫管理", weight=ft.FontWeight.BOLD),
        bgcolor=ft.Colors.WHITE,
        actions=[status_badge],
    )

    # ------------------------------------------
    # カメラ（WebView）バーコード読み取り共通ダイアログ
    # ------------------------------------------
    def open_camera_scanner(on_detected) -> None:
        if not hasattr(ft, "WebView"):
            show_snack("このビルド環境はWebViewカメラ非対応です。JANコードを手入力してください。", is_error=True)
            return

        data_url = "data:text/html;charset=utf-8," + urllib.parse.quote(BARCODE_SCANNER_HTML)
        manual_jan = ft.TextField(label="読み取ったJANコード（自動/手入力）", border_radius=10)

        def close_scan(_ev=None) -> None:
            dlg.open = False
            page.update()

        def apply_jan(_ev=None) -> None:
            val = (manual_jan.value or "").strip()
            if not val:
                show_snack("JANコードを入力またはスキャンしてください", is_error=True)
                return
            dlg.open = False
            on_detected(val)
            page.update()

        def on_url_change(e) -> None:
            url = str(getattr(e, "url", "") or getattr(e, "data", "") or "")
            if url.startswith("pantry://scan?jan="):
                jan_val = urllib.parse.unquote(url.split("jan=", 1)[1])
                dlg.open = False
                on_detected(jan_val)
                page.update()

        wv = ft.WebView(
            url=data_url,
            expand=True,
            height=300,
            on_url_change=on_url_change,
        )

        dlg = ft.AlertDialog(
            modal=True,
            title=ft.Text("📷 バーコードを読み取る"),
            content=ft.Column(
                tight=True,
                spacing=8,
                width=320,
                controls=[
                    ft.Container(content=wv, height=300, border_radius=12, bgcolor=ft.Colors.BLACK),
                    manual_jan,
                ],
            ),
            actions=[
                ft.TextButton("閉じる", on_click=close_scan),
                ElevatedBtn("このJANを反映", bgcolor=ft.Colors.GREEN_600, color=ft.Colors.WHITE, on_click=apply_jan),
            ],
        )
        page.overlay.append(dlg)
        dlg.open = True
        page.update()

    # ------------------------------------------
    # タブ1: 在庫一覧（品名単位でユニーク集計）
    # ------------------------------------------
    def build_inventory_view() -> ft.Control:
        search_field = ft.TextField(
            hint_text="🔍 品名・JANコードで検索",
            border_radius=12,
            bgcolor=ft.Colors.WHITE,
        )
        list_col = ft.Column(spacing=10)

        def refresh_list(_e=None) -> None:
            q = (search_field.value or "").strip().lower()
            products = store.get_products()
            filtered = [
                p for p in products
                if q in str(p.get("HINMEI", "")).lower() or q in str(p.get("JAN_CODE", ""))
            ]

            grouped: dict[str, dict] = {}
            for p in filtered:
                name = str(p.get("HINMEI", ""))
                p_min = int(p.get("MIN_KOSUU", 0) or 0)
                if name not in grouped:
                    grouped[name] = {
                        "HINMEI": name,
                        "TOTAL_QTY": 0,
                        "MIN_KOSUU": p_min,
                        "ITEMS": [],
                    }
                grouped[name]["TOTAL_QTY"] += int(p.get("KOSUU", 0))
                if p_min < 0 or grouped[name]["MIN_KOSUU"] < 0:
                    grouped[name]["MIN_KOSUU"] = -1
                else:
                    grouped[name]["MIN_KOSUU"] = max(grouped[name]["MIN_KOSUU"], p_min)
                grouped[name]["ITEMS"].append(p)

            list_col.controls.clear()
            for g in grouped.values():
                is_ignored = g["MIN_KOSUU"] < 0
                is_low = (not is_ignored) and g["TOTAL_QTY"] <= g["MIN_KOSUU"]
                jan_label = f"JAN: {len(g['ITEMS'])}種類" if len(g["ITEMS"]) > 1 else str(g["ITEMS"][0].get("JAN_CODE", ""))
                min_badge = "自動通知: OFF" if is_ignored else f"基準: {g['MIN_KOSUU']}以下"

                def make_adjust_handler(target_name: str, target_items: list[dict], current_min_qty: int):
                    def open_adj(_ev) -> None:
                        is_ign = current_min_qty < 0
                        jan_fields: list[tuple[str, ft.TextField]] = []
                        jan_rows_col = ft.Column(spacing=6, tight=True)
                        deleted_jans: list[str] = []
                        draft_items = [{"JAN_CODE": str(it.get("JAN_CODE", "")), "KOSUU": int(it.get("KOSUU", 0))} for it in target_items]

                        def render_jan_rows() -> None:
                            jan_fields.clear()
                            jan_rows_col.controls.clear()
                            for item in list(draft_items):
                                jcode = item["JAN_CODE"]
                                jqty = item["KOSUU"]
                                q_field = ft.TextField(
                                    value=str(jqty),
                                    width=56,
                                    text_align=ft.TextAlign.CENTER,
                                    keyboard_type=ft.KeyboardType.NUMBER,
                                    border_radius=8,
                                    dense=True,
                                )
                                jan_fields.append((jcode, q_field))

                                def make_step(item_ref: dict, delta: int):
                                    def _step(_ev2) -> None:
                                        item_ref["KOSUU"] = max(0, int(item_ref["KOSUU"]) + delta)
                                        render_jan_rows()
                                        page.update()
                                    return _step

                                def make_remove(item_ref: dict):
                                    def _remove(_ev2) -> None:
                                        if int(item_ref["KOSUU"]) > 0:
                                            return
                                        deleted_jans.append(item_ref["JAN_CODE"])
                                        draft_items.remove(item_ref)
                                        render_jan_rows()
                                        page.update()
                                    return _remove

                                remove_btn = (
                                    ft.IconButton(
                                        ft.Icons.CLOSE,
                                        icon_size=18,
                                        icon_color=ft.Colors.RED_500,
                                        tooltip="在庫0のJANコードを非表示にする",
                                        on_click=make_remove(item),
                                    )
                                    if jqty == 0
                                    else ft.Container(width=34)
                                )

                                jan_rows_col.controls.append(
                                    ft.Row(
                                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                        controls=[
                                            remove_btn,
                                            ft.Text(jcode, size=11, color=ft.Colors.GREY_700, expand=True),
                                            ft.IconButton(ft.Icons.REMOVE_CIRCLE_OUTLINE, icon_size=20, on_click=make_step(item, -1)),
                                            q_field,
                                            ft.IconButton(ft.Icons.ADD_CIRCLE_OUTLINE, icon_size=20, on_click=make_step(item, 1)),
                                        ],
                                    )
                                )

                        render_jan_rows()

                        min_qty_field = ft.TextField(
                            label="基準在庫（品名全体の合計）",
                            value="0" if is_ign else str(current_min_qty),
                            keyboard_type=ft.KeyboardType.NUMBER,
                            border_radius=10,
                            disabled=is_ign,
                        )
                        ignore_cb = ft.Checkbox(
                            label="買い物リストに自動表示しない（通知OFF）",
                            value=is_ign,
                        )

                        def on_ignore_change(_ev2) -> None:
                            min_qty_field.disabled = bool(ignore_cb.value)
                            page.update()

                        ignore_cb.on_change = on_ignore_change

                        def save_adj(_ev2) -> None:
                            try:
                                next_min_qty = -1 if ignore_cb.value else max(0, int(min_qty_field.value or "0"))
                                updates = [(jc, max(0, int(qf.value or "0"))) for jc, qf in jan_fields]
                            except ValueError:
                                show_snack("有効な数値を入力してください", is_error=True)
                                return

                            for dj in deleted_jans:
                                store.delete_product(dj)

                            for jc, nq in updates:
                                store.update_quantity(jc, nq, next_min_qty)

                            dlg.open = False
                            refresh_list()
                            total = sum(nq for _, nq in updates)
                            msg = f"「{target_name}」を保存しました（合計: {total}個 / 通知OFF）" if ignore_cb.value else f"「{target_name}」を保存しました（合計: {total}個 / 基準: {next_min_qty}）"
                            show_snack(msg)

                        def close_adj(_ev2) -> None:
                            dlg.open = False
                            page.update()

                        dlg = ft.AlertDialog(
                            modal=True,
                            title=ft.Text(f"✏️ {target_name} の数量調整"),
                            content=ft.Column(
                                tight=True,
                                scroll=ft.ScrollMode.AUTO,
                                spacing=8,
                                controls=[
                                    ft.Text("JANコードごとに個数を調整できます（在庫0は✕で非表示）", size=11, color=ft.Colors.GREY_600),
                                    jan_rows_col,
                                    ft.Divider(),
                                    min_qty_field,
                                    ignore_cb,
                                ],
                            ),
                            actions=[
                                ft.TextButton("キャンセル", on_click=close_adj),
                                ElevatedBtn("すべて保存", bgcolor=ft.Colors.GREEN_600, color=ft.Colors.WHITE, on_click=save_adj),
                            ],
                        )
                        page.overlay.append(dlg)
                        dlg.open = True
                        page.update()
                    return open_adj

                list_col.controls.append(
                    ft.Container(
                        bgcolor=ft.Colors.WHITE,
                        border_radius=16,
                        padding=14,
                        border=ft.Border.all(1, ft.Colors.GREY_200) if hasattr(ft, "Border") else ft.border.all(1, ft.Colors.GREY_200),
                        content=ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            controls=[
                                ft.Column(
                                    spacing=2,
                                    expand=True,
                                    controls=[
                                        ft.Text(g["HINMEI"], size=16, weight=ft.FontWeight.BOLD),
                                        ft.Text(jan_label, size=11, color=ft.Colors.GREY_600),
                                        ft.Text(
                                            f"在庫: {g['TOTAL_QTY']} 個（{min_badge}）",
                                            size=14,
                                            weight=ft.FontWeight.BOLD,
                                            color=ft.Colors.RED_600 if is_low else ft.Colors.GREEN_700,
                                        ),
                                    ],
                                ),
                                ft.OutlinedButton(
                                    "数量調整",
                                    on_click=make_adjust_handler(g["HINMEI"], g["ITEMS"], g["MIN_KOSUU"]),
                                ),
                            ],
                        ),
                    )
                )
            page.update()

        search_field.on_change = refresh_list
        refresh_list()
        return ft.Column(
            scroll=ft.ScrollMode.AUTO,
            spacing=12,
            controls=[search_field, list_col],
        )

    # ------------------------------------------
    # タブ2: 入庫（登録）
    # ------------------------------------------
    def build_inbound_view() -> ft.Control:
        in_jan = ft.TextField(label="JANコード", border_radius=12, bgcolor=ft.Colors.WHITE)
        in_name = ft.TextField(label="品名", hint_text="例: シャンプー", border_radius=12, bgcolor=ft.Colors.WHITE)
        in_qty = ft.TextField(label="入庫個数", value="1", keyboard_type=ft.KeyboardType.NUMBER, border_radius=12, bgcolor=ft.Colors.WHITE)
        in_date = ft.TextField(label="入庫日", value=store._today_str(), border_radius=12, bgcolor=ft.Colors.WHITE)

        def on_jan_change(_e=None) -> None:
            found = store.find_product(in_jan.value or "")
            if found and not (in_name.value or "").strip():
                in_name.value = str(found["HINMEI"])
                page.update()

        in_jan.on_change = on_jan_change

        def on_scan_inbound(jan_code: str) -> None:
            in_jan.value = jan_code
            on_jan_change()
            show_snack(f"JANコード「{jan_code}」を読み取りました")

        def submit_inbound(_e) -> None:
            jan = (in_jan.value or "").strip()
            name = (in_name.value or "").strip()
            if not jan or not name:
                show_snack("JANコードと品名を入力してください", is_error=True)
                return
            try:
                qty = max(1, int(in_qty.value or "1"))
            except ValueError:
                show_snack("有効な個数を入力してください", is_error=True)
                return
            store.record_inbound(jan, name, qty, (in_date.value or store._today_str()).strip())
            in_jan.value = ""
            in_name.value = ""
            in_qty.value = "1"
            show_snack(f"「{name}」を {qty} 個入庫しました")
            page.update()

        return ft.Column(
            scroll=ft.ScrollMode.AUTO,
            spacing=14,
            controls=[
                ft.Text("📥 入庫（登録）", size=20, weight=ft.FontWeight.BOLD),
                ElevatedBtn(
                    "📷 カメラでJANコードを読み取る",
                    bgcolor=ft.Colors.BLUE_GREY_800,
                    color=ft.Colors.WHITE,
                    height=44,
                    width=float("inf"),
                    on_click=lambda _: open_camera_scanner(on_scan_inbound),
                ),
                in_jan,
                in_name,
                in_qty,
                in_date,
                ElevatedBtn(
                    "入庫登録する",
                    icon=ft.Icons.ADD,
                    bgcolor=ft.Colors.GREEN_600,
                    color=ft.Colors.WHITE,
                    height=48,
                    width=float("inf"),
                    on_click=submit_inbound,
                ),
            ],
        )

    # ------------------------------------------
    # タブ3: 出庫（取り出し）
    # ------------------------------------------
    def build_outbound_view() -> ft.Control:
        out_jan = ft.TextField(label="JANコード", border_radius=12, bgcolor=ft.Colors.WHITE)
        out_info = ft.Text("", size=13, color=ft.Colors.GREY_700)
        out_qty = ft.TextField(label="取り出す個数", value="1", keyboard_type=ft.KeyboardType.NUMBER, border_radius=12, bgcolor=ft.Colors.WHITE)
        out_date = ft.TextField(label="出庫日", value=store._today_str(), border_radius=12, bgcolor=ft.Colors.WHITE)

        def on_jan_change(_e=None) -> None:
            found = store.find_product(out_jan.value or "")
            if found:
                out_info.value = f"対象商品: {found['HINMEI']}（現在庫: {found['KOSUU']} 個）"
                out_info.color = ft.Colors.GREEN_700
            elif (out_jan.value or "").strip():
                out_info.value = "未登録のJANコードです"
                out_info.color = ft.Colors.RED_600
            else:
                out_info.value = ""
            page.update()

        out_jan.on_change = on_jan_change

        def on_scan_outbound(jan_code: str) -> None:
            out_jan.value = jan_code
            on_jan_change()
            show_snack(f"JANコード「{jan_code}」を読み取りました")

        def submit_outbound(_e) -> None:
            jan = (out_jan.value or "").strip()
            if not jan:
                show_snack("JANコードを入力してください", is_error=True)
                return
            try:
                qty = max(1, int(out_qty.value or "1"))
            except ValueError:
                show_snack("有効な個数を入力してください", is_error=True)
                return
            ok, msg = store.record_outbound(jan, qty, (out_date.value or store._today_str()).strip())
            show_snack(msg, is_error=not ok)
            if ok:
                out_jan.value = ""
                out_qty.value = "1"
                out_info.value = ""
                page.update()

        return ft.Column(
            scroll=ft.ScrollMode.AUTO,
            spacing=14,
            controls=[
                ft.Text("📤 出庫（取り出し）", size=20, weight=ft.FontWeight.BOLD),
                ElevatedBtn(
                    "📷 カメラでJANコードを読み取る",
                    bgcolor=ft.Colors.BLUE_GREY_800,
                    color=ft.Colors.WHITE,
                    height=44,
                    width=float("inf"),
                    on_click=lambda _: open_camera_scanner(on_scan_outbound),
                ),
                out_jan,
                out_info,
                out_qty,
                out_date,
                ElevatedBtn(
                    "出庫（在庫から差し引く）",
                    icon=ft.Icons.REMOVE,
                    bgcolor=ft.Colors.ORANGE_600,
                    color=ft.Colors.WHITE,
                    height=48,
                    width=float("inf"),
                    on_click=submit_outbound,
                ),
            ],
        )

    # ------------------------------------------
    # タブ4: 買い物リスト
    # ------------------------------------------
    def build_shopping_view() -> ft.Control:
        grouped: dict[str, dict] = {}
        for p in store.get_products():
            name = str(p.get("HINMEI", ""))
            p_min = int(p.get("MIN_KOSUU", 0) or 0)
            if name not in grouped:
                grouped[name] = {"HINMEI": name, "TOTAL_QTY": 0, "MIN_KOSUU": p_min}
            grouped[name]["TOTAL_QTY"] += int(p.get("KOSUU", 0))
            if p_min < 0 or grouped[name]["MIN_KOSUU"] < 0:
                grouped[name]["MIN_KOSUU"] = -1
            else:
                grouped[name]["MIN_KOSUU"] = max(grouped[name]["MIN_KOSUU"], p_min)

        # MIN_KOSUU が -1（自動表示OFF）の商品は除外
        low_items = [g for g in grouped.values() if g["MIN_KOSUU"] >= 0 and g["TOTAL_QTY"] <= g["MIN_KOSUU"]]
        memo_input = ft.TextField(label="買いたいもの", expand=True, border_radius=12, bgcolor=ft.Colors.WHITE)
        current_memos = store.get_memos()
        active_memo_names = {str(m["ITEM_NAME"]) for m in current_memos if not bool(m.get("IS_DONE", 0))}

        def add_memo_click(_e) -> None:
            name = (memo_input.value or "").strip()
            if not name:
                return
            store.add_memo(name, 1)
            memo_input.value = ""
            render_tab()

        def make_copy_handler(item_name: str):
            def _copy(_e) -> None:
                store.add_memo(item_name, 1)
                show_snack(f"「{item_name}」を買い物メモに追加しました")
                render_tab()
            return _copy

        low_controls = (
            [
                ft.ListTile(
                    leading=ft.Icon(ft.Icons.WARNING_AMBER, color=ft.Colors.RED_600),
                    title=ft.Text(str(g["HINMEI"]), weight=ft.FontWeight.BOLD),
                    subtitle=ft.Text(f"残り {g['TOTAL_QTY']} 個 / 基準 {g['MIN_KOSUU']}"),
                    trailing=(
                        ft.Text("追加済", size=12, color=ft.Colors.GREY_500)
                        if str(g["HINMEI"]) in active_memo_names
                        else ft.OutlinedButton("＋ メモに追加", on_click=make_copy_handler(str(g["HINMEI"])))
                    ),
                )
                for g in low_items
            ]
            if low_items
            else [ft.Text("現在、補充が必要な在庫切れ商品はありません 🎉", color=ft.Colors.GREEN_700)]
        )

        memo_controls = []
        for m in current_memos:
            done = bool(m.get("IS_DONE", 0))
            memo_controls.append(
                ft.Row(
                    controls=[
                        ft.Checkbox(
                            label=f"{m['ITEM_NAME']} × {m['KOSUU']}",
                            value=done,
                            expand=True,
                            on_change=lambda e, mid=m["ID"]: (store.toggle_memo(mid, bool(e.control.value)), render_tab()),
                        ),
                        ft.IconButton(
                            ft.Icons.DELETE_OUTLINE,
                            icon_color=ft.Colors.RED_400,
                            on_click=lambda _, mid=m["ID"]: (store.delete_memo(mid), render_tab()),
                        ),
                    ]
                )
            )

        return ft.Column(
            scroll=ft.ScrollMode.AUTO,
            spacing=12,
            controls=[
                ft.Text("🛒 買い物リスト", size=20, weight=ft.FontWeight.BOLD),
                ft.Text("在庫少の商品（自動）", weight=ft.FontWeight.BOLD),
                *low_controls,
                ft.Divider(),
                ft.Text("買い物メモ", weight=ft.FontWeight.BOLD),
                ft.Row(controls=[memo_input, ElevatedBtn("追加", on_click=add_memo_click)]),
                *memo_controls,
            ],
        )

    # ------------------------------------------
    # タブ5: 入出庫履歴
    # ------------------------------------------
    def build_history_view() -> ft.Control:
        in_rows = [
            ft.ListTile(
                title=ft.Text(f"📥 {r['HINMEI']} (+{r['KOSUU']})"),
                subtitle=ft.Text(f"{r['DATE']} / {r['JAN_CODE']}"),
            )
            for r in store.get_inbound()[:20]
        ]
        out_rows = [
            ft.ListTile(
                title=ft.Text(f"📤 {r['HINMEI']} (-{r['KOSUU']})"),
                subtitle=ft.Text(f"{r['DATE']} / {r['JAN_CODE']}"),
            )
            for r in store.get_outbound()[:20]
        ]
        return ft.Column(
            scroll=ft.ScrollMode.AUTO,
            spacing=10,
            controls=[
                ft.Text("📊 入出庫履歴", size=20, weight=ft.FontWeight.BOLD),
                ft.Text("入庫履歴", weight=ft.FontWeight.BOLD, color=ft.Colors.GREEN_700),
                *(in_rows if in_rows else [ft.Text("履歴なし", color=ft.Colors.GREY_600)]),
                ft.Divider(),
                ft.Text("出庫履歴", weight=ft.FontWeight.BOLD, color=ft.Colors.ORANGE_700),
                *(out_rows if out_rows else [ft.Text("履歴なし", color=ft.Colors.GREY_600)]),
            ],
        )

    def render_tab() -> None:
        if current_tab == 0:
            content_area.content = build_inventory_view()
        elif current_tab == 1:
            content_area.content = build_inbound_view()
        elif current_tab == 2:
            content_area.content = build_outbound_view()
        elif current_tab == 3:
            content_area.content = build_shopping_view()
        else:
            content_area.content = build_history_view()
        page.update()

    def on_nav_change(e: ft.ControlEvent) -> None:
        nonlocal current_tab
        current_tab = int(e.control.selected_index)
        render_tab()

    page.navigation_bar = ft.NavigationBar(
        selected_index=0,
        on_change=on_nav_change,
        destinations=[
            ft.NavigationBarDestination(icon=ft.Icons.INVENTORY_2, label="在庫"),
            ft.NavigationBarDestination(icon=ft.Icons.ADD_BOX, label="入庫"),
            ft.NavigationBarDestination(icon=ft.Icons.OUTBOX, label="出庫"),
            ft.NavigationBarDestination(icon=ft.Icons.SHOPPING_CART, label="買い物"),
            ft.NavigationBarDestination(icon=ft.Icons.HISTORY, label="履歴"),
        ],
    )

    page.add(content_area)
    render_tab()


if __name__ == "__main__":
    ft.run(main)
