from sqlalchemy import func
from sqlalchemy.orm import Session
import os
import sys
import subprocess
import shutil
import datetime
import random
import time
import pandas as pd
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib import colors
from PyQt6.QtWidgets import *
from PyQt6.QtCore import *
from PyQt6.QtGui import *
import database as db_mod
from gui.utils import reshape_text, ServerWorker, draw_pdf_header, setup_excel_header, register_arabic_font
from gui.dialogs import *

class QualifiedDrawLoader(QThread):
    data_ready = pyqtSignal(list)

    def __init__(self, fetch_fn):
        super().__init__()
        self.fetch_fn = fetch_fn

    def run(self):
        bg_db = db_mod.SessionLocal()
        try:
            items = self.fetch_fn(bg_db)
            self.data_ready.emit(items)
        except Exception as e:
            print("Error loading qualified subscribers:", e)
            self.data_ready.emit([])
        finally:
            bg_db.close()

class ReportsDataLoader(QThread):
    """يجلب بيانات التقارير (مشتركون، فئات، موظفون) حسب الموسم النشط في خيط خلفي لتجنب تجميد الواجهة."""
    data_ready = pyqtSignal(list, list, list)  # (subscribers, categories, staff)

    def __init__(self, season_id=None):
        super().__init__()
        self.season_id = season_id

    def run(self):
        bg_db = db_mod.SessionLocal()
        try:
            q_subs = bg_db.query(db_mod.Subscriber).filter(
                (db_mod.Subscriber.status == None) | (func.lower(db_mod.Subscriber.status) != "rejected")
            )
            q_cats = bg_db.query(db_mod.Category)
            if self.season_id and self.season_id != -1:
                q_subs = q_subs.filter(db_mod.Subscriber.season_id == self.season_id)
                q_cats = q_cats.filter(db_mod.Category.season_id == self.season_id)

            subscribers = [
                (s.id, s.name, s.phone)
                for s in q_subs.order_by(db_mod.Subscriber.name).all()
            ]
            categories = [c.name for c in q_cats.order_by(db_mod.Category.id.asc()).all()]
            staff = [(st.id, st.name) for st in bg_db.query(db_mod.Staff).all()]
            self.data_ready.emit(subscribers, categories, staff)
        except Exception as e:
            print("Error in ReportsDataLoader:", e)
            self.data_ready.emit([], [], [])
        finally:
            bg_db.close()

