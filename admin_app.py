import sys
import warnings
import os
import subprocess
import threading
import re
import datetime
import random
import time
import shutil
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, 
    QPushButton, QLabel, QStackedWidget, QFrame, QScrollArea, 
    QLineEdit, QComboBox, QTableWidget, QTableWidgetItem, QHeaderView,
    QMessageBox, QDialog, QFormLayout, QRadioButton, QButtonGroup,
    QCheckBox,QAbstractItemView, QMenu, QTextEdit, QTabWidget,
    QListWidget, QListWidgetItem, QDateEdit, QGridLayout,
    QFileDialog, QSystemTrayIcon
)
from PyQt6.QtCore import Qt, QSize, pyqtSignal, QObject, QThread, QDate, QTimer, QPoint, QCoreApplication
from PyQt6.QtGui import QFont, QIcon, QAction, QColor, QPalette, QCursor
from sqlalchemy.orm import Session
from sqlalchemy import func
import database as db_mod

# كتم تحذير pkg_resources الخاص بمكتبة win10toast لتجنب الإزعاج في سطر الأوامر
warnings.filterwarnings("ignore", message="pkg_resources is deprecated as an API")

import security
import pandas as pd
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

# --- Imported GUI Modules ---
from gui.styles import HAKBAH_LIGHT, HAKBAH_DARK
from gui.utils import reshape_text, ServerWorker
from gui.dialogs import (
    ModernDialog, LoadingDialog, DrawAnimationDialog, SubscriberEditDialog, CategoryEditDialog,
    PaymentDialog, AddSubscriberDialog, BatchPaymentDialog, AccountDetailsDialog,
    LoginDialog, SetupAdminDialog
)
from gui.pages.dashboard import DashboardMixin
from gui.pages.subscribers import SubscribersMixin
from gui.pages.settings import SettingsMixin
from gui.pages.capital import CapitalMixin
from gui.pages.reports import ReportsMixin
from gui.pages.draw import DrawMixin
from gui.pages.cycles import CyclesMixin
from gui.pages.messaging import MessagingMixin
from gui.pages.staff import StaffMixin
from api_client import get_api_client, APIWorker

