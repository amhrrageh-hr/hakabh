from fastapi import FastAPI, Depends, Form, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware
from starlette.middleware.base import BaseHTTPMiddleware
import time
import math
from typing import Optional
from sqlalchemy import or_, func, case
from sqlalchemy.orm import Session
from contextlib import asynccontextmanager
import database as db_mod
import security
import datetime
import re
import traceback
import os
import asyncio
import sys
import logging
import secrets

# تحديد المسار الصحيح سواء كان البرنامج مجمّعاً (exe) أو يعمل كسكريبت عادي
if getattr(sys, 'frozen', False):
    BASE_DIR = sys._MEIPASS
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
import requests
from io import BytesIO
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
import textwrap
import platform
from arabic_reshaper import reshape
from bidi.algorithm import get_display

# إعداد المسجل (Logger)
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ── إدارة SECRET_KEY بشكل آمن ──
def _load_or_create_secret_key() -> str:
    """يحاول قراءة SECRET_KEY من البيئة أو ملف .env.
    إذا لم يوجد، يولد مفتاحاً عشوائياً آمناً ويحفظه في .env لإعادة الاستخدام."""
    # 1. من متغيرات البيئة (أولوية قصوى — مناسب للإنتاج)
    env_key = os.getenv("SECRET_KEY")
    if env_key:
        return env_key

    # 2. تحديد مسار ملف .env بشكل دائم (سواء كان في مجلد exe للبرنامج المجمّع أو مجلد العمل العادي)
    if getattr(sys, 'frozen', False):
        exe_dir = os.path.dirname(sys.executable)
    else:
        exe_dir = BASE_DIR
    env_file = os.path.join(exe_dir, ".env")
    if os.path.exists(env_file):
        with open(env_file, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line.startswith("SECRET_KEY="):
                    val = line.split("=", 1)[1].strip().strip('"').strip("'")
                    if val:
                        return val

    # 3. توليد مفتاح جديد وحفظه في .env
    new_key = secrets.token_hex(32)
    try:
        with open(env_file, "a", encoding="utf-8") as f:
            f.write(f"\nSECRET_KEY={new_key}\n")
        logger.info("تم توليد SECRET_KEY جديد وحفظه في ملف .env")
    except Exception as e:
        logger.warning(f"تعذر حفظ SECRET_KEY في .env: {e}")
    return new_key

secret_key = _load_or_create_secret_key()

@asynccontextmanager
async def lifespan(app: FastAPI):
    """إدارة دورة حياة التطبيق: بدء المهام الخلفية عند التشغيل وإيقافها عند الإغلاق"""
    # بدء مهمة تنظيف المشتركين المنتهية صلاحيتهم
    cleanup_task = asyncio.create_task(cleanup_expired_pending_subscribers())
    logger.info("✅ تم تشغيل مهمة التنظيف التلقائي للمشتركين المنتهية صلاحيتهم")
    # بدء مهمة التوليد اليومي للأقساط لجميع المشتركين
    daily_payments_task = asyncio.create_task(_daily_payments_background_task())
    logger.info("✅ تم تشغيل مهمة التوليد اليومي للأقساط في الخلفية")
    yield
    # إيقاف المهام عند إغلاق التطبيق
    cleanup_task.cancel()
    daily_payments_task.cancel()
    for task in [cleanup_task, daily_payments_task]:
        try:
            await task
        except asyncio.CancelledError:
            pass
    logger.info("🛑 تم إيقاف جميع المهام الخلفية")

app = FastAPI(title="هكبة المليون - Million Hakbah", lifespan=lifespan)

# مهلة عدم النشاط لتسجيل الخروج التلقائي (5 دقائق)
SESSION_IDLE_TIMEOUT_SECONDS = 5 * 60

# كاش تتبع المشتركين المتصلين في الذاكرة لتسريع الاستجابة الفورية
_online_subscribers: dict = {}

def log_site_visit(db: Session, page: str = "/", sub_id: int = None, request: Request = None):
    """تسجيل حركة زيارة إلى الموقع أو صفحة المشترك"""
    try:
        ip = None
        ua = None
        if request:
            ip = request.headers.get("x-forwarded-for") or (request.client.host if request.client else None)
            if ip and "," in ip:
                ip = ip.split(",")[0].strip()
            ua = request.headers.get("user-agent", "")[:250]
        v = db_mod.VisitLog(subscriber_id=sub_id, ip_address=ip, page=page, user_agent=ua)
        db.add(v)
        db.commit()
    except Exception:
        db.rollback()

class SessionInactivityMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        # التحقق من وجود جلسة لمستخدم مسجل (مشترك أو موظف)
        session = request.scope.get("session")
        if session and (session.get("staff_id") or session.get("sub_id")):
            path = request.url.path
            # عدم فحص مسار تسجيل الخروج أو الدخول
            if not path.startswith("/logout") and not path.startswith("/login"):
                now = int(time.time())
                last_activity = session.get("last_activity")
                if last_activity and (now - last_activity > SESSION_IDLE_TIMEOUT_SECONDS):
                    session.clear()
                    # إذا كان الطلب API عبر AJAX/Fetch، نرجع 401
                    if path.startswith("/api/") or "application/json" in request.headers.get("accept", ""):
                        return JSONResponse(status_code=401, content={"detail": "انتهت مهلة الجلسة لعدم النشاط", "session_expired": True})
                    # لطلبات التصفح العادية، يتم التوجيه لصفحة تسجيل الدخول مع وسم timeout
                    return RedirectResponse(url="/login?timeout=1", status_code=303)

                # تحديث وقت آخر نشاط لجميع الطلبات ما عدا طلبات الفحص الخلفية التلقائية (polling)
                if not path.startswith("/api/check-status"):
                    session["last_activity"] = now
                    sub_id = session.get("sub_id")
                    if sub_id:
                        _online_subscribers[int(sub_id)] = float(now)

        return await call_next(request)

# ── حماية ترويسات الأمان HTTP + حظر هجمات التخمين (Rate Limiting) ──
class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "geolocation=(), microphone=(), camera=()")
        proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "").lower()
        if proto == "https":
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        return response


_rate_limit_buckets: dict = {}


def _get_client_ip(request: Request) -> str:
    try:
        fwd = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
        if fwd:
            return fwd
        if request.client and request.client.host:
            return str(request.client.host)
    except Exception:
        pass
    return "unknown"


def _is_rate_limited(bucket_key: str, max_attempts: int, window_seconds: int) -> bool:
    now = time.time()
    cutoff = now - window_seconds
    attempts = [t for t in _rate_limit_buckets.get(bucket_key, []) if t >= cutoff]
    if attempts:
        _rate_limit_buckets[bucket_key] = attempts
    else:
        _rate_limit_buckets.pop(bucket_key, None)
    return len(attempts) >= max_attempts


def _record_rate_attempt(bucket_key: str) -> None:
    now = time.time()
    _rate_limit_buckets.setdefault(bucket_key, []).append(now)
    # تنظيف وقائي للذاكرة إذا زاد عدد المفاتيح عن 5000
    if len(_rate_limit_buckets) > 5000:
        cutoff = now - 900
        for k in list(_rate_limit_buckets.keys()):
            kept = [t for t in _rate_limit_buckets[k] if t >= cutoff]
            if kept:
                _rate_limit_buckets[k] = kept
            else:
                _rate_limit_buckets.pop(k, None)


def _clear_rate_attempts(bucket_key: str) -> None:
    _rate_limit_buckets.pop(bucket_key, None)


def _get_rate_limit_retry_after(bucket_key: str, max_attempts: int, window_seconds: int) -> int:
    now = time.time()
    cutoff = now - window_seconds
    attempts = [t for t in _rate_limit_buckets.get(bucket_key, []) if t >= cutoff]
    if len(attempts) < max_attempts:
        return 0
    oldest = min(attempts)
    return max(1, int(math.ceil((oldest + window_seconds) - now)))


def _build_failed_login_response(bucket_key: str, max_attempts: int = 8, window_seconds: int = 180) -> JSONResponse:
    _record_rate_attempt(bucket_key)
    retry_after = _get_rate_limit_retry_after(bucket_key, max_attempts=max_attempts, window_seconds=window_seconds)
    if retry_after > 0:
        return JSONResponse(
            status_code=429,
            content={
                "message": "تم تجاوز عدد محاولات الدخول الفاشلة (8 محاولات). يرجى الانتظار 3 دقائق ثم المحاولة مجدداً.",
                "retry_after": retry_after,
            }
        )
    return JSONResponse(status_code=401, content={"message": "بيانات الدخول غير صحيحة"})


# Add Security Headers, Inactivity Middleware and Session Middleware
# In Starlette, the LAST added middleware is outermost (runs first)
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(SessionInactivityMiddleware)
_is_prod_https = (
    os.getenv("SESSION_COOKIE_SECURE", "").lower() == "true"
    or (bool(os.getenv("RAILWAY_ENVIRONMENT")) and os.getenv("SESSION_COOKIE_SECURE", "").lower() != "false")
)
app.add_middleware(
    SessionMiddleware,
    secret_key=secret_key,
    https_only=_is_prod_https,
    same_site=os.getenv("SESSION_COOKIE_SAMESITE", "lax")
)

# Initialize database
db_mod.init_db()

# Mount REST API Router for Desktop Application and Integrations
from api.v1.router import api_v1_router
app.include_router(api_v1_router, prefix="/api/v1")

# Mount static files and templates
STATIC_DIR = os.path.join(BASE_DIR, "static")
TEMPLATES_DIR = os.path.join(BASE_DIR, "templates")

try:
    if os.path.exists(STATIC_DIR):
        app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    templates = Jinja2Templates(directory=TEMPLATES_DIR)
except Exception as e:
    print(f"تنبيه: فشل تحميل المجلدات الثابتة: {e}")

@app.get('/service-worker.js')
async def service_worker():
    return FileResponse(os.path.join(STATIC_DIR, 'service-worker.js'))

# Route for offline fallback when service worker cannot fetch pages
@app.get('/offline', response_class=HTMLResponse)
async def offline_page():
    return FileResponse(os.path.join(TEMPLATES_DIR, 'offline.html'))

# Dependency
def get_db():
    db = db_mod.SessionLocal()
    try:
        yield db
    finally:
        db.close()

def is_registration_open(db: Session) -> bool:
    reg_setting = db.query(db_mod.Setting).filter(db_mod.Setting.key == "registration_open").first()
    return reg_setting.value == "true" if reg_setting else False

# مدير اتصالات WebSocket لإرسال التحديثات الفورية
class ConnectionManager:
    def __init__(self):
        self.active_connections: dict = {}

    async def connect(self, websocket: WebSocket, subscriber_id: int):
        await websocket.accept()
        if subscriber_id not in self.active_connections:
            self.active_connections[subscriber_id] = []
        self.active_connections[subscriber_id].append(websocket)

    def disconnect(self, websocket: WebSocket, subscriber_id: int):
        if subscriber_id in self.active_connections:
            if websocket in self.active_connections[subscriber_id]:
                self.active_connections[subscriber_id].remove(websocket)

    async def notify_subscriber(self, subscriber_id: int, message: str):
        if subscriber_id in self.active_connections:
            for connection in self.active_connections[subscriber_id]:
                try:
                    await connection.send_text(message)
                except: pass

manager = ConnectionManager()

PENDING_EXPIRE_REASON = "تم إلغاء الطلب تلقائياً لانتهاء مهلة الـ 48 ساعة دون استكمال التفعيل والقبول من قبل الإدارة."


def _mark_pending_subscriber_expired(db: Session, sub) -> bool:
    """
    تحويل طلب الانضمام المنتهية مهلته (48 ساعة) إلى حالة rejected مع تحرير الرقم المحجوز فوراً.
    لا يحذف السجل حتى يتمكن المشترك من رؤية رسالة عدم القبول عند تسجيل الدخول.
    """
    if not sub or (sub.status or "").strip().lower() != "pending":
        return False
    if not getattr(sub, "created_at", None):
        return False

    threshold = datetime.datetime.now() - datetime.timedelta(hours=48)
    if sub.created_at > threshold:
        return False

    # 1. تحرير الرقم المحجوز في جدول الأرقام ليعود متاحاً للتسجيل
    db.query(db_mod.SubscriberNumber).filter(
        db_mod.SubscriberNumber.subscriber_id == sub.id
    ).update({
        db_mod.SubscriberNumber.is_reserved: False,
        db_mod.SubscriberNumber.subscriber_id: None,
    }, synchronize_session=False)

    if sub.selected_number_id:
        num = db.query(db_mod.SubscriberNumber).filter(
            db_mod.SubscriberNumber.id == sub.selected_number_id
        ).first()
        if num:
            num.is_reserved = False
            num.subscriber_id = None
        sub.selected_number_id = None

    sub.subscriber_number = None

    # 2. حذف الأقساط غير المسددة المرتبطة بالطلب المنتهي
    db.query(db_mod.Payment).filter(
        db_mod.Payment.subscriber_id == sub.id,
        db_mod.Payment.is_paid == False,
    ).delete(synchronize_session=False)

    # 3. تحويل الحالة إلى مرفوض مع توضيح السبب
    sub.status = "rejected"
    if not (sub.exclusion_reason or "").strip():
        sub.exclusion_reason = PENDING_EXPIRE_REASON
    return True


def _expire_pending_subscriber_if_needed(db: Session, sub) -> bool:
    """فحص وحفظ انتهاء مهلة 48 ساعة لمشترك واحد عند الحاجة (تسجيل الدخول / صفحة الانتظار)."""
    if _mark_pending_subscriber_expired(db, sub):
        try:
            db.commit()
            return True
        except Exception as e:
            db.rollback()
            logger.warning("Failed to expire pending subscriber %s: %s", getattr(sub, "id", None), e)
    return False


async def cleanup_expired_pending_subscribers():
    while True:
        db = None
        try:
            db = db_mod.SessionLocal()
            threshold = datetime.datetime.now() - datetime.timedelta(hours=48)

            expired_subs = db.query(db_mod.Subscriber).filter(
                db_mod.Subscriber.status == 'pending',
                db_mod.Subscriber.created_at <= threshold
            ).all()

            changed = 0
            for sub in expired_subs:
                if _mark_pending_subscriber_expired(db, sub):
                    changed += 1

            if changed:
                db.commit()
        except Exception as e:
            if db:
                db.rollback()
            print(f"Cleanup error: {e}")
        finally:
            if db:
                db.close()

        await asyncio.sleep(300) # فحص كل 5 دقائق


async def _daily_payments_background_task():
    """
    مهمة خلفية مجدولة تعمل مرة كل 24 ساعة (فجر كل يوم).
    تولّد أقساط اليوم لجميع المشتركين المقبولين دفعة واحدة بدلاً من
    الاعتماد على زيارة كل مشترك بشكل فردي لتشغيل هذه العملية.
    """
    # الانتظار 30 ثانية بعد بدء التشغيل لضمان اكتمال التهيئة
    await asyncio.sleep(30)
    while True:
        db = None
        try:
            db = db_mod.SessionLocal()
            logger.info("[DailyPayments] بدء توليد الأقساط اليومية لجميع المشتركين...")
            inactive_season_ids = {
                r[0] for r in db.query(db_mod.Season.id).filter(
                    func.lower(db_mod.Season.status).in_(["archived", "completed"])
                ).all() if r[0] is not None
            }
            q_acc = db.query(db_mod.Subscriber).filter(
                db_mod.Subscriber.status == "accepted",
                db_mod.Subscriber.category != None
            )
            if inactive_season_ids:
                q_acc = q_acc.filter(
                    (db_mod.Subscriber.season_id == None) | (~db_mod.Subscriber.season_id.in_(inactive_season_ids))
                )
            accepted_subs = q_acc.all()

            total_added = 0
            for sub in accepted_subs:
                try:
                    _ensure_daily_payments(db, sub)
                except Exception as sub_err:
                    logger.warning(f"[DailyPayments] فشل توليد أقساط المشترك {sub.id}: {sub_err}")

            logger.info(f"[DailyPayments] ✅ اكتمل توليد الأقساط اليومية ({len(accepted_subs)} مشترك).")
        except Exception as e:
            logger.error(f"[DailyPayments] ❌ خطأ أثناء التوليد الجماعي: {e}")
        finally:
            if db:
                db.close()

        # الانتظار 24 ساعة حتى الدورة التالية
        await asyncio.sleep(86400)

# تمت إزالة @app.on_event("startup") المهجور واستبداله بـ lifespan أعلاه

@app.get("/", response_class=HTMLResponse)
async def read_registration(request: Request, db: Session = Depends(get_db)):
    is_open = is_registration_open(db)
    public_season, is_early_registration = db_mod.get_public_registration_season(db)
    cat_query = db.query(db_mod.Category).filter(db_mod.Category.is_active == True)
    if public_season:
        cat_query = cat_query.filter(db_mod.Category.season_id == public_season.id)
    categories = cat_query.order_by(db_mod.Category.id.asc()).all()
    if not categories:
        categories = db.query(db_mod.Category).filter(db_mod.Category.is_active == True).order_by(db_mod.Category.id.asc()).all()

    # تسجيل زيارة الموقع
    log_site_visit(db, page="/", request=request)

    is_logged_in = bool(request.session.get("sub_id") or request.session.get("staff_id"))

    # حساب مبلغ القرعة الأسبوعية الصافي لكل فئة بعد خصم مخصص التشغيل (بطاقات الصفحة الرئيسية)
    _op_fee_by_name = {
        "العادية": 6500.0,
        "البرونزية": 10000.0,
        "الفضية": 20000.0,
        "الذهبية": 29000.0,
        "الماسية": 40000.0,
    }
    _op_fee_by_amount = {
        500: 6500.0,
        1000: 10000.0,
        2000: 20000.0,
        3000: 29000.0,
        5000: 40000.0,
    }
    category_weekly_draw = {}
    for c in categories:
        prize_val = float(c.prize_amount or 0.0)
        cat_name = (c.name or "").strip()
        op_fee = 0.0
        for key_name, fee_val in _op_fee_by_name.items():
            if key_name in cat_name:
                op_fee = fee_val
                break
        if op_fee == 0.0:
            op_fee = _op_fee_by_amount.get(int(round(float(c.amount or 0.0))), 0.0)
        category_weekly_draw[c.id] = {
            "operating_fee": op_fee,
            "net_amount": max(0.0, prize_val - op_fee),
        }

    return templates.TemplateResponse(request=request, name="registration.html", context={
        "request": request, 
        "is_open": is_open,
        "categories": categories,
        "current_season": public_season,
        "is_early_registration": is_early_registration,
        "is_logged_in": is_logged_in,
        "category_weekly_draw": category_weekly_draw,
    })

@app.get("/api/numbers/{cat_id}")
async def get_available_numbers(cat_id: int, db: Session = Depends(get_db)):
    cat_record = db.get(db_mod.Category, cat_id)
    if not cat_record:
        return []
    # جلب الأرقام المتاحة ضمن الفئة/المجموعة المحددة فقط دون التأثر بأرقام المجموعات الأخرى
    taken_in_cat = db.query(db_mod.Subscriber.subscriber_number).filter(
        db_mod.Subscriber.category == cat_record.name,
        db_mod.Subscriber.subscriber_number != None,
        db_mod.Subscriber.status != "rejected",
    )
    numbers = db.query(db_mod.SubscriberNumber).filter(
        db_mod.SubscriberNumber.category_id == cat_id,
        db_mod.SubscriberNumber.is_reserved == False,
        ~db_mod.SubscriberNumber.number.in_(taken_in_cat)
    ).all()
    return [{"id": n.id, "number": n.number} for n in numbers]

