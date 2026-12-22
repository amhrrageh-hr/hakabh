from sqlalchemy import func
from sqlalchemy.orm import Session
import os
import shutil
import datetime
import random
import time
import pandas as pd
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from PyQt6.QtWidgets import *
from PyQt6.QtCore import *
from PyQt6.QtGui import *
import database as db_mod
from gui.utils import reshape_text, ServerWorker, fit_dialog_to_screen
from gui.dialogs import *

class DashboardMixin:
    def init_dashboard_page(self):
        page = QScrollArea()
        page.setWidgetResizable(True)
        page.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(16)

        hdr_lay = QHBoxLayout()
        title = QLabel("إحصائيات النظام")
        title.setObjectName("PageTitle")
        hdr_lay.addWidget(title)
        hdr_lay.addStretch()

        btn_refresh_dash = QPushButton("🔄 تحديث الإحصائيات")
        btn_refresh_dash.setObjectName("PrimaryBtn")
        btn_refresh_dash.setFixedHeight(36)
        btn_refresh_dash.clicked.connect(self.refresh_stats)
        hdr_lay.addWidget(btn_refresh_dash)
        layout.addLayout(hdr_lay)

        # مؤقت تحديث تلقائي خفيف كل 30 ثانية (يعمل فقط عندما تكون صفحة الإحصائيات مفتوحة)
        self._dash_auto_timer = QTimer(page)
        self._dash_auto_timer.timeout.connect(self._safe_auto_refresh_dashboard)
        self._dash_auto_timer.start(30000)

        # Server Control
        server_card = QFrame(); server_card.setObjectName("StatCard")
        server_layout = QVBoxLayout(server_card); server_layout.setContentsMargins(18, 16, 18, 16); server_layout.setSpacing(10)

        # إضافة حاوية للأزرار لتكون جنباً إلى جنب
        server_btns_layout = QHBoxLayout()
        server_btns_layout.setSpacing(12)
        
        self.btn_start_server = QPushButton("تشغيل الموقع")
        self.btn_start_server.setObjectName("PrimaryBtn")
        self.btn_start_server.setFixedHeight(44)
        self.btn_start_server.clicked.connect(self.start_web_server)
        server_btns_layout.addWidget(self.btn_start_server)

        self.btn_stop_server = QPushButton("إيقاف الموقع")
        self.btn_stop_server.setObjectName("DangerBtn")
        self.btn_stop_server.setFixedHeight(44)
        self.btn_stop_server.setEnabled(False) # معطل حتى يتم التشغيل
        self.btn_stop_server.clicked.connect(self.stop_web_server)
        server_btns_layout.addWidget(self.btn_stop_server)

        server_layout.addLayout(server_btns_layout)

        self.lbl_public_link = QLabel("رابط الموقع: سيظهر هنا بعد التشغيل")
        self.lbl_public_link.setWordWrap(True)
        self.lbl_public_link.setStyleSheet("color: #94a3b8; font-size: 13px; margin-top: 4px;")
        server_layout.addWidget(self.lbl_public_link)

        self.btn_copy_link = QPushButton("نسخ الرابط العام")
        self.btn_copy_link.setFixedWidth(150)
        self.btn_copy_link.setObjectName("PrimaryBtn")
        self.btn_copy_link.clicked.connect(self.copy_link)
        self.btn_copy_link.hide()
        server_layout.addWidget(self.btn_copy_link)
        layout.addWidget(server_card)

        # Reg Toggle
        reg_card = QFrame(); reg_card.setObjectName("StatCard")
        reg_layout = QHBoxLayout(reg_card); reg_layout.setContentsMargins(18, 14, 18, 14)
        reg_layout.addWidget(QLabel("حالة التسجيل في الموقع"))
        self.reg_switch = QCheckBox()
        reg_setting = self.db.query(db_mod.Setting).filter(db_mod.Setting.key == "registration_open").first()
        self.reg_switch.setChecked(True if reg_setting and reg_setting.value == "true" else False)
        self.reg_switch.stateChanged.connect(self.toggle_reg)
        reg_layout.addStretch(); reg_layout.addWidget(self.reg_switch)
        layout.addWidget(reg_card)

        # Stats (شبكة متجاوبة من 3 أعمدة تتكيف مع الشاشات الصغيرة والكبيرة دون تمرير أفقي)
        self.stats_grid = QGridLayout()
        self.stats_grid.setSpacing(12)
        layout.addLayout(self.stats_grid)

        # جدول آخر 10 عمليات أخيرة
        recent_card = QFrame(); recent_card.setObjectName("StatCard")
        recent_lay = QVBoxLayout(recent_card)
        recent_lay.setContentsMargins(16, 14, 16, 14)
        recent_lay.setSpacing(10)

        recent_hdr = QHBoxLayout()
        recent_title = QLabel("🕒 آخر 10 عمليات")
        recent_title.setStyleSheet("font-size: 15px; font-weight: bold;")
        recent_hdr.addWidget(recent_title)
        recent_hdr.addStretch()
        recent_hint = QLabel("تتجدد تلقائياً مع أحدث الحركات (تسجيل، تسديد، قرعة، مصروف)")
        recent_hint.setStyleSheet("font-size: 11px; color: #64748b;")
        recent_hdr.addWidget(recent_hint)
        recent_lay.addLayout(recent_hdr)

        self.recent_ops_table = QTableWidget(0, 5)
        self.recent_ops_table.setHorizontalHeaderLabels(["نوع العملية", "التفاصيل", "المبلغ", "المنفّذ / الموظف", "الوقت والتاريخ"])
        self.recent_ops_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.recent_ops_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.recent_ops_table.setAlternatingRowColors(True)
        self.recent_ops_table.verticalHeader().setVisible(False)
        self.recent_ops_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.recent_ops_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.recent_ops_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.recent_ops_table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.recent_ops_table.setMinimumHeight(340)
        recent_lay.addWidget(self.recent_ops_table)
        layout.addWidget(recent_card)

        layout.addStretch(); page.setWidget(container)
        return page

    def start_web_server(self):
        self.lbl_public_link.setText("جاري تشغيل الموقع واستخراج الرابط... يرجى الانتظار")
        self.btn_start_server.setEnabled(False)
        self.btn_stop_server.setEnabled(True)
        self.thread = QThread()
        self.worker = ServerWorker()
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.link_found.connect(self._on_server_link_found)
        self.worker.error_occurred.connect(self._on_server_error)
        self.thread.start()

    def stop_web_server(self):
        if hasattr(self, 'worker'):
            self.worker.stop()
        if hasattr(self, 'thread'):
            self.thread.quit()
            self.thread.wait()
        
        self.btn_start_server.setEnabled(True)
        self.btn_stop_server.setEnabled(False)
        self.lbl_public_link.setText("تم إيقاف الموقع وفصل الرابط العام")
        self.btn_copy_link.hide()
        ModernDialog(self, "تنبيه", "تم إيقاف الموقع بنجاح ولن يتمكن المشتركون من الدخول إليه حالياً").exec()

    def _on_server_link_found(self, url):
        self.public_url = url
        self.lbl_public_link.setText(f"الرابط العام: {url}")
        self.btn_copy_link.show()
        ModernDialog(self, "نجاح", "الموقع متاح الآن للمشتركين").exec()

    def _on_server_error(self, err):
        self.btn_start_server.setEnabled(True)
        self.btn_stop_server.setEnabled(False)
        ModernDialog(self, "خطأ", f"حدث خطأ: {err}").exec()

    def copy_link(self):
        QApplication.clipboard().setText(self.public_url)
        ModernDialog(self, "نجاح", "تم نسخ الرابط").exec()
    def _safe_auto_refresh_dashboard(self):
        try:
            if hasattr(self, "content_stack") and hasattr(self, "page_dashboard"):
                if self.content_stack.currentWidget() is self.page_dashboard:
                    self.refresh_stats()
        except Exception:
            pass

    def toggle_reg(self):
        val = "true" if self.reg_switch.isChecked() else "false"
        row = self.db.query(db_mod.Setting).filter(db_mod.Setting.key == "registration_open").first()
        if row:
            row.value = val
        else:
            self.db.add(db_mod.Setting(key="registration_open", value=val))
        self.db.commit()
    def refresh_stats(self):
        self._render_dashboard_stats_db()

    def _render_dashboard_stats_api(self, data):
        for i in reversed(range(self.stats_grid.count())):
            w = self.stats_grid.itemAt(i).widget()
            if w:
                w.setParent(None)

        total_subscribers = data.get("total_subscribers", 0)
        online_count = data.get("online_count", 0)
        total_visits = data.get("total_visits", 0)
        visiting_subs = data.get("visiting_subscribers_count", 0)
        cat_counts = data.get("category_counts", {})
        
        items = [
            ("إجمالي المشتركين", total_subscribers, "#2e7d32", None),
            ("المتصلون الآن 🟢", online_count, "#10b981", self.show_online_subscribers_dialog),
            ("إجمالي الزيارات 👁️", total_visits, "#0284c7", None),
            ("مشتركون زاروا الموقع 👥", visiting_subs, "#8b5cf6", None)
        ]
        colors = ["#3b82f6", "#8b5cf6", "#f59e0b", "#ef4444"]
        
        cats = [c for c in cat_counts.keys() if c != "غير محدد"]
        if not cats and hasattr(self, 'db'):
            try:
                cats = [c.name for c in self.db.query(db_mod.Category).all()]
            except Exception:
                cats = []

        for i, cat_name in enumerate(cats):
            count = cat_counts.get(cat_name, 0)
            items.append((cat_name, count, colors[i % len(colors)], None))

        cols = 3
        for idx_card, (title, value, color, click_callback) in enumerate(items):
            card = QFrame(); card.setObjectName("StatCard"); card.setMinimumHeight(96)
            card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            vbox = QVBoxLayout(card); vbox.setContentsMargins(10, 8, 10, 8); vbox.setSpacing(4); vbox.setAlignment(Qt.AlignmentFlag.AlignCenter)
            t_lbl = QLabel(title); t_lbl.setObjectName("StatTitle"); t_lbl.setWordWrap(True); t_lbl.setStyleSheet("font-size: 13px; font-weight: bold;"); t_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            vbox.addWidget(t_lbl)
            v_lbl = QLabel(str(value)); v_lbl.setObjectName("StatValue"); v_lbl.setStyleSheet(f"color: {color}; font-size: 22px; font-weight: 800;"); v_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            vbox.addWidget(v_lbl)
            if click_callback:
                card.setCursor(Qt.CursorShape.PointingHandCursor)
                card.mousePressEvent = lambda e, cb=click_callback: cb()
                card.setToolTip("انقر هنا لعرض قائمة المتصلين حالياً")
            self.stats_grid.addWidget(card, idx_card // cols, idx_card % cols)
        for c_i in range(cols):
            self.stats_grid.setColumnStretch(c_i, 1)

        self.refresh_recent_operations(season_id)

    def refresh_recent_operations(self, season_id=None):
        """تحديث جدول آخر 10 عمليات فقط في أسفل شاشة الإحصائيات."""
        if not hasattr(self, "recent_ops_table") or self.recent_ops_table is None:
            return
        try:
            ops = db_mod.get_recent_operations(self.db, season_id=season_id, limit=10)
            self.recent_ops_table.setRowCount(0)
            color_map = {
                "payment": "#059669",
                "registration": "#2563eb",
                "draw": "#d97706",
                "expense": "#dc2626",
            }
            for row_idx, op in enumerate(ops):
                self.recent_ops_table.insertRow(row_idx)
                it_type = QTableWidgetItem(op.get("op_label", ""))
                it_type.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                it_type.setForeground(QColor(color_map.get(op.get("op_key", ""), "#0f172a")))
                font_b = it_type.font()
                font_b.setBold(True)
                it_type.setFont(font_b)

                it_det = QTableWidgetItem(op.get("details", ""))
                it_amt = QTableWidgetItem(op.get("amount", "—"))
                it_amt.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                it_actor = QTableWidgetItem(op.get("actor", "—"))
                it_actor.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                it_time = QTableWidgetItem(op.get("time", ""))
                it_time.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

                self.recent_ops_table.setItem(row_idx, 0, it_type)
                self.recent_ops_table.setItem(row_idx, 1, it_det)
                self.recent_ops_table.setItem(row_idx, 2, it_amt)
                self.recent_ops_table.setItem(row_idx, 3, it_actor)
                self.recent_ops_table.setItem(row_idx, 4, it_time)
        except Exception as e:
            print("Error refreshing recent operations:", e)

    def _render_dashboard_stats_db(self):
        try:
            self.db.expire_all()
        except Exception:
            pass
        for i in reversed(range(self.stats_grid.count())):
            w = self.stats_grid.itemAt(i).widget()
            if w:
                w.setParent(None)

        season_id = self.get_active_season_id() if hasattr(self, 'get_active_season_id') else None

        ten_min_ago = db_mod.get_utc_now() - datetime.timedelta(minutes=10)
        q_online = self.db.query(func.count(db_mod.Subscriber.id)).filter(
            db_mod.Subscriber.last_seen >= ten_min_ago
        )
        q_sub_visits = self.db.query(func.sum(db_mod.Subscriber.visit_count))
        q_visiting_subs = self.db.query(func.count(db_mod.Subscriber.id)).filter(
            func.coalesce(db_mod.Subscriber.visit_count, 0) > 0
        )
        q_cat_counts = self.db.query(db_mod.Subscriber.category, func.count(db_mod.Subscriber.id))
        q_total_subs = self.db.query(db_mod.Subscriber)
        q_cats = self.db.query(db_mod.Category)

        if season_id and season_id != -1:
            q_online = q_online.filter(db_mod.Subscriber.season_id == season_id)
            q_sub_visits = q_sub_visits.filter(db_mod.Subscriber.season_id == season_id)
            q_visiting_subs = q_visiting_subs.filter(db_mod.Subscriber.season_id == season_id)
            q_cat_counts = q_cat_counts.filter(db_mod.Subscriber.season_id == season_id)
            q_total_subs = q_total_subs.filter(db_mod.Subscriber.season_id == season_id)
            q_cats = q_cats.filter(db_mod.Category.season_id == season_id)

        online_count = q_online.scalar() or 0
        sub_visits = q_sub_visits.scalar() or 0
        anon_site_visits = self.db.query(func.count(db_mod.VisitLog.id)).filter(
            db_mod.VisitLog.subscriber_id == None
        ).scalar() or 0
        total_visits = int(sub_visits) + int(anon_site_visits)
        visiting_subs = q_visiting_subs.scalar() or 0

        cat_counts = dict(q_cat_counts.group_by(db_mod.Subscriber.category).all())
        total_subscribers = q_total_subs.count()
        cnt_accepted = q_total_subs.filter(db_mod.Subscriber.status == "accepted").count()
        cnt_pending = q_total_subs.filter(db_mod.Subscriber.status == "pending").count()
        cnt_excluded = q_total_subs.filter(db_mod.Subscriber.status == "excluded").count()
        subs_detail = f"مقبول: {cnt_accepted} | معلق: {cnt_pending} | مستبعد: {cnt_excluded}"

        items = [
            ("إجمالي المشتركين", total_subscribers, "#2e7d32", None, subs_detail),
            ("المتصلون الآن 🟢", online_count, "#10b981", self.show_online_subscribers_dialog, "انقر لفتح الفلاتر وقائمة المتصلين"),
            ("إجمالي الزيارات 👁️", total_visits, "#0284c7", None, f"مشتركون: {int(sub_visits)} | زوار: {int(anon_site_visits)}"),
            ("مشتركون زاروا الموقع 👥", visiting_subs, "#8b5cf6", self.show_visiting_subscribers_dialog, "انقر لفرز الزائرين وغير الزائرين"),
        ]
        colors = ["#3b82f6", "#8b5cf6", "#f59e0b", "#ef4444"]
        for i, cat in enumerate(q_cats.all()):
            count = cat_counts.get(cat.name, 0)
            items.append((cat.name, count, colors[i % len(colors)], None, ""))

        cols = 3
        for idx_card, (title, value, color, click_callback, sub_hint) in enumerate(items):
            card = QFrame(); card.setObjectName("StatCard"); card.setMinimumHeight(102)
            card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            vbox = QVBoxLayout(card); vbox.setContentsMargins(10, 8, 10, 8); vbox.setSpacing(3); vbox.setAlignment(Qt.AlignmentFlag.AlignCenter)
            t_lbl = QLabel(title); t_lbl.setObjectName("StatTitle"); t_lbl.setWordWrap(True); t_lbl.setStyleSheet("font-size: 13px; font-weight: bold;"); t_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            vbox.addWidget(t_lbl)
            v_lbl = QLabel(str(value)); v_lbl.setObjectName("StatValue"); v_lbl.setStyleSheet(f"color: {color}; font-size: 22px; font-weight: 800;"); v_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            vbox.addWidget(v_lbl)
            if sub_hint:
                h_lbl = QLabel(sub_hint)
                h_lbl.setWordWrap(True)
                h_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
                h_lbl.setStyleSheet("font-size: 10px; color: #64748b;")
                vbox.addWidget(h_lbl)
            if click_callback:
                card.setCursor(Qt.CursorShape.PointingHandCursor)
                card.mousePressEvent = lambda e, cb=click_callback: cb()
                card.setToolTip(sub_hint or "انقر للتفاصيل")
            self.stats_grid.addWidget(card, idx_card // cols, idx_card % cols)
        for c_i in range(cols):
            self.stats_grid.setColumnStretch(c_i, 1)

        self.refresh_recent_operations(season_id)

    def refresh_recent_operations(self, season_id=None):
        """تحديث جدول آخر 10 عمليات فقط في أسفل شاشة الإحصائيات."""
        if not hasattr(self, "recent_ops_table") or self.recent_ops_table is None:
            return
        try:
            ops = db_mod.get_recent_operations(self.db, season_id=season_id, limit=10)
            self.recent_ops_table.setRowCount(0)
            color_map = {
                "payment": "#059669",
                "registration": "#2563eb",
                "draw": "#d97706",
                "expense": "#dc2626",
            }
            for row_idx, op in enumerate(ops):
                self.recent_ops_table.insertRow(row_idx)
                it_type = QTableWidgetItem(op.get("op_label", ""))
                it_type.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                it_type.setForeground(QColor(color_map.get(op.get("op_key", ""), "#0f172a")))
                font_b = it_type.font()
                font_b.setBold(True)
                it_type.setFont(font_b)

                it_det = QTableWidgetItem(op.get("details", ""))
                it_amt = QTableWidgetItem(op.get("amount", "—"))
                it_amt.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                it_actor = QTableWidgetItem(op.get("actor", "—"))
                it_actor.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                it_time = QTableWidgetItem(op.get("time", ""))
                it_time.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

                self.recent_ops_table.setItem(row_idx, 0, it_type)
                self.recent_ops_table.setItem(row_idx, 1, it_det)
                self.recent_ops_table.setItem(row_idx, 2, it_amt)
                self.recent_ops_table.setItem(row_idx, 3, it_actor)
                self.recent_ops_table.setItem(row_idx, 4, it_time)
        except Exception as e:
            print("Error refreshing recent operations:", e)

    def show_online_subscribers_dialog(self):
        """نافذة تفاعلية بـ فلاتر (المدة، الفئة، البحث السريع، والتحديث) لعرض المشتركين المتصلين والنشطين."""
        season_id = self.get_active_season_id() if hasattr(self, 'get_active_season_id') else None

        dlg = QDialog(self)
        dlg.setWindowTitle("المشتركون المتصلون والنشطون بالموقع 🟢")
        fit_dialog_to_screen(dlg, 820, 540)
        dlg.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        layout = QVBoxLayout(dlg)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        hdr = QHBoxLayout()
        lbl_title = QLabel("المشتركون المتصلون الآن (0)")
        lbl_title.setFont(QFont("Tajawal", 13, QFont.Weight.Bold))
        lbl_title.setStyleSheet("color: #059669;")
        hdr.addWidget(lbl_title)
        hdr.addStretch()
        btn_ref = QPushButton("🔄 تحديث")
        btn_ref.setObjectName("PrimaryBtn")
        hdr.addWidget(btn_ref)
        layout.addLayout(hdr)

        # شريط الفلاتر
        filt_lay = QHBoxLayout()
        filt_lay.setSpacing(10)

        cb_window = QComboBox()
        cb_window.addItem("متصل الآن (آخر 10 دقائق)", 10)
        cb_window.addItem("نشط خلال آخر ساعة", 60)
        cb_window.addItem("نشط اليوم (آخر 24 ساعة)", 1440)
        filt_lay.addWidget(QLabel("الفترة:"))
        filt_lay.addWidget(cb_window)

        cb_cat = QComboBox()
        cb_cat.addItem("كل الفئات", None)
        q_c = self.db.query(db_mod.Category)
        if season_id and season_id != -1:
            q_c = q_c.filter(db_mod.Category.season_id == season_id)
        for c in q_c.order_by(db_mod.Category.id.asc()).all():
            cb_cat.addItem(c.name, c.name)
        filt_lay.addWidget(QLabel("الفئة:"))
        filt_lay.addWidget(cb_cat)

        ent_search = QLineEdit()
        ent_search.setPlaceholderText("بحث بالاسم، الرقم، أو الهاتف...")
        filt_lay.addWidget(ent_search, 1)
        layout.addLayout(filt_lay)

        table = QTableWidget()
        table.setColumnCount(5)
        table.setHorizontalHeaderLabels(["الاسم", "رقم الحساب", "رقم الهاتف", "الفئة", "آخر نشاط"])
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        layout.addWidget(table)

        lbl_hint = QLabel("💡 انقر نقراً مزدوجاً على أي مشترك لفتح كشف حسابه مباشرة.")
        lbl_hint.setStyleSheet("font-size: 11px; color: #64748b;")
        layout.addWidget(lbl_hint)

        def _reload_online():
            try:
                self.db.expire_all()
            except Exception:
                pass
            mins_window = cb_window.currentData() or 10
            sel_cat = cb_cat.currentData()
            q_txt = ent_search.text().strip().lower()
            cutoff = db_mod.get_utc_now() - datetime.timedelta(minutes=mins_window)

            q = self.db.query(db_mod.Subscriber).filter(db_mod.Subscriber.last_seen >= cutoff)
            if season_id and season_id != -1:
                q = q.filter(db_mod.Subscriber.season_id == season_id)
            if sel_cat:
                q = q.filter(db_mod.Subscriber.category == sel_cat)
            rows = q.order_by(db_mod.Subscriber.last_seen.desc()).all()
            if q_txt:
                rows = [
                    s for s in rows
                    if q_txt in (s.name or "").lower()
                    or q_txt in (s.phone or "").lower()
                    or q_txt in str(s.subscriber_number or "").lower()
                ]

            lbl_title.setText(f"{cb_window.currentText()} ({len(rows)})")
            table.setRowCount(len(rows))
            now = db_mod.get_utc_now()
            for r_idx, s in enumerate(rows):
                diff_sec = max(0, (now - s.last_seen).total_seconds()) if s.last_seen else 0
                mins = int(diff_sec // 60)
                if mins < 1:
                    time_str = "الآن 🟢"
                elif mins < 60:
                    time_str = f"منذ {mins} دقيقة"
                else:
                    time_str = f"منذ {mins // 60} ساعة"

                name_item = QTableWidgetItem(f"{'🟢' if mins <= 10 else '🟡'} {s.name or '-'}")
                name_item.setData(Qt.ItemDataRole.UserRole, s.id)
                name_item.setFont(QFont("Tajawal", 10, QFont.Weight.Bold))
                num_item = QTableWidgetItem(str(s.subscriber_number or "-"))
                phone_item = QTableWidgetItem(str(s.phone or "-"))
                cat_item = QTableWidgetItem(str(s.category or "-"))
                time_item = QTableWidgetItem(time_str)
                for it in (name_item, num_item, phone_item, cat_item, time_item):
                    it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                table.setItem(r_idx, 0, name_item)
                table.setItem(r_idx, 1, num_item)
                table.setItem(r_idx, 2, phone_item)
                table.setItem(r_idx, 3, cat_item)
                table.setItem(r_idx, 4, time_item)

        def _open_sub_account(row, _col):
            it = table.item(row, 0)
            if it and it.data(Qt.ItemDataRole.UserRole):
                AccountDetailsDialog(dlg, int(it.data(Qt.ItemDataRole.UserRole)), self.db).exec()

        cb_window.currentIndexChanged.connect(_reload_online)
        cb_cat.currentIndexChanged.connect(_reload_online)
        ent_search.textChanged.connect(_reload_online)
        btn_ref.clicked.connect(_reload_online)
        table.cellDoubleClicked.connect(_open_sub_account)
        _reload_online()

        btn_close = QPushButton("إغلاق")
        btn_close.setObjectName("PrimaryBtn")
        btn_close.setFixedHeight(38)
        btn_close.clicked.connect(dlg.accept)
        layout.addWidget(btn_close)

        dlg.exec()

    def show_visiting_subscribers_dialog(self):
        """نافذة تفاعلية لفرز المشتركين الذين زاروا الموقع مقابل الذين لم يزوروه أبداً."""
        season_id = self.get_active_season_id() if hasattr(self, 'get_active_season_id') else None

        dlg = QDialog(self)
        dlg.setWindowTitle("متابعة زيارات المشتركين للموقع 👥")
        fit_dialog_to_screen(dlg, 860, 560)
        dlg.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        layout = QVBoxLayout(dlg)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        lbl_title = QLabel("زيارات المشتركين للموقع (0)")
        lbl_title.setFont(QFont("Tajawal", 13, QFont.Weight.Bold))
        lbl_title.setStyleSheet("color: #6d28d9;")
        layout.addWidget(lbl_title)

        filt_lay = QHBoxLayout()
        filt_lay.setSpacing(10)

        cb_visit_mode = QComboBox()
        cb_visit_mode.addItem("زاروا الموقع 👥", "visited")
        cb_visit_mode.addItem("لم يزوروا الموقع أبداً 🚫", "never")
        cb_visit_mode.addItem("الكل", "all")
        filt_lay.addWidget(QLabel("الزيارة:"))
        filt_lay.addWidget(cb_visit_mode)

        cb_cat = QComboBox()
        cb_cat.addItem("كل الفئات", None)
        q_c = self.db.query(db_mod.Category)
        if season_id and season_id != -1:
            q_c = q_c.filter(db_mod.Category.season_id == season_id)
        for c in q_c.order_by(db_mod.Category.id.asc()).all():
            cb_cat.addItem(c.name, c.name)
        filt_lay.addWidget(QLabel("الفئة:"))
        filt_lay.addWidget(cb_cat)

        ent_search = QLineEdit()
        ent_search.setPlaceholderText("بحث بالاسم، الرقم، أو الهاتف...")
        filt_lay.addWidget(ent_search, 1)
        layout.addLayout(filt_lay)

        table = QTableWidget()
        table.setColumnCount(6)
        table.setHorizontalHeaderLabels(["الاسم", "رقم الحساب", "الهاتف", "الفئة", "عدد الزيارات", "آخر ظهور"])
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        layout.addWidget(table)

        def _reload_visits():
            try:
                self.db.expire_all()
            except Exception:
                pass
            mode = cb_visit_mode.currentData()
            sel_cat = cb_cat.currentData()
            q_txt = ent_search.text().strip().lower()

            q = self.db.query(db_mod.Subscriber)
            if season_id and season_id != -1:
                q = q.filter(db_mod.Subscriber.season_id == season_id)
            if sel_cat:
                q = q.filter(db_mod.Subscriber.category == sel_cat)
            if mode == "visited":
                q = q.filter(func.coalesce(db_mod.Subscriber.visit_count, 0) > 0)
            elif mode == "never":
                q = q.filter(func.coalesce(db_mod.Subscriber.visit_count, 0) == 0)

            rows = q.order_by(func.coalesce(db_mod.Subscriber.visit_count, 0).desc(), db_mod.Subscriber.name.asc()).all()
            if q_txt:
                rows = [
                    s for s in rows
                    if q_txt in (s.name or "").lower()
                    or q_txt in (s.phone or "").lower()
                    or q_txt in str(s.subscriber_number or "").lower()
                ]

            lbl_title.setText(f"{cb_visit_mode.currentText()} ({len(rows)})")
            table.setRowCount(len(rows))
            for r_idx, s in enumerate(rows):
                n_item = QTableWidgetItem(s.name or "-")
                n_item.setData(Qt.ItemDataRole.UserRole, s.id)
                last_str = s.last_seen.strftime("%Y-%m-%d %H:%M") if s.last_seen else "لم يسجل دخول"
                vals = [
                    n_item,
                    QTableWidgetItem(str(s.subscriber_number or "-")),
                    QTableWidgetItem(str(s.phone or "-")),
                    QTableWidgetItem(str(s.category or "-")),
                    QTableWidgetItem(str(int(s.visit_count or 0))),
                    QTableWidgetItem(last_str),
                ]
                for c_i, it in enumerate(vals):
                    it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    table.setItem(r_idx, c_i, it)

        def _open_sub_account(row, _col):
            it = table.item(row, 0)
            if it and it.data(Qt.ItemDataRole.UserRole):
                AccountDetailsDialog(dlg, int(it.data(Qt.ItemDataRole.UserRole)), self.db).exec()

        cb_visit_mode.currentIndexChanged.connect(_reload_visits)
        cb_cat.currentIndexChanged.connect(_reload_visits)
        ent_search.textChanged.connect(_reload_visits)
        table.cellDoubleClicked.connect(_open_sub_account)
        _reload_visits()

        btn_close = QPushButton("إغلاق")
        btn_close.setObjectName("PrimaryBtn")
        btn_close.setFixedHeight(38)
        btn_close.clicked.connect(dlg.accept)
        layout.addWidget(btn_close)

        dlg.exec()