class AdminApp(QMainWindow, DashboardMixin, SubscribersMixin, SettingsMixin, CapitalMixin, ReportsMixin, DrawMixin, CyclesMixin, MessagingMixin, StaffMixin):
    def __init__(self, staff=None):
        super().__init__()
        self.api_client = get_api_client()
        self.logged_in_staff = staff
        if db_mod.is_local_test_mode():
            self.setWindowTitle("لوحة تحكم هكبة المليون - Hakbah million — 🧪 وضع التجارب المحلي (معزول عن السيرفر)")
        else:
            self.setWindowTitle("لوحة تحكم هكبة المليون - Hakbah million")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)

        # ضبط أبعاد متجاوبة مع أي شاشة (صغيرة أو كبيرة) لتجنب تجاوز حدود الشاشات المحدودة
        screen = QApplication.primaryScreen()
        if screen:
            avail = screen.availableGeometry()
            target_w = min(1300, max(360, int(avail.width() * 0.95)))
            target_h = min(850, max(320, int(avail.height() * 0.92)))
            min_w = min(720, max(360, avail.width() - 40))
            min_h = min(500, max(300, avail.height() - 40))
            self.setMinimumSize(min_w, min_h)
            self.resize(target_w, target_h)
            # توسيط النافذة على الشاشة المتاحة
            pos_x = avail.x() + max(0, (avail.width() - target_w) // 2)
            pos_y = avail.y() + max(0, (avail.height() - target_h) // 2)
            self.move(pos_x, pos_y)
        else:
            self.resize(1150, 720)
            self.setMinimumSize(720, 500)
        
        # تعيين أيقونة البرنامج وتحميلها مرة واحدة بشكل آمن
        if getattr(sys, 'frozen', False):
            base_path = sys._MEIPASS
        else:
            base_path = os.path.dirname(os.path.abspath(__file__))
            
        # البحث عن الأيقونة في المسارات المحتملة
        possible_icon_paths = [
            os.path.join(base_path, "static", "logo.png"),
            os.path.join(base_path, "logo.png")
        ]
        icon_path = next((path for path in possible_icon_paths if os.path.exists(path)), None)
        self.app_icon = QIcon(icon_path) if icon_path else QIcon()

        if os.path.exists(icon_path):
            # حل مشكلة عدم ظهور الأيقونة في شريط مهام ويندوز عند التشغيل عبر Python
            if sys.platform == "win32":
                import ctypes
                ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("hakbah.million.admin.v1")

        self.setWindowIcon(self.app_icon)

        self.db = db_mod.SessionLocal()
        self.public_url = ""
        
        # تأكد من إغلاق الجلسة عند إغلاق البرنامج
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.access_granted = False

        if not self.prompt_admin_access():
            return

        self.access_granted = True

        self.setup_ui()
        self.apply_styles()
        self.update_logged_in_user()
        self.update_header_season_selector()
        self.show_dashboard()
        self._update_db_status_indicator()

        # تشغيل فحص الأقساط المتأخرة كل ساعة
        self.sync_timer = QTimer(self)
        self.sync_timer.timeout.connect(self.sync_unpaid_installments)
        self.sync_timer.start(3600000)
        QTimer.singleShot(2000, self.sync_unpaid_installments)

        # النسخ الاحتياطي التلقائي اليومي إلى Google Drive (صامت في الخلفية بعد التشغيل)
        self._gdrive_daily_timer = QTimer(self)
        self._gdrive_daily_timer.timeout.connect(self.check_and_run_auto_gdrive_backup)
        self._gdrive_daily_timer.start(3600000)  # يفحص كل ساعة، ويرفع مرة واحدة يومياً فقط
        QTimer.singleShot(15000, self.check_and_run_auto_gdrive_backup)

        # تشغيل مراقب المزامنة الفورية في الخلفية (Local-First + Instant Cloud Sync كل 4 ثوانٍ)
        self._last_known_online_state = db_mod.is_online_mode()
        db_mod.start_connectivity_monitor(
            check_interval=4,
            on_mode_change=self._on_db_mode_changed
        )

        # مؤقت لتحديث مؤشر الاتصال والمزامنة في شريط العنوان كل 4 ثوانٍ
        self._db_status_timer = QTimer(self)
        self._db_status_timer.timeout.connect(self._update_db_status_indicator)
        self._db_status_timer.start(4000)

        try:
            self.tray_icon = QSystemTrayIcon(self)
            self.tray_icon.setIcon(self.app_icon)
            self.tray_icon.show()
        except Exception:
            self.tray_icon = None

    def check_and_run_auto_gdrive_backup(self):
        """تشغيل النسخ الاحتياطي التلقائي اليومي إلى Google Drive بصمت في الخلفية مرة واحدة يومياً."""
        try:
            import gdrive_backup as gd
            if not gd.should_run_daily_backup(self.db):
                return
            if getattr(self, "_gdrive_auto_running", False):
                return
            self._gdrive_auto_running = True
            db_path = db_mod.get_local_db_path()

            def _bg_daily():
                try:
                    ok, msg, meta = gd.upload_backup_to_drive(db_path, keep_last=30)
                    if ok:
                        bg_db = db_mod.SessionLocal()
                        try:
                            gd.mark_daily_backup_done(bg_db, (meta or {}).get("name", "daily_backup.zip"))
                        finally:
                            bg_db.close()
                        print(f"[GDrive-AutoBackup] ✅ {msg}")
                        if hasattr(self, "load_gdrive_ui_state"):
                            QTimer.singleShot(0, self.load_gdrive_ui_state)
                    else:
                        print(f"[GDrive-AutoBackup] ⚠️ {msg}")
                except Exception as exc:
                    print(f"[GDrive-AutoBackup] Error: {exc}")
                finally:
                    self._gdrive_auto_running = False

            threading.Thread(target=_bg_daily, daemon=True, name="GDrive-AutoDailyBackup").start()
        except Exception as e:
            print(f"[GDrive-AutoBackup] Init warning: {e}")

    def _on_db_mode_changed(self, is_online: bool):
        """يُستدعى من الخيط الخلفي عند تغيير وضع الاتصال أو اكتمال المزامنة"""
        QTimer.singleShot(0, lambda: self._handle_db_mode_change(is_online))

    def _handle_db_mode_change(self, is_online: bool):
        """تحديث الواجهة ومؤشر المزامنة تلقائياً بسلاسة بدون نوافذ تعطل العمل"""
        try:
            self.db.expire_all()
        except Exception:
            try:
                self.db.close()
            except Exception:
                pass
            self.db = db_mod.SessionLocal()

        self._update_db_status_indicator()

        # تحديث عناصر وصفحات الواجهة بعد إتمام المزامنة
        try:
            self.update_header_season_selector()
            if hasattr(self, 'load_subscribers'):
                self.load_subscribers()
            if hasattr(self, 'load_dashboard_data'):
                self.load_dashboard_data()
        except Exception:
            pass

        # إشعار غير معطل في شريط النظام عند تغير حالة الاتصال الفعلية
        if getattr(self, '_last_known_online_state', None) != is_online:
            self._last_known_online_state = is_online
            if getattr(self, 'tray_icon', None):
                try:
                    if is_online:
                        self.tray_icon.showMessage(
                            "تم الاتصال بالسيرفر ومزامنة البيانات",
                            "تم ترحيل التعديلات المحلية إلى السيرفر السحابي بنجاح.",
                            QSystemTrayIcon.MessageIcon.Information,
                            3000
                        )
                    else:
                        self.tray_icon.showMessage(
                            "العمل في الوضع المحلي (بدون إنترنت)",
                            "يتم حفظ كافة تعديلاتك محلياً بسرعة فائقة وسيتم ترحيلها تلقائياً فور عودة الإنترنت.",
                            QSystemTrayIcon.MessageIcon.Warning,
                            3000
                        )
                except Exception:
                    pass

    def _update_db_status_indicator(self):
        """تحديث مؤشر حالة الاتصال والمزامنة الفورية في شريط العنوان"""
        try:
            pending = db_mod.has_pending_local_changes()
            if db_mod.is_online_mode():
                if pending > 0:
                    status = f"🔄 متصل بالسيرفر (جاري ترحيل {pending} تعديل...)"
                else:
                    status = "🟢 متصل بالسيرفر (سرعة محلية فورية + مزامنة سحابية)"
            else:
                pending_txt = f" — ({pending} تعديل محفوظ بانتظار الإنترنت)" if pending > 0 else ""
                status = f"🟠 وضع أوفلاين (محلي){pending_txt}"
            self.setWindowTitle(f"لوحة تحكم هكبة المليون  |  {status}")
        except Exception:
            pass

    def closeEvent(self, event):
        try:
            if db_mod.has_pending_local_changes() > 0 and db_mod.is_online_mode():
                db_mod.sync_local_to_server()
        except Exception:
            pass
        self.db.close()
        super().closeEvent(event)

    def apply_styles(self):
        theme_setting = self.db.query(db_mod.Setting).filter(db_mod.Setting.key == "admin_theme").first()
        theme = theme_setting.value if theme_setting else "dark"
        self.setStyleSheet(HAKBAH_DARK if theme == "dark" else HAKBAH_LIGHT)

    def get_setting_bool(self, key, default=False):
        setting = self.db.query(db_mod.Setting).filter(db_mod.Setting.key == key).first()
        if not setting:
            return default
        return str(setting.value).lower() in ("1", "true", "yes", "on")

    ROLE_ALLOWED_SECTIONS = {
        "مدير": {
            "الإحصائيات", "المشتركين", "إدارة رأس المال", "إدارة السحوبات",
            "إدارة الرسائل والتوعية", "الموظفين", "أداة التقارير", "الإعدادات"
        },
        "محاسب": {
            "الإحصائيات", "المشتركين", "إدارة رأس المال", "الموظفين", "أداة التقارير"
        },
        "موظف": {
            "الإحصائيات", "المشتركين"
        },
        "مشاهد": {
            "الإحصائيات", "المشتركين", "أداة التقارير"
        },
    }

    def get_current_user_role(self) -> str:
        if not self.logged_in_staff:
            return "مدير"
        return (getattr(self.logged_in_staff, "role", None) or "موظف").strip()

    def is_current_user_manager(self) -> bool:
        return self.get_current_user_role() == "مدير"

    def is_current_user_viewer(self) -> bool:
        return self.get_current_user_role() == "مشاهد"

    def has_section_permission(self, section_name: str) -> bool:
        role = self.get_current_user_role()
        allowed = self.ROLE_ALLOWED_SECTIONS.get(role, self.ROLE_ALLOWED_SECTIONS["موظف"])
        return section_name in allowed

    def apply_role_permissions(self):
        """تطبيق صلاحيات الدور الحالي بإخفاء الأقسام غير المصرح بها من القائمة الجانبية."""
        if not hasattr(self, "nav_btns"):
            return
        for sec_name, btn in self.nav_btns.items():
            btn.setVisible(self.has_section_permission(sec_name))

    def update_logged_in_user(self):
        if hasattr(self, 'lbl_current_user'):
            if self.logged_in_staff:
                role_txt = self.get_current_user_role()
                name_txt = self.logged_in_staff.name or self.logged_in_staff.staff_id_code
                self.lbl_current_user.setText(f"مرحباً، {name_txt}  ({role_txt})")
            else:
                self.lbl_current_user.setText("")
        self.apply_role_permissions()

    def update_header_season_selector(self):
        if not hasattr(self, 'combo_header_season') or not self.db:
            return
        seasons = db_mod.get_all_seasons(self.db)
        curr = db_mod.get_current_season(self.db)
        self.combo_header_season.blockSignals(True)
        self.combo_header_season.clear()
        for s in seasons:
            label = f"{s.name} (النشط ⭐)" if s.is_current else s.name
            self.combo_header_season.addItem(label, s.id)
        if curr:
            idx = self.combo_header_season.findData(curr.id)
            if idx >= 0:
                self.combo_header_season.setCurrentIndex(idx)
        self.combo_header_season.blockSignals(False)

    def get_active_season_id(self):
        """إرجاع معرف الموسم النشط المختار حالياً في الشريط العلوي."""
        if hasattr(self, 'combo_header_season') and self.combo_header_season:
            sid = self.combo_header_season.currentData()
            if sid:
                return sid
        if self.db:
            curr = db_mod.get_current_season(self.db)
            if curr:
                return curr.id
        return None

    def on_header_season_changed(self, index):
        if index < 0 or not hasattr(self, 'combo_header_season'):
            return
        sid = self.combo_header_season.currentData()
        if not sid:
            return
        curr = db_mod.get_current_season(self.db)
        if curr and curr.id == sid:
            return
        db_mod.set_current_season(self.db, sid)
        self.update_header_season_selector()

        # 1. تحديث قوائم المواسم والفئات والدورات في الإعدادات
        if hasattr(self, 'refresh_seasons_list'):
            try: self.refresh_seasons_list()
            except Exception: pass
        if hasattr(self, 'com_filter_season'):
            try:
                idx_fs = self.com_filter_season.findData(sid)
                if idx_fs >= 0:
                    self.com_filter_season.setCurrentIndex(idx_fs)
            except Exception: pass
        if hasattr(self, 'com_add_cat_season'):
            try:
                idx_as = self.com_add_cat_season.findData(sid)
                if idx_as >= 0:
                    self.com_add_cat_season.setCurrentIndex(idx_as)
            except Exception: pass
        if hasattr(self, 'refresh_cat_list'):
            try: self.refresh_cat_list()
            except Exception: pass
        if hasattr(self, 'refresh_cycles_cat_list'):
            try: self.refresh_cycles_cat_list()
            except Exception: pass

        # 2. تحديث لوحة الإحصائيات والمشتركين
        if hasattr(self, 'refresh_stats'):
            try: self.refresh_stats()
            except Exception: pass
        if hasattr(self, 'load_subscribers'):
            try: self.load_subscribers()
            except Exception: pass

        # 3. تحديث إدارة رأس المال إذا كانت مهيأة
        if getattr(self, 'page_capital', None) is not None:
            try:
                self.load_capital_category_filter()
                self.refresh_capital_stats()
                self.refresh_current_capital_tab()
            except Exception: pass

        # 4. تحديث إدارة السحوبات إذا كانت مهيأة
        if getattr(self, 'page_draw', None) is not None:
            try:
                self.refresh_draw_categories_filter()
                self.refresh_draw_stats()
                self.load_recent_winners()
                self.load_draw_excluded()
            except Exception: pass

        # 5. تحديث أداة التقارير إذا كانت مهيأة
        if getattr(self, 'page_reports', None) is not None:
            try:
                if hasattr(self, 'rep_contact_season'):
                    idx_rs = self.rep_contact_season.findData(sid)
                    if idx_rs >= 0:
                        self.rep_contact_season.setCurrentIndex(idx_rs)
                if hasattr(self, 'refresh_report_categories'):
                    self.refresh_report_categories()
            except Exception: pass

    def refresh_all_category_views(self):
        """تحديث شامل وآمن لجميع الشاشات والفلاتر المرتبطة بالفئات والمجموعات بعد إضافة أو تعديل فئة/مجموعة."""
        for method_name in (
            'refresh_cat_list',
            'refresh_seasons_list',
            'refresh_cycles_cat_list',
            'refresh_stats',
            'load_subscribers',
        ):
            if hasattr(self, method_name):
                try:
                    getattr(self, method_name)()
                except Exception:
                    pass

        if getattr(self, 'page_capital', None) is not None:
            try:
                self.load_capital_category_filter()
                self.refresh_capital_stats()
                self.refresh_current_capital_tab()
            except Exception:
                pass

        if getattr(self, 'page_draw', None) is not None:
            try:
                self.refresh_draw_categories_filter()
                self.refresh_draw_stats()
            except Exception:
                pass

        if getattr(self, 'page_reports', None) is not None:
            try:
                if hasattr(self, 'on_contact_season_changed'):
                    self.on_contact_season_changed()
                if hasattr(self, 'refresh_report_categories'):
                    self.refresh_report_categories()
            except Exception:
                pass

    def prompt_admin_access(self):
        if self.logged_in_staff:
            return True

        # Allow skipping admin prompt in development/debug by setting env var
        try:
            if os.environ.get("SKIP_ADMIN_PROMPT", "0").lower() in ("1", "true", "yes"):
                return True
        except Exception:
            pass

        db = db_mod.SessionLocal()
        try:
            # Attempt to check for staff, but handle failure gracefully on first run
            has_staff = db.query(db_mod.Staff).first() is not None
            pw_setting = db.query(db_mod.Setting).filter(db_mod.Setting.key == "require_login_password").first()
            require_password = (pw_setting and pw_setting.value == "1")
        except Exception as e:
            print(f"Initial DB check failed: {e}")
            db.close()
            err_lower = str(e).lower()
            if "malformed" in err_lower or "rootpage" in err_lower or "no such table" in err_lower:
                try:
                    self.db.close()
                except Exception:
                    pass
                db_mod.reconnect_engine()
                db_mod.init_db(force_migration=True)
                self.db = db_mod.SessionLocal()
                if db_mod.is_online_mode():
                    try:
                        db_mod.sync_server_to_local()
                    except Exception:
                        pass
                db2 = db_mod.SessionLocal()
                try:
                    has_staff = db2.query(db_mod.Staff).first() is not None
                    pw_setting = db2.query(db_mod.Setting).filter(db_mod.Setting.key == "require_login_password").first()
                    require_password = (pw_setting and pw_setting.value == "1")
                except Exception:
                    has_staff = False
                    require_password = True
                finally:
                    db2.close()
            else:
                has_staff = False
                require_password = True
        else:
            db.close()

        # إذا لم يكن هناك موظفون بعد، أنشئ حساب المدير الأول
        if not has_staff:
            setup_dialog = SetupAdminDialog()
            if setup_dialog.exec() != QDialog.DialogCode.Accepted:
                return False

            admin_data = setup_dialog.admin_data
            try:
                new_staff = db_mod.Staff(
                    name=admin_data["name"],
                    staff_id_code=admin_data["staff_id_code"],
                    password=security.hash_password(admin_data["password"]),
                    role="مدير"
                )
                self.db.add(new_staff)
                setting = self.db.query(db_mod.Setting).filter(db_mod.Setting.key == "require_login_password").first()
                if not setting:
                    self.db.add(db_mod.Setting(key="require_login_password", value="0"))
                self.db.commit()
                self.logged_in_staff = new_staff
                return True
            except Exception as save_err:
                try:
                    self.db.rollback()
                except Exception:
                    pass
                from gui.dialogs import ModernDialog
                ModernDialog(self, "خطأ", f"تعذر إنشاء حساب المدير: {save_err}").exec()
                return False

        # إذا كانت كلمة المرور مُلغاة، تجاوز واجهة تسجيل الدخول وادخل كمدير
        if not require_password:
            inner_db = db_mod.SessionLocal()
            try:
                admin = inner_db.query(db_mod.Staff).filter(db_mod.Staff.role == "مدير").first()
                if not admin:
                    admin = inner_db.query(db_mod.Staff).first()
                self.logged_in_staff = admin
            except Exception:
                self.logged_in_staff = None
            finally:
                inner_db.close()
            return True

        login_dialog = LoginDialog()
        if login_dialog.exec() != QDialog.DialogCode.Accepted:
            return False

        self.logged_in_staff = login_dialog.staff
        return True

    def set_theme(self, theme_name):
        theme_setting = self.db.query(db_mod.Setting).filter(db_mod.Setting.key == "admin_theme").first()
        if not theme_setting:
            self.db.add(db_mod.Setting(key="admin_theme", value=theme_name))
        else:
            theme_setting.value = theme_name
        self.db.commit()
        self.apply_styles()
    def setup_ui(self):
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        main_layout = QHBoxLayout(central_widget)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # Sidebar
        self.sidebar = QFrame()
        self.sidebar.setObjectName("Sidebar")
        sidebar_layout = QVBoxLayout(self.sidebar)
        sidebar_layout.setContentsMargins(20, 40, 20, 20)
        sidebar_layout.setSpacing(15)

        logo = QLabel("هكبة المليون")
        logo.setStyleSheet("font-size: 26px; font-weight: 800; color: #ffffff; margin-bottom: 30px;")
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sidebar_layout.addWidget(logo)

        self.nav_btns = {}
        nav_items = [
            ("الإحصائيات", self.show_dashboard), 
            ("المشتركين", self.show_subscribers), 
            ("إدارة رأس المال", self.show_capital_management),
            ("إدارة السحوبات", self.show_draw_management),
            ("إدارة الرسائل والتوعية", self.show_messaging_management),
            ("الموظفين", self.show_staff_management),
            ("أداة التقارير", self.show_reports),
            ("الإعدادات", self.show_main_settings)
        ]
        
        for text, nav_func in nav_items:
            btn = QPushButton(text)
            btn.clicked.connect(lambda checked=False, sec=text, fn=nav_func: self._guarded_navigate(sec, fn))
            sidebar_layout.addWidget(btn)
            self.nav_btns[text] = btn

        sidebar_layout.addStretch()
        
        btn_exit = QPushButton("خروج من البرنامج")
        btn_exit.setObjectName("DangerBtn")
        btn_exit.clicked.connect(self.close)
        sidebar_layout.addWidget(btn_exit)

        main_layout.addWidget(self.sidebar)

        # Right Side (Content + Header)
        right_side_container = QWidget()
        right_side_layout = QVBoxLayout(right_side_container)
        right_side_layout.setContentsMargins(0, 0, 0, 0)
        right_side_layout.setSpacing(0)

        # Header Bar
        self.header_bar = QFrame()
        self.header_bar.setFixedHeight(50)
        self.header_bar.setStyleSheet("background-color: transparent; border-bottom: 1px solid #e2e8f0;")
        header_layout = QHBoxLayout(self.header_bar)
        header_layout.setContentsMargins(15, 0, 15, 0)
        
        self.btn_toggle_sidebar = QPushButton("☰")
        self.btn_toggle_sidebar.setFixedSize(40, 40)
        self.btn_toggle_sidebar.setStyleSheet("""
            QPushButton {
                font-size: 24px;
                color: #64748b;
                background: transparent;
                border: none;
            }
            QPushButton:hover {
                color: #3b82f6;
                background-color: #f1f5f9;
                border-radius: 5px;
            }   
        """)
        self.btn_toggle_sidebar.clicked.connect(self.toggle_sidebar)
        self.btn_toggle_sidebar.setCursor(Qt.CursorShape.PointingHandCursor)
        
        header_layout.addWidget(self.btn_toggle_sidebar)

        if db_mod.is_local_test_mode():
            lbl_test_badge = QLabel("🧪 وضع التجارب المحلي — غير متصل بالسيرفر")
            lbl_test_badge.setStyleSheet("""
                QLabel {
                    background-color: #fff7ed;
                    color: #c2410c;
                    border: 1px solid #fb923c;
                    border-radius: 8px;
                    padding: 4px 12px;
                    font-weight: bold;
                    font-size: 13px;
                }
            """)
            header_layout.addWidget(lbl_test_badge)

        # Season Selector Widget in Header
        self.season_widget = QWidget()
        season_lay = QHBoxLayout(self.season_widget)
        season_lay.setContentsMargins(10, 0, 10, 0)
        season_lay.setSpacing(6)

        lbl_s_icon = QLabel("🏷️")
        lbl_s_icon.setStyleSheet("font-size: 15px;")
        season_lay.addWidget(lbl_s_icon)

        lbl_s_title = QLabel("الموسم:")
        lbl_s_title.setStyleSheet("font-weight: bold; font-size: 12px; color: #64748b;")
        season_lay.addWidget(lbl_s_title)

        self.combo_header_season = QComboBox()
        self.combo_header_season.setMinimumWidth(160)
        self.combo_header_season.setStyleSheet("""
            QComboBox {
                padding: 3px 8px;
                border: 1px solid #cbd5e1;
                border-radius: 6px;
                font-weight: bold;
                font-size: 12px;
                background-color: #f8fafc;
                color: #0f172a;
            }
        """)
        self.combo_header_season.currentIndexChanged.connect(self.on_header_season_changed)
        season_lay.addWidget(self.combo_header_season)

        header_layout.addWidget(self.season_widget)
        header_layout.addStretch()

        # Theme Switch Button
        self.btn_theme = QPushButton()
        self.btn_theme.setFixedSize(45, 45)
        self.btn_theme.setStyleSheet("""
            QPushButton {
                font-size: 24px;
                color: #10b981;
                background: transparent;
                border: none;
            }
            QPushButton:hover {
                background-color: #d1fae5;
                border-radius: 8px;
            }
        """)
        self.btn_theme.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_theme.clicked.connect(self.toggle_theme)

        # Notifications Button
        self.btn_notifications = QPushButton("🔔")
        self.btn_notifications.setFixedHeight(45)
        self.btn_notifications.setMinimumWidth(45)
        self.btn_notifications.setStyleSheet("""
            QPushButton {
                font-size: 16px;
                font-weight: bold;
                color: #10b981;
                background: transparent;
                border: none;
                padding: 0 8px;
            }
            QPushButton:hover {
                background-color: #d1fae5;
                border-radius: 8px;
            }
        """)
        self.btn_notifications.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_notifications.clicked.connect(self.show_notifications_menu)

        # Set initial icon for theme
        theme_setting_val = self.db.query(db_mod.Setting).filter(db_mod.Setting.key == "admin_theme").first()
        current_theme_val = theme_setting_val.value if theme_setting_val else "dark"
        self.btn_theme.setText("🌙" if current_theme_val == "light" else "☀️")

        header_layout.addWidget(self.btn_theme)
        header_layout.addWidget(self.btn_notifications)

        self.lbl_current_user = QLabel("")
        self.lbl_current_user.setObjectName("PageTitle")
        self.lbl_current_user.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        header_layout.addWidget(self.lbl_current_user)
        
        right_side_layout.addWidget(self.header_bar)

        # Content Area
        self.content_stack = QStackedWidget()
        self.content_stack.setObjectName("ContentFrame")
        right_side_layout.addWidget(self.content_stack, 1)
        
        main_layout.addWidget(right_side_container, 1)

        # Initialize Pages - immediate lightweight pages
        self.page_dashboard = self.init_dashboard_page()
        self.page_subscribers = self.init_subscribers_page()
        self.page_company_settings = self.init_company_settings_page()
        self.page_settings = self.init_settings_page()
        self.page_main_settings = self.init_main_settings_page()
        self.page_staff = self.init_staff_page()
        self.page_messaging = self.init_messaging_page()

        # Heavy pages initialized lazily (first access) to avoid startup freeze
        self.page_capital = None
        self.page_reports = None
        self.page_draw = None

        self.content_stack.addWidget(self.page_dashboard)
        self.content_stack.addWidget(self.page_subscribers)
        self.content_stack.addWidget(self.page_messaging)
        self.content_stack.addWidget(self.page_staff)
        self.content_stack.addWidget(self.page_main_settings)

        # تهيئة الصفحات الثقيلة في الخلفية بعد ظهور النافذة
        QTimer.singleShot(500, self._init_heavy_pages)

    def _update_nav_style(self, active_text):
        for text, btn in self.nav_btns.items():
            if text == active_text: btn.setObjectName("NavBtnActive")
            else: btn.setObjectName("")
            btn.style().unpolish(btn); btn.style().polish(btn)

    def _init_heavy_pages(self):
        """تهيئة الصفحات الثقيلة بعد ظهور النافذة لتجنب التجميد عند بدء التشغيل."""
        if self.page_capital is None:
            self.page_capital = self.init_capital_page()
            self.content_stack.addWidget(self.page_capital)
        if self.page_reports is None:
            self.page_reports = self.init_reports_page()
            self.content_stack.addWidget(self.page_reports)
        if self.page_draw is None:
            self.page_draw = self.init_draw_page()
            self.content_stack.addWidget(self.page_draw)

    def _ensure_page(self, attr, init_fn):
        """تأكد من تهيئة صفحة معينة إذا لم تكن مهيأة بعد (lazy init)."""
        if getattr(self, attr) is None:
            page = init_fn()
            setattr(self, attr, page)
            self.content_stack.addWidget(page)
        return getattr(self, attr)


    def toggle_sidebar(self):
        self.sidebar.setVisible(not self.sidebar.isVisible())

    def auto_refresh_current_page(self):
        """تحديث الصفحة النشطة حالياً لضمان مزامنة بيانات الموقع"""
        self.db.rollback() # إنهاء المعاملة الحالية لبدء واحدة جديدة ترى بيانات الموقع
        self.db.expire_all() # تحديث الجلسة لقراءة أي تغييرات من موقع الويب فوراً
        current_page = self.content_stack.currentWidget()
        
        # نقوم بالتحديث فقط إذا كان المستخدم فاتحاً لصفحة الإحصائيات أو المشتركين
        if current_page == self.page_dashboard:
            self.refresh_stats()
        elif current_page == self.page_subscribers:
            self.load_subscribers()
        elif current_page == self.page_capital:
            self.refresh_capital_stats()
        
        self.check_for_admin_notifications()

    def check_for_admin_notifications(self):
        """Checks for unread admin notifications and displays them."""
        unread_notifs = self.db.query(db_mod.AdminNotification).filter(
            db_mod.AdminNotification.is_read == False
        ).order_by(db_mod.AdminNotification.created_at.asc()).all()

        unread_count = len(unread_notifs)
        if hasattr(self, 'btn_notifications'):
            if unread_count > 0:
                self.btn_notifications.setText(f"🔔 ({unread_count})")
            else:
                self.btn_notifications.setText("🔔")

        if not hasattr(self, 'notified_tray_ids'):
            self.notified_tray_ids = set()

        for notif in unread_notifs:
            if notif.id not in self.notified_tray_ids:
                # تخصيص عنوان التنبيه بناءً على نوعه
                title = "إشعار جديد - هكبة المليون"
                if notif.type == "new_subscriber":
                    title = "تسجيل جديد 👤"
                elif notif.type == "payment_received":
                    title = "سداد مالي جديد 💰"

                if self.tray_icon:
                    self.tray_icon.showMessage(
                        title,
                        notif.message,
                        QSystemTrayIcon.MessageIcon.Information,
                        5000
                    )
                self.notified_tray_ids.add(notif.id)

    def toggle_theme(self):
        theme_setting = self.db.query(db_mod.Setting).filter(db_mod.Setting.key == "admin_theme").first()
        current = theme_setting.value if theme_setting else "dark"
        new_theme = "light" if current == "dark" else "dark"
        self.set_theme(new_theme)
        self.btn_theme.setText("🌙" if new_theme == "light" else "☀️")

    def show_notifications_menu(self):
        menu = QMenu(self)
        theme_setting = self.db.query(db_mod.Setting).filter(db_mod.Setting.key == "admin_theme").first()
        is_dark = (theme_setting and theme_setting.value == "dark")
        
        bg_color = "#1e293b" if is_dark else "#ffffff"
        text_color = "#f1f5f9" if is_dark else "#1e293b"
        hover_bg = "#334155" if is_dark else "#f8fafc"
        border_color = "#475569" if is_dark else "#cbd5e1"
        
        menu.setStyleSheet(f"""
            QMenu {{ background-color: {bg_color}; border: 1px solid {border_color}; border-radius: 5px; color: {text_color}; }}
            QMenu::item {{ padding: 10px 20px; font-size: 13px; font-family: Tajawal; border-bottom: 1px solid {border_color}; }}
            QMenu::item:selected {{ background-color: {hover_bg}; color: #3b82f6; }}
        """)
        
        # Load unread notifications only
        notifs = self.db.query(db_mod.AdminNotification).filter(
            db_mod.AdminNotification.is_read == False
        ).order_by(db_mod.AdminNotification.created_at.desc()).all()
        
        if not notifs:
            act = QAction("لا توجد إشعارات غير مقروءة حالياً", self)
            act.setEnabled(False)
            menu.addAction(act)
        else:
            for n in notifs:
                title = "إشعار"
                if n.type == "new_subscriber":
                    title = "👤 مشترك جديد"
                elif n.type == "payment_received":
                    title = "💰 دفعة مستلمة"
                
                short_msg = (n.message[:40] + '..') if len(n.message) > 40 else n.message
                act = QAction(f"🔴 {title}: {short_msg}", self)
                act.triggered.connect(lambda checked, notif_id=n.id: self.mark_notification_read(notif_id))
                menu.addAction(act)
                
            menu.addSeparator()
            mark_all = QAction("✔️ تحديد الكل كمقروء", self)
            mark_all.triggered.connect(self.mark_all_notifications_read)
            menu.addAction(mark_all)

        pos = self.btn_notifications.mapToGlobal(QPoint(0, self.btn_notifications.height()))
        menu.exec(pos)

    def mark_notification_read(self, notif_id):
        notif = self.db.get(db_mod.AdminNotification, notif_id)
        if notif:
            notif.is_read = True
            self.db.commit()
            self.check_for_admin_notifications()
            
    def mark_all_notifications_read(self):
        self.db.query(db_mod.AdminNotification).filter(db_mod.AdminNotification.is_read == False).update({"is_read": True})
        self.db.commit()
        self.check_for_admin_notifications()

    # --- Universal Modern Loading Overlay System ---
    def show_loading(self, title="جاري تنفيذ العملية", message="يرجى الانتظار، جاري معالجة البيانات..."):
        """عرض نافذة التحميل العصرية وتحديث أحداث النظام لمنع ظهور شاشة سوداء أو تجميد الواجهة"""
        if not hasattr(self, '_loading_dialog') or self._loading_dialog is None:
            self._loading_dialog = LoadingDialog(self, title=title, message=message)
        else:
            self._loading_dialog.set_message(message, title)

        if self.isVisible():
            geo = self.geometry()
            x = geo.x() + (geo.width() - self._loading_dialog.width()) // 2
            y = geo.y() + (geo.height() - self._loading_dialog.height()) // 2
            self._loading_dialog.move(x, y)

        self._loading_dialog.show()
        QCoreApplication.processEvents()

    def hide_loading(self):
        """إخفاء نافذة التحميل واستعادة التفاعل الكامل"""
        if hasattr(self, '_loading_dialog') and self._loading_dialog:
            try:
                self._loading_dialog.close()
            except Exception:
                pass
            self._loading_dialog = None
        QCoreApplication.processEvents()

    def run_async(self, worker_func, *args, on_success=None, on_error=None, title="جاري تنفيذ العملية", message="يرجى الانتظار، جاري معالجة البيانات...", **kwargs):
        """
        تشغيل أي عملية ثقيلة في خيط معالجة خلفي (Background Thread)
        مع إظهار نافذة التحميل ومنع ظهور شاشة سوداء أو تجميد التطبيق تماماً
        """
        self.show_loading(title=title, message=message)
        from api_client import APIWorker
        worker = APIWorker(worker_func, *args, **kwargs)

        def _handle_success(res):
            self.hide_loading()
            if on_success:
                on_success(res)

        def _handle_error(err):
            self.hide_loading()
            if on_error:
                on_error(err)
            else:
                from gui.dialogs import ModernDialog
                ModernDialog(self, "خطأ", f"حدث خطأ أثناء العملية: {err}").exec()

        worker.finished.connect(_handle_success)
        worker.error.connect(_handle_error)
        worker.start()

        if not hasattr(self, '_active_workers'):
            self._active_workers = []
        self._active_workers.append(worker)
        worker.finished.connect(lambda: self._active_workers.remove(worker) if worker in self._active_workers else None)
        return worker

    def show_dashboard(self):
        self.content_stack.setCurrentWidget(self.page_dashboard)
        self._update_nav_style("الإحصائيات")
        self.show_loading("جاري تحميل الإحصائيات", "يرجى الانتظار، جاري قراءة مؤشرات النظام واللوحة الرئيسية...")
        try:
            self.refresh_stats()
        finally:
            self.hide_loading()

    def show_subscribers(self):
        self.content_stack.setCurrentWidget(self.page_subscribers)
        self._update_nav_style("المشتركين")
        self.show_loading("جاري تحميل المشتركين", "يرجى الانتظار، جاري قراءة بيانات المشتركين والموقف المالي...")
        try:
            self.load_subscribers()
        finally:
            self.hide_loading()

    def show_cycles(self):
        self.content_stack.setCurrentWidget(self.page_main_settings)
        self._update_nav_style("الإعدادات")
        self.settings_sidebar.setCurrentRow(1)
        if hasattr(self, 'settings_tabs'):
            self.settings_tabs.setCurrentIndex(3)
        self.show_loading("جاري تحميل الدورات والأقساط", "يرجى الانتظار، جاري قراءة بيانات الفئات والدورات...")
        try:
            self.refresh_cycles_cat_list()
        finally:
            self.hide_loading()

    def show_messaging_management(self):
        self.content_stack.setCurrentWidget(self.page_messaging)
        self._update_nav_style("إدارة الرسائل والتوعية")
        self.show_loading("جاري تحميل الرسائل", "يرجى الانتظار، جاري جلب سجل رسائل المشتركين...")
        try:
            self.load_subscriber_messages()
        finally:
            self.hide_loading()

    def show_capital_management(self):
        """عرض صفحة رأس المال مع تحميل قائمة الفئات والجدول النشط فوراً."""
        page = self._ensure_page('page_capital', self.init_capital_page)
        try:
            self.db.rollback()
        except Exception:
            pass
        self.db.expire_all()
        self.content_stack.setCurrentWidget(page)
        self._update_nav_style("إدارة رأس المال")
        self.show_loading("جاري تحميل رأس المال", "يرجى الانتظار، جاري حساب مؤشرات رأس المال والسيولة...")
        try:
            self.load_capital_category_filter()
            self.refresh_capital_stats()
            self.refresh_current_capital_tab()
        finally:
            self.hide_loading()

    def show_draw_management(self):
        """عرض صفحة إدارة السحوبات مع lazy initialization لتجنب التجميد."""
        page = self._ensure_page('page_draw', self.init_draw_page)
        try:
            self.db.rollback()
        except Exception:
            pass
        self.db.expire_all()
        self.content_stack.setCurrentWidget(page)
        self._update_nav_style("إدارة السحوبات")
        self.show_loading("جاري تحميل السحوبات", "يرجى الانتظار، جاري حساب إحصائيات التأهل وجلب الفائزين...")
        try:
            self.refresh_draw_categories_filter()
            self.refresh_draw_stats()
            current_idx = self.draw_tabs.currentIndex()
            if current_idx == 1:
                self.load_draw_excluded()
            elif current_idx == 2:
                self.load_recent_winners()
        finally:
            self.hide_loading()

    def show_reports(self):
        """عرض صفحة التقارير مع lazy initialization لتجنب التجميد."""
        page = self._ensure_page('page_reports', self.init_reports_page)
        self.content_stack.setCurrentWidget(page)
        self._update_nav_style("أداة التقارير")
        self.show_loading("جاري إعداد التقارير", "يرجى الانتظار، جاري تجهيز بيانات التقارير والتحليلات...")
        try:
            self.refresh_reports_sub_list()
        finally:
            self.hide_loading()

    
    def init_main_settings_page(self):
        page = QWidget()
        layout = QHBoxLayout(page)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(20)

        # Settings Sidebar
        self.settings_sidebar = QListWidget()
        self.settings_sidebar.setMinimumWidth(160)
        self.settings_sidebar.setMaximumWidth(220)
        self.settings_sidebar.setStyleSheet("""
            QListWidget {
                background-color: #f8fafc;
                border: 1px solid #e2e8f0;
                border-radius: 10px;
                padding: 10px;
            }
            QListWidget::item {
                padding: 15px;
                margin-bottom: 5px;
                border-radius: 8px;
                font-size: 16px;
                font-weight: bold;
                color: #334155;
            }
            QListWidget::item:selected {
                background-color: #3b82f6;
                color: white;
            }
            QListWidget::item:hover:!selected {
                background-color: #e2e8f0;
            }
        """)

        self.settings_sidebar.addItem("إعدادات الشركة")
        self.settings_sidebar.addItem("إعدادات الفئات")
        self.settings_sidebar.addItem("إعدادات الأمان")
        self.settings_sidebar.addItem("إعدادات الانضباط المالي")

        # Inner Stack
        self.settings_stack = QStackedWidget()
        self.settings_stack.addWidget(self.page_company_settings)
        self.settings_stack.addWidget(self.page_settings)
        self.settings_stack.addWidget(self._build_security_settings_page())
        self.settings_stack.addWidget(self._build_financial_discipline_settings_page())

        layout.addWidget(self.settings_sidebar)
        layout.addWidget(self.settings_stack, 1)

        self.settings_sidebar.currentRowChanged.connect(self.on_settings_tab_changed)

        return page

    def get_setting(self, key, default=""):
        setting = self.db.query(db_mod.Setting).filter(db_mod.Setting.key == key).first()
        return setting.value if setting else default

    def _set_setting(self, key, value):
        setting = self.db.query(db_mod.Setting).filter(db_mod.Setting.key == key).first()
        if setting:
            setting.value = str(value)
        else:
            self.db.add(db_mod.Setting(key=key, value=str(value)))

    def _build_security_settings_page(self):
        """بناء صفحة إعدادات الأمان وحماية النظام."""
        page = QScrollArea()
        page.setWidgetResizable(True)
        container = QWidget()
        lay = QVBoxLayout(container)
        lay.setContentsMargins(40, 40, 40, 40)
        lay.setSpacing(25)

        title = QLabel("🔒  إعدادات الأمان وحماية النظام")
        title.setObjectName("PageTitle")
        lay.addWidget(title)

        # -------------------------------------------------------------
        # CARD 1: إعدادات التحقق وتسجيل الدخول
        # -------------------------------------------------------------
        card_login = QFrame()
        card_login.setObjectName("StatCard")
        c1_lay = QVBoxLayout(card_login)
        c1_lay.setSpacing(16)
        c1_lay.setContentsMargins(25, 25, 25, 25)

        c1_title = QLabel("🛡️  سياسات التحقق وتسجيل الدخول")
        c1_title.setObjectName("SectionTitle")
        c1_title.setStyleSheet("font-size: 16px; font-weight: bold; color: #3b82f6;")
        c1_lay.addWidget(c1_title)

        desc1 = QLabel(
            "يمكنك التحكم في اشتراط كلمة المرور عند فتح البرنامج، بالإضافة إلى تحديد سياسة القفل التلقائي ومحاولات الدخول."
        )
        desc1.setWordWrap(True)
        desc1.setStyleSheet("font-size: 13px; color: #64748b; line-height: 18px;")
        c1_lay.addWidget(desc1)

        self.chk_require_login = QCheckBox("تفعيل التحقق بكلمة المرور عند فتح البرنامج")
        self.chk_require_login.setStyleSheet("font-size: 15px; font-weight: 600; padding: 4px 0;")
        c1_lay.addWidget(self.chk_require_login)

        form_sec = QFormLayout()
        form_sec.setSpacing(14)

        self.combo_session_timeout = QComboBox()
        self.combo_session_timeout.addItems(["معطل (بدون قفل)", "5 دقائق", "10 دقائق", "15 دقيقة", "30 دقيقة", "60 دقيقة"])
        form_sec.addRow("القفل التلقائي عند الخمول:", self.combo_session_timeout)

        self.combo_max_attempts = QComboBox()
        self.combo_max_attempts.addItems(["3 محاولات", "5 محاولات", "10 محاولات", "غير محدود"])
        form_sec.addRow("الحد الأقصى لمحاولات الدخول الخاطئة:", self.combo_max_attempts)

        c1_lay.addLayout(form_sec)

        btn_save_general_sec = QPushButton("حفظ سياسات الدخول والأمان")
        btn_save_general_sec.setObjectName("PrimaryBtn")
        btn_save_general_sec.setFixedHeight(40)
        btn_save_general_sec.clicked.connect(self.save_security_settings)
        c1_lay.addWidget(btn_save_general_sec)

        lay.addWidget(card_login)

        # -------------------------------------------------------------
        # CARD 2: تغيير كلمة مرور المسؤول
        # -------------------------------------------------------------
        card_pwd = QFrame()
        card_pwd.setObjectName("StatCard")
        c2_lay = QVBoxLayout(card_pwd)
        c2_lay.setSpacing(16)
        c2_lay.setContentsMargins(25, 25, 25, 25)

        c2_title = QLabel("🔑  تغيير كلمة مرور المدير / المسؤول")
        c2_title.setObjectName("SectionTitle")
        c2_title.setStyleSheet("font-size: 16px; font-weight: bold; color: #10b981;")
        c2_lay.addWidget(c2_title)

        desc2 = QLabel("قم بتعيين كلمة مرور قوية لحماية حساب المسؤول من الوصول غير المصرح به.")
        desc2.setStyleSheet("font-size: 13px; color: #64748b;")
        c2_lay.addWidget(desc2)

        form_pwd = QFormLayout()
        form_pwd.setSpacing(14)

        self.txt_curr_pwd = QLineEdit()
        self.txt_curr_pwd.setEchoMode(QLineEdit.EchoMode.Password)
        self.txt_curr_pwd.setPlaceholderText("أدخل كلمة المرور الحالية")
        form_pwd.addRow("كلمة المرور الحالية:", self.txt_curr_pwd)

        self.txt_new_pwd = QLineEdit()
        self.txt_new_pwd.setEchoMode(QLineEdit.EchoMode.Password)
        self.txt_new_pwd.setPlaceholderText("أدخل كلمة المرور الجديدة (6 خانات على الأقل)")
        form_pwd.addRow("كلمة المرور الجديدة:", self.txt_new_pwd)

        self.txt_confirm_pwd = QLineEdit()
        self.txt_confirm_pwd.setEchoMode(QLineEdit.EchoMode.Password)
        self.txt_confirm_pwd.setPlaceholderText("أعد إدخال كلمة المرور الجديدة للتأكيد")
        form_pwd.addRow("تأكيد كلمة المرور:", self.txt_confirm_pwd)

        c2_lay.addLayout(form_pwd)

        btn_change_pwd = QPushButton("تحديث كلمة المرور الآن")
        btn_change_pwd.setObjectName("PrimaryBtn")
        btn_change_pwd.setStyleSheet("background-color: #10b981; color: white; font-weight: bold;")
        btn_change_pwd.setFixedHeight(40)
        btn_change_pwd.clicked.connect(self.change_admin_password)
        c2_lay.addWidget(btn_change_pwd)

        lay.addWidget(card_pwd)

        # -------------------------------------------------------------
        # CARD 3: إدارة المستخدمين والصلاحيات
        # -------------------------------------------------------------
        card_users = QFrame()
        card_users.setObjectName("StatCard")
        c3_lay = QVBoxLayout(card_users)
        c3_lay.setSpacing(14)
        c3_lay.setContentsMargins(25, 25, 25, 25)

        c3_title = QLabel("👥  إدارة صلاحيات المستخدمين والمشرفين")
        c3_title.setObjectName("SectionTitle")
        c3_title.setStyleSheet("font-size: 16px; font-weight: bold; color: #6366f1;")
        c3_lay.addWidget(c3_title)

        lbl_users_info = QLabel(
            "يمكنك إضافة موظفين ومشرفين جدد، وتحديد صلاحيات الوصول إلى أقسام النظام أو تعديل كلمات المرور الخاصة بهم."
        )
        lbl_users_info.setWordWrap(True)
        lbl_users_info.setStyleSheet("font-size: 13px; color: #64748b;")
        c3_lay.addWidget(lbl_users_info)

        btn_goto_users = QPushButton("الانتقال إلى شاشة المستخدمين والصلاحيات ↗")
        btn_goto_users.setObjectName("SecondaryBtn")
        btn_goto_users.setStyleSheet("background-color: #f1f5f9; color: #1e293b; border: 1px solid #cbd5e1; font-weight: bold;")
        btn_goto_users.setFixedHeight(38)
        btn_goto_users.clicked.connect(self.goto_users_permissions_tab)
        c3_lay.addWidget(btn_goto_users)

        lay.addWidget(card_users)

        lay.addStretch()
        page.setWidget(container)
        return page

    def load_security_settings(self):
        """تحميل حالة إعدادات الأمان من قاعدة البيانات."""
        require_login = self.get_setting_bool("require_login_password", default=False)
        self.chk_require_login.setChecked(require_login)

        timeout_val = self.get_setting("session_timeout_minutes", "معطل (بدون قفل)")
        idx = self.combo_session_timeout.findText(timeout_val)
        if idx >= 0:
            self.combo_session_timeout.setCurrentIndex(idx)

        attempts_val = self.get_setting("max_login_attempts", "5 محاولات")
        idx_att = self.combo_max_attempts.findText(attempts_val)
        if idx_att >= 0:
            self.combo_max_attempts.setCurrentIndex(idx_att)

    def save_security_settings(self):
        """حفظ إعدادات الأمان في قاعدة البيانات."""
        val = "1" if self.chk_require_login.isChecked() else "0"
        self._set_setting("require_login_password", val)
        self._set_setting("session_timeout_minutes", self.combo_session_timeout.currentText())
        self._set_setting("max_login_attempts", self.combo_max_attempts.currentText())
        self.db.commit()

        status = "مفعّلة" if self.chk_require_login.isChecked() else "مُلغاة"
        from gui.dialogs import ModernDialog
        ModernDialog(
            self,
            "نجاح",
            f"تم حفظ إعدادات الأمان بنجاح:\n"
            f"• التحقق عند فتح البرنامج: {status}\n"
            f"• القفل عند الخمول: {self.combo_session_timeout.currentText()}\n"
            f"• محاولات الدخول الخاطئة: {self.combo_max_attempts.currentText()}"
        ).exec()

    def change_admin_password(self):
        """تغيير كلمة المرور لحساب المدير/المشرف."""
        curr_pwd = self.txt_curr_pwd.text().strip()
        new_pwd = self.txt_new_pwd.text().strip()
        confirm_pwd = self.txt_confirm_pwd.text().strip()

        from gui.dialogs import ModernDialog

        if not new_pwd or not confirm_pwd:
            ModernDialog(self, "تنبيه", "يرجى إدخال كلمة المرور الجديدة وتأكيدها.").exec()
            return

        if len(new_pwd) < 6:
            ModernDialog(self, "تنبيه", "يجب أن تتكون كلمة المرور الجديدة من 6 خانات على الأقل.").exec()
            return

        if new_pwd != confirm_pwd:
            ModernDialog(self, "خطأ", "كلمة المرور الجديدة وتأكيدها غير متطابقين.").exec()
            return

        # البحث عن حساب المشرف/المدير
        admin_user = None
        if self.logged_in_staff:
            admin_user = self.db.query(db_mod.Staff).filter(db_mod.Staff.id == self.logged_in_staff.id).first()
        if not admin_user:
            admin_user = self.db.query(db_mod.Staff).filter(db_mod.Staff.role == "مدير").first() or self.db.query(db_mod.Staff).first()

        if not admin_user:
            ModernDialog(self, "خطأ", "لم يتم العثور على حساب مسؤول لتحديث كلمة المرور.").exec()
            return

        # التحقق من كلمة المرور الحالية إن وجدت
        if admin_user.password:
            if not curr_pwd:
                ModernDialog(self, "تنبيه", "يرجى كتابة كلمة المرور الحالية للتحقق.").exec()
                return
            if not security.verify_password(curr_pwd, admin_user.password):
                ModernDialog(self, "خطأ", "كلمة المرور الحالية غير صحيحة!").exec()
                return

        # حفظ كلمة المرور مشفرة
        admin_user.password = security.hash_password(new_pwd)
        self.db.commit()

        self.txt_curr_pwd.clear()
        self.txt_new_pwd.clear()
        self.txt_confirm_pwd.clear()

        ModernDialog(self, "نجاح", f"تم تحديث كلمة المرور للمستخدم ({admin_user.name or admin_user.staff_id_code}) بنجاح.").exec()

    def _guarded_navigate(self, section_name: str, nav_func):
        if not self.has_section_permission(section_name):
            ModernDialog(self, "صلاحية غير كافية", f"عذراً، دورك الحالي ({self.get_current_user_role()}) لا يملك صلاحية الدخول إلى قسم ({section_name}).").exec()
            return
        nav_func()

    def goto_users_permissions_tab(self):
        """الانتقال لتبويب المستخدمين والصلاحيات (للمدير فقط)."""
        if not self.is_current_user_manager():
            ModernDialog(self, "صلاحية غير كافية", "إدارة المستخدمين والصلاحيات متاحة للمدير فقط.").exec()
            return
        self.settings_sidebar.setCurrentRow(0)
        if hasattr(self, 'company_settings_tabs'):
            self.company_settings_tabs.setCurrentIndex(1)

    def on_settings_tab_changed(self, index):
        self.settings_stack.setCurrentIndex(index)
        if index == 0:
            self.load_company_settings()
        elif index == 1:
            self.refresh_cat_list()
            if hasattr(self, 'refresh_cycles_cat_list'):
                self.refresh_cycles_cat_list()
        elif index == 2:
            self.load_security_settings()
        elif index == 3:
            self.load_financial_discipline_settings()

    def _build_financial_discipline_settings_page(self):
        """بناء صفحة إعدادات الانضباط المالي لسطح المكتب."""
        page = QScrollArea()
        page.setWidgetResizable(True)
        container = QWidget()
        lay = QVBoxLayout(container)
        lay.setContentsMargins(40, 40, 40, 40)
        lay.setSpacing(25)

        title = QLabel("⚙️  إعدادات الانضباط المالي")
        title.setObjectName("PageTitle")
        lay.addWidget(title)

        # Card
        card = QFrame()
        card.setObjectName("StatCard")
        card_lay = QVBoxLayout(card)
        card_lay.setSpacing(18)
        card_lay.setContentsMargins(25, 25, 25, 25)

        card_title = QLabel("تخصيص حدود وقواعد الانضباط المالي")
        card_title.setObjectName("SectionTitle")
        card_title.setStyleSheet("font-size: 16px; color: #3b82f6;")
        card_lay.addWidget(card_title)

        desc = QLabel(
            "يمكنك التحكم في عدد الأقساط المتأخرة لتحديد حالة المشترك:\n"
            "• المشترك الذي لديه أقساط متأخرة تساوي أو تتجاوز حد التأخر يصبح حالته (متأخر 🔴).\n"
            "• المشترك الذي لديه أقساط متأخرة تساوي أو تتجاوز حد الإيقاف يصبح حالته (موقوف ⚫) ويُستبعد تلقائياً من القرعة والسحوبات."
        )
        desc.setWordWrap(True)
        desc.setStyleSheet("font-size: 13px; color: #64748b; line-height: 20px;")
        card_lay.addWidget(desc)

        form = QFormLayout()
        form.setSpacing(15)
        
        self.txt_late_threshold = QLineEdit()
        self.txt_late_threshold.setPlaceholderText("مثال: 1")
        
        self.txt_suspended_threshold = QLineEdit()
        self.txt_suspended_threshold.setPlaceholderText("مثال: 3")
        
        form.addRow("حد التأخر (عدد الأقساط المتأخرة):", self.txt_late_threshold)
        form.addRow("حد الإيقاف والاستبعاد (عدد الأقساط المتأخرة):", self.txt_suspended_threshold)
        
        card_lay.addLayout(form)

        btn_save = QPushButton("حفظ إعدادات الانضباط المالي")
        btn_save.setObjectName("PrimaryBtn")
        btn_save.setFixedHeight(42)
        btn_save.clicked.connect(self.save_financial_discipline_settings)
        card_lay.addWidget(btn_save)

        lay.addWidget(card)
        lay.addStretch()
        page.setWidget(container)
        return page

    def load_financial_discipline_settings(self):
        late_setting = self.db.query(db_mod.Setting).filter(db_mod.Setting.key == "discipline_late_threshold").first()
        late_val = late_setting.value if late_setting else "1"
        self.txt_late_threshold.setText(late_val)

        susp_setting = self.db.query(db_mod.Setting).filter(db_mod.Setting.key == "discipline_suspended_threshold").first()
        susp_val = susp_setting.value if susp_setting else "3"
        self.txt_suspended_threshold.setText(susp_val)

    def save_financial_discipline_settings(self):
        late_val = self.txt_late_threshold.text().strip()
        susp_val = self.txt_suspended_threshold.text().strip()

        if not late_val.isdigit() or not susp_val.isdigit():
            from gui.dialogs import ModernDialog
            ModernDialog(self, "خطأ", "يجب إدخال قيم رقمية صحيحة.").exec()
            return

        for key, val in [("discipline_late_threshold", late_val), ("discipline_suspended_threshold", susp_val)]:
            setting = self.db.query(db_mod.Setting).filter(db_mod.Setting.key == key).first()
            if setting:
                setting.value = val
            else:
                self.db.add(db_mod.Setting(key=key, value=val))
        
        self.db.commit()
        db_mod.invalidate_discipline_cache()
        from gui.dialogs import ModernDialog
        ModernDialog(self, "نجاح", "تم حفظ إعدادات الانضباط المالي بنجاح.").exec()


    def show_main_settings(self):
        self.content_stack.setCurrentWidget(self.page_main_settings)
        self._update_nav_style("الإعدادات")
        self.on_settings_tab_changed(self.settings_sidebar.currentRow())


if __name__ == "__main__":
    # تفعيل سياسة التكبير للشاشات عالية الدقة (High DPI) لتجنب تشوه الخطوط والأبعاد في ويندوز
    if hasattr(Qt.HighDpiScaleFactorRoundingPolicy, 'PassThrough'):
        QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)

    app = QApplication(sys.argv)
    db_mod.init_db() # ضمان تهيئة قاعدة البيانات قبل أي شيء آخر
    try:
        app.setFont(QFont("Tajawal", 10))
    except Exception:
        pass
    window = AdminApp()
    if window.access_granted:
        # فحص حجم الشاشة: الشاشات الصغيرة أو المتوسطة (مثل لابتوبات 1366x768 أو 1080p بتكبير 125%) تفتح بملء الشاشة تلقائياً
        screen = QApplication.primaryScreen()
        if screen:
            avail = screen.availableGeometry()
            if avail.width() <= 1440 or avail.height() <= 850:
                window.showMaximized()
            else:
                window.show()
        else:
            window.showMaximized()
        sys.exit(app.exec())
    else:
        sys.exit(0)
 