@app.post("/register")
async def register_subscriber(
    request: Request,
    name: str = Form(...),
    phone: str = Form(...),
    password: str = Form(...),
    national_id: str = Form(""),
    address: str = Form(""),
    email: str = Form(""),
    category_id: int = Form(...),
    number_id: int = Form(...),
    db: Session = Depends(get_db)
):
    reg_rl_key = f"register:{_get_client_ip(request)}"
    if _is_rate_limited(reg_rl_key, max_attempts=10, window_seconds=600):
        return JSONResponse(status_code=429, content={"message": "تم تجاوز الحد المسموح لطلبات التسجيل مؤقتاً. يرجى المحاولة بعد قليل."})
    _record_rate_attempt(reg_rl_key)

    if not is_registration_open(db):
        return JSONResponse(status_code=400, content={"message": "التسجيل مغلق حالياً"})

    name = name.strip()
    phone = phone.strip()
    if not name:
        return JSONResponse(status_code=400, content={"message": "الاسم مطلوب."})
    if not re.fullmatch(r"\d{9,15}", phone):
        return JSONResponse(status_code=400, content={"message": "أدخل رقم هاتف صالح مكون من 9 إلى 15 رقماً."})
    if len(password) < 6:
        return JSONResponse(status_code=400, content={"message": "كلمة المرور يجب أن تكون 6 أحرف على الأقل."})

    cat_record = db.get(db_mod.Category, category_id)
    if not cat_record or not cat_record.is_active:
        return JSONResponse(status_code=400, content={"message": "الفئة أو المجموعة المحددة غير موجودة أو غير نشطة."})

    # منع التسجيل في أي فئة تتبع موسماً منتهياً أو مؤرشفاً
    if getattr(cat_record, "season_id", None):
        season_rec = db.get(db_mod.Season, cat_record.season_id)
        if season_rec and (season_rec.status or "").strip().lower() in ("completed", "archived"):
            return JSONResponse(status_code=400, content={"message": f"عذراً، التسجيل مغلق لهذا الموسم ({season_rec.name})."})

    # حساب واحد فقط للمشترك في نفس الفئة الأساسية مهما تعددت مجموعاتها ضمن نفس الموسم
    existing = db_mod.find_existing_account_in_same_base_category(
        db, phone, cat_record.name, season_id=cat_record.season_id
    )
    if existing:
        return JSONResponse(
            status_code=400,
            content={
                "message": f"رقم الهاتف مسجل مسبقاً في نفس الفئة ({existing.category} — رقم #{existing.subscriber_number or '-'})، ولا يُسمح بأكثر من حساب واحد في نفس الفئة مهما تعددت مجموعاتها."
            }
        )

    num_record = db.query(db_mod.SubscriberNumber).filter(
        db_mod.SubscriberNumber.id == number_id,
        db_mod.SubscriberNumber.category_id == category_id,
        db_mod.SubscriberNumber.is_reserved == False
    ).first()
    
    if not num_record:
        return JSONResponse(status_code=400, content={"message": "عذراً، هذا الرقم غير متاح أو تم حجزه للتو."})
    
    try:
        new_sub = db_mod.Subscriber(
            name=name, 
            phone=phone, 
            password=security.hash_password(password),
            national_id=national_id.strip() or None,
            address=address.strip() or None,
            email=email.strip() or None,
            category=cat_record.name,
            season_id=cat_record.season_id,
            selected_number_id=number_id,
            subscriber_number=num_record.number
        )
        db.add(new_sub)
        db.flush() 

        num_record.is_reserved = True
        num_record.subscriber_id = new_sub.id

        # توليد الأقساط المستحقة للمشترك الجديد بناءً على تاريخ بداية الفئة
        if cat_record.start_date:
            start_date = cat_record.start_date.date()
            today = datetime.date.today()
            days_passed = (today - start_date).days

            if days_passed >= 0:
                max_c = int(cat_record.max_cycles or 1)
                max_i = int(cat_record.max_installments or 1)
                total_possible = max_c * max_i

                # حساب عدد الأقساط التي يجب توليدها:
                # - يُولد قسطاً واحداً لكل يوم مضى (نظام الهكبة اليومي)
                # - لا يتجاوز الحد الأقصى الإجمالي للأقساط في هذه الفئة
                # - لا يتجاوز ما مضى من أيام فعلاً (+1 لتضمين اليوم الأول)
                count_to_gen = min(max(0, days_passed + 1), total_possible)

                for i in range(count_to_gen):
                    c_idx = (i // max_i) + 1
                    i_idx = (i % max_i) + 1

                    # تأمين: لا توليد إذا تجاوزنا حد الدورات
                    if c_idx > max_c:
                        break

                    due_dt = datetime.datetime.combine(
                        start_date + datetime.timedelta(days=i),
                        datetime.time.min
                    )

                    # تجنب التكرار: التحقق من عدم وجود قسط بنفس الدورة والرقم مسبقاً
                    already_exists = db.query(db_mod.Payment).filter(
                        db_mod.Payment.subscriber_id == new_sub.id,
                        db_mod.Payment.cycle_number == c_idx,
                        db_mod.Payment.installment_number == i_idx
                    ).first()

                    if not already_exists:
                        db.add(db_mod.Payment(
                            subscriber_id=new_sub.id,
                            amount=cat_record.amount,
                            due_date=due_dt,
                            is_paid=False,
                            cycle_number=c_idx,
                            installment_number=i_idx,
                            note=db_mod.build_installment_note(is_paid=False, due_date=due_dt)
                        ))

        db.commit()

        # Add an admin notification for new registration
        admin_notif = db_mod.AdminNotification(
            message=f"تم تسجيل مشترك جديد: {name} ({phone})",
            type="new_subscriber"
        )
        db.add(admin_notif)
        db.commit()
        return JSONResponse(content={"message": "تم حجز الرقم وتقديم طلبك بنجاح!"})
    except Exception as e:
        db.rollback()
        logger.exception("Registration error: %s", e)
        return JSONResponse(status_code=500, content={"message": "حدث خطأ غير متوقع أثناء التسجيل. يرجى المحاولة لاحقاً."})

# مسار استقبال اتصالات الـ WebSocket من متصفح المشترك (محمي بالتحقق من الجلسة)
@app.websocket("/ws/notifications/{subscriber_id}")
async def websocket_endpoint(websocket: WebSocket, subscriber_id: int):
    try:
        sess = websocket.scope.get("session") or {}
        sess_sub_id = sess.get("sub_id")
        sess_staff_id = sess.get("staff_id")
        if not sess_staff_id and (sess_sub_id is None or int(sess_sub_id) != int(subscriber_id)):
            await websocket.close(code=1008)
            return
    except Exception:
        await websocket.close(code=1008)
        return

    await manager.connect(websocket, subscriber_id)
    try:
        while True:
            await websocket.receive_text() # الحفاظ على الاتصال مفتوحاً
    except WebSocketDisconnect:
        manager.disconnect(websocket, subscriber_id)

@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    return templates.TemplateResponse(request=request, name="login.html", context={"request": request})

@app.post("/login")
async def login_auth(
    request: Request,
    subscriber_number: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_db)
):
    try:
        # نقوم بتنظيف المدخلات مع الحفاظ على الأحرف لأن رقم الحساب قد يحتوي على أحرف (مثل A-1)
        raw_input = subscriber_number.strip()
        client_ip = _get_client_ip(request)
        login_rl_key = f"login:{client_ip}:{raw_input.lower()}"
        if _is_rate_limited(login_rl_key, max_attempts=8, window_seconds=180):
            retry_after = _get_rate_limit_retry_after(login_rl_key, max_attempts=8, window_seconds=180)
            return JSONResponse(
                status_code=429,
                content={
                    "message": "تم تجاوز عدد محاولات الدخول الفاشلة (8 محاولات). يرجى الانتظار 3 دقائق ثم المحاولة مجدداً.",
                    "retry_after": retry_after,
                }
            )
        
        # 1. محاولة تسجيل الدخول كموظف أولاً
        staff = db.query(db_mod.Staff).filter(db_mod.Staff.staff_id_code == raw_input).first()
        if staff:
            if security.verify_password(password, staff.password):
                _clear_rate_attempts(login_rl_key)
                request.session["staff_id"] = int(staff.id)
                request.session["last_activity"] = int(time.time())
                return JSONResponse(content={"success": True, "user_type": "staff"})
            else:
                return _build_failed_login_response(login_rl_key)

        # 2. إذا لم يكن موظفاً، ننتقل لمنطق المشتركين
        normalized_number = raw_input.lower()
        normalized_phone = re.sub(r"\D", "", raw_input)
        logger.info(f"Login attempt for: {raw_input}")
        
        if not raw_input:
            return JSONResponse(status_code=400, content={"message": "أدخل رقم المشترك أو الهاتف."})

        # Find subscriber by subscriber_number OR phone (prioritizing active/non-archived seasons)
        archived_season_ids = db_mod.get_archived_season_ids(db)
        curr_season_obj = db_mod.get_current_season(db)
        curr_season_id = curr_season_obj.id if curr_season_obj else None

        def _pick_best_active_account(candidates_list):
            non_arch = [s for s in candidates_list if getattr(s, "season_id", None) not in archived_season_ids]
            if not non_arch:
                return None, len(candidates_list) > 0
            # الأولوية: الموسم النشط الحالي ثم المقبول ثم الأحدث
            non_arch.sort(
                key=lambda s: (
                    0 if (curr_season_id and s.season_id == curr_season_id) else 1,
                    0 if (s.status == "accepted") else 1,
                    -(s.id or 0),
                )
            )
            return non_arch[0], False

        sub = None
        only_archived_found = False
        try:
            num_matches = db.query(db_mod.Subscriber).filter(
                func.lower(db_mod.Subscriber.subscriber_number) == normalized_number
            ).all()
            if num_matches:
                sub, only_archived_found = _pick_best_active_account(num_matches)

            if not sub and normalized_phone:
                phone_matches = db.query(db_mod.Subscriber).filter(
                    db_mod.Subscriber.phone == normalized_phone
                ).all()
                if phone_matches:
                    sub, phone_only_arch = _pick_best_active_account(phone_matches)
                    only_archived_found = only_archived_found or phone_only_arch
        except Exception as query_err:
            logger.error(f"Login query error, fallback to phone only: {query_err}")
            traceback.print_exc()
            phone_matches = db.query(db_mod.Subscriber).filter(db_mod.Subscriber.phone == normalized_phone).all()
            sub, only_archived_found = _pick_best_active_account(phone_matches)

        if not sub and not only_archived_found and normalized_phone:
            raw_matches = db.query(db_mod.Subscriber).filter(db_mod.Subscriber.phone == raw_input).all()
            if raw_matches:
                sub, only_archived_found = _pick_best_active_account(raw_matches)

        if not sub and only_archived_found:
            return JSONResponse(
                status_code=403,
                content={"message": "تم أرشفة هذا الموسم؛ لمراجعة حساباتك السابقة يرجى التواصل مع الإدارة."}
            )

        if not sub:
            print(f"[login] لم يتم العثور على المشترك: {raw_input}", flush=True)
            return _build_failed_login_response(login_rl_key)

        verified = security.verify_password(password, sub.password)
        # Fallback for legacy plaintext passwords: verify and upgrade to bcrypt
        if not verified:
            try:
                if sub.password and not sub.password.startswith(('$2b$', '$2a$', '$2y$')) and sub.password == password:
                    # Re-hash legacy plaintext password with bcrypt and save
                    sub.password = security.hash_password(password)
                    db.commit()
                    verified = True
            except Exception as ex:
                db.rollback()
                print(f"[login] password-upgrade-failed: {ex}", flush=True)

        if not verified:
            return _build_failed_login_response(login_rl_key)

        _clear_rate_attempts(login_rl_key)
        # التحقق الفوري من انتهاء مهلة الـ 48 ساعة للطلبات المعلقة وتحرير الرقم
        _expire_pending_subscriber_if_needed(db, sub)

        # تخزين معرف المشترك في الجلسة ووقت آخر نشاط
        sub_id_int = int(sub.id)
        request.session["sub_id"] = sub_id_int
        now_ts = int(time.time())
        request.session["last_activity"] = now_ts
        _online_subscribers[sub_id_int] = float(now_ts)

        # تحديث عدد الزيارات وتاريخ آخر ظهور وتسجيل الزيارة
        sub.visit_count = (sub.visit_count or 0) + 1
        sub.last_seen = db_mod.get_utc_now()
        db.commit()
        log_site_visit(db, page="/login", sub_id=sub_id_int, request=request)

        # إرجاع حالة المشترك لتوجيهه للصفحة المناسبة
        return JSONResponse(content={"success": True, "status": sub.status or "pending"})
    except Exception as e:
        # Log server-side error for debugging; return generic message to client
        print(f"[login] exception: {str(e)}", flush=True)
        traceback.print_exc()
        return JSONResponse(status_code=500, content={"message": "حدث خطأ داخلي أثناء محاولة تسجيل الدخول"})



def _ensure_daily_payments(db: Session, sub) -> None:
    """
    يُولّد الأقساط اليومية المفقودة للمشترك حتى تاريخ اليوم دون تكرار،
    بالاعتماد على الدالة المركزية الموحدة في database.py.
    """
    try:
        added = db_mod.ensure_daily_payments(db, sub)
        if added:
            print(f"[Dashboard] تم توليد {added} قسط مفقود للمشترك {sub.id} ({sub.name})", flush=True)
    except Exception as e:
        logger.warning(f"Error ensuring daily payments for sub {getattr(sub, 'id', '?')}: {e}")


