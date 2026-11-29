"""
وحدة النسخ الاحتياطي والاسترجاع السحابي عبر Google Drive (معزولة بالكامل).
تستخدم OAuth 2.0 بصلاحية drive.file المحدودة لإنشاء وإدارة مجلد Hakbah_Million_Backups فقط.
"""
import datetime
import io
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import zipfile

SCOPES = ["https://www.googleapis.com/auth/drive.file"]
BACKUP_FOLDER_NAME = "Hakbah_Million_Backups"
CORE_REQUIRED_TABLES = {"subscribers", "payments", "categories", "seasons"}


def get_app_base_dir() -> str:
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.abspath(os.path.dirname(__file__))


def get_credentials_path() -> str:
    base = get_app_base_dir()
    p1 = os.path.join(base, "gdrive_credentials.json")
    if os.path.exists(p1):
        return p1
    p2 = os.path.join(base, "credentials.json")
    if os.path.exists(p2):
        return p2
    return p1


def get_token_path() -> str:
    return os.path.join(get_app_base_dir(), "gdrive_token.json")


def is_gdrive_available():
    """التحقق من توفر مكتبات Google Drive الرسمية."""
    try:
        import google.oauth2.credentials  # noqa: F401
        import google_auth_oauthlib.flow  # noqa: F401
        import googleapiclient.discovery  # noqa: F401
        return True, ""
    except ImportError as e:
        return False, f"مكتبات Google Drive غير مثبتة: {e}"


def has_credentials_file() -> bool:
    return os.path.exists(get_credentials_path())


def import_credentials_file(src_path: str):
    """التحقق من صحة ملف credentials.json ونسخه إلى مجلد التطبيق."""
    if not src_path or not os.path.exists(src_path):
        return False, "الملف المحدد غير موجود."
    try:
        with open(src_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict) or ("installed" not in data and "web" not in data):
            return False, "هذا الملف ليس ملف OAuth Client JSON صالحاً من Google Cloud Console."
        dest = os.path.join(get_app_base_dir(), "gdrive_credentials.json")
        shutil.copy2(src_path, dest)
        return True, dest
    except Exception as e:
        return False, f"تعذر قراءة ملف الاعتماد: {e}"


def _load_valid_credentials():
    ok, _ = is_gdrive_available()
    if not ok:
        return None
    token_path = get_token_path()
    if not os.path.exists(token_path):
        return None
    try:
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request

        creds = Credentials.from_authorized_user_file(token_path, SCOPES)
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
            with open(token_path, "w", encoding="utf-8") as f:
                f.write(creds.to_json())
        if creds and creds.valid:
            return creds
        return None
    except Exception:
        return None


def is_connected() -> bool:
    return _load_valid_credentials() is not None


def _build_drive_service(creds=None):
    from googleapiclient.discovery import build
    c = creds or _load_valid_credentials()
    if not c:
        return None
    return build("drive", "v3", credentials=c, cache_discovery=False)


def get_connected_email() -> str:
    try:
        svc = _build_drive_service()
        if not svc:
            return ""
        about = svc.about().get(fields="user(emailAddress,displayName)").execute()
        return (about.get("user") or {}).get("emailAddress", "")
    except Exception:
        return ""


def connect_google_drive(expected_email: str = ""):
    """
    ربط حساب Google Drive عبر OAuth 2.0 في المتصفح (مرة واحدة فقط).
    يرجع: (success: bool, message: str, connected_email: str)
    """
    ok, err = is_gdrive_available()
    if not ok:
        return False, err, ""

    cred_path = get_credentials_path()
    if not os.path.exists(cred_path):
        return (
            False,
            "ملف الاعتماد (credentials.json) غير موجود.\nيرجى اختيار ملف credentials.json أولاً من زر «اختيار ملف credentials.json».",
            "",
        )

    try:
        from google_auth_oauthlib.flow import InstalledAppFlow

        flow = InstalledAppFlow.from_client_secrets_file(cred_path, SCOPES)
        kwargs = {"port": 0, "access_type": "offline", "prompt": "consent"}
        clean_hint = (expected_email or "").strip()
        if clean_hint:
            kwargs["login_hint"] = clean_hint

        creds = flow.run_local_server(**kwargs)
        svc = _build_drive_service(creds)
        about = svc.about().get(fields="user(emailAddress,displayName)").execute()
        actual_email = ((about.get("user") or {}).get("emailAddress") or "").strip()

        if clean_hint and actual_email and clean_hint.lower() != actual_email.lower():
            return (
                False,
                f"تم تسجيل الدخول بالبريد ({actual_email}) وهو يختلف عن البريد المكتوب ({clean_hint}).\n"
                f"يرجى تسجيل الدخول بنفس البريد المطلوب أو تعديل البريد في الحقل.",
                actual_email,
            )

        with open(get_token_path(), "w", encoding="utf-8") as f:
            f.write(creds.to_json())

        return True, f"تم ربط حساب Google Drive بنجاح ({actual_email or clean_hint}).", (actual_email or clean_hint)
    except Exception as e:
        return False, f"تعذر إتمام الربط مع Google Drive:\n{e}", ""