class ReportsMixin:
    # ------------------------------------------------------------------ helpers
    def _get_setting(self, key, default=""):
        """دالة مساعدة مركزية لجلب إعدادات الشركة من قاعدة البيانات."""
        s = self.db.query(db_mod.Setting).filter(db_mod.Setting.key == key).first()
        return s.value if s else default

    def _get_reports_season_id(self):
        """إرجاع معرف الموسم النشط المحدد حالياً في الشريط العلوي (أو الموسم النشط الافتراضي)."""
        if hasattr(self, "get_active_season_id"):
            sid = self.get_active_season_id()
            if sid:
                return sid
        if hasattr(self, "combo_header_season"):
            sid = self.combo_header_season.currentData()
            if sid:
                return sid
        curr_s = db_mod.get_current_season(self.db)
        return curr_s.id if curr_s else None

    def _get_reports_season_label(self, season_id=None) -> str:
        sid = season_id if season_id is not None else self._get_reports_season_id()
        if not sid or sid == -1:
            return "جميع المواسم"
        s = self.db.get(db_mod.Season, int(sid))
        return s.name if s else "الموسم الحالي"

    def _update_reports_season_banner(self):
        if hasattr(self, "lbl_reports_active_season"):
            s_lbl = self._get_reports_season_label()
            self.lbl_reports_active_season.setText(f"🏷️ الموسم المحدد حالياً للتقارير: {s_lbl}")

    def refresh_report_categories(self):
        """تحديث شامل لقوائم التقارير عند تغيير الموسم أو إضافة فئة/مجموعة جديدة."""
        self._update_reports_season_banner()
        self.refresh_reports_sub_list()

    def init_reports_page(self):
        page = QWidget(); layout = QVBoxLayout(page); layout.setContentsMargins(32, 24, 32, 24); layout.setSpacing(18)

        hdr_row = QHBoxLayout()
        title_box = QVBoxLayout(); title_box.setSpacing(4)
        title = QLabel("مركز التقارير المتكاملة"); title.setObjectName("PageTitle"); title_box.addWidget(title)
        subtitle = QLabel("جميع التقارير المالية، المشتركين، السحوبات، التسويات، وعُهد الموظفين حسب الموسم النشط.")
        subtitle.setWordWrap(True)
        subtitle.setStyleSheet("color: #94a3b8; font-size: 13px;")
        title_box.addWidget(subtitle)
        hdr_row.addLayout(title_box, 1)

        self.lbl_reports_active_season = QLabel("")
        self.lbl_reports_active_season.setStyleSheet("""
            QLabel {
                background-color: #e0f2fe;
                color: #0369a1;
                border: 1.5px solid #7dd3fc;
                border-radius: 10px;
                padding: 6px 14px;
                font-weight: bold;
                font-size: 13px;
            }
        """)
        hdr_row.addWidget(self.lbl_reports_active_season, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(hdr_row)
        self._update_reports_season_banner()

        excel_btn_style = "background-color: #059669; color: white; font-weight: bold; padding: 7px 14px; border-radius: 8px;"
        pdf_btn_style = "background-color: #dc2626; color: white; font-weight: bold; padding: 7px 14px; border-radius: 8px;"

        self.reports_tabs = QTabWidget()
        tabs = self.reports_tabs
        
        # --- Tab 1: التقارير المالية ---
        tab_fin = QScrollArea(); tab_fin.setWidgetResizable(True); con_fin = QWidget(); l_fin = QVBoxLayout(con_fin); l_fin.setSpacing(20); l_fin.setContentsMargins(20, 20, 20, 20)
        grid_fin = QGridLayout(); grid_fin.setSpacing(20)
        
        # Financial Summary Card
        fin_card = QFrame(); fin_card.setObjectName("StatCard"); f_layout = QVBoxLayout(fin_card); f_layout.setSpacing(14)
        f_title = QLabel("💰 الملخص المالي العام (للموسم النشط)"); f_title.setObjectName("SectionTitle"); f_layout.addWidget(f_title)
        f_desc = QLabel("تقرير شامل يجمع الإيرادات المحصلة، الجوائز المصروفة فعلياً، المصروفات التشغيلية، صافي السيولة، والمتأخرات."); f_desc.setWordWrap(True); f_desc.setStyleSheet("color: #94a3b8;")
        f_layout.addWidget(f_desc)
        f_layout.addStretch()
        fin_btns = QHBoxLayout()
        btn_fin_ex = QPushButton("📊 تصدير Excel"); btn_fin_ex.setStyleSheet(excel_btn_style); btn_fin_ex.clicked.connect(lambda: self.generate_overall_financial_summary_report("excel"))
        btn_fin_pdf = QPushButton("📄 تصدير PDF"); btn_fin_pdf.setStyleSheet(pdf_btn_style); btn_fin_pdf.clicked.connect(lambda: self.generate_overall_financial_summary_report("pdf"))
        fin_btns.addWidget(btn_fin_ex); fin_btns.addWidget(btn_fin_pdf)
        f_layout.addLayout(fin_btns)
        grid_fin.addWidget(fin_card, 0, 0)

        # Custom Payment Report Card
        cust_card = QFrame(); cust_card.setObjectName("StatCard"); cu_layout = QVBoxLayout(cust_card); cu_layout.setSpacing(14)
        cu_title = QLabel("📅 التقرير المخصص للأقساط"); cu_title.setObjectName("SectionTitle"); cu_layout.addWidget(cu_title)
        cu_desc = QLabel("حدد الفئة والحالة والفترة لتوليد تقرير الأقساط المخصص للموسم النشط بصيغة Excel."); cu_desc.setWordWrap(True); cu_desc.setStyleSheet("color: #94a3b8;")
        cu_layout.addWidget(cu_desc)
        form = QFormLayout()
        self.rep_date_start = QDateEdit(); self.rep_date_start.setCalendarPopup(True); self.rep_date_start.setDate(QDate.currentDate().addMonths(-1))
        self.rep_date_end = QDateEdit(); self.rep_date_end.setCalendarPopup(True); self.rep_date_end.setDate(QDate.currentDate())
        self.rep_status = QComboBox(); self.rep_status.addItems(["الكل", "مدفوع", "غير مدفوع"])
        self.rep_cat_filter = QComboBox()
        self.rep_cat_filter.addItem("الكل", None)
        form.addRow("من تاريخ:", self.rep_date_start)
        form.addRow("إلى تاريخ:", self.rep_date_end)
        form.addRow("الحالة:", self.rep_status)
        form.addRow("الفئة:", self.rep_cat_filter)
        cu_layout.addLayout(form)
        btn_cust = QPushButton("📊 تصدير Excel"); btn_cust.setStyleSheet(excel_btn_style); btn_cust.clicked.connect(self.generate_custom_report)
        cu_layout.addWidget(btn_cust)
        grid_fin.addWidget(cust_card, 0, 1)

        # Expense Report Card
        exp_card = QFrame(); exp_card.setObjectName("StatCard"); exp_layout = QVBoxLayout(exp_card); exp_layout.setSpacing(14)
        exp_title = QLabel("🧾 تقرير المصاريف التشغيلية"); exp_title.setObjectName("SectionTitle"); exp_layout.addWidget(exp_title)
        exp_desc = QLabel("تصدير مصاريف التشغيل للموسم النشط مع فلترة حسب التاريخ والتصنيف وإجمالي منسّق."); exp_desc.setWordWrap(True); exp_desc.setStyleSheet("color: #94a3b8;")
        exp_layout.addWidget(exp_desc)
        exp_form = QFormLayout()
        self.exp_rep_date_start = QDateEdit(); self.exp_rep_date_start.setCalendarPopup(True); self.exp_rep_date_start.setDate(QDate.currentDate().addMonths(-1))
        self.exp_rep_date_end = QDateEdit(); self.exp_rep_date_end.setCalendarPopup(True); self.exp_rep_date_end.setDate(QDate.currentDate())
        self.exp_rep_exp_cat_filter = QComboBox()
        self.exp_rep_exp_cat_filter.addItems(["الكل", "سيرفرات وتقنية", "رسائل SMS", "رواتب وأجور", "تسويق وإعلانات", "أخرى"])
        exp_form.addRow("من تاريخ:", self.exp_rep_date_start)
        exp_form.addRow("إلى تاريخ:", self.exp_rep_date_end)
        exp_form.addRow("التصنيف:", self.exp_rep_exp_cat_filter)
        exp_layout.addLayout(exp_form)
        btn_exp = QPushButton("📊 تصدير Excel"); btn_exp.setStyleSheet(excel_btn_style); btn_exp.clicked.connect(self.generate_expense_summary_report)
        exp_layout.addWidget(btn_exp)
        l_fin.addLayout(grid_fin); l_fin.addWidget(exp_card); l_fin.addStretch()
        tab_fin.setWidget(con_fin)
        tabs.addTab(tab_fin, "التقارير المالية")

        # --- Tab 2: تقارير المشتركين ---
        tab_sub = QScrollArea(); tab_sub.setWidgetResizable(True); con_sub = QWidget(); l_sub = QVBoxLayout(con_sub); l_sub.setSpacing(20); l_sub.setContentsMargins(20, 20, 20, 20)
        grid_sub = QGridLayout(); grid_sub.setSpacing(20)
        
        # Subscriber Statement Card
        sub_card = QFrame(); sub_card.setObjectName("StatCard"); s_layout = QVBoxLayout(sub_card); s_layout.setSpacing(14)
        s_title = QLabel("👤 كشف حساب مشترك"); s_title.setObjectName("SectionTitle"); s_layout.addWidget(s_title)
        s_desc = QLabel("اختر مشتركاً من الموسم النشط لتصدير كشف حسابه التفصيلي بتنسيق Excel أو PDF."); s_desc.setWordWrap(True); s_desc.setStyleSheet("color: #94a3b8;")
        s_layout.addWidget(s_desc)
        row1 = QHBoxLayout()
        self.rep_sub_cb = QComboBox(); self.rep_sub_cb.setEditable(True); self.rep_sub_cb.setPlaceholderText("اختر أو ابحث عن مشترك...")
        row1.addWidget(self.rep_sub_cb, 1)
        s_layout.addLayout(row1)
        s_layout.addStretch()
        row1_buttons = QHBoxLayout()
        btn_sub_ex = QPushButton("📊 تصدير Excel"); btn_sub_ex.setStyleSheet(excel_btn_style); btn_sub_ex.clicked.connect(lambda: self.generate_subscriber_report("excel"))
        btn_sub_pdf = QPushButton("📄 تصدير PDF"); btn_sub_pdf.setStyleSheet(pdf_btn_style); btn_sub_pdf.clicked.connect(lambda: self.generate_subscriber_report("pdf"))
        row1_buttons.addWidget(btn_sub_ex); row1_buttons.addWidget(btn_sub_pdf)
        s_layout.addLayout(row1_buttons)
        grid_sub.addWidget(sub_card, 0, 0)

        # Subscriber Contact List Card
        contact_card = QFrame(); contact_card.setObjectName("StatCard"); contact_layout = QVBoxLayout(contact_card); contact_layout.setSpacing(12)
        contact_title = QLabel("📋 قائمة المشتركين"); contact_title.setObjectName("SectionTitle"); contact_layout.addWidget(contact_title)
        contact_desc = QLabel("تصدير قائمة المشتركين مفلترة حسب الموسم والفئة والمجموعة."); contact_desc.setWordWrap(True); contact_desc.setStyleSheet("color: #94a3b8; font-size: 12px;")
        contact_layout.addWidget(contact_desc)

        contact_form = QFormLayout()
        contact_form.setSpacing(10)

        self.rep_contact_season = QComboBox()
        self.rep_contact_season.currentIndexChanged.connect(self.on_contact_season_changed)
        contact_form.addRow("الموسم:", self.rep_contact_season)

        self.rep_contact_category = QComboBox()
        self.rep_contact_category.currentIndexChanged.connect(self.on_contact_category_changed)
        contact_form.addRow("الفئة:", self.rep_contact_category)

        self.rep_contact_group = QComboBox()
        contact_form.addRow("المجموعة:", self.rep_contact_group)

        contact_layout.addLayout(contact_form)

        contact_buttons = QHBoxLayout()
        btn_contact_excel = QPushButton("📊 تصدير Excel"); btn_contact_excel.setStyleSheet(excel_btn_style); btn_contact_excel.clicked.connect(lambda: self.generate_subscriber_contact_list_report("excel"))
        btn_contact_pdf = QPushButton("📄 تصدير PDF"); btn_contact_pdf.setStyleSheet(pdf_btn_style); btn_contact_pdf.clicked.connect(lambda: self.generate_subscriber_contact_list_report("pdf"))
        contact_buttons.addWidget(btn_contact_excel); contact_buttons.addWidget(btn_contact_pdf)
        contact_layout.addLayout(contact_buttons)
        grid_sub.addWidget(contact_card, 0, 1)

        # Category Summary Card
        cat_card = QFrame(); cat_card.setObjectName("StatCard"); c_layout = QVBoxLayout(cat_card); c_layout.setSpacing(14)
        c_title = QLabel("📊 ملخص الفئات والمجموعات (للموسم النشط)"); c_title.setObjectName("SectionTitle"); c_layout.addWidget(c_title)
        c_desc = QLabel("تقرير PDF رسمي متعدد الصفحات يوضح لكل فئة/مجموعة: عدد المشتركين، القسط اليومي، إجمالي المحصّل، والمتبقي مع الإجمالي الكلي."); c_desc.setWordWrap(True); c_desc.setStyleSheet("color: #94a3b8;")
        c_layout.addWidget(c_desc)
        btn_cat = QPushButton("📄 تصدير PDF رسمي"); btn_cat.setStyleSheet(pdf_btn_style); btn_cat.clicked.connect(self.generate_categories_report)
        c_layout.addWidget(btn_cat)

        # Excluded Subscribers List Card
        ex_sub_card = QFrame(); ex_sub_card.setObjectName("StatCard"); ex_sub_layout = QVBoxLayout(ex_sub_card); ex_sub_layout.setSpacing(14)
        ex_sub_title = QLabel("🚫 قائمة المشتركين المستبعدين"); ex_sub_title.setObjectName("SectionTitle"); ex_sub_layout.addWidget(ex_sub_title)
        ex_sub_desc = QLabel("تصدير كشف كامل بأسماء المشتركين المستبعدين في الموسم المحدد مع الفئة، رقم الحساب، الهاتف، تاريخ وسبب الاستبعاد، وإجمالي المدفوع والمتبقي."); ex_sub_desc.setWordWrap(True); ex_sub_desc.setStyleSheet("color: #94a3b8;")
        ex_sub_layout.addWidget(ex_sub_desc)
        ex_sub_btns = QHBoxLayout()
        btn_ex_sub_excel = QPushButton("📊 تصدير Excel"); btn_ex_sub_excel.setStyleSheet(excel_btn_style); btn_ex_sub_excel.clicked.connect(lambda: self.generate_excluded_subscribers_report("excel"))
        btn_ex_sub_pdf = QPushButton("📄 تصدير PDF"); btn_ex_sub_pdf.setStyleSheet(pdf_btn_style); btn_ex_sub_pdf.clicked.connect(lambda: self.generate_excluded_subscribers_report("pdf"))
        ex_sub_btns.addWidget(btn_ex_sub_excel); ex_sub_btns.addWidget(btn_ex_sub_pdf)
        ex_sub_layout.addLayout(ex_sub_btns)

        grid_sub.addWidget(cat_card, 1, 0)
        grid_sub.addWidget(ex_sub_card, 1, 1)
        l_sub.addLayout(grid_sub); l_sub.addStretch()
        tab_sub.setWidget(con_sub)
        tabs.addTab(tab_sub, "تقارير المشتركين")

        # --- Tab 3: تقارير السحوبات ---
        tab_draw = QScrollArea(); tab_draw.setWidgetResizable(True); con_draw = QWidget(); l_draw = QVBoxLayout(con_draw); l_draw.setSpacing(20); l_draw.setContentsMargins(20, 20, 20, 20)
        grid_draw = QGridLayout(); grid_draw.setSpacing(20)
        
        # Winner Report Card
        win_card = QFrame(); win_card.setObjectName("StatCard"); w_layout = QVBoxLayout(win_card); w_layout.setSpacing(14)
        w_title = QLabel("🏆 تقرير الفائزين بالسحوبات"); w_title.setObjectName("SectionTitle"); w_layout.addWidget(w_title)
        w_desc = QLabel("سجل شامل بالفائزين في الموسم النشط مع المبلغ الفعلي المصروف وحالة وتاريخ التسليم."); w_desc.setWordWrap(True); w_desc.setStyleSheet("color: #94a3b8;")
        w_layout.addWidget(w_desc)
        
        row_w = QHBoxLayout()
        row_w.addWidget(QLabel("نوع السحب:"))
        self.rep_win_type = QComboBox()
        self.rep_win_type.addItems(["الكل", "القرعة الاسبوعية", "الجائزة التحفيزية", "الجائزة الكبرى", "قرعة المستبعدين"])
        row_w.addWidget(self.rep_win_type, 1)
        w_layout.addLayout(row_w)
        w_layout.addStretch()
        
        btn_win = QPushButton("📊 تصدير Excel"); btn_win.setStyleSheet(excel_btn_style); btn_win.clicked.connect(self.generate_winners_report)
        w_layout.addWidget(btn_win)
        grid_draw.addWidget(win_card, 0, 0)

        # Excluded & Financial Settlements Report Card (NEW)
        ex_settle_card = QFrame(); ex_settle_card.setObjectName("StatCard"); exs_layout = QVBoxLayout(ex_settle_card); exs_layout.setSpacing(14)
        exs_title = QLabel("⚖️ تقرير المستبعدين والتسويات المالية"); exs_title.setObjectName("SectionTitle"); exs_layout.addWidget(exs_title)
        exs_desc = QLabel("كشف بالمستبعدين في الموسم النشط، إجمالي ما دفعه كل مستبعد، الفائزين بقرعة المستبعدين، والمبلغ الفعلي المصروف وحالة التسوية."); exs_desc.setWordWrap(True); exs_desc.setStyleSheet("color: #94a3b8;")
        exs_layout.addWidget(exs_desc)
        exs_layout.addStretch()
        exs_btns = QHBoxLayout()
        btn_exs_ex = QPushButton("📊 تصدير Excel"); btn_exs_ex.setStyleSheet(excel_btn_style); btn_exs_ex.clicked.connect(lambda: self.generate_excluded_settlements_report("excel"))
        btn_exs_pdf = QPushButton("📄 تصدير PDF"); btn_exs_pdf.setStyleSheet(pdf_btn_style); btn_exs_pdf.clicked.connect(lambda: self.generate_excluded_settlements_report("pdf"))
        exs_btns.addWidget(btn_exs_ex); exs_btns.addWidget(btn_exs_pdf)
        exs_layout.addLayout(exs_btns)
        grid_draw.addWidget(ex_settle_card, 0, 1)

        l_draw.addLayout(grid_draw); l_draw.addStretch()
        tab_draw.setWidget(con_draw)
        tabs.addTab(tab_draw, "السحوبات والجوائز")

        # --- Tab 4: تقارير الموظفين ---
        tab_staff = QScrollArea(); tab_staff.setWidgetResizable(True); con_staff = QWidget(); l_staff = QVBoxLayout(con_staff); l_staff.setSpacing(20); l_staff.setContentsMargins(20, 20, 20, 20)
        
        staff_card = QFrame(); staff_card.setObjectName("StatCard"); st_layout = QVBoxLayout(staff_card); st_layout.setSpacing(14)
        st_title = QLabel("👥 تقرير تحصيلات وعُهد الموظفين"); st_title.setObjectName("SectionTitle"); st_layout.addWidget(st_title)
        st_desc = QLabel("تصدير تفصيلي للأقساط المحصّلة في الموسم النشط مع المبالغ المسلّمة (الكلي والجزئي) والمتبقي في عهدة كل موظف."); st_desc.setWordWrap(True); st_desc.setStyleSheet("color: #94a3b8;")
        st_layout.addWidget(st_desc)
        
        st_form = QFormLayout()
        self.rep_staff_cb = QComboBox()
        self.rep_staff_cb.addItem("الكل", None)
        self.rep_staff_date_start = QDateEdit(); self.rep_staff_date_start.setCalendarPopup(True); self.rep_staff_date_start.setDate(QDate.currentDate().addMonths(-1))
        self.rep_staff_date_end = QDateEdit(); self.rep_staff_date_end.setCalendarPopup(True); self.rep_staff_date_end.setDate(QDate.currentDate())
        
        st_form.addRow("الموظف:", self.rep_staff_cb)
        st_form.addRow("من تاريخ:", self.rep_staff_date_start)
        st_form.addRow("إلى تاريخ:", self.rep_staff_date_end)
        st_layout.addLayout(st_form)
        
        btn_staff = QPushButton("📊 تصدير Excel"); btn_staff.setStyleSheet(excel_btn_style); btn_staff.clicked.connect(self.generate_staff_report)
        st_layout.addWidget(btn_staff)
        l_staff.addWidget(staff_card); l_staff.addStretch()
        tab_staff.setWidget(con_staff)
        tabs.addTab(tab_staff, "تقارير الموظفين")

        # --- Tab 5: مركز المستندات ---
        tab_up = QScrollArea(); tab_up.setWidgetResizable(True); con_up = QWidget(); l_up = QVBoxLayout(con_up); l_up.setSpacing(20); l_up.setContentsMargins(20, 20, 20, 20)
        
        # Upload Center
        up_card = QFrame(); up_card.setObjectName("StatCard"); up_layout = QVBoxLayout(up_card); up_layout.setSpacing(15)
        up_title = QLabel("رفع مستندات وتقارير"); up_title.setObjectName("SectionTitle"); up_layout.addWidget(up_title)
        up_desc = QLabel("يمكنك رفع ملفات PDF أو Excel ومراجعتها لاحقاً من هنا."); up_desc.setWordWrap(True); up_desc.setStyleSheet("color: #94a3b8;")
        up_layout.addWidget(up_desc)
        row_up = QHBoxLayout()
        self.btn_upload_report = QPushButton("رفع ملف جديد"); self.btn_upload_report.setObjectName("PrimaryBtn"); self.btn_upload_report.setFixedHeight(40); self.btn_upload_report.clicked.connect(self.upload_new_report)
        row_up.addWidget(self.btn_upload_report); row_up.addStretch()
        up_layout.addLayout(row_up)
        self.list_uploaded_reports = QListWidget()
        self.list_uploaded_reports.setMinimumHeight(150)
        self.list_uploaded_reports.itemDoubleClicked.connect(lambda item: self.open_uploaded_file(item.data(Qt.ItemDataRole.UserRole) or item.text().split("  |")[0].strip()))
        self.list_uploaded_reports.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list_uploaded_reports.customContextMenuRequested.connect(self.show_upload_context_menu)
        up_layout.addWidget(self.list_uploaded_reports)
        l_up.addWidget(up_card); l_up.addStretch()
        tab_up.setWidget(con_up)
        tabs.addTab(tab_up, "مركز المستندات المحفوظة")

        # --- Tab 6: تقارير مؤهلي السحوبات والجوائز ---
        tab_qual = QScrollArea(); tab_qual.setWidgetResizable(True); con_qual = QWidget(); l_qual = QVBoxLayout(con_qual); l_qual.setSpacing(20); l_qual.setContentsMargins(20, 20, 20, 20)
        
        qual_card = QFrame(); qual_card.setObjectName("StatCard"); q_layout = QVBoxLayout(qual_card); q_layout.setSpacing(15)
        q_title = QLabel("مركز تقارير المؤهلين لدخول السحوبات والجوائز"); q_title.setObjectName("SectionTitle"); q_layout.addWidget(q_title)
        q_desc = QLabel("حدد نوع السحب والفئة ورقم الدورة لاستعراض وتوليد كشف المشتركين المؤهلين بشكل رسمي ومطابق لشروط المنظومة."); q_desc.setWordWrap(True); q_desc.setStyleSheet("color: #94a3b8;")
        q_layout.addWidget(q_desc)
        
        q_form = QFormLayout()
        q_form.setSpacing(12)
        
        self.rep_qual_draw_type = QComboBox()
        self.rep_qual_draw_type.addItems(["الكل", "القرعة الاسبوعية", "الجائزة التحفيزية", "الجائزة الكبرى"])
        self.rep_qual_draw_type.currentIndexChanged.connect(self.refresh_qualified_draw_table)
        q_form.addRow("نوع السحب / الجائزة:", self.rep_qual_draw_type)
        
        self.rep_qual_category = QComboBox()
        self.rep_qual_category.addItem("كل الفئات", None)
        self.rep_qual_category.currentIndexChanged.connect(self.on_qual_category_changed)
        q_form.addRow("الفئة المالية:", self.rep_qual_category)
        
        self.rep_qual_cycle = QComboBox()
        self.rep_qual_cycle.addItem("الدورة الحالية (تلقائي)", "auto")
        for cyc in range(1, 21):
            self.rep_qual_cycle.addItem(f"الدورة رقم {cyc}", cyc)
        self.rep_qual_cycle.currentIndexChanged.connect(self.refresh_qualified_draw_table)
        q_form.addRow("رقم الدورة المستهدفة:", self.rep_qual_cycle)
        
        self.rep_qual_status_filter = QComboBox()
        self.rep_qual_status_filter.addItem("الكل (مؤهلين وغير مؤهلين)", "all")
        self.rep_qual_status_filter.addItem("🟢 المؤهلون فقط", "qualified")
        self.rep_qual_status_filter.addItem("🔴 غير المؤهلين فقط", "not_qualified")
        self.rep_qual_status_filter.currentIndexChanged.connect(self.on_qual_status_filter_changed)
        q_form.addRow("تصفية بالأهلية:", self.rep_qual_status_filter)
        
        self.rep_qual_search = QLineEdit()
        self.rep_qual_search.setPlaceholderText("ابحث باسم المشترك، رقم الحساب، أو الهاتف...")
        self._rep_qual_search_timer = QTimer(page)
        self._rep_qual_search_timer.setSingleShot(True)
        self._rep_qual_search_timer.setInterval(350)
        self._rep_qual_search_timer.timeout.connect(self.refresh_qualified_draw_table)
        self.rep_qual_search.textChanged.connect(lambda: self._rep_qual_search_timer.start())
        self.rep_qual_search.returnPressed.connect(lambda: (self._rep_qual_search_timer.stop(), self.refresh_qualified_draw_table()))
        q_form.addRow("بحث سريع:", self.rep_qual_search)
        
        q_layout.addLayout(q_form)
        
        btn_row = QHBoxLayout()
        btn_qual_ex = QPushButton("تصدير Excel رسمياً")
        btn_qual_ex.setObjectName("PrimaryBtn")
        btn_qual_ex.clicked.connect(lambda: self.export_qualified_draw_report("excel"))
        
        btn_qual_pdf = QPushButton("تصدير PDF رسمياً")
        btn_qual_pdf.setObjectName("DangerBtn")
        btn_qual_pdf.clicked.connect(lambda: self.export_qualified_draw_report("pdf"))
        
        btn_qual_save_doc = QPushButton("حفظ التقرير في مركز المستندات")
        btn_qual_save_doc.setStyleSheet("background-color: #8b5cf6; color: white; border-radius: 4px; padding: 6px 12px; font-weight: bold;")
        btn_qual_save_doc.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_qual_save_doc.clicked.connect(self.save_qualified_report_to_documents)
        
        btn_row.addWidget(btn_qual_ex)
        btn_row.addWidget(btn_qual_pdf)
        btn_row.addWidget(btn_qual_save_doc)
        btn_row.addStretch()
        q_layout.addLayout(btn_row)
        
        l_qual.addWidget(qual_card)
        
        self.table_rep_draw_qualified = QTableWidget()
        self.table_rep_draw_qualified.setColumnCount(9)
        self.table_rep_draw_qualified.setHorizontalHeaderLabels([
            "اسم المشترك", "الهاتف", "الفئة", "رقم الحساب", "نوع السحب", "الدورة", "سداد الدورة", "الانضباط", "حالة الأهلية"
        ])
        self.table_rep_draw_qualified.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table_rep_draw_qualified.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table_rep_draw_qualified.setMinimumHeight(300)
        l_qual.addWidget(self.table_rep_draw_qualified)
        
        tab_qual.setWidget(con_qual)
        tabs.addTab(tab_qual, "تقارير مؤهلي السحوبات")
        tabs.currentChanged.connect(self._on_reports_tab_changed)

        layout.addWidget(tabs)
        self.populate_contact_filters()
        return page

    def _on_reports_tab_changed(self, idx):
        if idx == 4:
            self.refresh_uploaded_reports()
        elif idx == 5:
            self.on_qual_category_changed()

    def refresh_reports_sub_list(self):
        """تحميل بيانات التقارير حسب الموسم النشط في خيط خلفي لتجنب تجميد الواجهة."""
        self._update_reports_season_banner()
        # إلغاء أي تحميل سابق لم ينتهِ بعد
        if hasattr(self, '_reports_data_loader') and self._reports_data_loader.isRunning():
            return
        sid = self._get_reports_season_id()
        self._reports_data_loader = ReportsDataLoader(season_id=sid)
        self._reports_data_loader.data_ready.connect(self._on_reports_data_loaded)
        self._reports_data_loader.start()

    def _on_reports_data_loaded(self, subscribers, categories, staff):
        """تطبيق البيانات المحملة على عناصر الواجهة بعد إنجاز الخيط الخلفي."""
        # تعبئة قائمة المشتركين
        self.rep_sub_cb.blockSignals(True)
        self.rep_sub_cb.clear()
        for sid, name, phone in subscribers:
            self.rep_sub_cb.addItem(f"{name} ({phone})", sid)
        self.rep_sub_cb.blockSignals(False)

        # تعبئة فلاتر الفئات المالية
        self.rep_cat_filter.blockSignals(True)
        self.rep_cat_filter.clear()
        self.rep_cat_filter.addItem("الكل", None)
        for cat_name in categories:
            self.rep_cat_filter.addItem(cat_name, cat_name)
        self.rep_cat_filter.blockSignals(False)

        # تعبئة فلتر تصنيفات المصاريف بالتصنيفات التشغيلية الصحيحة
        self.exp_rep_exp_cat_filter.blockSignals(True)
        self.exp_rep_exp_cat_filter.clear()
        self.exp_rep_exp_cat_filter.addItems(["الكل", "سيرفرات وتقنية", "رسائل SMS", "رواتب وأجور", "تسويق وإعلانات", "أخرى"])
        self.exp_rep_exp_cat_filter.blockSignals(False)

        # تعبئة قائمة الموظفين
        if hasattr(self, 'rep_staff_cb'):
            self.rep_staff_cb.blockSignals(True)
            self.rep_staff_cb.clear()
            self.rep_staff_cb.addItem("الكل", None)
            for st_id, st_name in staff:
                self.rep_staff_cb.addItem(st_name, st_id)
            self.rep_staff_cb.blockSignals(False)

        # تحديث فلتر الفئات في نموذج تقرير المؤهلين
        if hasattr(self, 'rep_qual_category'):
            self.rep_qual_category.blockSignals(True)
            self.rep_qual_category.clear()
            self.rep_qual_category.addItem("كل الفئات", None)
            for cat_name in categories:
                self.rep_qual_category.addItem(cat_name, cat_name)
            self.rep_qual_category.blockSignals(False)
            if hasattr(self, 'reports_tabs') and self.reports_tabs.currentIndex() == 5:
                self.on_qual_category_changed()

        # تحديث قائمة المستندات المرفوعة
        if hasattr(self, 'list_uploaded_reports'):
            self.refresh_uploaded_reports()

        # تحديث فلاتر قائمة المشتركين
        self.populate_contact_filters()

    def populate_contact_filters(self):
        """تعبئة فلاتر تقرير قائمة المشتركين (الموسم، الفئة، المجموعة)"""
        if not hasattr(self, 'rep_contact_season'):
            return
        
        curr_season_id = self.rep_contact_season.currentData()
        self.rep_contact_season.blockSignals(True)
        self.rep_contact_season.clear()
        self.rep_contact_season.addItem("الكل (جميع المواسم)", None)
        
        try:
            seasons = db_mod.get_all_seasons(self.db)
            curr_s = db_mod.get_current_season(self.db)
        except Exception:
            seasons = []
            curr_s = None

        default_idx = 0
        for idx, s in enumerate(seasons, start=1):
            label = f"{s.name} (النشط ⭐)" if s.is_current else s.name
            self.rep_contact_season.addItem(label, s.id)
            if curr_season_id is not None and s.id == curr_season_id:
                default_idx = idx
            elif curr_season_id is None and curr_s and s.id == curr_s.id:
                default_idx = idx

        self.rep_contact_season.setCurrentIndex(default_idx)
        self.rep_contact_season.blockSignals(False)
        self.on_contact_season_changed()

    def on_contact_season_changed(self):
        """تحديث قائمة الفئات عند تغيير الموسم المختار"""
        if not hasattr(self, 'rep_contact_category'):
            return
            
        season_id = self.rep_contact_season.currentData()
        curr_cat_val = self.rep_contact_category.currentData()

        self.rep_contact_category.blockSignals(True)
        self.rep_contact_category.clear()
        self.rep_contact_category.addItem("الكل (جميع الفئات)", None)

        try:
            q = self.db.query(db_mod.Category)
            if season_id:
                q = q.filter(db_mod.Category.season_id == season_id)
            cats = q.all()
        except Exception:
            cats = []

        unique_base_cats = set()
        for c in cats:
            name = c.name or ""
            base = name.split(" - ")[0].strip() if " - " in name else name.strip()
            if base:
                unique_base_cats.add(base)

        default_idx = 0
        for idx, base in enumerate(sorted(unique_base_cats), start=1):
            self.rep_contact_category.addItem(base, base)
            if curr_cat_val == base:
                default_idx = idx

        self.rep_contact_category.setCurrentIndex(default_idx)
        self.rep_contact_category.blockSignals(False)
        self.on_contact_category_changed()

    def on_contact_category_changed(self):
        """تحديث قائمة المجموعات عند تغيير الفئة أو الموسم"""
        if not hasattr(self, 'rep_contact_group'):
            return

        season_id = self.rep_contact_season.currentData()
        base_cat = self.rep_contact_category.currentData()
        curr_grp = self.rep_contact_group.currentData()

        self.rep_contact_group.blockSignals(True)
        self.rep_contact_group.clear()
        self.rep_contact_group.addItem("الكل (جميع المجموعات)", None)

        try:
            q = self.db.query(db_mod.Category)
            if season_id:
                q = q.filter(db_mod.Category.season_id == season_id)
            cats = q.all()
        except Exception:
            cats = []

        groups = set()
        for c in cats:
            c_name = (c.name or "").strip()
            if base_cat:
                if not (c_name == base_cat or c_name.startswith(base_cat + " - ") or base_cat in c_name):
                    continue
            if " - " in c_name:
                grp_part = c_name.split(" - ", 1)[1].strip()
                if grp_part:
                    groups.add(grp_part)
            else:
                groups.add("المجموعة 1 (الأساسية)")

        default_idx = 0
        for idx, grp in enumerate(sorted(groups), start=1):
            self.rep_contact_group.addItem(grp, grp)
            if curr_grp == grp:
                default_idx = idx

        self.rep_contact_group.setCurrentIndex(default_idx)
        self.rep_contact_group.blockSignals(False)

    def generate_subscriber_report(self, fmt):
        sid = self.rep_sub_cb.currentData()
        if not sid:
            # محاولة إيجاد المشترك من النص المكتوب في حال البحث اليدوي
            txt = self.rep_sub_cb.currentText().strip()
            if txt:
                sub_match = self.db.query(db_mod.Subscriber).filter(
                    (db_mod.Subscriber.name.ilike(f"%{txt}%")) |
                    (db_mod.Subscriber.phone.ilike(f"%{txt}%"))
                ).first()
                if sub_match:
                    sid = sub_match.id
            if not sid:
                ModernDialog(self, "تنبيه", "يرجى اختيار مشترك من القائمة أولاً.").exec()
                return
        
        try:
            sub = self.db.get(db_mod.Subscriber, sid)
            payments = self.db.query(db_mod.Payment).filter(db_mod.Payment.subscriber_id == sid).order_by(
                db_mod.Payment.cycle_number.desc(),
                db_mod.Payment.installment_number.desc()
            ).all()
            
            total_paid = sum(p.amount for p in payments if p.is_paid)
            total_due = sum(p.amount for p in payments if not p.is_paid)
            
            if fmt == "excel":
                default_name = f"statement_{sub.phone}.xlsx"
                file_path, _ = QFileDialog.getSaveFileName(self, "حفظ كشف الحساب (Excel)", default_name, "Excel Files (*.xlsx)")
                if not file_path: return

                data = []
                for p in payments: data.append({
                    "التاريخ": (p.due_date.strftime("%Y-%m-%d") if p.due_date else "-"),
                    "المبلغ": p.amount,
                    "القسط": p.installment_number,
                    "الدورة": p.cycle_number,
                    "الحالة": "مدفوع" if p.is_paid else "غير مدفوع",
                    "الملاحظة": (p.note or "-").split("|")[0].strip()
                })
                
                df = pd.DataFrame(data)

                company_name = self._get_setting("company_name", "هكبة المليون")
                company_logo_path = self._get_setting("company_logo_path", "")

                with pd.ExcelWriter(file_path, engine='xlsxwriter') as writer:
                    df.to_excel(writer, sheet_name='Statement', index=False, startrow=8)
                    workbook = writer.book
                    worksheet = writer.sheets['Statement']
                    setup_excel_header(
                        workbook=workbook, worksheet=worksheet, df=df,
                        title="كشف حساب المشترك",
                        subtitle=f"{sub.name} ({sub.subscriber_number})",
                        company_name=company_name, company_logo_path=company_logo_path,
                        start_row=8
                    )

                    summary_header_format = workbook.add_format({'bold': True, 'bg_color': '#e8f5e9', 'color': '#0a3d0e', 'border': 1, 'font_name': 'Arial', 'font_size': 11})
                    summary_value_format = workbook.add_format({'bg_color': '#e8f5e9', 'border': 1, 'num_format': '#,##0.00', 'font_name': 'Arial', 'font_size': 11})
                    worksheet.write('A5', 'إجمالي المسدد', summary_header_format); worksheet.write('B5', total_paid, summary_value_format)
                    worksheet.write('C5', 'إجمالي المتبقي', summary_header_format); worksheet.write('D5', total_due, summary_value_format)
                    worksheet.write('E5', 'تاريخ التقرير', summary_header_format); worksheet.write('F5', datetime.datetime.now().strftime('%Y-%m-%d'), summary_value_format)

                ModernDialog(self, "نجاح", f"تم حفظ التقرير بنجاح في:\n{file_path}").exec()
            else:
                default_name = f"statement_{sub.phone}.pdf"
                file_path, _ = QFileDialog.getSaveFileName(self, "حفظ كشف الحساب (PDF)", default_name, "PDF Files (*.pdf)")
                if not file_path: return

                c = canvas.Canvas(file_path, pagesize=A4)
                W, H = A4
                M = 36

                font_name = register_arabic_font()

                GOLD        = colors.HexColor("#c9a84c")
                DARK_GREEN  = colors.HexColor("#052109")
                MID_GREEN   = colors.HexColor("#0a3d0e")
                LIGHT_GREEN = colors.HexColor("#e8f5e9")
                PAID_COLOR  = colors.HexColor("#1b5e20")
                UNPAID_CLR  = colors.HexColor("#b71c1c")
                ROW_ALT     = colors.HexColor("#f1f8f1")
                ROW_EVEN    = colors.white
                BORDER_CLR  = colors.HexColor("#c8e6c9")
                GREY_TXT    = colors.HexColor("#546e7a")

                company_name       = self._get_setting("company_name",             "هكبة المليون")
                company_legal_name = self._get_setting("company_legal_name",       "الاسبوعية")
                company_record     = self._get_setting("company_commercial_record", "")
                company_logo_path  = self._get_setting("company_logo_path",        "")

                def draw_ar(cv, x, y, text, size=10, color=colors.black):
                    cv.setFont(font_name, size)
                    cv.setFillColor(color)
                    cv.drawString(x, y, reshape_text(str(text)))

                def draw_header(cv, page_num=1):
                    draw_pdf_header(
                        c=cv, title="كشف حساب المشترك", subtitle="", page_num=page_num,
                        W=W, H=H, M=M, font_name=font_name,
                        company_name=company_name, company_legal_name=company_legal_name,
                        company_record=company_record, company_logo_path=company_logo_path
                    )

                page_num = 1
                draw_header(c, page_num)
                y = H - 152
                BOX_H = 96
                half  = (W - 2*M) / 2
                c.setFillColor(LIGHT_GREEN)
                c.setStrokeColor(BORDER_CLR)
                c.setLineWidth(0.8)
                c.roundRect(M, y - BOX_H, W - 2*M, BOX_H, 6, fill=1, stroke=1)
                c.setStrokeColor(colors.HexColor("#b2dfdb"))
                c.setLineWidth(0.5)
                c.line(M + half, y - 10, M + half, y - BOX_H + 10)
                c.setFillColor(MID_GREEN)
                c.roundRect(M + 6, y - 20, half - 12, 16, 3, fill=1, stroke=0)
                c.roundRect(M + half + 6, y - 20, half - 12, 16, 3, fill=1, stroke=0)
                draw_ar(c, M + 12, y - 15, "بيانات المشترك", size=9, color=GOLD)
                draw_ar(c, M + half + 12, y - 15, "بيانات المنظومة", size=9, color=GOLD)
                sub_rows = [("الاسم الكامل", sub.name or "—"), ("رقم المشترك", sub.subscriber_number or "—"), ("رقم الهاتف", sub.phone or "—"), ("الفئة", sub.category or "—")]
                yi = y - 34
                for lbl, val in sub_rows:
                    draw_ar(c, M + 12, yi, f"{lbl}:", size=8, color=GREY_TXT)
                    draw_ar(c, M + 90, yi, val, size=8, color=DARK_GREEN)
                    yi -= 14
                total_all = total_paid + total_due
                hak_rows = [("اسم المنظومة", company_name), ("النوع", company_legal_name or "منظومة ادخار"), ("إجمالي المسدّد", f"{total_paid:,.0f} ريال"), ("المتبقي", f"{total_due:,.0f} ريال")]
                yi = y - 34
                for lbl, val in hak_rows:
                    draw_ar(c, M + half + 12, yi, f"{lbl}:", size=8, color=GREY_TXT)
                    draw_ar(c, M + half + 90, yi, val, size=8, color=DARK_GREEN)
                    yi -= 14
                y -= BOX_H + 12
                c.setFillColor(MID_GREEN)
                c.roundRect(M, y - 18, W - 2*M, 18, 4, fill=1, stroke=0)
                draw_ar(c, M + 10, y - 13, "سجل الأقساط التفصيلي", size=10, color=GOLD)
                y -= 22
                COL_X = [M, M+52, M+120, M+200, M+290, M+375]
                HDRS  = ["الدورة/القسط", "المبلغ", "تاريخ الاستحقاق", "تاريخ السداد", "الحالة", "ملاحظة"]
                ROW_H = 17
                def draw_table_header(cv, y_pos):
                    cv.setFillColor(DARK_GREEN)
                    cv.rect(M, y_pos - ROW_H, W - 2*M, ROW_H, fill=1, stroke=0)
                    for idx, h in enumerate(HDRS): draw_ar(cv, COL_X[idx] + 3, y_pos - 12, h, size=8, color=GOLD)
                    return y_pos - ROW_H
                y = draw_table_header(c, y)
                for idx, p in enumerate(payments):
                    if y < M + 75:
                        c.showPage(); page_num += 1; draw_header(c, page_num)
                        y = H - 158; y = draw_table_header(c, y)
                    row_color = ROW_EVEN if idx % 2 == 0 else ROW_ALT
                    c.setFillColor(row_color); c.setStrokeColor(BORDER_CLR); c.setLineWidth(0.25)
                    c.rect(M, y - ROW_H, W - 2*M, ROW_H, fill=1, stroke=1)
                    due_date  = p.due_date.strftime('%Y-%m-%d') if isinstance(p.due_date, datetime.datetime) else str(p.due_date or "—")
                    paid_date = p.paid_date.strftime('%Y-%m-%d') if isinstance(p.paid_date, datetime.datetime) else "—"
                    status_lbl = "مدفوع ✓" if p.is_paid else "غير مدفوع"
                    status_fg  = PAID_COLOR if p.is_paid else UNPAID_CLR
                    note_short = (p.note or "").split("|")[0].strip()[:28]
                    txt_clr    = colors.HexColor("#1a2e1b")
                    draw_ar(c, COL_X[0]+3, y-12, f"{p.cycle_number or '-'}/{p.installment_number or '-'}", size=8, color=txt_clr)
                    draw_ar(c, COL_X[1]+3, y-12, f"{p.amount or 0:,.0f}", size=8, color=txt_clr)
                    draw_ar(c, COL_X[2]+3, y-12, due_date, size=7, color=txt_clr)
                    draw_ar(c, COL_X[3]+3, y-12, paid_date, size=7, color=txt_clr)
                    draw_ar(c, COL_X[4]+3, y-12, status_lbl, size=8, color=status_fg)
                    draw_ar(c, COL_X[5]+3, y-12, note_short, size=7, color=GREY_TXT)
                    y -= ROW_H
                if y < M + 58: c.showPage(); page_num += 1; draw_header(c, page_num); y = H - 160
                y -= 12; c.setStrokeColor(GOLD); c.setLineWidth(1); c.line(M, y, W - M, y); y -= 6
                c.setFillColor(DARK_GREEN); c.roundRect(M, y - 50, W - 2*M, 50, 6, fill=1, stroke=0)
                blk_w = (W - 2*M) / 3
                summary = [("إجمالي الأقساط", f"{total_all:,.0f} ريال", colors.white), ("إجمالي المسدّد", f"{total_paid:,.0f} ريال", colors.HexColor("#69f0ae")), ("المتبقي", f"{total_due:,.0f} ريال", colors.HexColor("#ff8a80"))]
                for idx, (lbl, val, clr) in enumerate(summary):
                    bx = M + idx * blk_w
                    if idx > 0: c.setStrokeColor(colors.HexColor("#1b5e20")); c.setLineWidth(0.4); c.line(bx, y - 8, bx, y - 44)
                    draw_ar(c, bx + 8, y - 18, lbl, size=8, color=colors.HexColor("#a5d6a7"))
                    draw_ar(c, bx + 8, y - 36, val, size=13, color=clr)
                c.setFont(font_name, 7); c.setFillColor(GREY_TXT)
                c.drawCentredString(W / 2, M + 8, reshape_text(f"صادر تلقائياً من منظومة {company_name} — {datetime.date.today().strftime('%Y-%m-%d')}"))

                c.save()
                ModernDialog(self, "نجاح", f"تم حفظ التقرير بنجاح في:\n{file_path}").exec()
        except Exception as e:
            ModernDialog(self, "خطأ", str(e)).exec()
    def generate_winners_report(self):
        """تصدير تقرير الفائزين للموسم النشط شاملاً قرعة المستبعدين والمبلغ الفعلي وحالة التسليم."""
        try:
            file_path, _ = QFileDialog.getSaveFileName(self, "حفظ تقرير الفائزين", "winners_report.xlsx", "Excel Files (*.xlsx)")
            if not file_path: return
            
            self.db.expire_all()
            season_id = self._get_reports_season_id()
            season_lbl = self._get_reports_season_label(season_id)

            query = self.db.query(db_mod.Winner)
            if season_id and season_id != -1:
                query = query.filter(db_mod.Winner.season_id == season_id)
            if hasattr(self, 'rep_win_type'):
                win_filter = self.rep_win_type.currentText()
                if win_filter != "الكل":
                    query = query.filter(db_mod.Winner.draw_type.contains(win_filter))
            
            winners = query.order_by(db_mod.Winner.draw_date.desc()).all()
            win_nums = list({w.subscriber_number for w in winners if w.subscriber_number})
            subs_by_num = {}
            if win_nums:
                q_s = self.db.query(db_mod.Subscriber).filter(db_mod.Subscriber.subscriber_number.in_(win_nums))
                if season_id and season_id != -1:
                    q_s = q_s.filter(db_mod.Subscriber.season_id == season_id)
                for s in q_s.all():
                    subs_by_num[s.subscriber_number] = s

            cols = [
                "رقم المشترك الفائز", "اسم المشترك", "رقم الهاتف", "الفئة",
                "نوع الجائزة", "الدورة", "المبلغ الفعلي المصروف (ر.ي)",
                "حالة التسليم", "تاريخ السحب", "تاريخ التسليم", "الملاحظات"
            ]
            data = []
            for w in winners:
                sub = subs_by_num.get(w.subscriber_number)
                data.append({
                    "رقم المشترك الفائز": w.subscriber_number or "-",
                    "اسم المشترك": (sub.name if sub else "—"),
                    "رقم الهاتف": (sub.phone if sub else "—"),
                    "الفئة": (sub.category if sub else "—"),
                    "نوع الجائزة": w.draw_type or "سحب عام",
                    "الدورة": (f"الدورة {w.cycle_number}" if w.cycle_number else "—"),
                    "المبلغ الفعلي المصروف (ر.ي)": float(w.payout_amount or 0.0),
                    "حالة التسليم": "تم التسليم ✅" if w.is_received else "لم يُسلّم بعد ⏳",
                    "تاريخ السحب": (w.draw_date.strftime("%Y-%m-%d %H:%M") if w.draw_date else ""),
                    "تاريخ التسليم": (w.received_date.strftime("%Y-%m-%d %H:%M") if (w.is_received and w.received_date) else "—"),
                    "الملاحظات": w.payout_note or "—",
                })
            df = pd.DataFrame(data, columns=cols)
            
            with pd.ExcelWriter(file_path, engine='xlsxwriter') as writer:
                df.to_excel(writer, sheet_name='الفائزون', index=False, startrow=8)
                workbook = writer.book
                worksheet = writer.sheets['الفائزون']
                
                company_name = self._get_setting("company_name", "هكبة المليون")
                company_logo_path = self._get_setting("company_logo_path", "")

                setup_excel_header(
                    workbook=workbook, worksheet=worksheet, df=df,
                    title="تقرير الفائزين بالسحوبات",
                    subtitle=f"الموسم: {season_lbl} | إجمالي الفائزين: {len(winners)}",
                    company_name=company_name, company_logo_path=company_logo_path,
                    start_row=8
                )
                tot_fmt = workbook.add_format({'bold': True, 'bg_color': '#e8f5e9', 'border': 1, 'num_format': '#,##0.00', 'align': 'center'})
                tot_lbl_fmt = workbook.add_format({'bold': True, 'bg_color': '#e8f5e9', 'border': 1, 'align': 'right'})
                tot_row = len(df) + 9
                total_payouts = float(df["المبلغ الفعلي المصروف (ر.ي)"].sum()) if not df.empty else 0.0
                worksheet.write(tot_row, 0, "إجمالي المبالغ المصروفة:", tot_lbl_fmt)
                worksheet.write(tot_row, 6, total_payouts, tot_fmt)

            ModernDialog(self, "نجاح", f"تم تصدير التقرير بنجاح إلى:\n{file_path}").exec()
        except Exception as e: ModernDialog(self, "خطأ", str(e)).exec()

    def generate_excluded_settlements_report(self, fmt="excel"):
        """تقرير المستبعدين والتسويات المالية للموسم النشط (Excel أو PDF)."""
        try:
            self.db.expire_all()
            season_id = self._get_reports_season_id()
            season_lbl = self._get_reports_season_label(season_id)

            q_ex = self.db.query(db_mod.Subscriber).filter(db_mod.Subscriber.status == "excluded")
            if season_id and season_id != -1:
                q_ex = q_ex.filter(db_mod.Subscriber.season_id == season_id)
            ex_subs = q_ex.order_by(db_mod.Subscriber.category, db_mod.Subscriber.subscriber_number).all()

            if not ex_subs:
                ModernDialog(self, "تنبيه", f"لا يوجد مشتركون مستبعدون في ({season_lbl}).").exec()
                return

            ex_ids = [s.id for s in ex_subs]
            paid_map = dict(
                self.db.query(db_mod.Payment.subscriber_id, func.coalesce(func.sum(db_mod.Payment.amount), 0.0))
                .filter(db_mod.Payment.subscriber_id.in_(ex_ids), db_mod.Payment.is_paid == True)
                .group_by(db_mod.Payment.subscriber_id).all()
            )
            unpaid_map = dict(
                self.db.query(db_mod.Payment.subscriber_id, func.coalesce(func.sum(db_mod.Payment.amount), 0.0))
                .filter(db_mod.Payment.subscriber_id.in_(ex_ids), db_mod.Payment.is_paid == False)
                .group_by(db_mod.Payment.subscriber_id).all()
            )
            q_w = self.db.query(db_mod.Winner).filter(db_mod.Winner.draw_type.contains("قرعة المستبعدين"))
            if season_id and season_id != -1:
                q_w = q_w.filter(db_mod.Winner.season_id == season_id)
            win_map = {w.subscriber_number: w for w in q_w.all() if w.subscriber_number}

            cols = [
                "رقم الحساب", "اسم المشترك", "الهاتف", "الفئة",
                "إجمالي المدفوع (ر.ي)", "غير المسدد (ر.ي)",
                "فائز بقرعة المستبعدين", "المبلغ المصروف (ر.ي)", "حالة التسوية"
            ]
            rows = []
            for s in ex_subs:
                paid = float(paid_map.get(s.id, 0.0) or 0.0)
                unpaid = float(unpaid_map.get(s.id, 0.0) or 0.0)
                w = win_map.get(s.subscriber_number)
                if w:
                    won_txt = "نعم"
                    payout = float(w.payout_amount or 0.0)
                    st_txt = "تمت التسوية ✅" if w.is_received else "بانتظار التسوية ⏳"
                else:
                    won_txt = "لا"
                    payout = 0.0
                    st_txt = "لم يفز بعد"
                rows.append({
                    "رقم الحساب": s.subscriber_number or "-",
                    "اسم المشترك": s.name or "-",
                    "الهاتف": s.phone or "-",
                    "الفئة": s.category or "-",
                    "إجمالي المدفوع (ر.ي)": paid,
                    "غير المسدد (ر.ي)": unpaid,
                    "فائز بقرعة المستبعدين": won_txt,
                    "المبلغ المصروف (ر.ي)": payout,
                    "حالة التسوية": st_txt,
                })

            company_name = self._get_setting("company_name", "هكبة المليون")
            company_logo_path = self._get_setting("company_logo_path", "")

            if fmt == "excel":
                file_path, _ = QFileDialog.getSaveFileName(self, "حفظ تقرير المستبعدين والتسويات", "excluded_settlements_report.xlsx", "Excel Files (*.xlsx)")
                if not file_path: return
                df = pd.DataFrame(rows, columns=cols)
                with pd.ExcelWriter(file_path, engine='xlsxwriter') as writer:
                    df.to_excel(writer, sheet_name='المستبعدون والتسويات', index=False, startrow=8)
                    wb = writer.book; ws = writer.sheets['المستبعدون والتسويات']
                    setup_excel_header(
                        workbook=wb, worksheet=ws, df=df,
                        title="تقرير المستبعدين والتسويات المالية",
                        subtitle=f"الموسم: {season_lbl} | إجمالي المستبعدين: {len(rows)}",
                        company_name=company_name, company_logo_path=company_logo_path,
                        start_row=8
                    )
                    tot_fmt = wb.add_format({'bold': True, 'bg_color': '#fef3c7', 'border': 1, 'num_format': '#,##0.00', 'align': 'center'})
                    tot_lbl = wb.add_format({'bold': True, 'bg_color': '#fef3c7', 'border': 1, 'align': 'right'})
                    tr = len(df) + 9
                    ws.write(tr, 0, "الإجمالي الكلي:", tot_lbl)
                    ws.write(tr, 4, float(df["إجمالي المدفوع (ر.ي)"].sum()), tot_fmt)
                    ws.write(tr, 5, float(df["غير المسدد (ر.ي)"].sum()), tot_fmt)
                    ws.write(tr, 7, float(df["المبلغ المصروف (ر.ي)"].sum()), tot_fmt)
                ModernDialog(self, "نجاح", f"تم تصدير التقرير بنجاح إلى:\n{file_path}").exec()
            else:
                file_path, _ = QFileDialog.getSaveFileName(self, "حفظ تقرير المستبعدين (PDF)", "excluded_settlements_report.pdf", "PDF Files (*.pdf)")
                if not file_path: return
                c = canvas.Canvas(file_path, pagesize=A4); W, H = A4; M = 30
                font_name = register_arabic_font()
                DARK_GREEN = colors.HexColor("#052109"); GOLD = colors.HexColor("#c9a84c")
                ROW_ALT = colors.HexColor("#f8fafc"); BORDER_CLR = colors.HexColor("#cbd5e1")
                company_legal_name = self._get_setting("company_legal_name", "الاسبوعية")
                company_record = self._get_setting("company_commercial_record", "")

                page_num = 1
                def _hdr(pno):
                    draw_pdf_header(
                        c=c, title="تقرير المستبعدين والتسويات المالية",
                        subtitle=f"الموسم: {season_lbl} | العدد: {len(rows)}",
                        page_num=pno, W=W, H=H, M=M, font_name=font_name,
                        company_name=company_name, company_legal_name=company_legal_name,
                        company_record=company_record, company_logo_path=company_logo_path
                    )
                    yy = H - 150
                    c.setFillColor(DARK_GREEN); c.rect(M, yy - 22, W - 2*M, 22, fill=1, stroke=0)
                    c.setFillColor(GOLD); c.setFont(font_name, 8.5)
                    hdrs = ["الحالة", "المصروف", "المدفوع", "الفئة", "المشترك", "الرقم"]
                    xs = [M + 45, M + 125, M + 205, M + 305, M + 425, W - M - 25]
                    for hx, htxt in zip(xs, hdrs):
                        c.drawCentredString(hx, yy - 15, reshape_text(htxt))
                    return yy - 22, xs

                y, xs = _hdr(page_num)
                tot_paid = 0.0; tot_pay = 0.0
                for idx_r, r in enumerate(rows):
                    if y < 60:
                        c.showPage(); page_num += 1; y, xs = _hdr(page_num)
                    c.setFillColor(colors.white if idx_r % 2 == 0 else ROW_ALT)
                    c.setStrokeColor(BORDER_CLR); c.setLineWidth(0.35)
                    c.rect(M, y - 20, W - 2*M, 20, fill=1, stroke=1)
                    c.setFillColor(colors.black); c.setFont(font_name, 8)
                    vals = [
                        r["حالة التسوية"].replace("✅", "").replace("⏳", "").strip(),
                        f"{r['المبلغ المصروف (ر.ي)']:,.0f}",
                        f"{r['إجمالي المدفوع (ر.ي)']:,.0f}",
                        str(r["الفئة"])[:22],
                        str(r["اسم المشترك"])[:22],
                        str(r["رقم الحساب"]),
                    ]
                    for vx, vtxt in zip(xs, vals):
                        c.drawCentredString(vx, y - 14, reshape_text(vtxt))
                    tot_paid += r["إجمالي المدفوع (ر.ي)"]
                    tot_pay += r["المبلغ المصروف (ر.ي)"]
                    y -= 20

                if y < 55:
                    c.showPage(); page_num += 1; y, xs = _hdr(page_num)
                c.setFillColor(colors.HexColor("#fef3c7")); c.rect(M, y - 22, W - 2*M, 22, fill=1, stroke=1)
                c.setFillColor(DARK_GREEN); c.setFont(font_name, 9)
                c.drawCentredString(xs[1], y - 15, f"{tot_pay:,.0f}")
                c.drawCentredString(xs[2], y - 15, f"{tot_paid:,.0f}")
                c.drawCentredString(xs[4], y - 15, reshape_text("الإجمالي الكلي"))
                c.save()
                ModernDialog(self, "نجاح", f"تم تصدير التقرير بنجاح إلى:\n{file_path}").exec()
        except Exception as e:
            ModernDialog(self, "خطأ", str(e)).exec()

    def generate_categories_report(self):
        """تقرير PDF رسمي متعدد الصفحات لملخص الفئات والمجموعات في الموسم النشط."""
        try:
            file_path, _ = QFileDialog.getSaveFileName(self, "حفظ ملخص الفئات (PDF)", "categories_summary.pdf", "PDF Files (*.pdf)")
            if not file_path: return

            season_id = self._get_reports_season_id()
            season_lbl = self._get_reports_season_label(season_id)

            q_cats = self.db.query(db_mod.Category)
            if season_id and season_id != -1:
                q_cats = q_cats.filter(db_mod.Category.season_id == season_id)
            cats = q_cats.order_by(db_mod.Category.id.asc()).all()

            c = canvas.Canvas(file_path, pagesize=A4); width, height = A4
            M = 34
            font_name = register_arabic_font()
            
            GOLD       = colors.HexColor("#c9a84c")
            DARK_GREEN = colors.HexColor("#052109")
            BORDER_CLR = colors.HexColor("#c8e6c9")
            ROW_EVEN   = colors.white
            ROW_ALT    = colors.HexColor("#f1f8f1")

            company_name = self._get_setting("company_name", "هكبة المليون")
            company_legal_name = self._get_setting("company_legal_name", "الاسبوعية")
            company_record = self._get_setting("company_commercial_record", "")
            company_logo_path = self._get_setting("company_logo_path", "")

            if not cats:
                draw_pdf_header(
                    c=c, title="ملخص الفئات والمبالغ", subtitle=f"الموسم: {season_lbl}", page_num=1,
                    W=width, H=height, M=M, font_name=font_name,
                    company_name=company_name, company_legal_name=company_legal_name,
                    company_record=company_record, company_logo_path=company_logo_path
                )
                c.setFillColor(colors.black); c.setFont(font_name, 12)
                c.drawCentredString(width / 2, height - 180, reshape_text("لا توجد فئات مسجلة في هذا الموسم."))
                c.save()
                ModernDialog(self, "تنبيه", "لا توجد فئات مسجلة في هذا الموسم.").exec()
                return

            ROW_H = 22
            col_centers = [M + 55, M + 150, M + 240, M + 325, width - M - 85]
            headers = ["المتبقي (ر.ي)", "المحصّل (ر.ي)", "المشتركين", "القسط اليومي", "اسم الفئة / المجموعة"]

            page_num = 1
            def _draw_cat_page_header(pno):
                draw_pdf_header(
                    c=c, title="ملخص الفئات والمجموعات", subtitle=f"الموسم: {season_lbl}", page_num=pno,
                    W=width, H=height, M=M, font_name=font_name,
                    company_name=company_name, company_legal_name=company_legal_name,
                    company_record=company_record, company_logo_path=company_logo_path
                )
                yy = height - 155
                c.setFillColor(DARK_GREEN)
                c.rect(M, yy - ROW_H, width - 2*M, ROW_H, fill=1, stroke=0)
                c.setFillColor(GOLD)
                c.setFont(font_name, 9.5)
                for cx, h in zip(col_centers, headers):
                    c.drawCentredString(cx, yy - 15, reshape_text(h))
                return yy - ROW_H

            y = _draw_cat_page_header(page_num)
            sum_subs = 0; sum_paid = 0.0; sum_unpaid = 0.0

            for idx, cat in enumerate(cats):
                if y < 65:
                    c.showPage(); page_num += 1
                    y = _draw_cat_page_header(page_num)

                q_sub = self.db.query(db_mod.Subscriber.id).filter(db_mod.Subscriber.category == cat.name)
                if season_id and season_id != -1:
                    q_sub = q_sub.filter(db_mod.Subscriber.season_id == season_id)
                sub_ids_cat = [r[0] for r in q_sub.all()]
                count = len(sub_ids_cat)
                paid_cat = 0.0; unpaid_cat = 0.0
                if sub_ids_cat:
                    paid_cat = float(
                        self.db.query(func.coalesce(func.sum(db_mod.Payment.amount), 0.0))
                        .filter(db_mod.Payment.subscriber_id.in_(sub_ids_cat), db_mod.Payment.is_paid == True).scalar() or 0.0
                    )
                    unpaid_cat = float(
                        self.db.query(func.coalesce(func.sum(db_mod.Payment.amount), 0.0))
                        .filter(db_mod.Payment.subscriber_id.in_(sub_ids_cat), db_mod.Payment.is_paid == False).scalar() or 0.0
                    )
                sum_subs += count; sum_paid += paid_cat; sum_unpaid += unpaid_cat

                row_color = ROW_EVEN if idx % 2 == 0 else ROW_ALT
                c.setFillColor(row_color); c.setStrokeColor(BORDER_CLR); c.setLineWidth(0.4)
                c.rect(M, y - ROW_H, width - 2*M, ROW_H, fill=1, stroke=1)

                c.setFillColor(colors.black); c.setFont(font_name, 9)
                vals = [f"{unpaid_cat:,.0f}", f"{paid_cat:,.0f}", str(count), f"{(cat.amount or 0):,.0f}", cat.name or "-"]
                for cx, v in zip(col_centers, vals):
                    c.drawCentredString(cx, y - 15, reshape_text(v))
                y -= ROW_H

            # صف الإجمالي الكلي
            if y < 55:
                c.showPage(); page_num += 1
                y = _draw_cat_page_header(page_num)
            c.setFillColor(colors.HexColor("#dcfce7")); c.setStrokeColor(DARK_GREEN); c.setLineWidth(0.8)
            c.rect(M, y - ROW_H, width - 2*M, ROW_H, fill=1, stroke=1)
            c.setFillColor(DARK_GREEN); c.setFont(font_name, 9.5)
            for cx, v in zip(col_centers, [f"{sum_unpaid:,.0f}", f"{sum_paid:,.0f}", str(sum_subs), "—", "الإجمالي الكلي"]):
                c.drawCentredString(cx, y - 15, reshape_text(v))

            c.save()
            ModernDialog(self, "نجاح", f"تم تصدير التقرير بنجاح إلى:\n{file_path}").exec()
        except Exception as e: ModernDialog(self, "خطأ", str(e)).exec()
    def generate_custom_report(self):
        try:
            start_date = datetime.datetime.combine(self.rep_date_start.date().toPyDate(), datetime.time.min)
            end_date = datetime.datetime.combine(self.rep_date_end.date().toPyDate(), datetime.time.max)
            status = self.rep_status.currentText()
            cat_name = self.rep_cat_filter.currentData()
            season_id = self._get_reports_season_id()
            season_lbl = self._get_reports_season_label(season_id)

            from sqlalchemy.orm import aliased
            sub_alias = aliased(db_mod.Subscriber)

            query = (
                self.db.query(db_mod.Payment, sub_alias.name.label('sub_name'), sub_alias.category.label('sub_cat'))
                .outerjoin(sub_alias, db_mod.Payment.subscriber_id == sub_alias.id)
                .filter(db_mod.Payment.due_date.between(start_date, end_date))
            )
            if season_id and season_id != -1:
                query = query.filter(sub_alias.season_id == season_id)
            if status == "مدفوع":
                query = query.filter(db_mod.Payment.is_paid == True)
            elif status == "غير مدفوع":
                query = query.filter(db_mod.Payment.is_paid == False)
            if cat_name:
                query = query.filter(sub_alias.category == cat_name)

            payments = query.order_by(
                db_mod.Payment.cycle_number.desc(),
                db_mod.Payment.installment_number.desc(),
                db_mod.Payment.due_date.desc()
            ).all()
            data = []
            for row in payments:
                p = row[0]
                sub_name = row.sub_name or "غير معروف"
                sub_cat  = row.sub_cat  or "-"
                data.append({
                    "المشترك": sub_name,
                    "الفئة": sub_cat,
                    "الدورة": p.cycle_number or 1,
                    "القسط": p.installment_number or "-",
                    "التاريخ": (p.due_date.strftime("%Y-%m-%d") if p.due_date else "-"),
                    "المبلغ (ر.ي)": float(p.amount or 0.0),
                    "الحالة": "مدفوع" if p.is_paid else "غير مدفوع",
                    "الملاحظة": p.note or "-"
                })

            cols = ["المشترك", "الفئة", "الدورة", "القسط", "التاريخ", "المبلغ (ر.ي)", "الحالة", "الملاحظة"]
            df = pd.DataFrame(data, columns=cols)
            file_path, _ = QFileDialog.getSaveFileName(self, "حفظ تقرير الأقساط", "custom_payments_report.xlsx", "Excel Files (*.xlsx)")
            if not file_path:
                return

            with pd.ExcelWriter(file_path, engine='xlsxwriter') as writer:
                df.to_excel(writer, sheet_name='الأقساط', index=False, startrow=8)
                workbook = writer.book
                worksheet = writer.sheets['الأقساط']
                
                company_name = self._get_setting("company_name", "هكبة المليون")
                company_logo_path = self._get_setting("company_logo_path", "")

                setup_excel_header(
                    workbook=workbook, worksheet=worksheet, df=df,
                    title="التقرير المخصص للأقساط",
                    subtitle=f"الموسم: {season_lbl} | الفترة: {start_date.strftime('%Y-%m-%d')} إلى {end_date.strftime('%Y-%m-%d')}",
                    company_name=company_name, company_logo_path=company_logo_path,
                    start_row=8
                )
                tot_fmt = workbook.add_format({'bold': True, 'bg_color': '#e8f5e9', 'border': 1, 'num_format': '#,##0.00', 'align': 'center'})
                tot_lbl = workbook.add_format({'bold': True, 'bg_color': '#e8f5e9', 'border': 1, 'align': 'right'})
                tr = len(df) + 9
                worksheet.write(tr, 0, "الإجمالي الكلي:", tot_lbl)
                worksheet.write(tr, 5, float(df["المبلغ (ر.ي)"].sum()) if not df.empty else 0.0, tot_fmt)
            ModernDialog(self, "نجاح", f"تم تصدير التقرير بنجاح إلى:\n{file_path}").exec()
        except Exception as e:
            ModernDialog(self, "خطأ", str(e)).exec()

    def generate_overall_financial_summary_report(self, fmt="excel"):
        """تقرير الملخص المالي العام للموسم النشط (Excel أو PDF) شاملاً الجوائز المصروفة وصافي السيولة."""
        try:
            season_id = self._get_reports_season_id()
            season_lbl = self._get_reports_season_label(season_id)

            q_pay = self.db.query(func.coalesce(func.sum(db_mod.Payment.amount), 0.0)).join(
                db_mod.Subscriber, db_mod.Payment.subscriber_id == db_mod.Subscriber.id
            )
            q_exp = self.db.query(func.coalesce(func.sum(db_mod.Expense.amount), 0.0))
            q_win = self.db.query(func.coalesce(func.sum(db_mod.Winner.payout_amount), 0.0)).filter(
                db_mod.Winner.is_received == True
            )

            if season_id and season_id != -1:
                q_pay = q_pay.filter(db_mod.Subscriber.season_id == season_id)
                q_exp = q_exp.filter(db_mod.Expense.season_id == season_id)
                q_win = q_win.filter(db_mod.Winner.season_id == season_id)

            total_expected = float(q_pay.scalar() or 0.0)
            total_collected = float(q_pay.filter(db_mod.Payment.is_paid == True).scalar() or 0.0)
            total_remaining = float(q_pay.filter(db_mod.Payment.is_paid == False).scalar() or 0.0)
            total_payouts = float(q_win.scalar() or 0.0)
            total_expenses = float(q_exp.scalar() or 0.0)
            net_cash = total_collected - total_payouts - total_expenses

            rows_data = [
                ("إجمالي الأقساط المسجلة (المتوقع)", total_expected),
                ("إجمالي المبالغ المحصّلة (الإيرادات)", total_collected),
                ("إجمالي الجوائز والتسويات المصروفة فعلياً", total_payouts),
                ("إجمالي النفقات التشغيلية (المصاريف)", total_expenses),
                ("صافي السيولة المتاحة (المحصّل − الجوائز − المصاريف)", net_cash),
                ("إجمالي الأقساط غير المسددة (المتأخرات)", total_remaining),
            ]
            company_name = self._get_setting("company_name", "هكبة المليون")
            company_logo_path = self._get_setting("company_logo_path", "")

            if fmt == "pdf":
                file_path, _ = QFileDialog.getSaveFileName(self, "حفظ الملخص المالي العام (PDF)", "overall_financial_summary.pdf", "PDF Files (*.pdf)")
                if not file_path: return
                c = canvas.Canvas(file_path, pagesize=A4); W, H = A4; M = 40
                font_name = register_arabic_font()
                DARK_GREEN = colors.HexColor("#052109"); GOLD = colors.HexColor("#c9a84c")
                draw_pdf_header(
                    c=c, title="الملخص المالي العام", subtitle=f"الموسم: {season_lbl}", page_num=1,
                    W=W, H=H, M=M, font_name=font_name,
                    company_name=company_name,
                    company_legal_name=self._get_setting("company_legal_name", "الاسبوعية"),
                    company_record=self._get_setting("company_commercial_record", ""),
                    company_logo_path=company_logo_path
                )
                y = H - 160; row_h = 28
                c.setFillColor(DARK_GREEN); c.rect(M, y - row_h, W - 2*M, row_h, fill=1, stroke=0)
                c.setFillColor(GOLD); c.setFont(font_name, 11)
                c.drawCentredString(M + 95, y - 18, reshape_text("المبلغ (ر.ي)"))
                c.drawRightString(W - M - 15, y - 18, reshape_text("البيان المالي"))
                y -= row_h
                for idx_f, (lbl, val) in enumerate(rows_data):
                    bg = colors.HexColor("#dcfce7") if idx_f == 4 else (colors.white if idx_f % 2 == 0 else colors.HexColor("#f8fafc"))
                    c.setFillColor(bg); c.setStrokeColor(colors.HexColor("#cbd5e1")); c.setLineWidth(0.5)
                    c.rect(M, y - row_h, W - 2*M, row_h, fill=1, stroke=1)
                    c.setFillColor(DARK_GREEN if idx_f == 4 else colors.black); c.setFont(font_name, 10.5)
                    c.drawCentredString(M + 95, y - 18, f"{val:,.2f}")
                    c.drawRightString(W - M - 15, y - 18, reshape_text(lbl))
                    y -= row_h
                c.save()
                ModernDialog(self, "نجاح", f"تم تصدير التقرير بنجاح إلى:\n{file_path}").exec()
                return

            file_path, _ = QFileDialog.getSaveFileName(self, "حفظ ملخص مالي عام", "overall_financial_summary.xlsx", "Excel Files (*.xlsx)")
            if not file_path: return
            df = pd.DataFrame(rows_data, columns=["البيان", "المبلغ (ر.ي)"])

            with pd.ExcelWriter(file_path, engine='xlsxwriter') as writer:
                df.to_excel(writer, sheet_name='ملخص مالي', index=False, startrow=8)
                workbook = writer.book
                worksheet = writer.sheets['ملخص مالي']
                setup_excel_header(
                    workbook=workbook, worksheet=worksheet, df=df,
                    title="الملخص المالي العام", subtitle=f"الموسم: {season_lbl}",
                    company_name=company_name, company_logo_path=company_logo_path,
                    start_row=8
                )
            ModernDialog(self, "نجاح", f"تم تصدير التقرير بنجاح إلى:\n{file_path}").exec()
        except Exception as e:
            ModernDialog(self, "خطأ", str(e)).exec()
    def generate_excluded_subscribers_report(self, fmt="excel"):
        """تصدير تقرير قائمة المشتركين المستبعدين للموسم المحدد بصيغة Excel أو PDF."""
        try:
            self.db.expire_all()
            season_id = self._get_reports_season_id()
            season_lbl = self._get_reports_season_label(season_id)

            q_ex = self.db.query(db_mod.Subscriber).filter(
                func.lower(db_mod.Subscriber.status) == "excluded"
            )
            if season_id and season_id != -1:
                q_ex = q_ex.filter(db_mod.Subscriber.season_id == season_id)

            ex_subs = q_ex.order_by(
                db_mod.Subscriber.category,
                db_mod.Subscriber.subscriber_number,
                db_mod.Subscriber.name
            ).all()

            if not ex_subs:
                ModernDialog(self, "تنبيه", f"لا يوجد مشتركون مستبعدون في ({season_lbl}).").exec()
                return

            ex_ids = [s.id for s in ex_subs]
            paid_map = dict(
                self.db.query(db_mod.Payment.subscriber_id, func.coalesce(func.sum(db_mod.Payment.amount), 0.0))
                .filter(db_mod.Payment.subscriber_id.in_(ex_ids), db_mod.Payment.is_paid == True)
                .group_by(db_mod.Payment.subscriber_id).all()
            )
            unpaid_map = dict(
                self.db.query(db_mod.Payment.subscriber_id, func.coalesce(func.sum(db_mod.Payment.amount), 0.0))
                .filter(db_mod.Payment.subscriber_id.in_(ex_ids), db_mod.Payment.is_paid == False)
                .group_by(db_mod.Payment.subscriber_id).all()
            )

            cols = [
                "م", "رقم الحساب", "الاسم", "رقم الهاتف", "الفئة / المجموعة",
                "تاريخ الاستبعاد", "سبب الاستبعاد", "إجمالي المدفوع (ر.ي)", "غير المسدد (ر.ي)"
            ]
            rows = []
            for idx, s in enumerate(ex_subs, 1):
                ex_dt = getattr(s, "excluded_at", None)
                ex_date_str = ex_dt.strftime("%Y-%m-%d") if isinstance(ex_dt, datetime.datetime) else "—"
                rows.append({
                    "م": idx,
                    "رقم الحساب": s.subscriber_number or "-",
                    "الاسم": s.name or "-",
                    "رقم الهاتف": s.phone or "-",
                    "الفئة / المجموعة": s.category or "-",
                    "تاريخ الاستبعاد": ex_date_str,
                    "سبب الاستبعاد": (getattr(s, "exclusion_reason", None) or "—").strip(),
                    "إجمالي المدفوع (ر.ي)": float(paid_map.get(s.id, 0.0) or 0.0),
                    "غير المسدد (ر.ي)": float(unpaid_map.get(s.id, 0.0) or 0.0),
                })

            company_name = self._get_setting("company_name", "هكبة المليون")
            company_logo_path = self._get_setting("company_logo_path", "")

            if fmt == "excel":
                file_path, _ = QFileDialog.getSaveFileName(
                    self, "حفظ تقرير المشتركين المستبعدين",
                    "excluded_subscribers_report.xlsx", "Excel Files (*.xlsx)"
                )
                if not file_path:
                    return
                df = pd.DataFrame(rows, columns=cols)
                with pd.ExcelWriter(file_path, engine='xlsxwriter') as writer:
                    df.to_excel(writer, sheet_name='المشتركون المستبعدون', index=False, startrow=8)
                    wb = writer.book
                    ws = writer.sheets['المشتركون المستبعدون']
                    setup_excel_header(
                        workbook=wb, worksheet=ws, df=df,
                        title="تقرير قائمة المشتركين المستبعدين",
                        subtitle=f"الموسم: {season_lbl} | إجمالي المستبعدين: {len(rows)}",
                        company_name=company_name, company_logo_path=company_logo_path,
                        start_row=8
                    )
                    tot_fmt = wb.add_format({'bold': True, 'bg_color': '#fef3c7', 'border': 1, 'num_format': '#,##0.00', 'align': 'center'})
                    tot_lbl = wb.add_format({'bold': True, 'bg_color': '#fef3c7', 'border': 1, 'align': 'right'})
                    tr = len(df) + 9
                    ws.write(tr, 0, "الإجمالي الكلي:", tot_lbl)
                    ws.write(tr, 7, float(df["إجمالي المدفوع (ر.ي)"].sum()), tot_fmt)
                    ws.write(tr, 8, float(df["غير المسدد (ر.ي)"].sum()), tot_fmt)
                ModernDialog(self, "نجاح", f"تم تصدير التقرير بنجاح إلى:\n{file_path}").exec()
            else:
                file_path, _ = QFileDialog.getSaveFileName(
                    self, "حفظ تقرير المشتركين المستبعدين (PDF)",
                    "excluded_subscribers_report.pdf", "PDF Files (*.pdf)"
                )
                if not file_path:
                    return
                c = canvas.Canvas(file_path, pagesize=A4)
                W, H = A4
                M = 28
                font_name = register_arabic_font()
                DARK_GREEN = colors.HexColor("#052109")
                GOLD = colors.HexColor("#c9a84c")
                ROW_ALT = colors.HexColor("#f8fafc")
                BORDER_CLR = colors.HexColor("#cbd5e1")
                company_legal_name = self._get_setting("company_legal_name", "الاسبوعية")
                company_record = self._get_setting("company_commercial_record", "")

                page_num = 1
                def _hdr_ex(pno):
                    draw_pdf_header(
                        c=c, title="تقرير قائمة المشتركين المستبعدين",
                        subtitle=f"الموسم: {season_lbl} | إجمالي المستبعدين: {len(rows)}",
                        page_num=pno, W=W, H=H, M=M, font_name=font_name,
                        company_name=company_name, company_legal_name=company_legal_name,
                        company_record=company_record, company_logo_path=company_logo_path
                    )
                    yy = H - 150
                    c.setFillColor(DARK_GREEN); c.rect(M, yy - 22, W - 2*M, 22, fill=1, stroke=0)
                    c.setFillColor(GOLD); c.setFont(font_name, 8)
                    hdrs = ["سبب الاستبعاد", "تاريخ الاستبعاد", "المدفوع", "الفئة", "الهاتف", "الاسم", "الحساب"]
                    xs = [M + 55, M + 135, M + 200, M + 265, M + 340, M + 445, W - M - 25]
                    for hx, htxt in zip(xs, hdrs):
                        c.drawCentredString(hx, yy - 15, reshape_text(htxt))
                    return yy - 22, xs

                y, xs = _hdr_ex(page_num)
                tot_paid = 0.0
                for idx, r in enumerate(rows):
                    if y < M + 45:
                        c.showPage()
                        page_num += 1
                        y, xs = _hdr_ex(page_num)
                    if idx % 2 == 1:
                        c.setFillColor(ROW_ALT)
                        c.rect(M, y - 20, W - 2*M, 20, fill=1, stroke=0)
                    c.setStrokeColor(BORDER_CLR)
                    c.setLineWidth(0.3)
                    c.line(M, y - 20, W - M, y - 20)

                    c.setFillColor(colors.HexColor("#1e293b"))
                    c.setFont(font_name, 7.5)
                    vals = [
                        str(r["سبب الاستبعاد"])[:20],
                        str(r["تاريخ الاستبعاد"]),
                        f"{r['إجمالي المدفوع (ر.ي)']:,.0f}",
                        str(r["الفئة / المجموعة"])[:16],
                        str(r["رقم الهاتف"]),
                        str(r["الاسم"])[:24],
                        str(r["رقم الحساب"]),
                    ]
                    for vx, vtxt in zip(xs, vals):
                        c.drawCentredString(vx, y - 14, reshape_text(vtxt))
                    tot_paid += r["إجمالي المدفوع (ر.ي)"]
                    y -= 20

                if y >= M + 30:
                    c.setFillColor(DARK_GREEN); c.rect(M, y - 24, W - 2*M, 24, fill=1, stroke=0)
                    c.setFillColor(GOLD); c.setFont(font_name, 9)
                    c.drawCentredString(W / 2, y - 16, reshape_text(f"إجمالي المستبعدين: {len(rows)}   |   إجمالي المبالغ المسددة منهم: {tot_paid:,.0f} ر.ي"))

                c.save()
                ModernDialog(self, "نجاح", f"تم تصدير التقرير بنجاح إلى:\n{file_path}").exec()
        except Exception as e:
            ModernDialog(self, "خطأ", f"حدث خطأ أثناء تصدير تقرير المستبعدين: {e}").exec()

    def generate_subscriber_contact_list_report(self, fmt):
        """توليد تقرير قائمة المشتركين مفلتراً بحسب الموسم والفئة والمجموعة المختارة بصيغة Excel أو PDF."""
        try:
            query = self.db.query(db_mod.Subscriber).filter(
                (db_mod.Subscriber.status == None) | (func.lower(db_mod.Subscriber.status) != "rejected")
            )

            # 1. فلتر الموسم
            season_id = self.rep_contact_season.currentData() if hasattr(self, 'rep_contact_season') else None
            season_text = self.rep_contact_season.currentText() if hasattr(self, 'rep_contact_season') else "الكل"
            if season_id:
                query = query.filter(db_mod.Subscriber.season_id == season_id)

            # 2. فلتر الفئة
            cat_val = self.rep_contact_category.currentData() if hasattr(self, 'rep_contact_category') else None
            cat_text = self.rep_contact_category.currentText() if hasattr(self, 'rep_contact_category') else "الكل"
            if cat_val:
                query = query.filter(db_mod.Subscriber.category.ilike(f"%{cat_val}%"))

            # 3. فلتر المجموعة
            grp_val = self.rep_contact_group.currentData() if hasattr(self, 'rep_contact_group') else None
            grp_text = self.rep_contact_group.currentText() if hasattr(self, 'rep_contact_group') else "الكل"
            if grp_val:
                if grp_val == "المجموعة 1 (الأساسية)":
                    query = query.filter(
                        (~db_mod.Subscriber.category.ilike("%المجموعة %")) |
                        (db_mod.Subscriber.category.ilike("%المجموعة 1%"))
                    )
                else:
                    query = query.filter(db_mod.Subscriber.category.ilike(f"%{grp_val}%"))

            subs = query.order_by(
                db_mod.Subscriber.category,
                db_mod.Subscriber.subscriber_number,
                db_mod.Subscriber.name
            ).all()

            if not subs:
                ModernDialog(self, "تنبيه", "لا يوجد مشتركون مطابقون لخيارات التصفية المحددة.").exec()
                return

            seasons_map = {s.id: s.name for s in self.db.query(db_mod.Season).all()}
            status_trans = {
                "accepted": "مقبول",
                "pending": "قيد المراجعة",
                "rejected": "مرفوض",
                "excluded": "مستبعد",
                "late": "متأخر",
                "suspended": "موقوف"
            }

            data = []
            for i, s in enumerate(subs, 1):
                s_name = s.name or ""
                s_phone = s.phone or ""
                s_num = s.subscriber_number or ""
                s_cat = s.category or ""
                s_season = s.season.name if s.season else (seasons_map.get(s.season_id, "") or "")
                s_status = status_trans.get(s.status, s.status or "مقبول")

                data.append({
                    "م": i,
                    "الاسم": s_name,
                    "رقم الهاتف": s_phone,
                    "رقم الحساب": s_num,
                    "الفئة / المجموعة": s_cat,
                    "الموسم": s_season,
                    "الحالة": s_status
                })

            df = pd.DataFrame(data)

            # تجهيز نص العنوان الفرعي الموضح للفلاتر
            sub_parts = []
            if season_text and "الكل" not in season_text:
                sub_parts.append(f"الموسم: {season_text}")
            if cat_text and "الكل" not in cat_text:
                sub_parts.append(f"الفئة: {cat_text}")
            if grp_text and "الكل" not in grp_text:
                sub_parts.append(f"المجموعة: {grp_text}")
            sub_parts.append(f"إجمالي المشتركين: {len(subs)}")
            subtitle_str = " | ".join(sub_parts)

            if fmt == "excel":
                file_path, _ = QFileDialog.getSaveFileName(self, "حفظ قائمة المشتركين (Excel)", "subscriber_contact_list.xlsx", "Excel Files (*.xlsx)")
                if not file_path:
                    return
                with pd.ExcelWriter(file_path, engine='xlsxwriter') as writer:
                    df.to_excel(writer, sheet_name='المشتركون', index=False, startrow=8)
                    workbook = writer.book
                    worksheet = writer.sheets['المشتركون']
                    
                    company_name = self._get_setting("company_name", "هكبة المليون")
                    company_logo_path = self._get_setting("company_logo_path", "")

                    setup_excel_header(
                        workbook=workbook, worksheet=worksheet, df=df,
                        title="قائمة المشتركين", subtitle=subtitle_str,
                        company_name=company_name, company_logo_path=company_logo_path,
                        start_row=8
                    )
                ModernDialog(self, "نجاح", f"تم تصدير التقرير بنجاح إلى:\n{file_path}").exec()
            else: # PDF
                file_path, _ = QFileDialog.getSaveFileName(self, "حفظ قائمة المشتركين (PDF)", "subscriber_contact_list.pdf", "PDF Files (*.pdf)")
                if not file_path:
                    return
                c = canvas.Canvas(file_path, pagesize=A4)
                width, height = A4
                M = 36
                font_name = register_arabic_font()

                GOLD       = colors.HexColor("#c9a84c")
                DARK_GREEN = colors.HexColor("#052109")
                BORDER_CLR = colors.HexColor("#c8e6c9")
                ROW_EVEN   = colors.white
                ROW_ALT    = colors.HexColor("#f1f8f1")

                company_name = self._get_setting("company_name", "هكبة المليون")
                company_legal_name = self._get_setting("company_legal_name", "الاسبوعية")
                company_record = self._get_setting("company_commercial_record", "")
                company_logo_path = self._get_setting("company_logo_path", "")

                ROW_H = 19
                headers = ["م", "الاسم", "الهاتف", "رقم الحساب", "الفئة / المجموعة"]
                col_x = [M + 6, M + 40, M + 210, M + 310, M + 395]

                def draw_contact_tbl_header(cv, y_pos):
                    cv.setFillColor(DARK_GREEN)
                    cv.rect(M, y_pos - ROW_H, width - 2*M, ROW_H, fill=1, stroke=0)
                    cv.setFillColor(GOLD)
                    cv.setFont(font_name, 9)
                    for i, h in enumerate(headers):
                        cv.drawString(col_x[i], y_pos - 13, reshape_text(h))
                    return y_pos - ROW_H

                page_num = 1
                draw_pdf_header(
                    c=c, title="قائمة المشتركين", subtitle=subtitle_str, page_num=page_num,
                    W=width, H=height, M=M, font_name=font_name,
                    company_name=company_name, company_legal_name=company_legal_name,
                    company_record=company_record, company_logo_path=company_logo_path
                )
                
                y = height - 152
                y = draw_contact_tbl_header(c, y)

                for idx, item in enumerate(data):
                    if y < M + 45:
                        c.showPage()
                        page_num += 1
                        draw_pdf_header(
                            c=c, title="قائمة المشتركين", subtitle=subtitle_str, page_num=page_num,
                            W=width, H=height, M=M, font_name=font_name,
                            company_name=company_name, company_legal_name=company_legal_name,
                            company_record=company_record, company_logo_path=company_logo_path
                        )
                        y = height - 152
                        y = draw_contact_tbl_header(c, y)

                    row_color = ROW_EVEN if idx % 2 == 0 else ROW_ALT
                    c.setFillColor(row_color)
                    c.setStrokeColor(BORDER_CLR)
                    c.setLineWidth(0.3)
                    c.rect(M, y - ROW_H, width - 2*M, ROW_H, fill=1, stroke=1)

                    c.setFillColor(colors.black)
                    c.setFont(font_name, 8.5)
                    c.drawString(col_x[0], y - 13, str(item["م"]))
                    c.drawString(col_x[1], y - 13, reshape_text(str(item["الاسم"])[:32]))
                    c.drawString(col_x[2], y - 13, reshape_text(str(item["رقم الهاتف"])))
                    c.drawString(col_x[3], y - 13, reshape_text(str(item["رقم الحساب"])))
                    c.drawString(col_x[4], y - 13, reshape_text(str(item["الفئة / المجموعة"])[:22]))
                    y -= ROW_H
                c.save()

                ModernDialog(self, "نجاح", f"تم تصدير التقرير بنجاح إلى:\n{file_path}").exec()
        except Exception as e:
            ModernDialog(self, "خطأ", str(e)).exec()
    def generate_expense_summary_report(self):
        """تصدير تقرير المصاريف التشغيلية للموسم النشط مع فلترة التاريخ والتصنيف."""
        try:
            start_date = datetime.datetime.combine(self.exp_rep_date_start.date().toPyDate(), datetime.time.min)
            end_date = datetime.datetime.combine(self.exp_rep_date_end.date().toPyDate(), datetime.time.max)
            expense_category = self.exp_rep_exp_cat_filter.currentText()
            season_id = self._get_reports_season_id()
            season_lbl = self._get_reports_season_label(season_id)

            query = self.db.query(db_mod.Expense).filter(db_mod.Expense.date.between(start_date, end_date))
            if season_id and season_id != -1:
                query = query.filter(db_mod.Expense.season_id == season_id)

            if expense_category != "الكل":
                query = query.filter(db_mod.Expense.category == expense_category)
            
            expenses = query.order_by(db_mod.Expense.date.desc()).all()
            
            data = []
            for e in expenses:
                data.append({
                    "البيان / الوصف": e.title,
                    "المبلغ (ر.ي)": float(e.amount or 0.0),
                    "التصنيف": e.category or "-",
                    "التاريخ والوقت": e.date.strftime("%Y-%m-%d %H:%M") if e.date else "-",
                    "الملاحظات": e.note or "-"
                })
            
            cols = ["البيان / الوصف", "المبلغ (ر.ي)", "التصنيف", "التاريخ والوقت", "الملاحظات"]
            df = pd.DataFrame(data, columns=cols)
            file_path, _ = QFileDialog.getSaveFileName(self, "حفظ تقرير المصاريف", "detailed_expenses_report.xlsx", "Excel Files (*.xlsx)")
            if not file_path: return
            
            with pd.ExcelWriter(file_path, engine='xlsxwriter') as writer:
                df.to_excel(writer, sheet_name='المصاريف', index=False, startrow=8)
                workbook = writer.book
                worksheet = writer.sheets['المصاريف']
                
                company_name = self._get_setting("company_name", "هكبة المليون")
                company_logo_path = self._get_setting("company_logo_path", "")

                subtitle = f"الموسم: {season_lbl} | من: {start_date.strftime('%Y-%m-%d')} إلى: {end_date.strftime('%Y-%m-%d')}"
                if expense_category != "الكل": subtitle += f" | التصنيف: {expense_category}"

                setup_excel_header(
                    workbook=workbook, worksheet=worksheet, df=df,
                    title="تقرير المصاريف", subtitle=subtitle,
                    company_name=company_name, company_logo_path=company_logo_path,
                    start_row=8
                )
                
                tot_fmt = workbook.add_format({'bold': True, 'bg_color': '#fee2e2', 'border': 1, 'num_format': '#,##0.00', 'align': 'center'})
                tot_lbl = workbook.add_format({'bold': True, 'bg_color': '#fee2e2', 'border': 1, 'align': 'right'})
                total_amount = float(df["المبلغ (ر.ي)"].sum()) if not df.empty else 0.0
                worksheet.write(len(df) + 9, 0, "الإجمالي الكلي:", tot_lbl)
                worksheet.write(len(df) + 9, 1, total_amount, tot_fmt)

            ModernDialog(self, "نجاح", f"تم تصدير التقرير بنجاح إلى:\n{file_path}").exec()
        except Exception as e:
            ModernDialog(self, "خطأ", str(e)).exec()
    def upload_new_report(self):
        file_path, _ = QFileDialog.getOpenFileName(self, "اختر التقرير للرفع", "", "All Files (*);;PDF Files (*.pdf);;Excel Files (*.xlsx *.xls)")
        if file_path:
            try:
                if getattr(sys, 'frozen', False):
                    base_dir = os.path.dirname(sys.executable)
                else:
                    base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
                upload_dir = os.path.join(base_dir, "uploaded_reports")
                if not os.path.exists(upload_dir): os.makedirs(upload_dir)
                
                filename = os.path.basename(file_path)
                dest_path = os.path.join(upload_dir, filename)
                
                # Check for duplicates
                if os.path.exists(dest_path):
                    if not ModernDialog(self, "تنبيه", "هذا الملف موجود بالفعل، هل تريد استبداله؟", is_confirm=True).exec():
                        return
                
                shutil.copy2(file_path, dest_path)
                self.refresh_uploaded_reports()
                ModernDialog(self, "نجاح", f"تم رفع الملف {filename} بنجاح").exec()
            except PermissionError: ModernDialog(self, "خطأ", "الملف مفتوح حالياً في برنامج آخر (مثل Excel أو Acrobat) أو لا توجد صلاحيات للكتابة. يرجى إغلاق الملف أولاً ثم إعادة المحاولة.").exec()
            except Exception as e: ModernDialog(self, "خطأ", f"فشل الرفع: {e}").exec()
    def refresh_uploaded_reports(self):
        self.list_uploaded_reports.clear()
        if getattr(sys, 'frozen', False):
            base_dir = os.path.dirname(sys.executable)
        else:
            base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        upload_dir = os.path.join(base_dir, "uploaded_reports")
        if os.path.exists(upload_dir):
            files = os.listdir(upload_dir)
            for f in files:
                try:
                    file_path = os.path.join(upload_dir, f)
                    stat = os.stat(file_path)
                    upload_time = datetime.datetime.fromtimestamp(stat.st_mtime).strftime('%Y-%m-%d %H:%M')
                    size_kb = stat.st_size / 1024
                    display_text = f"{f}  |  (تاريخ الرفع: {upload_time}, الحجم: {size_kb:.1f} KB)"
                    it = QListWidgetItem(QIcon.fromTheme("document-new"), display_text)
                    it.setData(Qt.ItemDataRole.UserRole, f)
                    self.list_uploaded_reports.addItem(it)
                except Exception:
                    it = QListWidgetItem(QIcon.fromTheme("document-new"), f)
                    it.setData(Qt.ItemDataRole.UserRole, f)
                    self.list_uploaded_reports.addItem(it)
    def open_uploaded_file(self, filename):
        # If a full display text was passed (e.g. "name  |  (meta)"), extract the real filename
        if isinstance(filename, str) and "  |" in filename:
            filename = filename.split("  |")[0].strip()
        if getattr(sys, 'frozen', False):
            base_dir = os.path.dirname(sys.executable)
        else:
            base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        file_path = os.path.abspath(os.path.join(base_dir, "uploaded_reports", filename))
        # التحقق من وجود الملف قبل محاولة فتحه
        if os.path.isfile(file_path):
            try:
                if sys.platform == "win32": os.startfile(file_path)
                else: subprocess.run(["open", file_path] if sys.platform == "darwin" else ["xdg-open", file_path])
            except Exception as e: ModernDialog(self, "خطأ", f"فشل فتح الملف: {e}").exec()
        else:
            ModernDialog(self, "تنبيه", f"الملف '{filename}' غير موجود أو تم حذفه.").exec()
            self.refresh_uploaded_reports()
    def show_upload_context_menu(self, pos):
        item = self.list_uploaded_reports.itemAt(pos)
        if not item: return
        
        filename = item.data(Qt.ItemDataRole.UserRole) or item.text().split("  |")[0].strip()
        menu = QMenu(self)
        
        act_open = QAction("فتح الملف", self)
        act_open.triggered.connect(lambda: self.open_uploaded_file(filename))
        
        act_del = QAction("حذف الملف", self)
        act_del.triggered.connect(lambda: self.delete_uploaded_file(filename))
        
        menu.addAction(act_open)
        menu.addAction(act_del)
        menu.exec(QCursor.pos())
    def delete_uploaded_file(self, filename):
        if ModernDialog(self, "تأكيد", f"هل أنت متأكد من حذف الملف {filename} نهائياً؟", is_confirm=True).exec():
            try:
                if getattr(sys, 'frozen', False):
                    base_dir = os.path.dirname(sys.executable)
                else:
                    base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
                file_to_delete = os.path.join(base_dir, "uploaded_reports", filename)
                if os.path.exists(file_to_delete):
                    os.remove(file_to_delete)
                self.refresh_uploaded_reports()
            except Exception as e: ModernDialog(self, "خطأ", str(e)).exec()
            
    def generate_staff_report(self):
        """تقرير تحصيلات وعُهد الموظفين للموسم النشط شاملاً التسليم الجزئي والمتبقي في العهدة."""
        try:
            start_date = datetime.datetime.combine(self.rep_staff_date_start.date().toPyDate(), datetime.time.min)
            end_date = datetime.datetime.combine(self.rep_staff_date_end.date().toPyDate(), datetime.time.max)
            staff_id = self.rep_staff_cb.currentData()
            season_id = self._get_reports_season_id()
            season_lbl = self._get_reports_season_label(season_id)

            query = self.db.query(db_mod.Payment).join(
                db_mod.Subscriber, db_mod.Payment.subscriber_id == db_mod.Subscriber.id
            ).filter(
                db_mod.Payment.paid_date.between(start_date, end_date),
                db_mod.Payment.is_paid == True
            )
            if season_id and season_id != -1:
                query = query.filter(db_mod.Subscriber.season_id == season_id)
            if staff_id:
                query = query.filter(db_mod.Payment.staff_id == staff_id)
            
            payments = query.order_by(db_mod.Payment.paid_date.desc()).all()
            
            all_staff_ids = list({p.staff_id for p in payments if p.staff_id})
            all_sub_ids = list({p.subscriber_id for p in payments if p.subscriber_id})
            staff_map = {s.id: s for s in self.db.query(db_mod.Staff).filter(db_mod.Staff.id.in_(all_staff_ids)).all()} if all_staff_ids else {}
            sub_map = {s.id: s for s in self.db.query(db_mod.Subscriber).filter(db_mod.Subscriber.id.in_(all_sub_ids)).all()} if all_sub_ids else {}

            data = []
            for p in payments:
                staff = staff_map.get(p.staff_id)
                sub = sub_map.get(p.subscriber_id)
                amt = float(p.amount or 0.0)
                if p.is_staff_settled:
                    settled = amt
                else:
                    settled = min(amt, max(0.0, float(getattr(p, "staff_settled_amount", 0.0) or 0.0)))
                remaining = max(0.0, amt - settled)
                if remaining <= 0.01:
                    st_txt = "مسلّم بالكامل ✅"
                elif settled > 0.01:
                    st_txt = "تسليم جزئي 🟡"
                else:
                    st_txt = "غير مسلّم ⏳"
                
                data.append({
                    "الموظف المحصل": staff.name if staff else "الإدارة / غير محدد",
                    "المشترك": sub.name if sub else "غير محدد",
                    "الفئة": (sub.category if sub else "-"),
                    "الدورة / القسط": f"د{p.cycle_number or 1} / ق{p.installment_number or '-'}",
                    "المبلغ المحصّل (ر.ي)": amt,
                    "المسلّم للإدارة (ر.ي)": settled,
                    "المتبقي في العهدة (ر.ي)": remaining,
                    "تاريخ التحصيل": p.paid_date.strftime("%Y-%m-%d %H:%M") if p.paid_date else "-",
                    "حالة التسليم": st_txt,
                })
            
            cols = [
                "الموظف المحصل", "المشترك", "الفئة", "الدورة / القسط",
                "المبلغ المحصّل (ر.ي)", "المسلّم للإدارة (ر.ي)", "المتبقي في العهدة (ر.ي)",
                "تاريخ التحصيل", "حالة التسليم"
            ]
            df = pd.DataFrame(data, columns=cols)
            file_path, _ = QFileDialog.getSaveFileName(self, "حفظ تقرير الموظفين", "staff_report.xlsx", "Excel Files (*.xlsx)")
            if not file_path: return
            
            with pd.ExcelWriter(file_path, engine='xlsxwriter') as writer:
                df.to_excel(writer, sheet_name='تحصيلات الموظفين', index=False, startrow=8)
                workbook = writer.book
                worksheet = writer.sheets['تحصيلات الموظفين']

                company_name = self._get_setting("company_name", "هكبة المليون")
                company_logo_path = self._get_setting("company_logo_path", "")

                setup_excel_header(
                    workbook=workbook, worksheet=worksheet, df=df,
                    title="تقرير تحصيلات وعُهد الموظفين",
                    subtitle=f"الموسم: {season_lbl} | الفترة: {start_date.strftime('%Y-%m-%d')} إلى {end_date.strftime('%Y-%m-%d')}",
                    company_name=company_name, company_logo_path=company_logo_path,
                    start_row=8
                )
                
                tot_fmt = workbook.add_format({'bold': True, 'bg_color': '#e0f2fe', 'border': 1, 'num_format': '#,##0.00', 'align': 'center'})
                tot_lbl = workbook.add_format({'bold': True, 'bg_color': '#e0f2fe', 'border': 1, 'align': 'right'})
                tr = len(df) + 9
                worksheet.write(tr, 0, "الإجمالي الكلي:", tot_lbl)
                worksheet.write(tr, 4, float(df["المبلغ المحصّل (ر.ي)"].sum()) if not df.empty else 0.0, tot_fmt)
                worksheet.write(tr, 5, float(df["المسلّم للإدارة (ر.ي)"].sum()) if not df.empty else 0.0, tot_fmt)
                worksheet.write(tr, 6, float(df["المتبقي في العهدة (ر.ي)"].sum()) if not df.empty else 0.0, tot_fmt)

            ModernDialog(self, "نجاح", f"تم تصدير التقرير بنجاح إلى:\n{file_path}").exec()
        except Exception as e:
            ModernDialog(self, "خطأ", str(e)).exec()

    def on_qual_category_changed(self):
        """Update cycle numbers dynamically based on the selected category."""
        if not hasattr(self, 'rep_qual_cycle') or not hasattr(self, 'rep_qual_category'):
            return

        sel_cat_name = self.rep_qual_category.currentData()

        self.rep_qual_cycle.blockSignals(True)
        self.rep_qual_cycle.clear()
        self.rep_qual_cycle.addItem("الدورة الحالية (تلقائي)", "auto")

        if sel_cat_name:
            # Load cycles for the specific selected category
            cat_obj = self.db.query(db_mod.Category).filter(db_mod.Category.name == sel_cat_name).first()
            max_cycles = cat_obj.max_cycles if (cat_obj and cat_obj.max_cycles) else 10
            for cyc in range(1, max_cycles + 1):
                self.rep_qual_cycle.addItem(f"الدورة رقم {cyc}", cyc)
        else:
            # All categories: show union of all cycles (max of all max_cycles)
            all_cats = self.db.query(db_mod.Category).all()
            if all_cats:
                max_cycles = max((c.max_cycles or 10) for c in all_cats)
            else:
                max_cycles = 10
            for cyc in range(1, max_cycles + 1):
                self.rep_qual_cycle.addItem(f"الدورة رقم {cyc}", cyc)

        self.rep_qual_cycle.blockSignals(False)
        self.refresh_qualified_draw_table()


    def get_qualified_subscribers_list(self, db=None):
        active_db = db or self.db
        sel_draw = self.rep_qual_draw_type.currentText() if hasattr(self, 'rep_qual_draw_type') else "الكل"
        sel_cat = self.rep_qual_category.currentData() if hasattr(self, 'rep_qual_category') else None
        sel_cycle = self.rep_qual_cycle.currentData() if hasattr(self, 'rep_qual_cycle') else "auto"
        search_txt = self.rep_qual_search.text().strip().lower() if hasattr(self, 'rep_qual_search') else ""
        
        season_id = self._get_reports_season_id()
        query = active_db.query(db_mod.Subscriber).filter(db_mod.Subscriber.status == "accepted")
        if season_id and season_id != -1:
            query = query.filter(db_mod.Subscriber.season_id == season_id)
        if sel_cat:
            query = query.filter(db_mod.Subscriber.category == sel_cat)
            
        all_subs = query.all()
        if not all_subs:
            return []

        today = datetime.datetime.now()
        today_date = today.date()
        sub_ids = [s.id for s in all_subs]

        # 1. جلب الحالات المالية دفعة واحدة
        fin_status_map = db_mod.calculate_financial_status_batch(all_subs, active_db)

        # 2. جلب جميع فئات الموسم النشط كقاموس في الذاكرة
        q_cats_m = active_db.query(db_mod.Category)
        if season_id and season_id != -1:
            q_cats_m = q_cats_m.filter(db_mod.Category.season_id == season_id)
        cats_map = {c.name: c for c in q_cats_m.all()}

        # 3. جلب أرقام الفائزين بالقرعة الأسبوعية ضمن الموسم النشط
        q_win_m = active_db.query(db_mod.Winner.subscriber_number).filter(
            db_mod.Winner.draw_type.contains("القرعة الاسبوعية")
        )
        if season_id and season_id != -1:
            q_win_m = q_win_m.filter(db_mod.Winner.season_id == season_id)
        winners_set = set(w[0] for w in q_win_m.all())

        # 4. جلب الدورات الحالية دفعة واحدة
        if sel_cycle != "auto" and isinstance(sel_cycle, int):
            active_cycles = {sid: sel_cycle for sid in sub_ids}
        else:
            try:
                active_cycles = dict(
                    active_db.query(db_mod.Payment.subscriber_id, func.max(db_mod.Payment.cycle_number))
                    .filter(db_mod.Payment.subscriber_id.in_(sub_ids), db_mod.Payment.due_date <= today)
                    .group_by(db_mod.Payment.subscriber_id)
                    .all()
                )
            except Exception:
                active_cycles = {}

        # 5. جلب أقساط هؤلاء المشتركين فقط للدورات المحددة لتسريع الاستعلام
        needed_cycles = set(active_cycles.values()) if active_cycles else {1}
        payments_data = active_db.query(
            db_mod.Payment.subscriber_id,
            db_mod.Payment.cycle_number,
            db_mod.Payment.amount,
            db_mod.Payment.due_date,
            db_mod.Payment.paid_date,
            db_mod.Payment.is_paid
        ).filter(
            db_mod.Payment.subscriber_id.in_(sub_ids),
            db_mod.Payment.cycle_number.in_(needed_cycles)
        ).all()

        payments_by_sub = {}
        for p in payments_data:
            payments_by_sub.setdefault(p[0], []).append(p)

        setting_inc = active_db.query(db_mod.Setting).filter(db_mod.Setting.key == "incentive_max_late_installments").first()
        max_late_allowed = int(setting_inc.value) if (setting_inc and setting_inc.value and str(setting_inc.value).isdigit()) else 1
        
        result = []
        for sub in all_subs:
            sub_name = sub.name or "غير محدد"
            sub_phone = sub.phone or "-"
            sub_cat = sub.category or "-"
            sub_num = sub.subscriber_number or "-"
            
            if search_txt:
                match = (search_txt in sub_name.lower()) or (search_txt in sub_phone.lower()) or (search_txt in sub_num.lower())
                if not match:
                    continue
                    
            fin_status = fin_status_map.get(sub.id, "committed")
            is_disciplined = (fin_status not in ["late", "suspended"])
            
            target_cycle = active_cycles.get(sub.id, 1)
            all_s_p = payments_by_sub.get(sub.id, [])
            payments = [p for p in all_s_p if p[1] == target_cycle]
            
            cat_obj = cats_map.get(sub.category)
            max_inst = cat_obj.max_installments if cat_obj else 12
            cat_amount = cat_obj.amount if cat_obj else 0.0
            
            total_expected_cycle = cat_amount * max_inst
            total_paid_cycle = sum(p[2] for p in payments if p[5]) if payments else 0.0
            pay_ratio = (total_paid_cycle / total_expected_cycle * 100) if total_expected_cycle > 0 else 0.0
            
            is_cycle_finished = (total_paid_cycle >= total_expected_cycle - 0.01) and (all(p[5] for p in payments) if payments else False)
            last_p_date = max([p[3] for p in payments if p[3]], default=today) if payments else today
            is_date_reached = (today >= last_p_date)
            
            is_incentive = True
            has_paid_something = False
            late_count = 0
            for p in payments:
                if not p[3]:
                    continue
                p_due = p[3].date()
                is_p = p[5]
                p_paid = p[4].date() if p[4] else None
                
                if p_due <= today_date:
                    if not is_p:
                        late_count += 1
                    else:
                        has_paid_something = True
                        if p_paid and p_paid > p_due:
                            late_count += 1
                else:
                    if is_p:
                        has_paid_something = True
                        if p_paid and p_paid > p_due:
                            late_count += 1
                            
            if late_count > max_late_allowed:
                is_incentive = False
                
            won_weekly = sub_num in winners_set
            
            qual_weekly = is_disciplined and is_cycle_finished and is_date_reached and (not won_weekly)
            qual_incentive = is_disciplined and is_incentive and has_paid_something
            qual_grand = is_disciplined and is_cycle_finished and is_date_reached
            
            if sel_draw == "القرعة الاسبوعية":
                is_qualified = qual_weekly
                draw_label = "القرعة الاسبوعية"
            elif sel_draw == "الجائزة التحفيزية":
                is_qualified = qual_incentive
                draw_label = "الجائزة التحفيزية"
            elif sel_draw == "الجائزة الكبرى":
                is_qualified = qual_grand
                draw_label = "الجائزة الكبرى"
            else:
                is_qualified = qual_weekly or qual_incentive or qual_grand
                draw_label = "كل السحوبات"
                
            result.append({
                "sub": sub,
                "sub_id": sub.id,
                "name": sub_name,
                "phone": sub_phone,
                "category": sub_cat,
                "number": sub_num,
                "draw_type": draw_label,
                "cycle": target_cycle,
                "pay_ratio": pay_ratio,
                "total_paid": total_paid_cycle,
                "total_expected": total_expected_cycle,
                "fin_status": fin_status,
                "is_qualified": is_qualified
            })
            
        return result

    def refresh_qualified_draw_table(self):
        try:
            self.db.rollback()
        except Exception:
            pass
        self.db.expire_all()
        
        # إذا كان هناك خيط يعمل حالياً، نجدول إعادة التحميل فور انتهائه لتجنب انهيار QThread
        if hasattr(self, '_qual_draw_loader') and self._qual_draw_loader.isRunning():
            self._qual_reload_pending = True
            return

        self._qual_reload_pending = False

        # إظهار مؤشر تحميل فوري في الجدول لعدم تجميد واجهة البرنامج إطلاقاً
        self.table_rep_draw_qualified.setRowCount(1)
        loading_item = QTableWidgetItem("⏳ جاري فحص وتحديث بيانات المؤهلين للسحب في الخلفية...")
        loading_item.setForeground(QColor("#64748b"))
        self.table_rep_draw_qualified.setItem(0, 0, loading_item)

        self._qual_draw_loader = QualifiedDrawLoader(lambda bg_db: self.get_qualified_subscribers_list(bg_db))
        self._qual_draw_loader.data_ready.connect(self._on_qualified_draw_data_ready)
        self._qual_draw_loader.start()

    def _on_qualified_draw_data_ready(self, all_items):
        if getattr(self, '_qual_reload_pending', False):
            self._qual_reload_pending = False
            self.refresh_qualified_draw_table()
            return
        self._cached_qual_draw_items = all_items
        self._populate_qualified_draw_table(all_items)

    def on_qual_status_filter_changed(self):
        if hasattr(self, '_cached_qual_draw_items') and self._cached_qual_draw_items:
            self._populate_qualified_draw_table(self._cached_qual_draw_items)
        else:
            self.refresh_qualified_draw_table()

    def _populate_qualified_draw_table(self, all_items):
        # Apply qualification status filter
        status_filter = self.rep_qual_status_filter.currentData() if hasattr(self, 'rep_qual_status_filter') else "all"
        if status_filter == "qualified":
            items = [it for it in all_items if it["is_qualified"]]
        elif status_filter == "not_qualified":
            items = [it for it in all_items if not it["is_qualified"]]
        else:
            items = all_items
            
        self.table_rep_draw_qualified.setRowCount(len(items))
        
        for i, item in enumerate(items):
            name_cell = QTableWidgetItem(item["name"])
            sub_id = item.get("sub_id") or (item["sub"].id if item.get("sub") else None)
            name_cell.setData(Qt.ItemDataRole.UserRole, sub_id)
            
            self.table_rep_draw_qualified.setItem(i, 0, name_cell)
            self.table_rep_draw_qualified.setItem(i, 1, QTableWidgetItem(item["phone"]))
            self.table_rep_draw_qualified.setItem(i, 2, QTableWidgetItem(item["category"]))
            self.table_rep_draw_qualified.setItem(i, 3, QTableWidgetItem(item["number"]))
            self.table_rep_draw_qualified.setItem(i, 4, QTableWidgetItem(item["draw_type"]))
            self.table_rep_draw_qualified.setItem(i, 5, QTableWidgetItem(f"دورة {item['cycle']}"))
            self.table_rep_draw_qualified.setItem(i, 6, QTableWidgetItem(f"{item['pay_ratio']:.1f}%"))
            
            fin_st = item["fin_status"]
            fin_lbl = "ملتزم" if fin_st == "committed" else ("بانتظار الدفع" if fin_st == "pending_payment" else ("متأخر" if fin_st == "late" else "موقوف"))
            fin_item = QTableWidgetItem(fin_lbl)
            if fin_st in ["late", "suspended"]:
                fin_item.setForeground(QColor("#ef4444"))
                fin_item.setFont(QFont("Tajawal", 9, QFont.Weight.Bold))
            else:
                fin_item.setForeground(QColor("#16a34a"))
            self.table_rep_draw_qualified.setItem(i, 7, fin_item)
            
            qual_w = QWidget()
            q_lay = QHBoxLayout(qual_w)
            q_lay.setContentsMargins(4, 2, 4, 2)
            q_lbl = QLabel()
            q_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            if item["is_qualified"]:
                q_lbl.setText("🟢 مؤهل للدخول")
                q_lbl.setStyleSheet("background-color: #dcfce7; color: #15803d; font-weight: bold; border-radius: 4px; padding: 4px 8px;")
            else:
                q_lbl.setText("🔴 غير مؤهل")
                q_lbl.setStyleSheet("background-color: #fee2e2; color: #b91c1c; font-weight: bold; border-radius: 4px; padding: 4px 8px;")
            q_lay.addWidget(q_lbl)
            self.table_rep_draw_qualified.setCellWidget(i, 8, qual_w)

    def get_filtered_draw_subscribers_for_export(self):
        """جلب قائمة المشتركين مفلترة بحسب كافة خيارات الواجهة الحالية (نوع السحب، الفئة، الدورة، تصفية الأهلية، والبحث)."""
        all_items = self.get_qualified_subscribers_list()
        status_filter = self.rep_qual_status_filter.currentData() if hasattr(self, 'rep_qual_status_filter') else "all"
        if status_filter == "qualified":
            items = [it for it in all_items if it["is_qualified"]]
        elif status_filter == "not_qualified":
            items = [it for it in all_items if not it["is_qualified"]]
        else:
            items = all_items
        return items, status_filter

    def export_qualified_draw_report(self, fmt):
        try:
            target_items, status_filter = self.get_filtered_draw_subscribers_for_export()
            
            sel_draw = self.rep_qual_draw_type.currentText() if hasattr(self, 'rep_qual_draw_type') else "الكل"
            sel_cat = self.rep_qual_category.currentText() if (hasattr(self, 'rep_qual_category') and self.rep_qual_category.currentData()) else "كل الفئات"
            sel_cycle_text = self.rep_qual_cycle.currentText() if hasattr(self, 'rep_qual_cycle') else "التلقائية"
            
            if status_filter == "qualified":
                status_label = "المؤهلون فقط"
                report_title = f"تقرير المشتركين المؤهلين لدخول السحب ({sel_draw})"
                file_prefix = "qualified_draw_subscribers"
            elif status_filter == "not_qualified":
                status_label = "غير المؤهلين فقط"
                report_title = f"تقرير المشتركين غير المؤهلين لدخول السحب ({sel_draw})"
                file_prefix = "unqualified_draw_subscribers"
            else:
                status_label = "الكل (مؤهلين وغير مؤهلين)"
                report_title = f"تقرير أهلية المشتركين لدخول السحب ({sel_draw})"
                file_prefix = "draw_eligibility_report"
                
            subtitle = f"الفئة: {sel_cat} | الدورة: {sel_cycle_text} | التصفية: {status_label} | إجمالي العدد: {len(target_items)}"
            
            if fmt == "excel":
                default_name = f"{file_prefix}_{datetime.date.today().strftime('%Y%m%d')}.xlsx"
                file_path, _ = QFileDialog.getSaveFileName(self, "حفظ تقرير السحب (Excel)", default_name, "Excel Files (*.xlsx)")
                if not file_path: return
                
                data = []
                for it in target_items:
                    fin_st = it["fin_status"]
                    fin_lbl = "ملتزم" if fin_st == "committed" else ("بانتظار الدفع" if fin_st == "pending_payment" else ("متأخر" if fin_st == "late" else "موقوف"))
                    data.append({
                        "اسم المشترك": it["name"],
                        "رقم الهاتف": it["phone"],
                        "الفئة المالية": it["category"],
                        "رقم الحساب": it["number"],
                        "نوع السحب / الجائزة": it["draw_type"],
                        "رقم الدورة": f"دورة {it['cycle']}",
                        "المبلغ المسدد بالدورة": it["total_paid"],
                        "المبلغ المطلوب بالدورة": it["total_expected"],
                        "نسبة السداد": f"{it['pay_ratio']:.1f}%",
                        "الانضباط المالي": fin_lbl,
                        "حالة الأهلية": "مؤهل للدخول ✓" if it["is_qualified"] else "غير مؤهل ✗"
                    })
                    
                df = pd.DataFrame(data)
                company_name = self._get_setting("company_name", "هكبة المليون")
                company_logo_path = self._get_setting("company_logo_path", "")
                
                with pd.ExcelWriter(file_path, engine='xlsxwriter') as writer:
                    sheet_name = 'كشف السحب'
                    df.to_excel(writer, sheet_name=sheet_name, index=False, startrow=8)
                    workbook = writer.book
                    worksheet = writer.sheets[sheet_name]
                    
                    setup_excel_header(
                        workbook=workbook, worksheet=worksheet, df=df,
                        title=report_title, subtitle=subtitle,
                        company_name=company_name, company_logo_path=company_logo_path,
                        start_row=8
                    )
                    
                ModernDialog(self, "نجاح", f"تم حفظ التقرير بنجاح في:\n{file_path}").exec()
                
            else: # PDF
                default_name = f"{file_prefix}_{datetime.date.today().strftime('%Y%m%d')}.pdf"
                file_path, _ = QFileDialog.getSaveFileName(self, "حفظ تقرير السحب (PDF)", default_name, "PDF Files (*.pdf)")
                if not file_path: return
                
                c = canvas.Canvas(file_path, pagesize=A4)
                W, H = A4
                M = 28
                font_name = register_arabic_font()
                
                GOLD        = colors.HexColor("#c9a84c")
                DARK_GREEN  = colors.HexColor("#052109")
                BORDER_CLR  = colors.HexColor("#c8e6c9")
                ROW_EVEN    = colors.white
                ROW_ALT     = colors.HexColor("#f1f8f1")
                QUAL_COLOR  = colors.HexColor("#15803d")
                NOT_QUAL_CLR= colors.HexColor("#b91c1c")
                
                company_name       = self._get_setting("company_name", "هكبة المليون")
                company_legal_name = self._get_setting("company_legal_name", "الاسبوعية")
                company_record     = self._get_setting("company_commercial_record", "")
                company_logo_path  = self._get_setting("company_logo_path", "")
                
                def draw_ar(cv, x, y, text, size=8, color=colors.black):
                    cv.setFont(font_name, size)
                    cv.setFillColor(color)
                    cv.drawString(x, y, reshape_text(str(text)))
                    
                page_num = 1
                draw_pdf_header(
                    c=c, title=report_title, subtitle=subtitle, page_num=page_num,
                    W=W, H=H, M=M, font_name=font_name,
                    company_name=company_name, company_legal_name=company_legal_name,
                    company_record=company_record, company_logo_path=company_logo_path
                )
                
                y = H - 150
                # الأعمدة: الاسم، الهاتف، الفئة، رقم الحساب، الدورة، نسبة السداد، الانضباط، الأهلية
                COL_X = [M, M+115, M+185, M+250, M+315, M+365, M+425, M+480]
                HDRS  = ["الاسم", "الهاتف", "الفئة", "رقم الحساب", "الدورة", "السداد", "الانضباط", "الأهلية"]
                ROW_H = 18
                
                def draw_tbl_header(cv, y_pos):
                    cv.setFillColor(DARK_GREEN)
                    cv.rect(M, y_pos - ROW_H, W - 2*M, ROW_H, fill=1, stroke=0)
                    for idx, h in enumerate(HDRS):
                        draw_ar(cv, COL_X[idx] + 3, y_pos - 13, h, size=8, color=GOLD)
                    return y_pos - ROW_H
                    
                y = draw_tbl_header(c, y)
                for idx, it in enumerate(target_items):
                    if y < M + 60:
                        c.showPage(); page_num += 1
                        draw_pdf_header(
                            c=c, title=report_title, subtitle=subtitle, page_num=page_num,
                            W=W, H=H, M=M, font_name=font_name,
                            company_name=company_name, company_legal_name=company_legal_name,
                            company_record=company_record, company_logo_path=company_logo_path
                        )
                        y = H - 150
                        y = draw_tbl_header(c, y)
                        
                    row_color = ROW_EVEN if idx % 2 == 0 else ROW_ALT
                    c.setFillColor(row_color); c.setStrokeColor(BORDER_CLR); c.setLineWidth(0.25)
                    c.rect(M, y - ROW_H, W - 2*M, ROW_H, fill=1, stroke=1)
                    
                    fin_st = it["fin_status"]
                    fin_lbl = "ملتزم" if fin_st == "committed" else ("بانتظار الدفع" if fin_st == "pending_payment" else ("متأخر" if fin_st == "late" else "موقوف"))
                    fin_color = colors.HexColor("#ef4444") if fin_st in ["late", "suspended"] else colors.HexColor("#16a34a")
                    
                    qual_lbl = "مؤهل ✓" if it["is_qualified"] else "غير مؤهل ✗"
                    qual_color = QUAL_COLOR if it["is_qualified"] else NOT_QUAL_CLR
                    
                    draw_ar(c, COL_X[0]+3, y-13, it["name"][:18], size=7.5)
                    draw_ar(c, COL_X[1]+3, y-13, it["phone"], size=7.5)
                    draw_ar(c, COL_X[2]+3, y-13, it["category"][:10], size=7.5)
                    draw_ar(c, COL_X[3]+3, y-13, it["number"], size=7.5)
                    draw_ar(c, COL_X[4]+3, y-13, f"دورة {it['cycle']}", size=7.5)
                    draw_ar(c, COL_X[5]+3, y-13, f"{it['pay_ratio']:.0f}%", size=7.5)
                    draw_ar(c, COL_X[6]+3, y-13, fin_lbl, size=7.5, color=fin_color)
                    draw_ar(c, COL_X[7]+3, y-13, qual_lbl, size=7.5, color=qual_color)
                    y -= ROW_H
                    
                c.save()
                ModernDialog(self, "نجاح", f"تم حفظ التقرير بنجاح في:\n{file_path}").exec()
        except Exception as e:
            ModernDialog(self, "خطأ", str(e)).exec()

    def save_qualified_report_to_documents(self):
        try:
            if getattr(sys, 'frozen', False):
                base_dir = os.path.dirname(sys.executable)
            else:
                base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
            upload_dir = os.path.join(base_dir, "uploaded_reports")
            if not os.path.exists(upload_dir): os.makedirs(upload_dir)
            
            target_items, status_filter = self.get_filtered_draw_subscribers_for_export()
            sel_draw = self.rep_qual_draw_type.currentText() if hasattr(self, 'rep_qual_draw_type') else "عام"
            sel_cat = self.rep_qual_category.currentText() if (hasattr(self, 'rep_qual_category') and self.rep_qual_category.currentData()) else "كل الفئات"
            sel_cycle_text = self.rep_qual_cycle.currentText() if hasattr(self, 'rep_qual_cycle') else "التلقائية"
            
            if status_filter == "qualified":
                type_name = "المؤهلين"
            elif status_filter == "not_qualified":
                type_name = "غير_المؤهلين"
            else:
                type_name = "أهلية_المشتركين"
                
            filename = f"تقرير_{type_name}_{sel_draw}_{datetime.date.today().strftime('%Y%m%d_%H%M')}.xlsx"
            dest_path = os.path.join(upload_dir, filename)
            
            data = []
            for it in target_items:
                fin_st = it["fin_status"]
                fin_lbl = "ملتزم" if fin_st == "committed" else ("بانتظار الدفع" if fin_st == "pending_payment" else ("متأخر" if fin_st == "late" else "موقوف"))
                data.append({
                    "اسم المشترك": it["name"],
                    "رقم الهاتف": it["phone"],
                    "الفئة المالية": it["category"],
                    "رقم الحساب": it["number"],
                    "نوع السحب / الجائزة": it["draw_type"],
                    "رقم الدورة": f"دورة {it['cycle']}",
                    "المبلغ المسدد بالدورة": it["total_paid"],
                    "المبلغ المطلوب بالدورة": it["total_expected"],
                    "نسبة السداد": f"{it['pay_ratio']:.1f}%",
                    "الانضباط المالي": fin_lbl,
                    "حالة الأهلية": "مؤهل للدخول ✓" if it["is_qualified"] else "غير مؤهل ✗"
                })
            df = pd.DataFrame(data)
            company_name = self._get_setting("company_name", "هكبة المليون")
            company_logo_path = self._get_setting("company_logo_path", "")
            
            with pd.ExcelWriter(dest_path, engine='xlsxwriter') as writer:
                sheet_name = 'كشف السحب'
                df.to_excel(writer, sheet_name=sheet_name, index=False, startrow=8)
                workbook = writer.book
                worksheet = writer.sheets[sheet_name]
                
                report_title = f"تقرير {type_name.replace('_', ' ')} بالسحب ({sel_draw})"
                subtitle = f"الفئة: {sel_cat} | الدورة: {sel_cycle_text} | إجمالي العدد: {len(target_items)}"
                
                setup_excel_header(
                    workbook=workbook, worksheet=worksheet, df=df,
                    title=report_title,
                    subtitle=subtitle,
                    company_name=company_name, company_logo_path=company_logo_path,
                    start_row=8
                )
                
            self.refresh_uploaded_reports()
            ModernDialog(self, "نجاح", f"تم حفظ التقرير في مركز المستندات المرفوعة باسم:\n{filename}").exec()
        except Exception as err:
            ModernDialog(self, "خطأ", f"حدث خطأ أثناء حفظ المستند: {err}").exec()