@app.get("/million-hakbah", response_class=HTMLResponse)
async def dashboard(request: Request, db: Session = Depends(get_db)):
    try:
        # التحقق إذا كان المسجل موظفاً
        staff_id = request.session.get("staff_id")
        if staff_id:
            staff = db.query(db_mod.Staff).filter(db_mod.Staff.id == staff_id).first()
            if not staff:
                request.session.clear()
                return RedirectResponse(url="/login")
            
            # جلب فئات ومشتركي الموسم المختار (للمدير من القائمة العلوية، وللموظف الموسم النشط)
            all_seasons = db_mod.get_all_seasons(db)
            if staff.role == "مدير":
                selected_season = _get_admin_selected_season(request, db)
            else:
                selected_season = db_mod.get_current_season(db)

            q_staff_cats = db.query(db_mod.Category)
            q_staff_subs = db.query(db_mod.Subscriber).filter(db_mod.Subscriber.status == "accepted")
            if selected_season:
                q_staff_cats = q_staff_cats.filter(db_mod.Category.season_id == selected_season.id)
                q_staff_subs = q_staff_subs.filter(db_mod.Subscriber.season_id == selected_season.id)

            categories = q_staff_cats.order_by(db_mod.Category.id.asc()).all()
            categories_dict = [
                {
                    "id": c.id,
                    "name": c.name,
                    "amount": float(c.amount or 0.0),
                    "max_cycles": int(c.max_cycles or 1),
                    "max_installments": int(c.max_installments or 12),
                    "start_date": c.start_date.strftime("%Y-%m-%d") if c.start_date else "",
                    "end_date": c.end_date.strftime("%Y-%m-%d") if c.end_date else ""
                }
                for c in categories
            ]
            import json
            categories_json = json.dumps(categories_dict)
            
            # تحميل مشتركي الموسم المختار مسبقا وتمريرهم كمتغير JSON
            subs = q_staff_subs.all()
            subscribers_dict = {}
            for s in subs:
                cat = s.category or ""
                if cat not in subscribers_dict:
                    subscribers_dict[cat] = []
                subscribers_dict[cat].append({"id": s.id, "number": s.subscriber_number, "name": s.name})
            subscribers_json = json.dumps(subscribers_dict)

            return templates.TemplateResponse(request=request, name="staff_dashboard.html", context={
                "request": request,
                "staff": staff,
                "categories": categories,
                "categories_json": categories_json,
                "subscribers_json": subscribers_json,
                "all_seasons": all_seasons,
                "selected_season": selected_season,
                "registration_open": is_registration_open(db),
                "now": datetime.datetime.now()
            })

        # التحقق إذا كان المسجل مشتركاً
        sub_id = request.session.get("sub_id")
        if not sub_id:
            return RedirectResponse(url="/login")

        sub = db.query(db_mod.Subscriber).filter(db_mod.Subscriber.id == sub_id).first()
        if not sub:
            request.session.clear()
            return RedirectResponse(url="/login")

        # إذا كان الموسم التابع لهذا الحساب قد أُرشف، نحول المشترك تلقائياً لحسابه في الموسم النشط أو نغلق الجلسة
        if db_mod.is_season_archived(db, getattr(sub, "season_id", None)):
            active_linked = db_mod.get_linked_subscriber_accounts(db, sub, exclude_archived=True)
            if active_linked:
                sub = next((a for a in active_linked if a.status == "accepted"), active_linked[-1])
                sub_id = sub.id
                request.session["sub_id"] = int(sub.id)
            else:
                request.session.clear()
                return RedirectResponse(url="/login")

        # تحديث وقت آخر ظهور وحالة الاتصال وتسجيل الزيارة
        sub.last_seen = db_mod.get_utc_now()
        _online_subscribers[int(sub.id)] = time.time()
        db.commit()
        log_site_visit(db, page="/million-hakbah", sub_id=int(sub.id), request=request)

        # إذا لم يتم قبول المشترك بعد أو تم رفض طلبه، أعد توجيهه لصفحة الانتظار/الرفض
        if (sub.status or "pending") in ("pending", "rejected"):
            return RedirectResponse(url="/pending")

        # ─── توليد الأقساط اليومية المفقودة حتى اليوم (للمقبولين فقط، وليس للمستبعدين) ───
        # يضمن هذا أن رقم الدورة الظاهر للمشترك يتزامن مع التاريخ الفعلي
        if (sub.status or "") == "accepted":
            try:
                _ensure_daily_payments(db, sub)
            except Exception as _epay_err:
                print(f"[Dashboard] تحذير: فشل توليد الأقساط التلقائية: {_epay_err}", flush=True)

        # Load payments for the subscriber
        payments = db.query(db_mod.Payment).filter(db_mod.Payment.subscriber_id == sub_id)\
                     .order_by(db_mod.Payment.cycle_number, db_mod.Payment.installment_number).all()

        sub_season_id = getattr(sub, "season_id", None)

        # جلب الفائزين في نفس فئة المشترك ونفس موسمه فقط (بدون استعلامات N+1 وبدون خلط قرعة المستبعدين بالأسبوعية)
        category_winners = []
        if sub.category:
            q_cat_subs = db.query(db_mod.Subscriber.subscriber_number).filter(
                db_mod.Subscriber.category == sub.category
            )
            if sub_season_id:
                q_cat_subs = q_cat_subs.filter(db_mod.Subscriber.season_id == sub_season_id)
            cat_subscriber_numbers = [s[0] for s in q_cat_subs.all() if s[0]]

            q_cw = db.query(db_mod.Winner).filter(
                or_(
                    db_mod.Winner.subscriber_number.in_(cat_subscriber_numbers),
                    db_mod.Winner.draw_type.contains(sub.category)
                )
            )
            if sub_season_id:
                q_cw = q_cw.filter(db_mod.Winner.season_id == sub_season_id)
            category_winners = q_cw.order_by(db_mod.Winner.draw_date.desc(), db_mod.Winner.id.desc()).all()

        weekly_winners = []
        incentive_winners = []
        grand_winners = []

        for w in category_winners:
            d_type = (w.draw_type or "").strip()
            # استبعاد فائزي قرعة المستبعدين من جدول القرعات الثلاث حتى لا يظهروا في عمود الأسبوعية
            if "المستبعدين" in d_type or "مستبعدين" in d_type:
                continue
            w.cycle_display = w.cycle_number if w.cycle_number else 1
            if "تحفيز" in d_type:
                incentive_winners.append(w)
            elif "كبرى" in d_type or "الكبرى" in d_type:
                grand_winners.append(w)
            else:
                weekly_winners.append(w)

        max_rows = max(len(weekly_winners), len(incentive_winners), len(grand_winners)) if (weekly_winners or incentive_winners or grand_winners) else 0
        winners_table_rows = []
        for i in range(max_rows):
            winners_table_rows.append({
                "weekly": weekly_winners[i] if i < len(weekly_winners) else None,
                "incentive": incentive_winners[i] if i < len(incentive_winners) else None,
                "grand": grand_winners[i] if i < len(grand_winners) else None,
            })

        # جلب جوائز هذا المشترك تحديداً ضمن نفس الموسم
        today_dt = datetime.datetime.now()
        q_sub_win = db.query(db_mod.Winner).filter(db_mod.Winner.subscriber_number == sub.subscriber_number)
        if getattr(sub, "season_id", None):
            q_sub_win = q_sub_win.filter(db_mod.Winner.season_id == sub.season_id)
        all_sub_winnings = q_sub_win.order_by(db_mod.Winner.draw_date.desc()).all()
        
        # الجوائز الحديثة التي تم الفوز بها خلال آخر 24 ساعة (تظهر في البانر التنبيهي المؤقت لليوم الأول فقط)
        recent_winnings = []
        for w in all_sub_winnings:
            if w.draw_date:
                diff_sec = (today_dt - w.draw_date).total_seconds()
                if 0 <= diff_sec <= 86400:  # 86400 ثانية = 24 ساعة
                    recent_winnings.append(w)

        # الإشعارات غير المشاهدة فقط لجرس التنبيهات والنافذة المنبثقة (تختفي بمجرد فتحها ورؤيتها)
        sub_winnings = [w for w in all_sub_winnings if not getattr(w, 'is_notif_seen', False)]
        has_won_weekly = any("اسبوعية" in (w.draw_type or "") or "أسبوعية" in (w.draw_type or "") for w in all_sub_winnings)
        has_won_grand = any("كبرى" in (w.draw_type or "") or "الكبرى" in (w.draw_type or "") for w in all_sub_winnings)
        excluded_win_record = next(
            (w for w in all_sub_winnings if "المستبعدين" in (w.draw_type or "") or "مستبعدين" in (w.draw_type or "")),
            None
        )
        
        # Fetch category info (مفلترة بموسم المشترك لمنع تداخل الفئات المتشابهة بين المواسم)
        category_info = None
        if sub.category:
            q_cinfo = db.query(db_mod.Category).filter(db_mod.Category.name == sub.category)
            if sub_season_id:
                category_info = q_cinfo.filter(db_mod.Category.season_id == sub_season_id).first()
            if not category_info:
                category_info = q_cinfo.first()
        else:
            print(f"[Dashboard] تنبيه: المشترك {sub.id} ليس لديه فئة محددة.", flush=True)

        # تصفية الأقساط ضمن حدود الفئة فقط (تجنب احتساب أقساط خارج max_cycles/max_installments)
        max_cycles_limit = category_info.max_cycles if category_info else None
        max_inst_limit   = category_info.max_installments if category_info else None

        def is_within_limits(p):
            if max_cycles_limit is not None and (p.cycle_number or 0) > max_cycles_limit:
                return False
            if max_inst_limit is not None and (p.installment_number or 0) > max_inst_limit:
                return False
            return True

        valid_payments = [p for p in payments if is_within_limits(p)]

        # Prepare safe payment display values
        today_dt = datetime.datetime.now()
        # إجمالي المسدد: جميع الأقساط المدفوعة ضمن الحدود
        total_paid = sum((p.amount or 0) for p in valid_payments if p.is_paid)
        # إجمالي المتبقي (المتأخر): الأقساط غير المدفوعة المستحقة حتى اليوم فقط (لا المستقبلية)
        total_due  = sum((p.amount or 0) for p in valid_payments if not p.is_paid and (p.due_date or today_dt) <= today_dt)

        # المبلغ المستهدف الإجمالي من أول الهكبة إلى نهايتها
        target_amount = 0.0
        if category_info:
            if category_info.prize_amount and category_info.prize_amount > 0:
                target_amount = float(category_info.prize_amount)
            elif category_info.amount:
                max_c = category_info.max_cycles or 1
                max_i = category_info.max_installments or 1
                target_amount = float(category_info.amount * max_c * max_i)

        # المبلغ المستحق = المستهدف الكلي ناقص المسدد
        remaining_target = max(0.0, target_amount - total_paid)
        # الاستبدال: payments تُستخدم لاحقاً للعرض - نستخدم valid_payments بدلاً منها
        payments = valid_payments
        for p in payments:
            if isinstance(p.due_date, datetime.datetime):
                p.due_date_str = p.due_date.strftime('%Y-%m-%d')
            else:
                p.due_date_str = str(p.due_date) if p.due_date else 'غير محدد'

            if isinstance(p.paid_date, datetime.datetime):
                p.paid_date_str = p.paid_date.strftime('%Y-%m-%d %H:%M')
            else:
                p.paid_date_str = str(p.paid_date) if p.paid_date else '-'

        # Calculate cycle and installment progress
        sorted_payments = sorted(payments, key=lambda x: (x.cycle_number or 0, x.installment_number or 0))
        
        current_cycle = 1
        current_installment = 1
        completed_cycles = 0
        max_cycles = category_info.max_cycles if category_info else 10
        max_installments = category_info.max_installments if category_info else 12

        if sorted_payments:
            # الدورة الحالية = أعلى رقم دورة موجود في سجلات المشترك
            # (أحدث دورة حسب التاريخ بغض النظر عن وضع السداد)
            current_cycle = max((p.cycle_number or 1) for p in sorted_payments)

            # القسط الحالي = أول قسط غير مسدد في الدورة الحالية (إن وُجد)
            # أو آخر قسط في الدورة الحالية إن كانت كلها مسدودة
            current_cycle_all = [p for p in sorted_payments if (p.cycle_number or 1) == current_cycle]
            unpaid_current = [p for p in current_cycle_all if not p.is_paid]
            if unpaid_current:
                current_installment = int(unpaid_current[0].installment_number or 1)
            elif current_cycle_all:
                current_installment = int(current_cycle_all[-1].installment_number or 1)
            else:
                current_installment = 1

            if category_info:
                cycle_groups = {}
                for p in sorted_payments:
                    c_num = p.cycle_number or 1
                    cycle_groups.setdefault(c_num, []).append(p)
                for c_num, c_payments in cycle_groups.items():
                    paid_count = sum(1 for p in c_payments if p.is_paid)
                    if paid_count >= max_installments:
                        completed_cycles += 1

        workflow_data = {
            "current_cycle": current_cycle,
            "current_installment": current_installment,
            "completed_cycles": completed_cycles,
            "max_cycles": max_cycles,
            "max_installments": max_installments,
            "payments_current_cycle": sorted(
                [p for p in sorted_payments if p.cycle_number == current_cycle],
                key=lambda x: (int(x.installment_number) if str(x.installment_number).isdigit() else 0)
            )
        }
        # Calculate financial status dynamically
        fin_status = db_mod.calculate_financial_status(sub, db)

        # ترتيب المدفوعات تنازلياً: أحدث دورة وأحدث قسط في الأعلى
        sorted_payments_desc = sorted(
            sorted_payments,
            key=lambda x: (-(x.cycle_number or 0), -(x.installment_number or 0))
        )

        # جلب الرسائل التوعوية والتعليمية والتذكيرية النشطة والغير منتهية الصلاحية
        now_time = datetime.datetime.now()
        announcements = db.query(db_mod.SubscriberMessage).filter(
            db_mod.SubscriberMessage.is_active == True,
            (db_mod.SubscriberMessage.start_date == None) | (db_mod.SubscriberMessage.start_date <= now_time),
            (db_mod.SubscriberMessage.end_date == None) | (db_mod.SubscriberMessage.end_date >= now_time),
            (db_mod.SubscriberMessage.target_category == 'all') | (db_mod.SubscriberMessage.target_category == None) | (db_mod.SubscriberMessage.target_category == sub.category)
        ).order_by(db_mod.SubscriberMessage.priority.asc(), db_mod.SubscriberMessage.id.desc()).all()

        # ─── احتساب إحصائيات الانضباط في السداد (للأيقونات التحفيزية) ───
        # أقساط الدورة الحالية فقط
        current_cycle_payments = workflow_data["payments_current_cycle"]
        on_time_count   = 0   # سُدِّد في موعده أو قبله
        late_count      = 0   # سُدِّد متأخراً (paid_date > due_date)
        unpaid_overdue  = 0   # لم يُسدَّد وتاريخه مضى
        today_date = now_time.date()

        for p in current_cycle_payments:
            p_due = p.due_date.date() if isinstance(p.due_date, datetime.datetime) else (p.due_date if isinstance(p.due_date, datetime.date) else None)
            if p.is_paid:
                p_paid = p.paid_date.date() if isinstance(p.paid_date, datetime.datetime) else (p.paid_date if isinstance(p.paid_date, datetime.date) else None)
                # القسط المسدد بدون تاريخ سداد مسجل يُعامل كمسدد في موعده حتى لا يُظلم المشترك
                if (not p_paid) or (not p_due) or (p_paid <= p_due):
                    on_time_count += 1
                    setattr(p, 'punctuality_status', 'on_time')
                else:
                    late_count += 1
                    setattr(p, 'punctuality_status', 'late')
            else:
                if p_due and p_due < today_date:
                    unpaid_overdue += 1
                    setattr(p, 'punctuality_status', 'unpaid_overdue')
                else:
                    setattr(p, 'punctuality_status', 'upcoming')

        # ─── حساب الأهلية الفعلية للتحفيزية والجائزة الكبرى (مطابقة لقواعد السحب الحقيقية) ───
        inc_keys = ["incentive_allow_late_3", "incentive_allow_late_2", "incentive_allow_late_1"]
        inc_set_map = {
            r.key: str(r.value or "").strip()
            for r in db.query(db_mod.Setting).filter(db_mod.Setting.key.in_(inc_keys)).all()
        }
        if inc_set_map.get("incentive_allow_late_3") == "1":
            max_late_inc = 3
        elif inc_set_map.get("incentive_allow_late_2") == "1":
            max_late_inc = 2
        elif inc_set_map.get("incentive_allow_late_1") == "1":
            max_late_inc = 1
        else:
            max_late_inc = 0

        is_sub_excluded = ((sub.status or "").strip().lower() == "excluded")
        is_incentive_elig_real = (
            (not is_sub_excluded)
            and (fin_status == "committed")
            and ((on_time_count + late_count) > 0)
            and (late_count <= max_late_inc)
            and (unpaid_overdue == 0)
        )

        # حساب أهلية الجائزة الكبرى الفعلية عبر نفس دالة التقييم الموحدة (تأهل في جميع أسابيع الفترة)
        is_grand_elig_real = False
        grand_status_note = "يُشترط التأهل للتحفيزية في جميع أسابيع الفترة"
        if is_sub_excluded:
            grand_status_note = "الحساب مستبعد إدارياً"
        elif has_won_grand:
            grand_status_note = "🏆 فزت بالجائزة الكبرى سابقاً في هذا الموسم"
        elif sub.category:
            try:
                from api.v1.draw import _evaluate_grand_prize_per_category
                gp_eval = _evaluate_grand_prize_per_category(
                    db=db,
                    season_id=sub_season_id,
                    category=sub.category,
                    selected_period=1,
                )
                gp_cats = gp_eval.get("categories") or []
                if gp_cats:
                    gp_cat = gp_cats[0]
                    if any(x.get("sub_id") == sub.id for x in gp_cat.get("qualified", [])):
                        is_grand_elig_real = True
                        grand_status_note = "✅ مؤهل في جميع أسابيع الفترة حتى الآن"
                    else:
                        excl_rec = next((x for x in gp_cat.get("excluded", []) if x.get("sub_id") == sub.id), None)
                        if excl_rec and excl_rec.get("reason"):
                            grand_status_note = excl_rec["reason"]
            except Exception:
                is_grand_elig_real = (not is_sub_excluded) and is_incentive_elig_real

        season_name = sub.season.name if (hasattr(sub, 'season') and sub.season) else (category_info.season.name if (category_info and hasattr(category_info, 'season') and category_info.season) else "الموسم الأول")

        # ─── جلب جميع حسابات المشترك في الفئات المختلفة (مع إخفاء المواسم المؤرشفة تماماً) ───
        linked_accounts = db_mod.get_linked_subscriber_accounts(db, sub, exclude_archived=True)
        subscribed_cat_names = {
            (a.category or "").strip() for a in linked_accounts if a.category
        }

        target_season_id = sub.season_id or (category_info.season_id if category_info else None)
        if not target_season_id:
            curr_s_obj = db_mod.get_current_season(db)
            target_season_id = curr_s_obj.id if curr_s_obj else None

        archived_s_ids = db_mod.get_archived_season_ids(db)
        cat_q = db.query(db_mod.Category).filter(db_mod.Category.is_active == True)
        if target_season_id:
            cat_q = cat_q.filter(db_mod.Category.season_id == target_season_id)
        if archived_s_ids:
            cat_q = cat_q.filter(~db_mod.Category.season_id.in_(archived_s_ids))
        all_season_categories = cat_q.order_by(db_mod.Category.id.asc()).all()
        if not all_season_categories:
            fallback_q = db.query(db_mod.Category).filter(db_mod.Category.is_active == True)
            if archived_s_ids:
                fallback_q = fallback_q.filter(~db_mod.Category.season_id.in_(archived_s_ids))
            all_season_categories = fallback_q.order_by(db_mod.Category.id.asc()).all()

        subscribed_base_cats = {
            db_mod.get_base_category_name(a.category)
            for a in linked_accounts
            if a.category
            and (getattr(a, "status", None) or "").strip().lower() != "rejected"
            and (target_season_id is None or getattr(a, "season_id", None) is None or a.season_id == target_season_id)
        }

        available_other_categories = [
            c for c in all_season_categories
            if db_mod.get_base_category_name(c.name) not in subscribed_base_cats
        ]

        return templates.TemplateResponse(request=request, name="dashboard.html", context={
            "request": request,
            "sub": sub,
            "season_name": season_name,
            "linked_accounts": linked_accounts,
            "all_season_categories": all_season_categories,
            "available_other_categories": available_other_categories,
            "subscribed_cat_names": subscribed_cat_names,
            "payments": sorted_payments_desc,
            "winners": category_winners,
            "winners_table_rows": winners_table_rows,
            "weekly_winners": weekly_winners,
            "incentive_winners": incentive_winners,
            "grand_winners": grand_winners,
            "category_info": category_info,
            "workflow_data": workflow_data,
            "total_paid": total_paid,
            "total_due": total_due,
            "target_amount": target_amount,
            "remaining_target": remaining_target,
            "fin_status": fin_status,
            "sub_winnings": sub_winnings,
            "all_sub_winnings": all_sub_winnings,
            "recent_winnings": recent_winnings,
            "has_won_weekly": has_won_weekly,
            "has_won_grand": has_won_grand,
            "is_sub_excluded": is_sub_excluded,
            "excluded_win_record": excluded_win_record,
            "max_late_inc": max_late_inc,
            "is_incentive_elig_real": is_incentive_elig_real,
            "is_grand_elig_real": is_grand_elig_real,
            "grand_status_note": grand_status_note,
            "announcements": announcements,
            "now": now_time,
            # إحصائيات الانضباط للأيقونات التحفيزية
            "on_time_count":  on_time_count,
            "late_count":     late_count,
            "unpaid_overdue": unpaid_overdue,
        })
    except Exception as e:
        print(f"[Dashboard Error]: {str(e)}", flush=True)
        traceback.print_exc()
        return HTMLResponse(content="<h2>حدث خطأ أثناء تحميل لوحة التحكم. يرجى التواصل مع الإدارة.</h2>", status_code=500)


@app.post("/api/subscriber/switch-account")
async def switch_subscriber_account(
    request: Request,
    target_sub_id: int = Form(...),
    db: Session = Depends(get_db)
):
    """التبديل السلس بين حسابات المشترك المسجلة في الفئات المختلفة"""
    sub_id = request.session.get("sub_id")
    if not sub_id:
        return JSONResponse(status_code=401, content={"success": False, "message": "يرجى تسجيل الدخول أولاً"})

    current_sub = db.get(db_mod.Subscriber, int(sub_id))
    if not current_sub:
        return JSONResponse(status_code=404, content={"success": False, "message": "الحساب الحالي غير موجود"})

    linked = db_mod.get_linked_subscriber_accounts(db, current_sub, exclude_archived=True)
    allowed_ids = {a.id for a in linked}
    if int(target_sub_id) not in allowed_ids:
        return JSONResponse(status_code=403, content={"success": False, "message": "غير مصرح بالانتقال لهذا الحساب أو أنه يتبع موسماً مؤرشفاً، يرجى التواصل مع الإدارة."})

    target_sub = db.get(db_mod.Subscriber, int(target_sub_id))
    if not target_sub:
        return JSONResponse(status_code=404, content={"success": False, "message": "الحساب المطلوب غير موجود"})

    request.session["sub_id"] = int(target_sub.id)
    now_ts = int(time.time())
    request.session["last_activity"] = now_ts
    _online_subscribers[int(target_sub.id)] = float(now_ts)

    redirect_url = "/pending" if (target_sub.status or "pending") == "pending" else "/million-hakbah"
    return JSONResponse(content={
        "success": True,
        "redirect": redirect_url,
        "category": target_sub.category,
        "subscriber_number": target_sub.subscriber_number
    })


@app.post("/api/subscriber/join-category")
async def subscriber_join_another_category(
    request: Request,
    category_id: int = Form(...),
    number_id: int = Form(...),
    db: Session = Depends(get_db)
):
    """اشتراك المشترك الحالي في فئة إضافية أخرى من داخل حسابه (مرة واحدة فقط لكل فئة)"""
    sub_id = request.session.get("sub_id")
    if not sub_id:
        return JSONResponse(status_code=401, content={"success": False, "message": "يرجى تسجيل الدخول أولاً"})

    current_sub = db.get(db_mod.Subscriber, int(sub_id))
    if not current_sub:
        return JSONResponse(status_code=404, content={"success": False, "message": "الحساب غير موجود"})

    cat_record = db.get(db_mod.Category, int(category_id))
    if not cat_record or not cat_record.is_active:
        return JSONResponse(status_code=400, content={"success": False, "message": "الفئة المختارة غير متاحة حالياً."})

    # التحقق الصارم: حساب واحد فقط للمشترك في نفس الفئة الأساسية مهما تعددت مجموعاتها!
    linked_accounts = db_mod.get_linked_subscriber_accounts(db, current_sub, exclude_archived=True)
    existing_same = db_mod.find_existing_account_in_same_base_category(
        db,
        current_sub.phone,
        cat_record.name,
        season_id=cat_record.season_id or current_sub.season_id,
        linked_accounts=linked_accounts,
    )
    if existing_same:
        return JSONResponse(
            status_code=400,
            content={
                "success": False,
                "message": f"أنت مشترك بالفعل في نفس الفئة ({existing_same.category} — رقم #{existing_same.subscriber_number or '-'})، ولا يُسمح بأكثر من حساب واحد في نفس الفئة مهما تعددت مجموعاتها."
            }
        )

    num_record = db.query(db_mod.SubscriberNumber).filter(
        db_mod.SubscriberNumber.id == int(number_id),
        db_mod.SubscriberNumber.category_id == int(category_id),
        db_mod.SubscriberNumber.is_reserved == False
    ).first()

    if not num_record:
        return JSONResponse(status_code=400, content={"success": False, "message": "عذراً، هذا الرقم غير متاح أو تم حجزه للتو. يرجى اختيار رقم آخر."})

    try:
        new_sub = db_mod.Subscriber(
            name=current_sub.name,
            phone=current_sub.phone,
            password=current_sub.password,
            national_id=current_sub.national_id,
            address=current_sub.address,
            email=current_sub.email,
            category=cat_record.name,
            season_id=cat_record.season_id or current_sub.season_id,
            selected_number_id=num_record.id,
            subscriber_number=num_record.number,
            status="accepted" if current_sub.status == "accepted" else "pending"
        )
        db.add(new_sub)
        db.flush()

        num_record.is_reserved = True
        num_record.subscriber_id = new_sub.id

        # توليد الأقساط المستحقة للفئة الجديدة
        db_mod.ensure_daily_payments(db, new_sub)

        admin_notif = db_mod.AdminNotification(
            message=f"قام المشترك {current_sub.name} ({current_sub.phone}) بالاشتراك في فئة إضافية ({cat_record.name}) برقم {num_record.number}",
            type="new_subscriber"
        )
        db.add(admin_notif)
        db.commit()

        # الانتقال التلقائي إلى الحساب الجديد
        request.session["sub_id"] = int(new_sub.id)
        _online_subscribers[int(new_sub.id)] = time.time()

        return JSONResponse(content={
            "success": True,
            "new_sub_id": new_sub.id,
            "message": f"تم اشتراكك في ({cat_record.name}) برقم (#{num_record.number}) بنجاح! يمكنك الآن التبديل بين حساباتك من الأعلى."
        })
    except Exception as e:
        db.rollback()
        return JSONResponse(status_code=500, content={"success": False, "message": f"حدث خطأ أثناء إتمام الاشتراك: {str(e)}"})

@app.get("/pending", response_class=HTMLResponse)
async def pending_page(request: Request, db: Session = Depends(get_db)):
    """صفحة انتظار القبول من الإدارة للمشتركين الجدد"""
    sub_id = request.session.get("sub_id")
    if not sub_id:
        return RedirectResponse(url="/login")
    sub = db.query(db_mod.Subscriber).filter(db_mod.Subscriber.id == sub_id).first()
    if not sub:
        request.session.clear()
        return RedirectResponse(url="/login")
    if db_mod.is_season_archived(db, getattr(sub, "season_id", None)):
        active_linked = db_mod.get_linked_subscriber_accounts(db, sub, exclude_archived=True)
        if active_linked:
            sub = next((a for a in active_linked if a.status == "accepted"), active_linked[-1])
            request.session["sub_id"] = int(sub.id)
        else:
            request.session.clear()
            return RedirectResponse(url="/login")
    # التحقق من انتهاء مهلة الـ 48 ساعة للطلب المعلق وتحرير الرقم قبل عرض الصفحة
    _expire_pending_subscriber_if_needed(db, sub)

    # إذا تم قبوله بالفعل، وجّهه للوحة التحكم
    if sub.status == "accepted":
        return RedirectResponse(url="/million-hakbah")
    # جلب بيانات الفئة لعرض مبلغ القسط
    category_info = None
    if sub.category:
        category_info = db.query(db_mod.Category).filter(db_mod.Category.name == sub.category).first()
    return templates.TemplateResponse(request=request, name="pending.html", context={
        "request": request,
        "sub": sub,
        "category_info": category_info
    })


@app.post("/api/subscriber/acknowledge-rejection")
async def acknowledge_rejection_and_delete(request: Request, db: Session = Depends(get_db)):
    """حذف سجل طلب الانضمام المرفوض نهائياً بعد مشاهدة المشترك لرسالة الرفض وخروجه منها"""
    sub_id = request.session.get("sub_id")
    if not sub_id:
        request.session.clear()
        return JSONResponse(content={"success": True, "redirect": "/login"})

    sub = db.get(db_mod.Subscriber, int(sub_id))
    if not sub:
        request.session.clear()
        return JSONResponse(content={"success": True, "redirect": "/login"})

    # حماية صارمة: لا يُحذف أبداً إلا الحساب الذي حالته rejected فعلاً
    if (sub.status or "").strip().lower() != "rejected":
        return JSONResponse(status_code=400, content={"success": False, "message": "هذا الحساب ليس في حالة رفض"})

    try:
        # 1. التأكد من تحرير أي رقم محجوز
        db.query(db_mod.SubscriberNumber).filter(
            db_mod.SubscriberNumber.subscriber_id == sub.id
        ).update({
            db_mod.SubscriberNumber.is_reserved: False,
            db_mod.SubscriberNumber.subscriber_id: None
        }, synchronize_session=False)
        if sub.selected_number_id:
            sel_num = db.get(db_mod.SubscriberNumber, sub.selected_number_id)
            if sel_num:
                sel_num.is_reserved = False
                sel_num.subscriber_id = None
            sub.selected_number_id = None

        # 2. تنظيف سجلات الزيارات والأقساط غير المسددة المرتبطة بالطلب المرفوض
        db.query(db_mod.VisitLog).filter(db_mod.VisitLog.subscriber_id == sub.id).delete(synchronize_session=False)
        db.query(db_mod.Payment).filter(
            db_mod.Payment.subscriber_id == sub.id,
            db_mod.Payment.is_paid == False
        ).delete(synchronize_session=False)

        # 3. حذف سجل الطلب المرفوض وإغلاق الجلسة
        _online_subscribers.pop(int(sub.id), None)
        db.delete(sub)
        db.commit()
        request.session.clear()
        return JSONResponse(content={"success": True, "redirect": "/login"})
    except Exception as e:
        db.rollback()
        logger.exception("Acknowledge rejection delete error: %s", e)
        return JSONResponse(status_code=500, content={"success": False, "message": "حدث خطأ أثناء إغلاق الطلب"})


@app.post("/mark-notifications-seen")
async def mark_notifications_seen(request: Request, db: Session = Depends(get_db)):
    """تحديث حالة إشعارات الفوز للمشترك لتصبح مقروءة/مشاهدة فتختفي من جرس التنبيهات"""
    sub_id = request.session.get("sub_id")
    if not sub_id:
        return JSONResponse(status_code=401, content={"ok": False, "error": "Unauthorized"})
    sub = db.query(db_mod.Subscriber).filter(db_mod.Subscriber.id == sub_id).first()
    if not sub:
        return JSONResponse(status_code=404, content={"ok": False, "error": "Subscriber not found"})
    
    db.query(db_mod.Winner).filter(
        db_mod.Winner.subscriber_number == sub.subscriber_number,
        or_(db_mod.Winner.is_notif_seen == False, db_mod.Winner.is_notif_seen == None)
    ).update({"is_notif_seen": True}, synchronize_session=False)
    db.commit()
    return JSONResponse(content={"ok": True})


# وظيفة إرسال الرسائل النصية
def send_sms_notification(phone: str, message: str):
    """
    هذه الوظيفة تعمل كقالب لربط أي بوابة رسائل (SMS Gateway).
    يجب عليك وضع رابط API الخاص بمزود الخدمة لديك هنا.
    """
    try:
        # مثال لمنطق الربط مع مزود خدمة (مثل Twilio أو مزود محلي)
        # api_url = "https://api.smsprovider.com/send"
        # params = {
        #     "apiKey": "YOUR_API_KEY",
        #     "to": phone,
        #     "message": message
        # }
        # response = requests.get(api_url, params=params)
        # return response.status_code == 200
        print(f"[SMS Simulator] إرسال إلى {phone}: {message}")
        return True
    except Exception as e:
        print(f"[SMS Error]: {str(e)}")
        return False

# مسار لجلب المشتركين التابعين لفئة معينة في الموسم النشط (يستخدمه الموظف في الواجهة)
@app.get("/api/staff/subscribers/{cat_name}")
async def get_subs_by_category(cat_name: str, request: Request, db: Session = Depends(get_db)):
    try:
        _get_staff_id(request)
    except PermissionError:
        return JSONResponse(status_code=401, content={"message": "غير مصرح"})

    curr_season = db_mod.get_current_season(db)
    q = db.query(db_mod.Subscriber).filter(
        db_mod.Subscriber.category == cat_name,
        db_mod.Subscriber.status == "accepted"
    )
    if curr_season:
        q = q.filter(db_mod.Subscriber.season_id == curr_season.id)
    subs = q.all()
    return [{"id": s.id, "number": s.subscriber_number, "name": s.name} for s in subs]


@app.get("/api/staff/search-subscribers")
async def search_staff_subscribers(
    request: Request,
    q: str = "",
    db: Session = Depends(get_db),
):
    """بحث سريع بالاسم أو الهاتف أو الرقم الدائم، مع تجميع جميع فئات المشترك في الموسم النشط."""
    try:
        _get_staff_id(request)
    except (PermissionError, ValueError):
        return JSONResponse(status_code=401, content={"message": "غير مصرح"})

    query_text = (q or "").strip()
    if not query_text:
        return []

    curr_season = db_mod.get_current_season(db)
    like_pattern = f"%{query_text}%"

    sub_q = db.query(db_mod.Subscriber).filter(
        db_mod.Subscriber.status == "accepted",
        or_(
            db_mod.Subscriber.name.ilike(like_pattern),
            db_mod.Subscriber.phone.ilike(like_pattern),
            db_mod.Subscriber.subscriber_number.ilike(like_pattern),
        ),
    )
    if curr_season:
        sub_q = sub_q.filter(db_mod.Subscriber.season_id == curr_season.id)

    matches = sub_q.order_by(db_mod.Subscriber.name.asc(), db_mod.Subscriber.id.asc()).limit(60).all()
    if not matches:
        return []

    # جلب مبالغ الفئات للعرض السريع
    cat_q = db.query(db_mod.Category)
    if curr_season:
        cat_q = cat_q.filter(db_mod.Category.season_id == curr_season.id)
    cat_amounts = {
        (c.name or "").strip(): float(c.amount or 0.0)
        for c in cat_q.all()
    }

    # تجميع الحسابات حسب الشخص (رقم الهاتف أو الاسم الموحد)
    grouped = {}
    ordered_keys = []
    for s in matches:
        phone_key = re.sub(r"\D", "", (s.phone or ""))
        person_key = phone_key if phone_key else f"name:{(s.name or '').strip().lower()}"
        if person_key not in grouped:
            grouped[person_key] = {
                "person_key": person_key,
                "name": s.name or "",
                "phone": s.phone or "",
                "accounts": [],
            }
            ordered_keys.append(person_key)

        cat_name = (s.category or "").strip()
        grouped[person_key]["accounts"].append({
            "id": int(s.id),
            "category": cat_name,
            "number": s.subscriber_number or "-",
            "amount": cat_amounts.get(cat_name, 0.0),
        })

    return [grouped[k] for k in ordered_keys[:20]]

@app.get("/api/staff/subscriber-info/{sub_id}")
async def get_staff_subscriber_info(sub_id: int, request: Request, db: Session = Depends(get_db)):
    """جلب معلومات مستحقات المشترك والقسط القادم لمساعدة الموظف على السداد الدقيق دون تضارب"""
    try:
        _get_staff_id(request)
    except PermissionError:
        return JSONResponse(status_code=401, content={"message": "غير مصرح"})

    sub = db.get(db_mod.Subscriber, sub_id)
    if not sub:
        return JSONResponse(status_code=404, content={"message": "المشترك غير موجود"})

    db_mod.ensure_daily_payments(db, sub)

    cat = db.query(db_mod.Category).filter(func.lower(db_mod.Category.name) == func.lower(sub.category)).first()
    cat_amount = cat.amount if cat else 0.0

    unpaid_payments = db.query(db_mod.Payment).filter(
        db_mod.Payment.subscriber_id == sub_id,
        db_mod.Payment.is_paid == False
    ).order_by(db_mod.Payment.cycle_number.asc(), db_mod.Payment.installment_number.asc()).all()

    now = datetime.datetime.now()
    overdue_count = sum(1 for p in unpaid_payments if p.due_date and p.due_date < now)
    total_unpaid = sum(p.amount for p in unpaid_payments)

    next_inst = None
    if unpaid_payments:
        first_unpaid = unpaid_payments[0]
        next_inst = {
            "cycle": first_unpaid.cycle_number,
            "installment": first_unpaid.installment_number,
            "amount": first_unpaid.amount,
            "due_date": first_unpaid.due_date.strftime("%Y-%m-%d") if first_unpaid.due_date else None,
            "is_overdue": bool(first_unpaid.due_date and first_unpaid.due_date < now)
        }

    return {
        "id": sub.id,
        "name": sub.name,
        "number": sub.subscriber_number,
        "category": sub.category,
        "category_amount": cat_amount,
        "next_installment": next_inst,
        "total_unpaid": total_unpaid,
        "unpaid_count": len(unpaid_payments),
        "overdue_count": overdue_count
    }


def _get_staff_id(request: Request) -> int:
    raw_staff_id = request.session.get("staff_id")
    if raw_staff_id is None:
        raise PermissionError("غير مصرح للموظفين فقط")
    return int(raw_staff_id)


def process_staff_payment(
    db: Session,
    staff_id: int,
    subscriber_id: int,
    amount: float,
    note: str,
    client_reference: str = None
):
    staff_obj = db.get(db_mod.Staff, staff_id) if staff_id else None
    if staff_obj and (staff_obj.role or "").strip() == "مشاهد":
        raise PermissionError("صلاحية «مشاهد» للعرض فقط ولا يُسمح بتسجيل السداد.")

    if amount <= 0:
        raise ValueError("المبلغ يجب أن يكون أكبر من صفر")

    sub = db.query(db_mod.Subscriber).filter(db_mod.Subscriber.id == subscriber_id).first()
    if not sub:
        raise ValueError("المشترك غير موجود")

    if client_reference:
        existing_payment = db.query(db_mod.Payment).filter(
            db_mod.Payment.subscriber_id == subscriber_id,
            db_mod.Payment.client_reference == client_reference,
            db_mod.Payment.is_paid == True
        ).first()
        if existing_payment:
            return sub

    # ضمان توليد الأقساط اليومية المجدولة حتى اليوم قبل تخصيص الدفعة
    db_mod.ensure_daily_payments(db, sub)

    cat = db.query(db_mod.Category).filter(func.lower(db_mod.Category.name) == func.lower(sub.category)).first()
    cat_amount = cat.amount if cat else 0
    max_i = cat.max_installments if cat else 12
    max_c = cat.max_cycles if cat else 10
    cat_start = (cat.start_date.date() if hasattr(cat.start_date, 'date') else cat.start_date) if (cat and cat.start_date) else None

    if cat_amount <= 0:
        raise ValueError("خطأ في بيانات فئة المشترك، يرجى مراجعة الإدارة")

    remaining = amount
    now = datetime.datetime.now()

    # 1. سداد الأقساط غير المسددة المستحقة أولاً بأول (FIFO)
    targets = db.query(db_mod.Payment).filter(
        db_mod.Payment.subscriber_id == subscriber_id,
        db_mod.Payment.is_paid == False
    ).order_by(db_mod.Payment.cycle_number.asc(), db_mod.Payment.installment_number.asc()).all()

    for p in targets:
        if remaining <= 0:
            break

        if remaining < p.amount:
            balance = p.amount - remaining
            p.amount = remaining
            p.is_paid = True
            p.paid_date = now
            p.staff_id = staff_id
            p.is_staff_settled = False
            p.client_reference = client_reference
            p.note = db_mod.build_installment_note(is_paid=True, due_date=p.due_date, paid_date=now, user_note=note, is_partial=True)

            db.add(db_mod.Payment(
                subscriber_id=subscriber_id,
                amount=balance,
                due_date=p.due_date,
                is_paid=False,
                cycle_number=p.cycle_number,
                installment_number=p.installment_number,
                note=db_mod.build_installment_note(is_paid=False, due_date=p.due_date, is_partial=True)
            ))
            remaining = 0
        else:
            p.is_paid = True
            p.paid_date = now
            p.staff_id = staff_id
            p.is_staff_settled = False
            p.client_reference = client_reference
            p.note = db_mod.build_installment_note(is_paid=True, due_date=p.due_date, paid_date=now, user_note=note)
            remaining -= p.amount

    # 2. في حالة وجود فائض، يتم تسجيله كأقساط مقدمة مع ضبط التواريخ المجدولة الصحيحة
    if remaining > 0 and cat_amount > 0:
        last_p = db.query(db_mod.Payment).filter(
            db_mod.Payment.subscriber_id == subscriber_id
        ).order_by(db_mod.Payment.cycle_number.desc(), db_mod.Payment.installment_number.desc()).first()

        curr_c, curr_i = 1, 1
        if last_p:
            curr_c = last_p.cycle_number or 1
            curr_i = (last_p.installment_number or 0) + 1
            if curr_i > max_i:
                curr_i = 1
                curr_c += 1

        safety_counter = 0
        max_safety = max_c * max_i

        while remaining > 0 and curr_c <= max_c and safety_counter < max_safety:
            safety_counter += 1
            pay_now = min(remaining, cat_amount)
            is_partial = (pay_now < cat_amount)

            # حساب تاريخ الاستحقاق المجدول الطبيعي للقسط
            if cat_start:
                day_offset = (curr_c - 1) * max_i + (curr_i - 1)
                sched_due = datetime.datetime.combine(cat_start + datetime.timedelta(days=day_offset), datetime.time.min)
            else:
                sched_due = now

            exists = db.query(db_mod.Payment).filter(
                db_mod.Payment.subscriber_id == subscriber_id,
                db_mod.Payment.cycle_number == curr_c,
                db_mod.Payment.installment_number == curr_i
            ).first()

            if exists:
                if exists.is_paid:
                    curr_i += 1
                    if curr_i > max_i:
                        curr_i = 1
                        curr_c += 1
                    continue
                else:
                    if pay_now < exists.amount:
                        balance = exists.amount - pay_now
                        exists.amount = pay_now
                        exists.is_paid = True
                        exists.paid_date = now
                        exists.staff_id = staff_id
                        exists.is_staff_settled = False
                        exists.client_reference = client_reference
                        exists.note = db_mod.build_installment_note(is_paid=True, due_date=exists.due_date, paid_date=now, user_note=note, is_partial=True)
                        db.add(db_mod.Payment(
                            subscriber_id=subscriber_id,
                            amount=balance,
                            due_date=exists.due_date,
                            is_paid=False,
                            cycle_number=curr_c,
                            installment_number=curr_i,
                            note=db_mod.build_installment_note(is_paid=False, due_date=exists.due_date, is_partial=True)
                        ))
                    else:
                        exists.amount = pay_now
                        exists.is_paid = True
                        exists.paid_date = now
                        exists.staff_id = staff_id
                        exists.is_staff_settled = False
                        exists.client_reference = client_reference
                        exists.note = db_mod.build_installment_note(is_paid=True, due_date=exists.due_date, paid_date=now, user_note=note)
            else:
                db.add(db_mod.Payment(
                    subscriber_id=subscriber_id,
                    amount=pay_now,
                    due_date=sched_due,
                    paid_date=now,
                    is_paid=True,
                    cycle_number=curr_c,
                    installment_number=curr_i,
                    staff_id=staff_id,
                    note=db_mod.build_installment_note(is_paid=True, due_date=sched_due, paid_date=now, user_note=note, is_partial=is_partial),
                    is_staff_settled=False,
                    client_reference=client_reference
                ))
                if is_partial:
                    db.add(db_mod.Payment(
                        subscriber_id=subscriber_id,
                        amount=cat_amount - pay_now,
                        due_date=sched_due,
                        is_paid=False,
                        cycle_number=curr_c,
                        installment_number=curr_i,
                        note=db_mod.build_installment_note(is_paid=False, due_date=sched_due, is_partial=True)
                    ))

            remaining -= pay_now
            curr_i += 1
            if curr_i > max_i:
                curr_i = 1
                curr_c += 1

    admin_notif = db_mod.AdminNotification(
        message=f"تم استلام مبلغ {amount} ريال من المشترك {sub.name}",
        type="payment_received"
    )
    db.add(admin_notif)

    return sub


# مسار معالجة سداد الموظف للمشترك
@app.post("/staff/submit-payment")
async def staff_submit_payment(
    request: Request,
    subscriber_id: int = Form(...),
    amount: float = Form(...),
    note: str = Form(""),
    client_reference: Optional[str] = Form(None),
    db: Session = Depends(get_db)
):
    try:
        staff_id = _get_staff_id(request)
        sub = process_staff_payment(db, staff_id, subscriber_id, amount, note, client_reference)
        db.commit()
        db.refresh(sub)

        await manager.notify_subscriber(subscriber_id, "refresh_dashboard")

        staff_obj = db.get(db_mod.Staff, staff_id) if staff_id else None
        staff_name = staff_obj.name if staff_obj else ""
        sms_cfg = db_mod.get_payment_sms_settings(db)
        sms_msg = db_mod.render_payment_sms_message(db, sub, amount, staff_name=staff_name)
        raw_phone = (sub.phone or "").strip()
        phone_number = ("+" + raw_phone) if (raw_phone and not raw_phone.startswith("+")) else raw_phone
        send_sms_notification(phone_number, sms_msg)

        return JSONResponse(content={
            "success": True,
            "message": "تم تسجيل السداد بنجاح",
            "sms_prompt_enabled": bool(sms_cfg["prompt_enabled"] and raw_phone),
            "sms_phone": raw_phone,
            "sms_text": sms_msg,
            "subscriber_name": sub.name or "",
            "subscriber_number": sub.subscriber_number or "",
            "amount": float(amount or 0.0),
        })
    except PermissionError as e:
        return JSONResponse(status_code=401, content={"message": str(e)})
    except ValueError as e:
        db.rollback()
        return JSONResponse(status_code=400, content={"message": str(e)})
    except Exception as e:
        db.rollback()
        print(f"[Staff Payment Error]: {str(e)}")
        return JSONResponse(status_code=500, content={"message": "حدث خطأ أثناء معالجة العملية"})


@app.post("/staff/sync-payments")
async def staff_sync_payments(request: Request, db: Session = Depends(get_db)):
    try:
        staff_id = _get_staff_id(request)
    except PermissionError as e:
        return JSONResponse(status_code=401, content={"message": str(e)})

    try:
        payload = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"message": "طلب غير صالح"})

    payments = []
    if isinstance(payload, dict):
        payments = payload.get("payments") if isinstance(payload.get("payments"), list) else []
    elif isinstance(payload, list):
        payments = payload

    if not payments:
        return JSONResponse(status_code=400, content={"message": "لا توجد دفعات للمزامنة"})

    processed = 0
    try:
        for item in payments:
            if not isinstance(item, dict):
                continue
            subscriber_id = int(item.get("subscriber_id", 0))
            amount = float(item.get("amount", 0))
            note = item.get("note", "")
            client_reference = item.get("client_reference")
            process_staff_payment(db, staff_id, subscriber_id, amount, note, client_reference)
            processed += 1

        db.commit()
        return JSONResponse(content={"success": True, "message": f"تم مزامنة {processed} دفعة بنجاح"})
    except ValueError as e:
        db.rollback()
        return JSONResponse(status_code=400, content={"message": str(e)})
    except Exception as e:
        db.rollback()
        print(f"[Staff Sync Payment Error]: {str(e)}")
        return JSONResponse(status_code=500, content={"message": "حدث خطأ أثناء مزامنة المدفوعات"})


@app.post("/api/staff/change-password")
async def change_staff_password(
    request: Request,
    db: Session = Depends(get_db),
):
    """تغيير كلمة المرور لحساب الموظف أو المحاسب أو المدير من داخل لوحة التحكم."""
    try:
        staff_id = _get_staff_id(request)
    except (PermissionError, ValueError) as e:
        return JSONResponse(status_code=401, content={"success": False, "message": str(e)})

    try:
        payload = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"success": False, "message": "بيانات الطلب غير صالحة"})

    current_password = str(payload.get("current_password") or "")
    new_password = str(payload.get("new_password") or "").strip()
    confirm_password = str(payload.get("confirm_password") or "").strip()

    if not current_password:
        return JSONResponse(status_code=400, content={"success": False, "message": "يرجى إدخال كلمة المرور الحالية"})
    if len(new_password) < 6:
        return JSONResponse(status_code=400, content={"success": False, "message": "كلمة المرور الجديدة يجب أن تكون 6 أحرف أو أرقام على الأقل"})
    if new_password != confirm_password:
        return JSONResponse(status_code=400, content={"success": False, "message": "كلمة المرور الجديدة وتأكيدها غير متطابقتين"})

    staff = db.get(db_mod.Staff, staff_id)
    if not staff:
        return JSONResponse(status_code=404, content={"success": False, "message": "الحساب غير موجود"})

    is_current_valid = security.verify_password(current_password, staff.password)
    if not is_current_valid and staff.password and not staff.password.startswith(('$2b$', '$2a$', '$2y$')):
        is_current_valid = (staff.password == current_password)

    if not is_current_valid:
        return JSONResponse(status_code=400, content={"success": False, "message": "كلمة المرور الحالية غير صحيحة"})

    if new_password == current_password:
        return JSONResponse(status_code=400, content={"success": False, "message": "كلمة المرور الجديدة مطابقة للحالية"})

    try:
        staff.password = security.hash_password(new_password)
        db.commit()
        return JSONResponse(content={"success": True, "message": "تم تحديث كلمة المرور بنجاح ✅"})
    except Exception as e:
        db.rollback()
        logger.exception("Staff change password failed: %s", e)
        return JSONResponse(status_code=500, content={"success": False, "message": "حدث خطأ أثناء حفظ كلمة المرور الجديدة"})


@app.get("/api/staff/my-payments")
async def get_staff_my_payments(
    request: Request,
    date_from: str = "",
    date_to: str = "",
    category: str = "",
    search: str = "",
    filter_staff_id: str = "",
    db: Session = Depends(get_db),
):
    """
    جلب سجل تسديدات الموظف:
    - الموظف العادي: تظهر له تسديداته هو فقط بشكل صارم.
    - المدير: يظهر له ملخص كم سدد كل موظف للمشتركين مع إمكانية الفلترة حسب الموظف والتاريخ والفئة.
    """
    try:
        staff_id = _get_staff_id(request)
    except (PermissionError, ValueError) as e:
        return JSONResponse(status_code=401, content={"success": False, "message": str(e)})

    try:
        current_staff = db.get(db_mod.Staff, staff_id)
        if not current_staff:
            return JSONResponse(status_code=401, content={"success": False, "message": "الحساب غير موجود"})

        is_manager = (current_staff.role == "مدير")

        q = (
            db.query(db_mod.Payment, db_mod.Subscriber, db_mod.Staff)
            .join(db_mod.Subscriber, db_mod.Payment.subscriber_id == db_mod.Subscriber.id)
            .outerjoin(db_mod.Staff, db_mod.Payment.staff_id == db_mod.Staff.id)
            .filter(db_mod.Payment.is_paid == True)
        )
        if not is_manager:
            # الموظف العادي يرى تسديداته فقط لا غير
            q = q.filter(db_mod.Payment.staff_id == staff_id)

        rows = q.order_by(db_mod.Payment.paid_date.desc(), db_mod.Payment.id.desc()).all()

        parsed_from = None
        parsed_to = None
        if date_from and date_from.strip():
            try:
                parsed_from = datetime.date.fromisoformat(date_from.strip())
            except ValueError:
                parsed_from = None
        if date_to and date_to.strip():
            try:
                parsed_to = datetime.date.fromisoformat(date_to.strip())
            except ValueError:
                parsed_to = None

        cat_filter = (category or "").strip()
        if cat_filter in ("الكل", "all", "ALL"):
            cat_filter = ""
        search_q = (search or "").strip().lower()

        # فلتر الموظف (يعمل للمدير فقط)
        target_staff_filter = (filter_staff_id or "").strip() if is_manager else ""
        if target_staff_filter in ("all", "الكل"):
            target_staff_filter = ""

        today_date = datetime.date.today()
        today_amount = 0.0
        today_payments = 0
        today_sub_ids = set()

        all_categories = set()
        filtered_payments = []
        daily_map = {}
        filtered_sub_ids = set()
        total_amount = 0.0

        # تجميع إحصائيات كل موظف (للمدير فقط)
        staff_summary_map = {}
        if is_manager:
            all_staff_members = db.query(db_mod.Staff).order_by(db_mod.Staff.id.asc()).all()
            for st in all_staff_members:
                staff_summary_map[str(st.id)] = {
                    "staff_key": str(st.id),
                    "staff_name": st.name or st.staff_id_code or f"موظف #{st.id}",
                    "staff_role": st.role or "موظف",
                    "total_amount": 0.0,
                    "payments_count": 0,
                    "sub_ids": set(),
                    "today_amount": 0.0,
                    "today_sub_ids": set(),
                    "today_payments": 0,
                }

        for p, sub, st in rows:
            eff_dt = p.paid_date or p.due_date
            eff_date = eff_dt.date() if eff_dt else None
            amt = float(p.amount or 0.0)
            cat_name = (sub.category or "").strip()
            if cat_name:
                all_categories.add(cat_name)

            p_staff_key = str(p.staff_id) if p.staff_id is not None else "unassigned"
            p_staff_name = (st.name if st else ("الإدارة / سداد مباشر" if p.staff_id is None else f"موظف #{p.staff_id}"))
            p_staff_role = (st.role if st else "إدارة")

            if is_manager and p_staff_key not in staff_summary_map:
                staff_summary_map[p_staff_key] = {
                    "staff_key": p_staff_key,
                    "staff_name": p_staff_name,
                    "staff_role": p_staff_role,
                    "total_amount": 0.0,
                    "payments_count": 0,
                    "sub_ids": set(),
                    "today_amount": 0.0,
                    "today_sub_ids": set(),
                    "today_payments": 0,
                }

            # تحصيل اليوم لكل موظف (للمدير)
            if is_manager and eff_date == today_date:
                sm_entry = staff_summary_map[p_staff_key]
                sm_entry["today_amount"] += amt
                sm_entry["today_payments"] += 1
                sm_entry["today_sub_ids"].add(sub.id)

            # تحصيل اليوم للبطاقة العلوية (مع مراعاة فلتر الموظف إن اختاره المدير)
            matches_staff_filter = (not target_staff_filter) or (p_staff_key == target_staff_filter)
            if eff_date == today_date and matches_staff_filter:
                today_amount += amt
                today_payments += 1
                today_sub_ids.add(sub.id)

            # تطبيق فلاتر التاريخ والفئة والبحث
            if parsed_from and (eff_date is None or eff_date < parsed_from):
                continue
            if parsed_to and (eff_date is None or eff_date > parsed_to):
                continue
            if cat_filter and cat_name != cat_filter:
                continue

            clean_note = (p.note or "").split("|")[0].strip()
            if search_q:
                haystack = f"{sub.name or ''} {sub.subscriber_number or ''} {sub.phone or ''} {clean_note} {p_staff_name}".lower()
                if search_q not in haystack:
                    continue

            # تحديث ملخص كل موظف ضمن الفترة المفلترة (قبل تطبيق فلتر الموظف الفردي ليبقى جدول المقارنة كاملاً للمدير)
            if is_manager:
                sm_entry = staff_summary_map[p_staff_key]
                sm_entry["total_amount"] += amt
                sm_entry["payments_count"] += 1
                sm_entry["sub_ids"].add(sub.id)

            if not matches_staff_filter:
                continue

            total_amount += amt
            filtered_sub_ids.add(sub.id)

            day_key = eff_date.isoformat() if eff_date else "غير محدد"
            if day_key not in daily_map:
                daily_map[day_key] = {
                    "date": day_key,
                    "total_amount": 0.0,
                    "payments_count": 0,
                    "sub_ids": set(),
                }
            daily_map[day_key]["total_amount"] += amt
            daily_map[day_key]["payments_count"] += 1
            daily_map[day_key]["sub_ids"].add(sub.id)

            filtered_payments.append({
                "id": p.id,
                "subscriber_id": sub.id,
                "subscriber_name": sub.name or "-",
                "subscriber_number": sub.subscriber_number or "-",
                "subscriber_phone": sub.phone or "-",
                "category": cat_name or "-",
                "amount": amt,
                "installment_number": p.installment_number or 0,
                "cycle_number": p.cycle_number or 0,
                "paid_date_str": eff_dt.strftime("%Y-%m-%d") if eff_dt else "-",
                "paid_time_str": eff_dt.strftime("%H:%M") if eff_dt else "-",
                "paid_datetime_str": eff_dt.strftime("%Y-%m-%d %H:%M") if eff_dt else "-",
                "note": clean_note or "-",
                "staff_name": p_staff_name,
            })

        daily_summary = []
        for day_key in sorted(daily_map.keys(), reverse=True):
            d_obj = daily_map[day_key]
            daily_summary.append({
                "date": d_obj["date"],
                "total_amount": round(d_obj["total_amount"], 2),
                "payments_count": d_obj["payments_count"],
                "unique_subscribers": len(d_obj["sub_ids"]),
            })

        staff_summary = []
        staff_list = []
        if is_manager:
            for item in staff_summary_map.values():
                staff_summary.append({
                    "staff_key": item["staff_key"],
                    "staff_name": item["staff_name"],
                    "staff_role": item["staff_role"],
                    "total_amount": round(item["total_amount"], 2),
                    "payments_count": item["payments_count"],
                    "unique_subscribers": len(item["sub_ids"]),
                    "today_amount": round(item["today_amount"], 2),
                    "today_subscribers": len(item["today_sub_ids"]),
                    "today_payments": item["today_payments"],
                })
                staff_list.append({
                    "key": item["staff_key"],
                    "name": item["staff_name"],
                    "role": item["staff_role"],
                })
            # ترتيب الموظفين حسب الأعلى تحصيلاً خلال الفترة المحددة
            staff_summary.sort(key=lambda x: (-x["total_amount"], -x["payments_count"], x["staff_name"]))

        return JSONResponse(content={
            "success": True,
            "is_manager": is_manager,
            "summary": {
                "total_amount": round(total_amount, 2),
                "payments_count": len(filtered_payments),
                "unique_subscribers": len(filtered_sub_ids),
                "today_amount": round(today_amount, 2),
                "today_payments": today_payments,
                "today_subscribers": len(today_sub_ids),
            },
            "staff_summary": staff_summary,
            "staff_list": staff_list,
            "daily_summary": daily_summary,
            "payments": filtered_payments,
            "categories": sorted(all_categories),
        })
    except Exception as e:
        print(f"[Staff My Payments Error]: {str(e)}")
        return JSONResponse(status_code=500, content={"success": False, "message": "حدث خطأ أثناء جلب سجل التسديدات"})


# ─── إدارة الدورات والأقساط للفئات (نفس منطق تطبيق سطح المكتب) ───
@app.post("/api/cycles/save-settings")
async def save_cycle_settings_api(request: Request, db: Session = Depends(get_db)):
    """حفظ إعدادات الدورات والأقساط للفئة المحددة (متاح للمدير فقط)"""
    staff_id = request.session.get("staff_id")
    if not staff_id:
        return JSONResponse(status_code=401, content={"success": False, "message": "غير مصرح - يرجى تسجيل الدخول كمدير"})
    staff = db.query(db_mod.Staff).filter(db_mod.Staff.id == staff_id).first()
    if not staff or staff.role != "مدير":
        return JSONResponse(status_code=403, content={"success": False, "message": "صلاحية غير كافية - متاح للمدير فقط"})

    try:
        body = await request.json()
        cat_id = int(body.get("category_id"))
        cycles = int(body.get("max_cycles"))
        inst_per_cycle = int(body.get("max_installments"))
        start_date_str = body.get("start_date")
        end_date_str = body.get("end_date")

        cat = db.get(db_mod.Category, cat_id)
        if not cat:
            return JSONResponse(status_code=404, content={"success": False, "message": "الفئة غير موجودة"})

        cat.max_cycles = cycles
        cat.max_installments = inst_per_cycle

        if start_date_str:
            s_d = datetime.date.fromisoformat(start_date_str)
            cat.start_date = datetime.datetime.combine(s_d, datetime.time.min)
        if end_date_str:
            e_d = datetime.date.fromisoformat(end_date_str)
            cat.end_date = datetime.datetime.combine(e_d, datetime.time.min)

        db.commit()
        return JSONResponse(content={
            "success": True,
            "message": f"تم حفظ إعدادات الفئة {cat.name} بنجاح",
            "category": {
                "id": cat.id,
                "name": cat.name,
                "max_cycles": cat.max_cycles,
                "max_installments": cat.max_installments,
                "start_date": cat.start_date.strftime("%Y-%m-%d") if cat.start_date else "",
                "end_date": cat.end_date.strftime("%Y-%m-%d") if cat.end_date else ""
            }
        })
    except ValueError:
        return JSONResponse(status_code=400, content={"success": False, "message": "يرجى إدخال أرقام وتواريخ صحيحة"})
    except Exception as e:
        db.rollback()
        logger.exception("Cycle settings save error: %s", e)
        return JSONResponse(status_code=500, content={"success": False, "message": "حدث خطأ داخلي أثناء حفظ الإعدادات"})


@app.post("/api/cycles/generate-schedule")
async def generate_cycle_schedule_api(request: Request, db: Session = Depends(get_db)):
    """توليد جدول الأقساط لجميع المشتركين في الفئة المحددة (نفس منطق تطبيق سطح المكتب)"""
    staff_id = request.session.get("staff_id")
    if not staff_id:
        return JSONResponse(status_code=401, content={"success": False, "message": "غير مصرح - يرجى تسجيل الدخول كمدير"})
    staff = db.query(db_mod.Staff).filter(db_mod.Staff.id == staff_id).first()
    if not staff or staff.role != "مدير":
        return JSONResponse(status_code=403, content={"success": False, "message": "صلاحية غير كافية - متاح للمدير فقط"})

    try:
        body = await request.json()
        cat_id = int(body.get("category_id"))
        cycles = int(body.get("max_cycles"))
        inst_per_cycle = int(body.get("max_installments"))
        start_date_str = body.get("start_date")

        total_installments = cycles * inst_per_cycle
        if total_installments < 1:
            return JSONResponse(status_code=400, content={"success": False, "message": "يجب أن يكون إجمالي الأقساط قسطاً واحداً على الأقل"})

        start_date = datetime.date.fromisoformat(start_date_str) if start_date_str else datetime.date.today()

        cat = db.get(db_mod.Category, cat_id)
        if not cat:
            return JSONResponse(status_code=404, content={"success": False, "message": "الفئة غير موجودة"})

        cat.max_cycles = cycles
        cat.max_installments = inst_per_cycle
        cat.start_date = datetime.datetime.combine(start_date, datetime.time.min)

        # حساب تاريخ النهاية تلقائياً
        days = (total_installments - 1) * 1
        end_date = start_date + datetime.timedelta(days=days)
        cat.end_date = datetime.datetime.combine(end_date, datetime.time.min)
        db.commit()

        subs = db.query(db_mod.Subscriber).filter(db_mod.Subscriber.category == cat.name).all()
        if not subs:
            return JSONResponse(status_code=400, content={"success": False, "message": "لا يوجد مشتركون في هذه الفئة حالياً"})

        sub_ids = [sub.id for sub in subs]
        existing = set(
            db.query(db_mod.Payment.subscriber_id, db_mod.Payment.cycle_number, db_mod.Payment.installment_number)
            .filter(db_mod.Payment.subscriber_id.in_(sub_ids))
            .all()
        )

        total_created = 0
        new_payments = []
        for c_idx in range(1, cycles + 1):
            for i_idx in range(1, inst_per_cycle + 1):
                global_idx = (c_idx - 1) * inst_per_cycle + (i_idx - 1)
                days_to_add = global_idx
                due_date = start_date + datetime.timedelta(days=days_to_add)
                due_datetime = datetime.datetime.combine(due_date, datetime.time.min)

                for sub in subs:
                    if (sub.id, c_idx, i_idx) not in existing:
                        new_p = db_mod.Payment(
                            subscriber_id=sub.id,
                            amount=cat.amount,
                            due_date=due_datetime,
                            is_paid=False,
                            cycle_number=c_idx,
                            installment_number=i_idx,
                            note=f"دورة {c_idx} - قسط {i_idx}"
                        )
                        new_payments.append(new_p)
                        existing.add((sub.id, c_idx, i_idx))
                        total_created += 1

        if new_payments:
            db.add_all(new_payments)
            db.commit()

        return JSONResponse(content={
            "success": True,
            "message": f"تم توليد {total_created} سجل دفع بنجاح لـ {len(subs)} مشترك",
            "total_created": total_created,
            "subs_count": len(subs)
        })
    except ValueError:
        return JSONResponse(status_code=400, content={"success": False, "message": "يرجى إدخال أرقام وتواريخ صحيحة"})
    except Exception as e:
        db.rollback()
        return JSONResponse(status_code=500, content={"success": False, "message": f"حدث خطأ أثناء التوليد: {str(e)}"})


def reshape_arabic(text: str) -> str:
    try:
        return get_display(reshape(text))
    except Exception:
        return text

@app.get("/download-statement")
async def download_statement(request: Request, db: Session = Depends(get_db)):
    sub_id = request.session.get("sub_id")
    if not sub_id:
        return RedirectResponse(url="/login")

    sub = db.query(db_mod.Subscriber).filter(db_mod.Subscriber.id == sub_id).first()
    if not sub:
        request.session.clear()
        return RedirectResponse(url="/login")

    payments = db.query(db_mod.Payment).filter(db_mod.Payment.subscriber_id == sub_id)
    payments = payments.order_by(db_mod.Payment.cycle_number, db_mod.Payment.installment_number).all()

    # جلب بيانات الفئة للتصفية ضمن الحدود
    _cat_info = None
    if sub.category:
        _cat_info = db.query(db_mod.Category).filter(db_mod.Category.name == sub.category).first()

    _max_c = _cat_info.max_cycles if _cat_info else None
    _max_i = _cat_info.max_installments if _cat_info else None

    def _in_limits(p):
        if _max_c is not None and (p.cycle_number or 0) > _max_c:
            return False
        if _max_i is not None and (p.installment_number or 0) > _max_i:
            return False
        return True

    payments = [p for p in payments if _in_limits(p)]

    _now_dt = datetime.datetime.now()
    total_paid = sum((p.amount or 0) for p in payments if p.is_paid)
    total_due  = sum((p.amount or 0) for p in payments if not p.is_paid and (p.due_date or _now_dt) <= _now_dt)
    total_all  = total_paid + total_due

    # ── جلب إعدادات الشركة ──
    def get_setting(key, default=""):
        s = db.query(db_mod.Setting).filter(db_mod.Setting.key == key).first()
        return s.value if s else default

    company_name       = get_setting("company_name",             "هكبة المليون")
    company_legal_name = get_setting("company_legal_name",       "الاسبوعية")
    company_record     = get_setting("company_commercial_record", "")
    company_logo_path  = get_setting("company_logo_path",        "")

    # ── إعداد الخط ──
    buffer = BytesIO()
    c = canvas.Canvas(buffer, pagesize=A4)
    W, H = A4
    M = 36

    font_name = "ArabicFont"
    possible_font_paths = [
        os.path.join(STATIC_DIR, "tahoma.ttf"),
        os.path.join(STATIC_DIR, "arial.ttf"),
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/tahoma.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/System/Library/Fonts/Cache/Arial.ttf",
    ]
    font_path = next((p for p in possible_font_paths if os.path.exists(p)), None)
    if font_path and font_name not in pdfmetrics.getRegisteredFontNames():
        try:
            pdfmetrics.registerFont(TTFont(font_name, font_path))
        except Exception:
            font_name = "Helvetica"
    elif font_name not in pdfmetrics.getRegisteredFontNames():
        font_name = "Helvetica"

    # ── الألوان ──
    from reportlab.lib.colors import HexColor, white, black
    GOLD        = HexColor("#c9a84c")
    DARK_GREEN  = HexColor("#052109")
    MID_GREEN   = HexColor("#0a3d0e")
    LIGHT_GREEN = HexColor("#e8f5e9")
    PAID_COLOR  = HexColor("#1b5e20")
    UNPAID_CLR  = HexColor("#b71c1c")
    ROW_ALT     = HexColor("#f1f8f1")
    ROW_EVEN    = HexColor("#ffffff")
    BORDER_CLR  = HexColor("#c8e6c9")
    GREY_TXT    = HexColor("#546e7a")

    # ── دالة رسم نص عربي ──
    def draw_ar(cv, x, y, text, size=10, color=black):
        cv.setFont(font_name, size)
        cv.setFillColor(color)
        cv.drawString(x, y, reshape_arabic(str(text)))

    # ── دالة رسم الترويسة ──
    def draw_header(cv, page_num=1):
        # خلفية الترويسة الخضراء الداكنة
        cv.setFillColor(DARK_GREEN)
        cv.roundRect(M, H - 132, W - 2*M, 120, 8, fill=1, stroke=0)

        # الشعار على اليسار
        static_logo = os.path.join(STATIC_DIR, "logo.png")
        logo_src = (company_logo_path if (company_logo_path and os.path.exists(company_logo_path))
                    else (static_logo if os.path.exists(static_logo) else ""))
        if logo_src:
            try:
                cv.drawImage(logo_src, M + 12, H - 122, width=68, height=68,
                             preserveAspectRatio=True, mask='auto')
            except Exception:
                pass

        # اسم الهكبة في الوسط
        cx = W / 2
        cv.setFillColor(GOLD)
        cv.setFont(font_name, 22)
        cv.drawCentredString(cx, H - 68, reshape_arabic(company_name))
        cv.setFont(font_name, 11)
        cv.setFillColor(white)
        cv.drawCentredString(cx, H - 84, reshape_arabic(company_legal_name))
        if company_record:
            cv.setFont(font_name, 8)
            cv.setFillColor(HexColor("#a5d6a7"))
            cv.drawCentredString(cx, H - 97, reshape_arabic(f"السجل التجاري: {company_record}"))

        # بيانات الكشف على اليمين
        cv.setFont(font_name, 9)
        cv.setFillColor(HexColor("#a5d6a7"))
        cv.drawRightString(W - M - 12, H - 62, reshape_arabic(f"تاريخ الإصدار: {datetime.date.today().strftime('%Y-%m-%d')}"))
        cv.setFont(font_name, 8)
        cv.setFillColor(HexColor("#69f0ae"))
        cv.drawRightString(W - M - 12, H - 76, reshape_arabic("كشف حساب المشترك"))
        cv.setFont(font_name, 8)
        cv.setFillColor(white)
        cv.drawRightString(W - M - 12, H - 90, reshape_arabic(f"صفحة {page_num}"))

        # خط ذهبي فاصل
        cv.setStrokeColor(GOLD)
        cv.setLineWidth(1.5)
        cv.line(M, H - 137, W - M, H - 137)

    # ══════════════════════ الصفحة الأولى ══════════════════════
    page_num = 1
    draw_header(c, page_num)
    y = H - 152

    # ── بطاقة ثنائية: المشترك | الهكبة ──
    BOX_H = 96
    half  = (W - 2*M) / 2

    c.setFillColor(LIGHT_GREEN)
    c.setStrokeColor(BORDER_CLR)
    c.setLineWidth(0.8)
    c.roundRect(M, y - BOX_H, W - 2*M, BOX_H, 6, fill=1, stroke=1)

    # خط فاصل عمودي
    c.setStrokeColor(HexColor("#b2dfdb"))
    c.setLineWidth(0.5)
    c.line(M + half, y - 10, M + half, y - BOX_H + 10)

    # عناوين القسمين
    c.setFillColor(DARK_GREEN)
    c.roundRect(M + 6,        y - 20, half - 12, 16, 3, fill=1, stroke=0)
    c.roundRect(M + half + 6, y - 20, half - 12, 16, 3, fill=1, stroke=0)
    draw_ar(c, M + 12,        y - 15, "بيانات المشترك", size=9, color=GOLD)
    draw_ar(c, M + half + 12, y - 15, "بيانات هكبة المليون", size=9, color=GOLD)

    # بيانات المشترك
    sub_rows = [
        ("الاسم الكامل",  sub.name or "—"),
        ("رقم المشترك",   sub.subscriber_number or "—"),
        ("رقم الهاتف",    sub.phone or "—"),
        ("الفئة",         sub.category or "—"),
    ]
    yi = y - 34
    for lbl, val in sub_rows:
        draw_ar(c, M + 12, yi, f"{lbl}:", size=8, color=GREY_TXT)
        draw_ar(c, M + 90, yi, val,        size=8, color=DARK_GREEN)
        yi -= 14

    # بيانات الهكبة
    hak_rows = [
        ("اسم المنظومة",   company_name),
        ("النوع",          company_legal_name or "منظومة ادخار"),
        ("إجمالي المسدّد", f"{total_paid:,.0f} ريال"),
        ("المتبقي",        f"{total_due:,.0f} ريال"),
    ]
    yi = y - 34
    for lbl, val in hak_rows:
        draw_ar(c, M + half + 12, yi, f"{lbl}:", size=8, color=GREY_TXT)
        draw_ar(c, M + half + 90, yi, val,        size=8, color=DARK_GREEN)
        yi -= 14

    y -= BOX_H + 12

    # ── عنوان الجدول ──
    c.setFillColor(MID_GREEN)
    c.roundRect(M, y - 18, W - 2*M, 18, 4, fill=1, stroke=0)
    draw_ar(c, M + 10, y - 13, "سجل الأقساط التفصيلي", size=10, color=GOLD)
    y -= 22

    # ── أعمدة الجدول ──
    COL_X = [M, M+52, M+120, M+200, M+290, M+375]
    HDRS  = ["الدورة/القسط", "المبلغ", "الاستحقاق", "تاريخ السداد", "الحالة", "ملاحظة"]
    ROW_H = 17

    def draw_table_header(cv, y_pos):
        cv.setFillColor(DARK_GREEN)
        cv.rect(M, y_pos - ROW_H, W - 2*M, ROW_H, fill=1, stroke=0)
        for i, h in enumerate(HDRS):
            draw_ar(cv, COL_X[i] + 3, y_pos - 12, h, size=8, color=GOLD)
        return y_pos - ROW_H

    y = draw_table_header(c, y)

    # ── صفوف الجدول ──
    for idx, p in enumerate(payments):
        if y < M + 75:
            c.showPage()
            page_num += 1
            draw_header(c, page_num)
            y = H - 158
            y = draw_table_header(c, y)

        row_color = ROW_EVEN if idx % 2 == 0 else ROW_ALT
        c.setFillColor(row_color)
        c.setStrokeColor(BORDER_CLR)
        c.setLineWidth(0.25)
        c.rect(M, y - ROW_H, W - 2*M, ROW_H, fill=1, stroke=1)

        due_date  = p.due_date.strftime('%Y-%m-%d')  if isinstance(p.due_date,  datetime.datetime) else str(p.due_date  or "—")
        paid_date = p.paid_date.strftime('%Y-%m-%d') if isinstance(p.paid_date, datetime.datetime) else "—"
        status_lbl = "مدفوع ✓" if p.is_paid else "غير مدفوع"
        status_clr = PAID_COLOR if p.is_paid else UNPAID_CLR
        note_short = (p.note or "").split("|")[0].strip()[:28]
        txt_clr    = HexColor("#1a2e1b")

        draw_ar(c, COL_X[0]+3, y-12, f"{p.cycle_number or '-'}/{p.installment_number or '-'}", size=8, color=txt_clr)
        draw_ar(c, COL_X[1]+3, y-12, f"{p.amount or 0:,.0f}", size=8, color=txt_clr)
        draw_ar(c, COL_X[2]+3, y-12, due_date,                size=7, color=txt_clr)
        draw_ar(c, COL_X[3]+3, y-12, paid_date,               size=7, color=txt_clr)
        draw_ar(c, COL_X[4]+3, y-12, status_lbl,              size=8, color=status_clr)
        draw_ar(c, COL_X[5]+3, y-12, note_short,              size=7, color=GREY_TXT)
        y -= ROW_H

    # ── ملخص نهائي ──
    if y < M + 58:
        c.showPage()
        page_num += 1
        draw_header(c, page_num)
        y = H - 160

    y -= 12
    c.setStrokeColor(GOLD)
    c.setLineWidth(1)
    c.line(M, y, W - M, y)
    y -= 6

    c.setFillColor(DARK_GREEN)
    c.roundRect(M, y - 50, W - 2*M, 50, 6, fill=1, stroke=0)

    blk_w = (W - 2*M) / 3
    summary = [
        ("إجمالي الأقساط",  f"{total_all:,.0f} ريال",  white),
        ("إجمالي المسدّد",  f"{total_paid:,.0f} ريال",  HexColor("#69f0ae")),
        ("المتبقي",          f"{total_due:,.0f} ريال",   HexColor("#ff8a80")),
    ]
    for i, (lbl, val, clr) in enumerate(summary):
        bx = M + i * blk_w
        if i > 0:
            c.setStrokeColor(HexColor("#1b5e20"))
            c.setLineWidth(0.4)
            c.line(bx, y - 8, bx, y - 44)
        draw_ar(c, bx + 8, y - 18, lbl, size=8,  color=HexColor("#a5d6a7"))
        draw_ar(c, bx + 8, y - 36, val, size=13, color=clr)

    # ── تذييل الصفحة ──
    c.setFont(font_name, 7)
    c.setFillColor(GREY_TXT)
    c.drawCentredString(W / 2, M + 8,
        reshape_arabic(f"صادر تلقائياً من منظومة {company_name} — {datetime.date.today().strftime('%Y-%m-%d')}"))

    c.save()
    buffer.seek(0)

    filename = f"statement_{sub.subscriber_number or sub.id}.pdf"
    return StreamingResponse(buffer, media_type="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="{filename}"'
    })

@app.get("/million-hakbah/download-statement")
@app.get("/million-hakbah/download_statement")
async def download_statement_alias(request: Request, db: Session = Depends(get_db)):
    return await download_statement(request, db)

@app.post("/update-profile")
async def update_profile(
    request: Request,
    name: str = Form(...),
    phone: str = Form(...),
    password: str = Form(""),
    db: Session = Depends(get_db)
):
    sub_id = request.session.get("sub_id")
    if not sub_id:
        return JSONResponse(status_code=401, content={"message": "غير مصرح لك"})

    # Ignore submitted name changes and keep the registered name unchanged.
    name = name.strip()
    phone = phone.strip()
    password = password.strip() if password else ""
    if not re.fullmatch(r"\d{9,15}", phone):
        return JSONResponse(status_code=400, content={"message": "أدخل رقم هاتف صالح مكون من 9 إلى 15 رقماً."})
    if password and len(password) < 6:
        return JSONResponse(status_code=400, content={"message": "كلمة المرور يجب أن تكون 6 أحرف على الأقل."})
        
    sub = db.query(db_mod.Subscriber).filter(db_mod.Subscriber.id == sub_id).first()
    if not sub:
        return JSONResponse(status_code=404, content={"message": "المشترك غير موجود"})
        
    # تحديث حسابات المواسم غير المؤرشفة فقط حتى يبقى أرشيف المواسم السابقة ثابتاً لا يتغير
    linked_accounts = db_mod.get_linked_subscriber_accounts(db, sub, exclude_archived=True)
    if not linked_accounts:
        return JSONResponse(status_code=403, content={"message": "لا يمكن تعديل بيانات حساب تابع لموسم مؤرشف، يرجى التواصل مع الإدارة."})
    linked_ids = {a.id for a in linked_accounts}
    archived_ids = db_mod.get_archived_season_ids(db)

    # Check if the new phone is used by another active (non-archived) subscriber
    if phone != sub.phone:
        q_phone = db.query(db_mod.Subscriber).filter(
            db_mod.Subscriber.phone == phone,
            ~db_mod.Subscriber.id.in_(linked_ids)
        )
        if archived_ids:
            q_phone = q_phone.filter(
                (db_mod.Subscriber.season_id == None) | (~db_mod.Subscriber.season_id.in_(archived_ids))
            )
        existing_phone = q_phone.first()
        if existing_phone:
            return JSONResponse(status_code=400, content={"message": "رقم الهاتف مسجل مسبقاً لمشترك آخر"})

    password_changed = False
    new_pwd_hash = None
    if password and password.strip():
        new_pwd_hash = security.hash_password(password)
        password_changed = True

    for acc in linked_accounts:
        if name:
            acc.name = name
        acc.phone = phone
        if new_pwd_hash:
            acc.password = new_pwd_hash
        
    try:
        db.commit()
        if password_changed:
            request.session.clear()
            return JSONResponse(content={"success": True, "message": "تم تحديث البيانات بنجاح. سيتم تسجيل خروجك.", "logout": True})
        return JSONResponse(content={"success": True, "message": "تم تحديث البيانات بنجاح."})
    except Exception as e:
        db.rollback()
        return JSONResponse(status_code=500, content={"message": f"حدث خطأ أثناء الحفظ: {str(e)}"})

@app.get("/api/check-status")
async def check_subscriber_status(request: Request, db: Session = Depends(get_db)):
    """فحص حالة المشترك الحالي - يستخدمه Polling في صفحة الانتظار"""
    sub_id = request.session.get("sub_id")
    if not sub_id:
        return JSONResponse(status_code=401, content={"status": "unauthenticated"})
    sub = db.query(db_mod.Subscriber).filter(db_mod.Subscriber.id == sub_id).first()
    if not sub:
        return JSONResponse(status_code=404, content={"status": "not_found"})
    _expire_pending_subscriber_if_needed(db, sub)
    return JSONResponse(content={"status": sub.status or "pending", "name": sub.name})

@app.api_route("/api/heartbeat", methods=["GET", "POST"])
async def user_heartbeat(request: Request, db: Session = Depends(get_db)):
    """تحديث نبضات اتصال المستخدم (مشترك أو موظف) للحفاظ على حالة المتصل الآن"""
    sub_id = request.session.get("sub_id")
    now_ts = time.time()
    if sub_id:
        sub_id_int = int(sub_id)
        _online_subscribers[sub_id_int] = now_ts
        request.session["last_activity"] = int(now_ts)
        try:
            now_utc = db_mod.get_utc_now()
            db.query(db_mod.Subscriber).filter(db_mod.Subscriber.id == sub_id_int).update({
                "last_seen": now_utc
            }, synchronize_session=False)
            db.commit()
        except Exception:
            db.rollback()
        return JSONResponse({"ok": True, "type": "subscriber", "id": sub_id_int})
    staff_id = request.session.get("staff_id")
    if staff_id:
        request.session["last_activity"] = int(now_ts)
        return JSONResponse({"ok": True, "type": "staff", "id": int(staff_id)})
    return JSONResponse({"ok": False, "type": "guest"})

@app.get("/api/stats/visitors")
async def get_site_visitors_stats(
    request: Request,
    period: str = "10m",
    scope: str = "season",
    db: Session = Depends(get_db)
):
    """إحصائيات الزيارات والمشتركين المتصلين حالياً للموظفين والإدارة مع دعم الموسم والفترة"""
    staff_id = request.session.get("staff_id")
    api_key_header = request.headers.get("x-api-key")
    from api.auth import get_configured_api_key
    admin_key = get_configured_api_key()
    api_key_valid = bool(api_key_header and secrets.compare_digest(api_key_header, admin_key))
    if not staff_id and not api_key_valid:
        return JSONResponse(status_code=403, content={"error": "غير مصرح"})

    # تحديد الموسم المختار عند طلب نطاق الموسم
    selected_season = None
    if scope != "all":
        selected_season = _get_admin_selected_season(request, db) if staff_id else db_mod.get_current_season(db)
    season_id = selected_season.id if selected_season else None

    # تحديد نافذة النشاط حسب الفلتر المختار
    period_map = {"10m": 10, "1h": 60, "24h": 1440}
    period_key = period if period in period_map else "10m"
    window_minutes = period_map[period_key]
    now_utc = db_mod.get_utc_now()
    cutoff_utc = now_utc - datetime.timedelta(minutes=window_minutes)

    q_online = db.query(db_mod.Subscriber).filter(
        db_mod.Subscriber.last_seen >= cutoff_utc
    )
    if season_id is not None:
        q_online = q_online.filter(db_mod.Subscriber.season_id == season_id)
    online_subs = q_online.order_by(db_mod.Subscriber.last_seen.desc()).all()

    # دمج المشتركين النشطين في كاش الذاكرة اللحظي ضمن نفس النطاق
    found_ids = {s.id for s in online_subs}
    memory_active_ids = [
        sid for sid, ts in _online_subscribers.items()
        if (time.time() - ts) <= (window_minutes * 60) and sid not in found_ids
    ]
    if memory_active_ids:
        q_mem = db.query(db_mod.Subscriber).filter(db_mod.Subscriber.id.in_(memory_active_ids))
        if season_id is not None:
            q_mem = q_mem.filter(db_mod.Subscriber.season_id == season_id)
        online_subs.extend(q_mem.all())

    # حساب عدد المتصلين الآن فعلياً (آخر 10 دقائق) لبطاقة "متصلون الآن" دائماً
    ten_min_cutoff = now_utc - datetime.timedelta(minutes=10)
    if period_key == "10m":
        realtime_online_count = len(online_subs)
    else:
        q_rt = db.query(db_mod.Subscriber.id).filter(db_mod.Subscriber.last_seen >= ten_min_cutoff)
        if season_id is not None:
            q_rt = q_rt.filter(db_mod.Subscriber.season_id == season_id)
        rt_ids = {r[0] for r in q_rt.all()}
        mem_10m_ids = [
            sid for sid, ts in _online_subscribers.items()
            if (time.time() - ts) <= 600 and sid not in rt_ids
        ]
        if mem_10m_ids:
            q_m10 = db.query(db_mod.Subscriber.id).filter(db_mod.Subscriber.id.in_(mem_10m_ids))
            if season_id is not None:
                q_m10 = q_m10.filter(db_mod.Subscriber.season_id == season_id)
            rt_ids.update(r[0] for r in q_m10.all())
        realtime_online_count = len(rt_ids)

    online_list = []
    for s in online_subs:
        diff_sec = max(0, (now_utc - s.last_seen).total_seconds()) if s.last_seen else 0
        mins = int(diff_sec // 60)
        online_list.append({
            "id": s.id,
            "name": s.name,
            "phone": s.phone or "",
            "subscriber_number": s.subscriber_number or "",
            "category": s.category or "",
            "status": s.status or "",
            "last_seen": s.last_seen.strftime("%Y-%m-%d %H:%M:%S") if s.last_seen else "",
            "minutes_ago": mins,
            "visit_count": s.visit_count or 0
        })

    # ترتيب القائمة بحيث يظهر الأحدث نشاطاً في البداية
    online_list.sort(key=lambda x: x["minutes_ago"])

    q_sub_visits = db.query(func.sum(db_mod.Subscriber.visit_count))
    q_visiting = db.query(func.count(db_mod.Subscriber.id)).filter(
        or_(db_mod.Subscriber.visit_count > 0, db_mod.Subscriber.last_seen != None)
    )
    q_total_subs = db.query(func.count(db_mod.Subscriber.id))
    if season_id is not None:
        q_sub_visits = q_sub_visits.filter(db_mod.Subscriber.season_id == season_id)
        q_visiting = q_visiting.filter(db_mod.Subscriber.season_id == season_id)
        q_total_subs = q_total_subs.filter(db_mod.Subscriber.season_id == season_id)

    total_sub_visits = int(q_sub_visits.scalar() or 0)
    visiting_subs = int(q_visiting.scalar() or 0)
    total_subs_count = int(q_total_subs.scalar() or 0)

    total_site_visits = int(db.query(func.count(db_mod.VisitLog.id)).scalar() or 0)
    anonymous_site_visits = int(
        db.query(func.count(db_mod.VisitLog.id)).filter(db_mod.VisitLog.subscriber_id == None).scalar() or 0
    )
    combined_total_visits = total_sub_visits + anonymous_site_visits

    today_start = datetime.datetime.combine(datetime.date.today(), datetime.time.min)
    today_visits = int(
        db.query(func.count(db_mod.VisitLog.id)).filter(
            db_mod.VisitLog.created_at >= today_start
        ).scalar() or 0
    )

    return JSONResponse(content={
        "online_count": realtime_online_count,
        "period_online_count": len(online_list),
        "online_subscribers": online_list,
        "total_subscriber_visits": total_sub_visits,
        "visiting_subscribers_count": visiting_subs,
        "total_subscribers_count": total_subs_count,
        "total_site_visits": total_site_visits,
        "anonymous_site_visits": anonymous_site_visits,
        "combined_total_visits": combined_total_visits,
        "today_site_visits": today_visits,
        "period": period_key,
        "scope": "all" if season_id is None else "season",
        "season_name": selected_season.name if selected_season else "كل المواسم"
    })


@app.get("/api/stats/visiting-subscribers")
async def get_visiting_subscribers_list(
    request: Request,
    mode: str = "visited",
    scope: str = "season",
    category: str = "",
    search: str = "",
    db: Session = Depends(get_db)
):
    """قائمة المشتركين حسب حالة زيارتهم للموقع (زاروا / لم يزوروا / الكل) مع الفلترة والبحث"""
    staff_id = request.session.get("staff_id")
    api_key_header = request.headers.get("x-api-key")
    from api.auth import get_configured_api_key
    admin_key = get_configured_api_key()
    api_key_valid = bool(api_key_header and secrets.compare_digest(api_key_header, admin_key))
    if not staff_id and not api_key_valid:
        return JSONResponse(status_code=403, content={"error": "غير مصرح"})

    selected_season = None
    if scope != "all":
        selected_season = _get_admin_selected_season(request, db) if staff_id else db_mod.get_current_season(db)
    season_id = selected_season.id if selected_season else None

    base_q = db.query(db_mod.Subscriber)
    if season_id is not None:
        base_q = base_q.filter(db_mod.Subscriber.season_id == season_id)

    total_all = int(base_q.count())
    visited_count = int(
        base_q.filter(or_(db_mod.Subscriber.visit_count > 0, db_mod.Subscriber.last_seen != None)).count()
    )
    never_visited_count = max(0, total_all - visited_count)

    # جلب أسماء الفئات المتوفرة في نفس النطاق
    cat_q = db.query(db_mod.Category.name)
    if season_id is not None:
        cat_q = cat_q.filter(db_mod.Category.season_id == season_id)
    cat_names = [r[0] for r in cat_q.order_by(db_mod.Category.id.asc()).all() if r[0]]

    q = base_q
    if mode == "visited":
        q = q.filter(or_(db_mod.Subscriber.visit_count > 0, db_mod.Subscriber.last_seen != None))
    elif mode == "never":
        q = q.filter(
            or_(db_mod.Subscriber.visit_count == None, db_mod.Subscriber.visit_count == 0),
            db_mod.Subscriber.last_seen == None
        )

    cat_clean = (category or "").strip()
    if cat_clean and cat_clean != "الكل":
        q = q.filter(db_mod.Subscriber.category == cat_clean)

    search_clean = (search or "").strip()
    if search_clean:
        like_pat = f"%{search_clean}%"
        q = q.filter(
            or_(
                db_mod.Subscriber.name.ilike(like_pat),
                db_mod.Subscriber.subscriber_number.ilike(like_pat),
                db_mod.Subscriber.phone.ilike(like_pat),
            )
        )

    total_matching = int(q.count())
    if mode == "never":
        rows = q.order_by(db_mod.Subscriber.id.desc()).limit(500).all()
    else:
        rows = q.order_by(
            db_mod.Subscriber.visit_count.desc(),
            db_mod.Subscriber.last_seen.desc()
        ).limit(500).all()

    now_utc = db_mod.get_utc_now()
    items = []
    for s in rows:
        has_visited = bool((s.visit_count or 0) > 0 or s.last_seen is not None)
        mins_ago = None
        if s.last_seen:
            mins_ago = int(max(0, (now_utc - s.last_seen).total_seconds()) // 60)
        items.append({
            "id": s.id,
            "name": s.name or "",
            "phone": s.phone or "",
            "subscriber_number": s.subscriber_number or "",
            "category": s.category or "",
            "status": s.status or "",
            "visit_count": int(s.visit_count or 0),
            "last_seen": s.last_seen.strftime("%Y-%m-%d %H:%M") if s.last_seen else "",
            "minutes_ago": mins_ago,
            "has_visited": has_visited
        })

    return JSONResponse(content={
        "subscribers": items,
        "total_matching": total_matching,
        "total_all": total_all,
        "visited_count": visited_count,
        "never_visited_count": never_visited_count,
        "categories": cat_names,
        "season_name": selected_season.name if selected_season else "كل المواسم"
    })


@app.post("/api/admin/toggle-registration")
async def api_toggle_registration(request: Request, db: Session = Depends(get_db)):
    """فتح أو إغلاق التسجيل العام من واجهة المدير بالموقع"""
    if not _is_manager(request, db):
        return JSONResponse(status_code=403, content={"success": False, "error": "صلاحية غير كافية - متاح للمدير فقط"})
    try:
        reg_setting = db.query(db_mod.Setting).filter(db_mod.Setting.key == "registration_open").first()
        if not reg_setting:
            reg_setting = db_mod.Setting(key="registration_open", value="false")
            db.add(reg_setting)
            new_open = False
        else:
            new_open = (str(reg_setting.value or "").lower() != "true")
            reg_setting.value = "true" if new_open else "false"
        db.commit()
        return JSONResponse(content={"success": True, "registration_open": new_open})
    except Exception as e:
        db.rollback()
        logger.exception("Toggle registration error: %s", e)
        return JSONResponse(status_code=500, content={"success": False, "error": "حدث خطأ داخلي أثناء تحديث حالة التسجيل"})


@app.get("/api/admin/sms-template")
async def api_get_sms_template(request: Request, db: Session = Depends(get_db)):
    """جلب قالب رسالة السداد النصية وإعداد التفعيل للمدير فقط."""
    if not _is_manager(request, db):
        return JSONResponse(status_code=403, content={"success": False, "error": "صلاحية غير كافية - متاح للمدير فقط"})
    cfg = db_mod.get_payment_sms_settings(db)
    return JSONResponse(content={"success": True, **cfg})


@app.post("/api/admin/sms-template")
async def api_save_sms_template(request: Request, db: Session = Depends(get_db)):
    """حفظ قالب رسالة السداد النصية وإعداد التفعيل للمدير فقط."""
    if not _is_manager(request, db):
        return JSONResponse(status_code=403, content={"success": False, "error": "صلاحية غير كافية - متاح للمدير فقط"})
    try:
        data = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"success": False, "error": "بيانات غير صالحة"})

    tpl = str(data.get("template") or "").strip() or db_mod.DEFAULT_PAYMENT_SMS_TEMPLATE
    prompt_enabled = bool(data.get("prompt_enabled", True))

    def _upsert(k, v):
        row = db.query(db_mod.Setting).filter(db_mod.Setting.key == k).first()
        if not row:
            db.add(db_mod.Setting(key=k, value=v))
        else:
            row.value = v

    _upsert("staff_payment_sms_template", tpl)
    _upsert("staff_payment_sms_prompt_enabled", "1" if prompt_enabled else "0")
    db.commit()
    return JSONResponse(content={
        "success": True,
        "message": "تم حفظ إعدادات رسالة السداد النصية بنجاح",
        "template": tpl,
        "prompt_enabled": prompt_enabled,
    })


@app.post("/api/admin/generate-daily-payments")
async def trigger_daily_payments(request: Request, db: Session = Depends(get_db)):
    """
    نقطة نهاية مخصصة للمدير فقط لتشغيل توليد الأقساط اليومية يدوياً دون انتظار الدورة التلقائية.
    مفيدة عند إضافة فئات جديدة أو تعديل إعدادات الأقساط.
    """
    staff_id = request.session.get("staff_id")
    if not staff_id:
        return JSONResponse(status_code=403, content={"error": "غير مصرح"})
    staff = db.query(db_mod.Staff).filter(db_mod.Staff.id == staff_id).first()
    if not staff or staff.role != "مدير":
        return JSONResponse(status_code=403, content={"error": "هذه الوظيفة متاحة للمدير فقط"})

    try:
        inactive_season_ids = {
            r[0] for r in db.query(db_mod.Season.id).filter(
                func.lower(db_mod.Season.status).in_(["archived", "completed"])
            ).all() if r[0] is not None
        }
        q_acc = db.query(db_mod.Subscriber).filter(
            db_mod.Subscriber.status == "accepted",
            db_mod.Subscriber.category != None
        )
        if inactive_season_ids:
            q_acc = q_acc.filter(
                (db_mod.Subscriber.season_id == None) | (~db_mod.Subscriber.season_id.in_(inactive_season_ids))
            )
        accepted_subs = q_acc.all()
        failed = 0
        for sub in accepted_subs:
            try:
                _ensure_daily_payments(db, sub)
            except Exception:
                failed += 1
        return JSONResponse(content={
            "success": True,
            "processed": len(accepted_subs),
            "failed": failed,
            "message": f"تم توليد الأقساط لـ {len(accepted_subs) - failed} مشترك بنجاح."
        })
    except Exception as e:
        logger.error(f"[AdminTrigger] خطأ في توليد الأقساط: {e}")
        return JSONResponse(status_code=500, content={"error": "حدث خطأ أثناء التوليد"})


# =========================================================================
# API: إدارة رسائل وتوعية الموقع (Manager Only)
# =========================================================================

def _is_manager(request: Request, db: Session) -> bool:
    """التحقق من أن المستخدم الحالي هو مدير"""
    staff_id = request.session.get("staff_id")
    if not staff_id:
        return False
    staff = db.query(db_mod.Staff).filter(db_mod.Staff.id == staff_id).first()
    return staff is not None and staff.role == "مدير"


def _get_admin_selected_season(request: Request, db: Session):
    """إرجاع الموسم المختار في جلسة المدير (أو الموسم النشط الافتراضي)."""
    try:
        sid = request.session.get("admin_selected_season_id")
        if sid:
            s_obj = db.get(db_mod.Season, int(sid))
            if s_obj:
                return s_obj
    except Exception:
        pass
    return db_mod.get_current_season(db)


@app.post("/api/admin/select-season")
async def admin_select_season(request: Request, db: Session = Depends(get_db)):
    """تبديل الموسم المعروض في لوحة المدير بالموقع فقط دون تغيير الموسم النشط العام."""
    if not _is_manager(request, db):
        return JSONResponse(status_code=403, content={"success": False, "error": "صلاحية غير كافية - متاح للمدير فقط"})
    try:
        data = await request.json()
        sid = int(data.get("season_id"))
    except Exception:
        return JSONResponse(status_code=400, content={"success": False, "error": "معرف الموسم غير صالح"})
    s_obj = db.get(db_mod.Season, sid)
    if not s_obj:
        return JSONResponse(status_code=404, content={"success": False, "error": "الموسم غير موجود"})
    request.session["admin_selected_season_id"] = int(s_obj.id)
    return JSONResponse(content={"success": True, "season_id": s_obj.id, "season_name": s_obj.name})

@app.get("/api/admin/messages")
async def get_all_messages(request: Request, db: Session = Depends(get_db)):
    """جلب جميع رسائل الموقع للمدير"""
    if not _is_manager(request, db):
        return JSONResponse(status_code=403, content={"error": "غير مصرح"})
    
    now = datetime.datetime.now()
    messages = db.query(db_mod.SubscriberMessage).order_by(
        db_mod.SubscriberMessage.priority.asc(),
        db_mod.SubscriberMessage.id.desc()
    ).all()
    
    result = []
    for m in messages:
        is_expired = (m.end_date is not None and m.end_date < now)
        is_effectively_active = m.is_active and not is_expired
        result.append({
            "id": m.id,
            "title": m.title or "",
            "content": m.content or "",
            "msg_type": m.msg_type or "awareness",
            "is_active": bool(m.is_active),
            "is_effectively_active": is_effectively_active,
            "is_expired": is_expired,
            "priority": m.priority or 1,
            "display_duration": m.display_duration or 7,
            "target_category": m.target_category or "all",
            "start_date": m.start_date.strftime("%Y-%m-%dT%H:%M") if m.start_date else None,
            "end_date": m.end_date.strftime("%Y-%m-%dT%H:%M") if m.end_date else None,
            "created_at": m.created_at.strftime("%Y-%m-%d") if m.created_at else ""
        })
    
    # إحصائيات
    total = len(result)
    active_count = sum(1 for r in result if r["is_effectively_active"])
    expired_count = sum(1 for r in result if r["is_expired"])
    
    return JSONResponse(content={
        "messages": result,
        "stats": {"total": total, "active": active_count, "expired": expired_count}
    })

@app.post("/api/admin/messages")
async def create_message(request: Request, db: Session = Depends(get_db)):
    """إضافة رسالة جديدة"""
    if not _is_manager(request, db):
        return JSONResponse(status_code=403, content={"error": "غير مصرح"})
    
    try:
        data = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"error": "بيانات غير صحيحة"})
    
    title = (data.get("title") or "").strip()
    content = (data.get("content") or "").strip()
    if not title or not content:
        return JSONResponse(status_code=400, content={"error": "العنوان والمحتوى مطلوبان"})
    
    end_date = None
    if data.get("end_date"):
        try:
            end_date = datetime.datetime.fromisoformat(data["end_date"])
        except Exception:
            pass
    
    new_msg = db_mod.SubscriberMessage(
        title=title,
        content=content,
        msg_type=data.get("msg_type", "awareness"),
        is_active=bool(data.get("is_active", True)),
        priority=int(data.get("priority", 1)),
        display_duration=int(data.get("display_duration", 7)),
        target_category=data.get("target_category", "all"),
        end_date=end_date
    )
    db.add(new_msg)
    db.commit()
    db.refresh(new_msg)
    return JSONResponse(content={"success": True, "message": "تمت إضافة الرسالة بنجاح", "id": new_msg.id})

@app.put("/api/admin/messages/{msg_id}")
async def update_message(msg_id: int, request: Request, db: Session = Depends(get_db)):
    """تحديث رسالة موجودة"""
    if not _is_manager(request, db):
        return JSONResponse(status_code=403, content={"error": "غير مصرح"})
    
    msg = db.query(db_mod.SubscriberMessage).filter(db_mod.SubscriberMessage.id == msg_id).first()
    if not msg:
        return JSONResponse(status_code=404, content={"error": "الرسالة غير موجودة"})
    
    try:
        data = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"error": "بيانات غير صحيحة"})
    
    title = (data.get("title") or "").strip()
    content = (data.get("content") or "").strip()
    if not title or not content:
        return JSONResponse(status_code=400, content={"error": "العنوان والمحتوى مطلوبان"})
    
    end_date = None
    if data.get("end_date"):
        try:
            end_date = datetime.datetime.fromisoformat(data["end_date"])
        except Exception:
            pass
    
    msg.title = title
    msg.content = content
    msg.msg_type = data.get("msg_type", msg.msg_type)
    msg.is_active = bool(data.get("is_active", msg.is_active))
    msg.priority = int(data.get("priority", msg.priority or 1))
    msg.display_duration = int(data.get("display_duration", msg.display_duration or 7))
    msg.target_category = data.get("target_category", msg.target_category or "all")
    msg.end_date = end_date
    db.commit()
    return JSONResponse(content={"success": True, "message": "تم تحديث الرسالة بنجاح"})

@app.patch("/api/admin/messages/{msg_id}/toggle")
async def toggle_message(msg_id: int, request: Request, db: Session = Depends(get_db)):
    """تفعيل/تعطيل رسالة"""
    if not _is_manager(request, db):
        return JSONResponse(status_code=403, content={"error": "غير مصرح"})
    
    msg = db.query(db_mod.SubscriberMessage).filter(db_mod.SubscriberMessage.id == msg_id).first()
    if not msg:
        return JSONResponse(status_code=404, content={"error": "الرسالة غير موجودة"})
    
    msg.is_active = not msg.is_active
    db.commit()
    status_text = "نشطة" if msg.is_active else "معطلة"
    return JSONResponse(content={"success": True, "is_active": msg.is_active, "message": f"الرسالة الآن {status_text}"})

@app.delete("/api/admin/messages/{msg_id}")
async def delete_message(msg_id: int, request: Request, db: Session = Depends(get_db)):
    """حذف رسالة"""
    if not _is_manager(request, db):
        return JSONResponse(status_code=403, content={"error": "غير مصرح"})
    
    msg = db.query(db_mod.SubscriberMessage).filter(db_mod.SubscriberMessage.id == msg_id).first()
    if not msg:
        return JSONResponse(status_code=404, content={"error": "الرسالة غير موجودة"})
    
    db.delete(msg)
    db.commit()
    return JSONResponse(content={"success": True, "message": "تم حذف الرسالة بنجاح"})


# =====================================================================
#  إدارة طلبات التسجيل الجديدة (متاح للمدير فقط - قبول / رفض)
# =====================================================================
@app.get("/api/admin/pending-subscribers")
async def get_admin_pending_subscribers(
    request: Request,
    db: Session = Depends(get_db)
):
    """جلب جميع طلبات التسجيل المعلقة (pending) للموسم المختار."""
    if not _is_manager(request, db):
        return JSONResponse(status_code=403, content={"error": "صلاحية غير كافية - متاح للمدير فقط"})

    curr_s = _get_admin_selected_season(request, db)
    q = db.query(db_mod.Subscriber).filter(db_mod.Subscriber.status == "pending")
    if curr_s:
        q = q.filter(db_mod.Subscriber.season_id == curr_s.id)

    subs = q.order_by(db_mod.Subscriber.created_at.desc(), db_mod.Subscriber.id.desc()).all()

    # تنظيف أي طلب منتهي الـ 48 ساعة تلقائياً قبل العرض
    expired_any = False
    active_pending = []
    now_dt = datetime.datetime.now()
    for s in subs:
        if _mark_pending_subscriber_expired(db, s):
            expired_any = True
            continue
        created_dt = getattr(s, "created_at", None)
        remaining_text = "—"
        if created_dt:
            expire_dt = created_dt + datetime.timedelta(hours=48)
            rem_sec = max(0, int((expire_dt - now_dt).total_seconds()))
            hrs = rem_sec // 3600
            mins = (rem_sec % 3600) // 60
            remaining_text = f"{hrs} س و {mins} د"
        active_pending.append({
            "id": int(s.id),
            "name": s.name or "",
            "phone": s.phone or "",
            "category": s.category or "",
            "subscriber_number": s.subscriber_number or "-",
            "national_id": getattr(s, "national_id", None) or "",
            "address": getattr(s, "address", None) or "",
            "created_at": created_dt.strftime("%Y-%m-%d %H:%M") if created_dt else "—",
            "remaining": remaining_text,
        })

    if expired_any:
        try:
            db.commit()
        except Exception:
            db.rollback()

    return JSONResponse(content={
        "success": True,
        "season_name": curr_s.name if curr_s else "كل المواسم",
        "items": active_pending,
    })


@app.post("/api/admin/pending-subscribers/{sub_id}/approve")
async def approve_admin_pending_subscriber(
    sub_id: int,
    request: Request,
    db: Session = Depends(get_db)
):
    """قبول طلب تسجيل مشترك من لوحة المدير في الموقع."""
    if not _is_manager(request, db):
        return JSONResponse(status_code=403, content={"success": False, "message": "صلاحية غير كافية - متاح للمدير فقط"})

    sub = db.get(db_mod.Subscriber, sub_id)
    if not sub:
        return JSONResponse(status_code=404, content={"success": False, "message": "المشترك غير موجود"})
    if (sub.status or "").strip().lower() != "pending":
        return JSONResponse(status_code=400, content={"success": False, "message": "هذا الطلب ليس في حالة انتظار القبول"})

    try:
        sub.status = "accepted"
        sub.exclusion_reason = None
        db.commit()
        return JSONResponse(content={"success": True, "message": f"تم قبول المشترك {sub.name} بنجاح ✅"})
    except Exception as e:
        db.rollback()
        logger.exception("Admin approve pending subscriber failed: %s", e)
        return JSONResponse(status_code=500, content={"success": False, "message": "حدث خطأ أثناء قبول الطلب"})


@app.post("/api/admin/pending-subscribers/{sub_id}/reject")
async def reject_admin_pending_subscriber(
    sub_id: int,
    request: Request,
    db: Session = Depends(get_db)
):
    """رفض طلب تسجيل مشترك من لوحة المدير في الموقع وتحرير الرقم المحجوز فوراً."""
    if not _is_manager(request, db):
        return JSONResponse(status_code=403, content={"success": False, "message": "صلاحية غير كافية - متاح للمدير فقط"})

    sub = db.get(db_mod.Subscriber, sub_id)
    if not sub:
        return JSONResponse(status_code=404, content={"success": False, "message": "المشترك غير موجود"})
    if (sub.status or "").strip().lower() != "pending":
        return JSONResponse(status_code=400, content={"success": False, "message": "هذا الطلب ليس في حالة انتظار القبول"})

    reason = ""
    try:
        body = await request.json()
        reason = str(body.get("reason") or "").strip()
    except Exception:
        pass
    if not reason:
        reason = "لم يتم قبول الطلب من قبل الإدارة."

    try:
        # 1. تحرير الرقم المحجوز
        db.query(db_mod.SubscriberNumber).filter(
            db_mod.SubscriberNumber.subscriber_id == sub.id
        ).update({
            db_mod.SubscriberNumber.is_reserved: False,
            db_mod.SubscriberNumber.subscriber_id: None,
        }, synchronize_session=False)
        if sub.selected_number_id:
            sel_num = db.get(db_mod.SubscriberNumber, sub.selected_number_id)
            if sel_num:
                sel_num.is_reserved = False
                sel_num.subscriber_id = None
            sub.selected_number_id = None
        sub.subscriber_number = None

        # 2. حذف الأقساط غير المسددة للطلب المرفوض
        db.query(db_mod.Payment).filter(
            db_mod.Payment.subscriber_id == sub.id,
            db_mod.Payment.is_paid == False,
        ).delete(synchronize_session=False)

        # 3. تحديث الحالة إلى rejected مع حفظ سبب الرفض
        sub.status = "rejected"
        sub.exclusion_reason = reason
        db.commit()
        return JSONResponse(content={"success": True, "message": f"تم رفض طلب {sub.name} وتحرير الرقم المحجوز"})
    except Exception as e:
        db.rollback()
        logger.exception("Admin reject pending subscriber failed: %s", e)
        return JSONResponse(status_code=500, content={"success": False, "message": "حدث خطأ أثناء رفض الطلب"})


# =====================================================================
#  كشف المسجلين / المشتركين (متاح للمدير فقط - معاينة + PDF + CSV/Excel)
# =====================================================================
def _query_admin_subscribers_report(db: Session, season_id, category: str = "", status: str = "accepted", search: str = ""):
    """استعلام موحّد لكشف المشتركين مع استبعاد المرفوضين (rejected) دائماً."""
    q = db.query(db_mod.Subscriber).filter(
        (db_mod.Subscriber.status == None) | (func.lower(db_mod.Subscriber.status) != "rejected")
    )
    if season_id:
        q = q.filter(db_mod.Subscriber.season_id == season_id)

    cat_clean = (category or "").strip()
    if cat_clean and cat_clean != "الكل":
        q = q.filter(db_mod.Subscriber.category == cat_clean)

    st_clean = (status or "accepted").strip().lower()
    if st_clean in ("accepted", "pending", "excluded"):
        q = q.filter(func.lower(db_mod.Subscriber.status) == st_clean)

    srch = (search or "").strip()
    if srch:
        pat = f"%{srch}%"
        q = q.filter(
            or_(
                db_mod.Subscriber.name.ilike(pat),
                db_mod.Subscriber.phone.ilike(pat),
                db_mod.Subscriber.subscriber_number.ilike(pat),
            )
        )

    subs = q.order_by(
        db_mod.Subscriber.category.asc(),
        db_mod.Subscriber.subscriber_number.asc(),
        db_mod.Subscriber.name.asc(),
    ).all()

    if not subs:
        return []

    sub_ids = [s.id for s in subs]
    paid_map = dict(
        db.query(db_mod.Payment.subscriber_id, func.coalesce(func.sum(db_mod.Payment.amount), 0.0))
        .filter(db_mod.Payment.subscriber_id.in_(sub_ids), db_mod.Payment.is_paid == True)
        .group_by(db_mod.Payment.subscriber_id).all()
    )
    now_dt = datetime.datetime.now()
    due_map = dict(
        db.query(db_mod.Payment.subscriber_id, func.coalesce(func.sum(db_mod.Payment.amount), 0.0))
        .filter(
            db_mod.Payment.subscriber_id.in_(sub_ids),
            db_mod.Payment.is_paid == False,
            db_mod.Payment.due_date <= now_dt,
        )
        .group_by(db_mod.Payment.subscriber_id).all()
    )

    st_labels = {
        "accepted": "مقبول",
        "pending": "قيد المراجعة",
        "excluded": "مستبعد",
    }
    rows = []
    for idx, s in enumerate(subs, 1):
        st_key = (s.status or "accepted").strip().lower()
        rows.append({
            "index": idx,
            "id": int(s.id),
            "subscriber_number": s.subscriber_number or "-",
            "name": s.name or "",
            "phone": s.phone or "",
            "category": s.category or "-",
            "status_key": st_key,
            "status_label": st_labels.get(st_key, s.status or "مقبول"),
            "total_paid": float(paid_map.get(s.id, 0.0) or 0.0),
            "total_due": float(due_map.get(s.id, 0.0) or 0.0),
            "created_at": s.created_at.strftime("%Y-%m-%d") if getattr(s, "created_at", None) else "—",
        })
    return rows


@app.get("/api/admin/subscribers-report")
async def get_admin_subscribers_report(
    request: Request,
    category: str = "",
    status: str = "accepted",
    search: str = "",
    db: Session = Depends(get_db),
):
    """معاينة كشف المسجلين في لوحة المدير (بدون المرفوضين)."""
    if not _is_manager(request, db):
        return JSONResponse(status_code=403, content={"success": False, "error": "صلاحية غير كافية - متاح للمدير فقط"})

    curr_s = _get_admin_selected_season(request, db)
    season_id = curr_s.id if curr_s else None
    rows = _query_admin_subscribers_report(db, season_id, category=category, status=status, search=search)
    return JSONResponse(content={
        "success": True,
        "season_name": curr_s.name if curr_s else "كل المواسم",
        "count": len(rows),
        "total_paid": sum(r["total_paid"] for r in rows),
        "total_due": sum(r["total_due"] for r in rows),
        "items": rows,
    })


@app.get("/api/admin/recent-operations")
async def get_admin_recent_operations(
    request: Request,
    db: Session = Depends(get_db),
):
    """جلب أحدث 10 عمليات فقط (تسجيل، تسديد، قرعة، مصروف) للمدير فقط."""
    if not _is_manager(request, db):
        return JSONResponse(status_code=403, content={"success": False, "error": "صلاحية غير كافية - متاح للمدير فقط"})

    curr_s = _get_admin_selected_season(request, db)
    season_id = curr_s.id if curr_s else None
    items = db_mod.get_recent_operations(db, season_id=season_id, limit=10)
    return JSONResponse(content={"success": True, "items": items})


@app.get("/api/admin/subscribers-report/export")
async def export_admin_subscribers_report(
    request: Request,
    fmt: str = "pdf",
    category: str = "",
    status: str = "accepted",
    search: str = "",
    db: Session = Depends(get_db),
):
    """تصدير كشف المسجلين بصيغة PDF عربي منسّق أو CSV/Excel (UTF-8 BOM) للمدير فقط."""
    if not _is_manager(request, db):
        return JSONResponse(status_code=403, content={"success": False, "error": "صلاحية غير كافية - متاح للمدير فقط"})

    curr_s = _get_admin_selected_season(request, db)
    season_id = curr_s.id if curr_s else None
    season_name = curr_s.name if curr_s else "كل المواسم"
    rows = _query_admin_subscribers_report(db, season_id, category=category, status=status, search=search)

    status_titles = {
        "accepted": "المقبولون",
        "pending": "قيد المراجعة",
        "excluded": "المستبعدون",
        "all": "الجميع (بدون المرفوضين)",
    }
    st_title = status_titles.get((status or "accepted").strip().lower(), "المقبولون")
    cat_title = category.strip() if (category and category.strip() != "الكل") else "كل الفئات"
    fmt_clean = (fmt or "pdf").strip().lower()

    if fmt_clean in ("csv", "excel", "xlsx"):
        import csv
        from io import StringIO
        sio = StringIO()
        writer = csv.writer(sio)
        writer.writerow(["م", "رقم الحساب", "الاسم الكامل", "رقم الهاتف", "الفئة / المجموعة", "الحالة", "إجمالي المسدد (ر.ي)", "المتبقي المستحق (ر.ي)", "تاريخ التسجيل"])
        for r in rows:
            writer.writerow([
                r["index"],
                r["subscriber_number"],
                r["name"],
                r["phone"],
                r["category"],
                r["status_label"],
                f"{r['total_paid']:.2f}",
                f"{r['total_due']:.2f}",
                r["created_at"],
            ])
        csv_bytes = ("\ufeff" + sio.getvalue()).encode("utf-8")
        return StreamingResponse(
            BytesIO(csv_bytes),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="subscribers_report.csv"'},
        )

    # ── تصدير PDF عربي رسمي ──
    from reportlab.lib.colors import HexColor, white, black
    buffer = BytesIO()
    c = canvas.Canvas(buffer, pagesize=A4)
    W, H = A4
    M = 28

    font_name = "ArabicFont"
    possible_font_paths = [
        os.path.join(STATIC_DIR, "tahoma.ttf"),
        os.path.join(STATIC_DIR, "arial.ttf"),
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/tahoma.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    font_path = next((p for p in possible_font_paths if os.path.exists(p)), None)
    if font_path and font_name not in pdfmetrics.getRegisteredFontNames():
        try:
            pdfmetrics.registerFont(TTFont(font_name, font_path))
        except Exception:
            font_name = "Helvetica"
    elif font_name not in pdfmetrics.getRegisteredFontNames():
        font_name = "Helvetica"

    def _ar(txt):
        try:
            return get_display(reshape(str(txt or "")))
        except Exception:
            return str(txt or "")

    DARK_GREEN = HexColor("#0b3b28")
    GOLD = HexColor("#d4af37")
    ROW_ALT = HexColor("#f5efe6")
    BORDER_CLR = HexColor("#cbd5e1")
    TEXT_CLR = HexColor("#0f291e")

    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    page_num = 1

    # مواقع الأعمدة من اليسار لليمين (لأن العرض عربي RTL)
    col_centers = [M + 35, M + 90, M + 150, M + 215, M + 295, M + 380, M + 468, W - M - 20]
    col_headers = ["المتبقي", "المسدد", "الحالة", "الفئة", "الهاتف", "الاسم الكامل", "الحساب", "م"]

    def _draw_page_header(pno):
        c.setFillColor(DARK_GREEN)
        c.rect(0, H - 86, W, 86, fill=1, stroke=0)
        c.setFillColor(GOLD)
        c.rect(0, H - 89, W, 3, fill=1, stroke=0)
        c.setFont(font_name, 16)
        c.drawRightString(W - M, H - 36, _ar("كشف المسجلين — هكبة المليون الأسبوعية"))
        c.setFillColor(white)
        c.setFont(font_name, 9)
        c.drawRightString(W - M, H - 56, _ar(f"الموسم: {season_name}   |   الفئة: {cat_title}   |   الحالة: {st_title}"))
        c.drawRightString(W - M, H - 72, _ar(f"العدد الإجمالي: {len(rows)}   |   تاريخ الاستخراج: {now_str}"))
        c.drawString(M, H - 72, _ar(f"صفحة {pno}"))

        yy = H - 108
        c.setFillColor(DARK_GREEN)
        c.rect(M, yy - 22, W - 2 * M, 22, fill=1, stroke=0)
        c.setFillColor(GOLD)
        c.setFont(font_name, 8.5)
        for hx, htxt in zip(col_centers, col_headers):
            c.drawCentredString(hx, yy - 15, _ar(htxt))
        return yy - 22

    y = _draw_page_header(page_num)
    tot_paid = 0.0
    tot_due = 0.0

    for idx, r in enumerate(rows):
        if y < M + 42:
            c.showPage()
            page_num += 1
            y = _draw_page_header(page_num)
        if idx % 2 == 1:
            c.setFillColor(ROW_ALT)
            c.rect(M, y - 20, W - 2 * M, 20, fill=1, stroke=0)
        c.setStrokeColor(BORDER_CLR)
        c.setLineWidth(0.3)
        c.line(M, y - 20, W - M, y - 20)

        c.setFillColor(TEXT_CLR)
        c.setFont(font_name, 7.8)
        vals = [
            f"{r['total_due']:,.0f}",
            f"{r['total_paid']:,.0f}",
            r["status_label"],
            str(r["category"])[:16],
            str(r["phone"]),
            str(r["name"])[:24],
            str(r["subscriber_number"]),
            str(r["index"]),
        ]
        for vx, vtxt in zip(col_centers, vals):
            c.drawCentredString(vx, y - 14, _ar(vtxt))
        tot_paid += r["total_paid"]
        tot_due += r["total_due"]
        y -= 20

    if y < M + 36:
        c.showPage()
        page_num += 1
        y = _draw_page_header(page_num)

    c.setFillColor(DARK_GREEN)
    c.rect(M, y - 28, W - 2 * M, 26, fill=1, stroke=0)
    c.setFillColor(GOLD)
    c.setFont(font_name, 9.5)
    c.drawCentredString(
        W / 2, y - 18,
        _ar(f"الإجمالي: {len(rows)} مشترك   |   إجمالي المسدد: {tot_paid:,.0f} ر.ي   |   إجمالي المتبقي: {tot_due:,.0f} ر.ي"),
    )

    c.save()
    buffer.seek(0)
    return StreamingResponse(
        buffer,
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="subscribers_report.pdf"'},
    )


# =====================================================================
#  إدارة رأس المال في موقع الويب (متاح للمدير فقط - حسب الموسم النشط)
# =====================================================================
def _compute_default_winner_payout_web(w, cat_obj) -> float:
    """حساب المبلغ المستحق الافتراضي للفائز حسب نوع القرعة والفئة (مطابق لسطح المكتب)."""
    saved_amt = float(w.payout_amount or 0.0)
    if saved_amt > 0:
        return saved_amt
    if not cat_obj:
        return 0.0
    draw_t = (w.draw_type or "").strip()
    if "تحفيزية" in draw_t:
        return float(cat_obj.amount or 0.0)
    if cat_obj.prize_amount and float(cat_obj.prize_amount) > 0:
        return float(cat_obj.prize_amount)
    return float((cat_obj.amount or 0.0) * (cat_obj.max_installments or 1))


@app.get("/api/admin/capital/overview")
async def admin_capital_overview(
    request: Request,
    category: Optional[str] = None,
    db: Session = Depends(get_db)
):
    """جلب ملخص رأس المال، الفئات، المصاريف، وتسليم الجوائز للموسم المختار (موحد محاسبياً مع سطح المكتب)."""
    if not _is_manager(request, db):
        return JSONResponse(status_code=403, content={"error": "صلاحية غير كافية - متاح للمدير فقط"})

    curr_s = _get_admin_selected_season(request, db)
    season_id = curr_s.id if curr_s else None
    season_name = curr_s.name if curr_s else "الموسم الحالي"
    cat_filter = (category or "").strip()
    now_val = datetime.datetime.now()

    # 1. الفئات في الموسم المختار
    q_cats = db.query(db_mod.Category)
    if season_id:
        q_cats = q_cats.filter(db_mod.Category.season_id == season_id)
    all_cats = q_cats.order_by(db_mod.Category.id.asc()).all()
    filtered_cats = [c for c in all_cats if not cat_filter or c.name == cat_filter]
    cats_map = {c.name: c for c in all_cats}

    # عدد المشتركين المقبولين لكل فئة
    q_sub_cnt = db.query(db_mod.Subscriber.category, func.count(db_mod.Subscriber.id)).filter(
        db_mod.Subscriber.status == "accepted"
    )
    if season_id:
        q_sub_cnt = q_sub_cnt.filter(db_mod.Subscriber.season_id == season_id)
    sub_counts_by_cat = dict(q_sub_cnt.group_by(db_mod.Subscriber.category).all())

    season_target_capital = 0.0
    for c_obj in filtered_cats:
        s_cnt = int(sub_counts_by_cat.get(c_obj.name, 0))
        c_inst = max(1, int(c_obj.max_installments or 1))
        c_cycles = max(1, int(c_obj.max_cycles or 1))
        season_target_capital += s_cnt * float(c_obj.amount or 0.0) * c_inst * c_cycles

    # 2. إحصائيات الأقساط (موحدة مع سطح المكتب)
    acc_filter = [db_mod.Subscriber.status == "accepted"]
    if season_id:
        acc_filter.append(db_mod.Subscriber.season_id == season_id)
    if cat_filter:
        acc_filter.append(db_mod.Subscriber.category == cat_filter)

    stats_row = db.query(
        func.coalesce(func.sum(db_mod.Payment.amount), 0.0).label("generated_expected"),
        func.coalesce(func.sum(case((db_mod.Payment.due_date <= now_val, db_mod.Payment.amount), else_=0.0)), 0.0).label("due_so_far"),
        func.coalesce(func.sum(case((db_mod.Payment.is_paid == True, db_mod.Payment.amount), else_=0.0)), 0.0).label("accepted_collected"),
        func.coalesce(func.sum(case(((db_mod.Payment.is_paid == False) & (db_mod.Payment.due_date <= now_val), db_mod.Payment.amount), else_=0.0)), 0.0).label("arrears"),
    ).join(db_mod.Subscriber, db_mod.Payment.subscriber_id == db_mod.Subscriber.id).filter(*acc_filter).first()

    # كل المبالغ المدفوعة فعلياً في الصندوق (تشمل مدفوعات المستبعدين)
    paid_filter = [db_mod.Payment.is_paid == True]
    if season_id:
        paid_filter.append(db_mod.Subscriber.season_id == season_id)
    if cat_filter:
        paid_filter.append(db_mod.Subscriber.category == cat_filter)
    total_collected = float(
        db.query(func.coalesce(func.sum(db_mod.Payment.amount), 0.0))
        .join(db_mod.Subscriber, db_mod.Payment.subscriber_id == db_mod.Subscriber.id)
        .filter(*paid_filter).scalar() or 0.0
    )

    generated_expected = float(stats_row.generated_expected or 0.0) if stats_row else 0.0
    due_so_far = float(stats_row.due_so_far or 0.0) if stats_row else 0.0
    accepted_collected = float(stats_row.accepted_collected or 0.0) if stats_row else 0.0
    total_arrears = float(stats_row.arrears or 0.0) if stats_row else 0.0
    if season_target_capital <= 0:
        season_target_capital = generated_expected
    total_expected = season_target_capital
    total_remaining = total_arrears
    collection_pct = round(min(100.0, (accepted_collected / due_so_far * 100.0)), 1) if due_so_far > 0 else 0.0

    # 3. المصاريف التشغيلية للموسم المختار (مع فلتر الفئة إن وجد)
    q_exp = db.query(db_mod.Expense)
    if season_id:
        q_exp = q_exp.filter(db_mod.Expense.season_id == season_id)
    if cat_filter:
        q_exp = q_exp.filter(db_mod.Expense.subscriber_category == cat_filter)
    expenses_rows = q_exp.order_by(db_mod.Expense.date.desc()).all()
    total_expenses = sum(float(e.amount or 0.0) for e in expenses_rows)

    # 4. الفائزون والجوائز المصروفة في الموسم المختار
    q_win = db.query(db_mod.Winner)
    if season_id:
        q_win = q_win.filter(db_mod.Winner.season_id == season_id)
    winners_rows = q_win.order_by(db_mod.Winner.draw_date.desc()).all()

    win_nums = list({w.subscriber_number for w in winners_rows if w.subscriber_number})
    subs_by_num = {}
    if win_nums:
        q_ws = db.query(db_mod.Subscriber).filter(db_mod.Subscriber.subscriber_number.in_(win_nums))
        if season_id:
            q_ws = q_ws.filter(db_mod.Subscriber.season_id == season_id)
        for s in q_ws.all():
            subs_by_num[s.subscriber_number] = s

    winners_list = []
    total_payouts = 0.0
    pending_payouts_amount = 0.0
    for w in winners_rows:
        sub = subs_by_num.get(w.subscriber_number)
        s_cat = sub.category if sub else "—"
        if cat_filter and s_cat != cat_filter:
            continue
        def_amt = _compute_default_winner_payout_web(w, cats_map.get(s_cat))
        saved_amt = float(w.payout_amount or 0.0)
        display_amt = saved_amt if w.is_received else def_amt
        if w.is_received:
            total_payouts += saved_amt
        else:
            pending_payouts_amount += def_amt
        winners_list.append({
            "id": w.id,
            "subscriber_number": w.subscriber_number or "-",
            "sub_name": sub.name if sub else "—",
            "category": s_cat,
            "draw_type": w.draw_type or "سحب",
            "cycle_number": w.cycle_number,
            "payout_amount": display_amt,
            "is_received": bool(w.is_received),
            "draw_date": w.draw_date.strftime("%Y-%m-%d %H:%M") if w.draw_date else "-",
            "received_date": w.received_date.strftime("%Y-%m-%d %H:%M") if (w.is_received and w.received_date) else "-",
            "payout_note": w.payout_note or "",
        })

    net_cash = total_collected - total_payouts - total_expenses

    # 5. ملخص الفئات (موحد مع سطح المكتب)
    q_cat_agg = db.query(
        db_mod.Subscriber.category,
        func.coalesce(func.sum(db_mod.Payment.amount), 0.0).label("generated_expected"),
        func.coalesce(func.sum(case((db_mod.Payment.due_date <= now_val, db_mod.Payment.amount), else_=0.0)), 0.0).label("due_so_far"),
        func.coalesce(func.sum(case((db_mod.Payment.is_paid == True, db_mod.Payment.amount), else_=0.0)), 0.0).label("accepted_collected"),
        func.coalesce(func.sum(case(((db_mod.Payment.is_paid == False) & (db_mod.Payment.due_date <= now_val), db_mod.Payment.amount), else_=0.0)), 0.0).label("arrears"),
    ).outerjoin(
        db_mod.Payment, db_mod.Subscriber.id == db_mod.Payment.subscriber_id
    ).filter(db_mod.Subscriber.status == "accepted")
    if season_id:
        q_cat_agg = q_cat_agg.filter(db_mod.Subscriber.season_id == season_id)
    if cat_filter:
        q_cat_agg = q_cat_agg.filter(db_mod.Subscriber.category == cat_filter)
    cat_agg_map = {r[0]: r for r in q_cat_agg.group_by(db_mod.Subscriber.category).all()}

    q_cat_paid_all = db.query(
        db_mod.Subscriber.category,
        func.coalesce(func.sum(db_mod.Payment.amount), 0.0)
    ).join(
        db_mod.Payment, db_mod.Subscriber.id == db_mod.Payment.subscriber_id
    ).filter(db_mod.Payment.is_paid == True)
    if season_id:
        q_cat_paid_all = q_cat_paid_all.filter(db_mod.Subscriber.season_id == season_id)
    cat_paid_all_map = {r[0]: float(r[1] or 0.0) for r in q_cat_paid_all.group_by(db_mod.Subscriber.category).all()}

    categories_summary = []
    for c in filtered_cats:
        sub_count = int(sub_counts_by_cat.get(c.name, 0))
        agg = cat_agg_map.get(c.name)
        c_due = float(agg.due_so_far or 0.0) if agg else 0.0
        c_acc_paid = float(agg.accepted_collected or 0.0) if agg else 0.0
        c_paid = float(cat_paid_all_map.get(c.name, c_acc_paid))
        c_arrears = float(agg.arrears or 0.0) if agg else 0.0
        rate = round(min(100.0, (c_acc_paid / c_due) * 100.0), 1) if c_due > 0 else 0.0
        categories_summary.append({
            "name": c.name,
            "amount": float(c.amount or 0.0),
            "prize_amount": float(c.prize_amount or 0.0),
            "sub_count": sub_count,
            "due_so_far": c_due,
            "collected": c_paid,
            "remaining": c_arrears,
            "rate": rate,
        })

    expenses_list = [
        {
            "id": e.id,
            "title": e.title or "-",
            "amount": float(e.amount or 0.0),
            "category": e.category or "أخرى",
            "subscriber_category": e.subscriber_category or "عامة",
            "date": e.date.strftime("%Y-%m-%d %H:%M") if e.date else "-",
            "note": e.note or "",
        }
        for e in expenses_rows
    ]

    return JSONResponse(content={
        "success": True,
        "season_name": season_name,
        "categories": [c.name for c in all_cats],
        "stats": {
            "total_expected": total_expected,
            "due_so_far": due_so_far,
            "total_collected": total_collected,
            "total_payouts": total_payouts,
            "pending_payouts_amount": pending_payouts_amount,
            "total_expenses": total_expenses,
            "net_cash": net_cash,
            "total_remaining": total_remaining,
            "collection_pct": collection_pct,
        },
        "categories_summary": categories_summary,
        "expenses": expenses_list,
        "winners": winners_list,
    })


@app.post("/api/admin/capital/expenses")
async def admin_add_capital_expense(request: Request, db: Session = Depends(get_db)):
    """إضافة مصروف تشغيلي جديد للموسم المختار (للمدير فقط)."""
    if not _is_manager(request, db):
        return JSONResponse(status_code=403, content={"error": "صلاحية غير كافية - متاح للمدير فقط"})
    try:
        data = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"error": "بيانات غير صالحة"})

    title = (data.get("title") or "").strip()
    category = (data.get("category") or "أخرى").strip()
    sub_category = (data.get("subscriber_category") or "").strip() or None
    note = (data.get("note") or "").strip()
    try:
        amount = float(data.get("amount") or 0)
    except (TypeError, ValueError):
        amount = 0.0

    if not title or amount <= 0:
        return JSONResponse(status_code=400, content={"error": "يرجى إدخال بيان المصروف ومبلغ أكبر من صفر"})

    curr_s = _get_admin_selected_season(request, db)
    new_exp = db_mod.Expense(
        title=title,
        amount=amount,
        category=category,
        subscriber_category=sub_category,
        note=note or None,
        date=datetime.datetime.now(),
        season_id=curr_s.id if curr_s else None,
    )
    db.add(new_exp)
    db.commit()
    return JSONResponse(content={"success": True, "message": "تم إضافة المصروف بنجاح", "id": new_exp.id})


@app.delete("/api/admin/capital/expenses/{expense_id}")
async def admin_delete_capital_expense(expense_id: int, request: Request, db: Session = Depends(get_db)):
    """حذف مصروف تشغيلي (للمدير فقط)."""
    if not _is_manager(request, db):
        return JSONResponse(status_code=403, content={"error": "صلاحية غير كافية - متاح للمدير فقط"})
    exp = db.get(db_mod.Expense, expense_id)
    if not exp:
        return JSONResponse(status_code=404, content={"error": "المصروف غير موجود"})
    db.delete(exp)
    db.commit()
    return JSONResponse(content={"success": True, "message": "تم حذف المصروف بنجاح"})


@app.post("/api/admin/capital/winners/{winner_id}/payout")
async def admin_update_winner_payout(winner_id: int, request: Request, db: Session = Depends(get_db)):
    """تأكيد أو تحديث تسليم جائزة فائز وتسجيل المبلغ الفعلي (للمدير فقط)."""
    if not _is_manager(request, db):
        return JSONResponse(status_code=403, content={"error": "صلاحية غير كافية - متاح للمدير فقط"})
    w = db.get(db_mod.Winner, winner_id)
    if not w:
        return JSONResponse(status_code=404, content={"error": "سجل الفائز غير موجود"})
    try:
        data = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"error": "بيانات غير صالحة"})

    try:
        payout_amount = float(data.get("payout_amount", w.payout_amount or 0.0))
        if payout_amount < 0:
            raise ValueError()
    except (TypeError, ValueError):
        return JSONResponse(status_code=400, content={"error": "يرجى إدخال مبلغ صحيح غير سالب"})

    is_received = bool(data.get("is_received", True))
    note = (data.get("payout_note") or "").strip()

    w.payout_amount = payout_amount
    w.is_received = is_received
    w.received_date = datetime.datetime.now() if is_received else None
    if note:
        w.payout_note = note
    db.commit()
    return JSONResponse(content={"success": True, "message": "تم تحديث حالة تسليم الجائزة بنجاح"})

@app.get("/logout")
async def logout(request: Request):
    sub_id = request.session.get("sub_id")
    if sub_id and int(sub_id) in _online_subscribers:
        _online_subscribers.pop(int(sub_id), None)
    request.session.clear()
    timeout = request.query_params.get("timeout")
    if timeout:
        return RedirectResponse(url="/login?timeout=1", status_code=303)
    return RedirectResponse(url="/login", status_code=303)


if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("PORT", 8000))
    print(f"Starting server on http://0.0.0.0:{port}")
    uvicorn.run(app, host="0.0.0.0", port=port, proxy_headers=True, forwarded_allow_ips="*")