def disconnect_google_drive():
    try:
        tp = get_token_path()
        if os.path.exists(tp):
            os.remove(tp)
        return True, "تم فصل حساب Google Drive بنجاح."
    except Exception as e:
        return False, f"تعذر فصل الحساب: {e}"


def _ensure_backup_folder(svc) -> str:
    query = (
        f"name = '{BACKUP_FOLDER_NAME}' and "
        "mimeType = 'application/vnd.google-apps.folder' and trashed = false"
    )
    res = svc.files().list(q=query, spaces="drive", fields="files(id, name)", pageSize=5).execute()
    files = res.get("files", [])
    if files:
        return files[0]["id"]
    meta = {
        "name": BACKUP_FOLDER_NAME,
        "mimeType": "application/vnd.google-apps.folder",
    }
    created = svc.files().create(body=meta, fields="id").execute()
    return created["id"]


def verify_sqlite_backup_file(db_file_path: str):
    """التحقق الصارم من سلامة ملف SQLite ووجود الجداول الأساسية قبل الاسترجاع."""
    if not db_file_path or not os.path.exists(db_file_path):
        return False, "ملف قاعدة البيانات غير موجود."
    conn = None
    try:
        conn = sqlite3.connect(db_file_path, timeout=10.0)
        res = conn.execute("PRAGMA integrity_check").fetchone()
        if not res or str(res[0]).lower() != "ok":
            return False, f"فشل فحص سلامة قاعدة البيانات: {res}"
        tables = {
            r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        missing = CORE_REQUIRED_TABLES - tables
        if missing:
            return False, f"النسخة ناقصة ولا تحتوي على الجداول الأساسية: {', '.join(sorted(missing))}"
        return True, "سليمة"
    except Exception as e:
        return False, f"ملف النسخة تالف أو غير صالح: {e}"
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def upload_backup_to_drive(local_db_path: str, keep_last: int = 30):
    """
    أخذ نسخة آمنة من قاعدة البيانات (متوافقة مع WAL)، ضغطها بـ ZIP، ورفعها إلى Google Drive.
    يرجع: (success: bool, message: str, meta_dict: dict)
    """
    ok, err = is_gdrive_available()
    if not ok:
        return False, err, {}

    svc = _build_drive_service()
    if not svc:
        return False, "حساب Google Drive غير مربوط. يرجى ربط الحساب أولاً من الإعدادات.", {}

    if not local_db_path or not os.path.exists(local_db_path):
        return False, "ملف قاعدة البيانات المحلية غير موجود.", {}

    tmp_dir = tempfile.mkdtemp(prefix="hakbah_gdrive_")
    try:
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        snap_db = os.path.join(tmp_dir, f"hakbah_backup_{ts}.db")
        zip_name = f"hakbah_backup_{ts}.zip"
        zip_path = os.path.join(tmp_dir, zip_name)

        # نسخة نظيفة متوافقة مع WAL
        src = sqlite3.connect(local_db_path, timeout=15.0)
        dst = sqlite3.connect(snap_db, timeout=15.0)
        with src:
            src.backup(dst)
        dst.close()
        src.close()

        ok_v, msg_v = verify_sqlite_backup_file(snap_db)
        if not ok_v:
            return False, f"تم إلغاء الرفع لأن النسخة غير سليمة: {msg_v}", {}

        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            zf.write(snap_db, arcname="hakbah.db")

        from googleapiclient.http import MediaFileUpload

        folder_id = _ensure_backup_folder(svc)
        file_meta = {"name": zip_name, "parents": [folder_id]}
        media = MediaFileUpload(zip_path, mimetype="application/zip", resumable=True)
        uploaded = (
            svc.files()
            .create(body=file_meta, media_body=media, fields="id, name, size, createdTime")
            .execute()
        )

        # تنظيف النسخ الأقدم من الحد المسموح لتوفير المساحة
        if keep_last and keep_last > 0:
            try:
                q_old = f"'{folder_id}' in parents and trashed = false"
                all_files = (
                    svc.files()
                    .list(q=q_old, orderBy="createdTime desc", fields="files(id, name)", pageSize=100)
                    .execute()
                    .get("files", [])
                )
                for old_f in all_files[keep_last:]:
                    svc.files().delete(fileId=old_f["id"]).execute()
            except Exception:
                pass

        return True, f"تم رفع النسخة الاحتياطية ({zip_name}) إلى Google Drive بنجاح.", uploaded
    except Exception as e:
        return False, f"حدث خطأ أثناء الرفع إلى Google Drive:\n{e}", {}
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def list_drive_backups(limit: int = 50):
    """جلب قائمة النسخ الاحتياطية المحفوظة في مجلد Hakbah_Million_Backups."""
    ok, err = is_gdrive_available()
    if not ok:
        return False, err, []

    svc = _build_drive_service()
    if not svc:
        return False, "حساب Google Drive غير مربوط.", []

    try:
        folder_id = _ensure_backup_folder(svc)
        q = f"'{folder_id}' in parents and trashed = false"
        res = (
            svc.files()
            .list(
                q=q,
                orderBy="createdTime desc",
                fields="files(id, name, createdTime, size)",
                pageSize=limit,
            )
            .execute()
        )
        return True, "", res.get("files", [])
    except Exception as e:
        return False, f"تعذر جلب قائمة النسخ من Google Drive:\n{e}", []


def download_and_verify_backup(file_id: str, file_name: str):
    """
    تنزيل النسخة المحددة من Google Drive وفك ضغطها وفحص سلامتها.
    يرجع: (success: bool, message: str, verified_db_path: str, temp_dir: str)
    """
    ok, err = is_gdrive_available()
    if not ok:
        return False, err, "", ""

    svc = _build_drive_service()
    if not svc:
        return False, "حساب Google Drive غير مربوط.", "", ""

    tmp_dir = tempfile.mkdtemp(prefix="hakbah_restore_")
    try:
        from googleapiclient.http import MediaIoBaseDownload

        raw_path = os.path.join(tmp_dir, file_name or "backup.zip")
        request = svc.files().get_media(fileId=file_id)
        with io.FileIO(raw_path, "wb") as fh:
            downloader = MediaIoBaseDownload(fh, request)
            done = False
            while not done:
                _, done = downloader.next_chunk()

        db_path = raw_path
        if zipfile.is_zipfile(raw_path):
            with zipfile.ZipFile(raw_path, "r") as zf:
                db_members = [m for m in zf.namelist() if m.lower().endswith(".db")]
                if not db_members:
                    shutil.rmtree(tmp_dir, ignore_errors=True)
                    return False, "ملف الـ ZIP لا يحتوي على ملف قاعدة بيانات (.db).", "", ""
                extracted_path = zf.extract(db_members[0], path=tmp_dir)
                db_path = extracted_path

        ok_v, msg_v = verify_sqlite_backup_file(db_path)
        if not ok_v:
            shutil.rmtree(tmp_dir, ignore_errors=True)
            return False, msg_v, "", ""

        return True, "تم التنزيل وفحص سلامة النسخة بنجاح.", db_path, tmp_dir
    except Exception as e:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        return False, f"فشل تنزيل النسخة من Google Drive:\n{e}", "", ""


def should_run_daily_backup(db) -> bool:
    """التحقق مما إذا كان النسخ الاحتياطي التلقائي اليومي مفعّلاً ولم يُنفذ اليوم بعد."""
    try:
        import database as db_mod
        if db_mod.is_local_test_mode():
            return False
        auto_row = db.query(db_mod.Setting).filter(db_mod.Setting.key == "gdrive_auto_daily_backup").first()
        if not auto_row or str(auto_row.value or "").strip() not in ("1", "true", "yes"):
            return False
        if not is_connected():
            return False
        today_str = datetime.date.today().strftime("%Y-%m-%d")
        last_row = db.query(db_mod.Setting).filter(db_mod.Setting.key == "gdrive_last_backup_date").first()
        if last_row and str(last_row.value or "").strip() == today_str:
            return False
        return True
    except Exception:
        return False


def mark_daily_backup_done(db, filename: str):
    """تسجيل تاريخ وآخر نسخة احتياطية مرفوعة إلى Google Drive في جدول settings."""
    try:
        import database as db_mod
        now_dt = datetime.datetime.now()
        updates = {
            "gdrive_last_backup_date": now_dt.strftime("%Y-%m-%d"),
            "gdrive_last_backup_info": f"{now_dt.strftime('%Y-%m-%d %H:%M')} — {filename}",
        }
        for k, v in updates.items():
            row = db.query(db_mod.Setting).filter(db_mod.Setting.key == k).first()
            if row:
                row.value = v
            else:
                db.add(db_mod.Setting(key=k, value=v))
        db.commit()
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass
