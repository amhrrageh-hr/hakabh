from sqlalchemy import func
from sqlalchemy.orm import Session
import sys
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
import security
from gui.utils import reshape_text, ServerWorker
from gui.dialogs import *

class SettingsMixin:
    def init_settings_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(40, 40, 40, 40)
        layout.setSpacing(20)
        
        title = QLabel("إعدادات الفئات والنظام")
        title.setObjectName("PageTitle")
        layout.addWidget(title)
        
        self.settings_tabs = QTabWidget()

        # --- TAB 0: Seasons Management ---
        tab0 = QScrollArea(); tab0.setWidgetResizable(True)
        con0 = QWidget(); lay0 = QVBoxLayout(con0); lay0.setContentsMargins(20, 20, 20, 20); lay0.setSpacing(25)

        f0 = QFrame(); f0.setObjectName("StatCard"); v_lay0 = QVBoxLayout(f0)
        
        # Seasons header with action button
        season_header_lay = QHBoxLayout()
        season_title_lbl = QLabel("مواسم الهكبة المسجلة:")
        season_title_lbl.setStyleSheet("font-weight: bold; font-size: 15px; color: #1e3a8a;")
        season_header_lay.addWidget(season_title_lbl)
        season_header_lay.addStretch()

        btn_add_season = QPushButton("➕ إنشاء موسم جديد")
        btn_add_season.setObjectName("PrimaryBtn")
        btn_add_season.setStyleSheet("background-color: #059669; color: white; padding: 6px 14px; font-weight: bold; font-size: 12px;")
        btn_add_season.clicked.connect(self.add_season)
        season_header_lay.addWidget(btn_add_season)
        v_lay0.addLayout(season_header_lay)

        # شريط التحكم في الموسم المعروض للتسجيل في الواجهة الرئيسية للموقع
        web_season_box = QFrame()
        web_season_box.setStyleSheet("""
            QFrame {
                background-color: #f0f9ff;
                border: 1px solid #bae6fd;
                border-radius: 10px;
                padding: 8px 12px;
            }
        """)
        ws_lay = QHBoxLayout(web_season_box)
        ws_lay.setContentsMargins(6, 4, 6, 4)
        ws_lay.setSpacing(10)

        lbl_ws = QLabel("🌐 موسم التسجيل في الموقع:")
        lbl_ws.setStyleSheet("font-weight: bold; color: #0369a1; border: none; background: transparent;")
        ws_lay.addWidget(lbl_ws)

        self.com_public_reg_season = QComboBox()
        self.com_public_reg_season.setMinimumWidth(240)
        ws_lay.addWidget(self.com_public_reg_season)

        lbl_ed = QLabel("أيام التسجيل المبكر:")
        lbl_ed.setStyleSheet("font-weight: bold; color: #0369a1; border: none; background: transparent;")
        ws_lay.addWidget(lbl_ed)

        self.ent_early_reg_days = QLineEdit("30")
        self.ent_early_reg_days.setFixedWidth(58)
        self.ent_early_reg_days.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.ent_early_reg_days.setToolTip("عدد الأيام قبل بدء الموسم الجديد ليظهر تلقائياً للتسجيل في الموقع (افتراضياً 30 يوماً = شهر)")
        ws_lay.addWidget(self.ent_early_reg_days)

        btn_save_ws = QPushButton("💾 حفظ")
        btn_save_ws.setObjectName("PrimaryBtn")
        btn_save_ws.setStyleSheet("background-color: #0284c7; color: white; font-weight: bold; padding: 5px 14px; font-size: 12px;")
        btn_save_ws.clicked.connect(self.save_public_registration_season_settings)
        ws_lay.addWidget(btn_save_ws)
        ws_lay.addStretch()
        v_lay0.addWidget(web_season_box)

        self.table_seasons = QTableWidget()
        self.table_seasons.setColumnCount(7)
        self.table_seasons.setHorizontalHeaderLabels(["اسم الموسم", "الرقم", "الحالة", "الموسم الحالي", "عدد الفئات", "تاريخ البدء", "إجراءات"])
        self.table_seasons.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table_seasons.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.table_seasons.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table_seasons.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.table_seasons.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.table_seasons.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        self.table_seasons.horizontalHeader().setSectionResizeMode(6, QHeaderView.ResizeMode.Fixed)
        self.table_seasons.setColumnWidth(6, 260)
        self.table_seasons.setMinimumHeight(280)
        v_lay0.addWidget(self.table_seasons)
        lay0.addWidget(f0)

        lay0.addStretch()
        tab0.setWidget(con0)
        self.settings_tabs.addTab(tab0, "إدارة المواسم")
        
        # --- TAB 1: Categories Management ---
        tab1 = QScrollArea(); tab1.setWidgetResizable(True)
        con1 = QWidget(); lay1 = QVBoxLayout(con1); lay1.setContentsMargins(20, 20, 20, 20); lay1.setSpacing(25)

        # Add Category
        f1 = QFrame(); f1.setObjectName("StatCard"); v_lay1 = QVBoxLayout(f1)
        v_lay1.addWidget(QLabel("إضافة فئة جديدة"))
        form_cat = QFormLayout()
        self.en1 = QLineEdit(); self.en2 = QLineEdit(); self.en3 = QLineEdit()
        self.com_add_cat_season = QComboBox()
        form_cat.addRow("الموسم التابع له:", self.com_add_cat_season)
        form_cat.addRow("اسم الفئة:", self.en1)
        form_cat.addRow("المبلغ اليومي:", self.en2)
        form_cat.addRow("مبلغ الجائزة:", self.en3)
        v_lay1.addLayout(form_cat)
        ba = QPushButton("إضافة فئة"); ba.setObjectName("PrimaryBtn"); ba.clicked.connect(self.add_category); v_lay1.addWidget(ba)
        
        # Categories header with action button & season filter
        cat_header_lay = QHBoxLayout()
        cat_title_lbl = QLabel("الفئات والمجموعات الحالية:")
        cat_title_lbl.setStyleSheet("font-weight: bold; font-size: 15px; color: #1e3a8a; margin-top: 10px;")
        cat_header_lay.addWidget(cat_title_lbl)

        cat_header_lay.addSpacing(15)
        lbl_flt = QLabel("تصفية بحسب الموسم:")
        lbl_flt.setStyleSheet("font-size: 12px; color: #64748b;")
        cat_header_lay.addWidget(lbl_flt)
        self.com_filter_season = QComboBox()
        self.com_filter_season.setMinimumWidth(160)
        self.com_filter_season.currentIndexChanged.connect(self.refresh_cat_list)
        cat_header_lay.addWidget(self.com_filter_season)

        cat_header_lay.addStretch()

        btn_top_batch = QPushButton("➕ فتح مجموعة / دفعة جديدة")
        btn_top_batch.setObjectName("PrimaryBtn")
        btn_top_batch.setStyleSheet("background-color: #059669; color: white; padding: 6px 14px; font-weight: bold; font-size: 12px;")
        btn_top_batch.clicked.connect(self.create_new_group_batch_from_top)
        cat_header_lay.addWidget(btn_top_batch)
        v_lay1.addLayout(cat_header_lay)

        self.table_cats = QTableWidget()
        self.table_cats.setColumnCount(6)
        self.table_cats.setHorizontalHeaderLabels(["اسم الفئة / المجموعة", "الموسم", "المبلغ اليومي", "مبلغ الجائزة", "إجمالي الأرقام", "إجراء"])
        self.table_cats.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table_cats.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.table_cats.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table_cats.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.table_cats.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.table_cats.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        self.table_cats.setColumnWidth(5, 270)
        self.table_cats.setMinimumHeight(300)
        v_lay1.addWidget(self.table_cats)
        lay1.addWidget(f1)
        
        lay1.addStretch()
        tab1.setWidget(con1)
        self.settings_tabs.addTab(tab1, "إدارة الفئات")
        
        # --- TAB 2: Numbers Management ---
        tab2 = QScrollArea(); tab2.setWidgetResizable(True)
        con2 = QWidget(); lay2 = QVBoxLayout(con2); lay2.setContentsMargins(20, 20, 20, 20); lay2.setSpacing(25)
        
        f2 = QFrame(); f2.setObjectName("StatCard"); l2 = QVBoxLayout(f2)
        l2.addWidget(QLabel("توليد أرقام المشتركين"))
        num_form = QFormLayout()
        self.com = QComboBox(); self.com.currentIndexChanged.connect(self.refresh_numbers_list)
        self.en_prefix = QLineEdit(); self.en_prefix.setPlaceholderText("مثال: A-")
        self.en_start = QLineEdit(); self.en_start.setPlaceholderText("1")
        self.en_end = QLineEdit(); self.en_end.setPlaceholderText("100")
        num_form.addRow("اختر الفئة:", self.com)
        num_form.addRow("البادئة (Prefix):", self.en_prefix)
        num_form.addRow("من رقم:", self.en_start)
        num_form.addRow("إلى رقم:", self.en_end)
        l2.addLayout(num_form)
        bs = QPushButton("توليد وحفظ الأرقام"); bs.setObjectName("PrimaryBtn"); bs.clicked.connect(self.add_numbers); l2.addWidget(bs)
        
        nums_hdr = QHBoxLayout()
        nums_hdr.addWidget(QLabel("الأرقام المسجلة في هذه الفئة:"))
        nums_hdr.addStretch()
        btn_del_unreserved = QPushButton("🗑️ حذف جميع الأرقام غير المحجوزة")
        btn_del_unreserved.setObjectName("DangerBtn")
        btn_del_unreserved.setStyleSheet("padding: 4px 12px; font-size: 12px; font-weight: bold;")
        btn_del_unreserved.clicked.connect(self.delete_all_unreserved_numbers)
        nums_hdr.addWidget(btn_del_unreserved)
        l2.addLayout(nums_hdr)
        self.table_nums = QTableWidget()
        self.table_nums.setColumnCount(3)
        self.table_nums.setHorizontalHeaderLabels(["الرقم", "الحالة", "إجراء"])
        self.table_nums.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table_nums.setMinimumHeight(400)
        l2.addWidget(self.table_nums)
        lay2.addWidget(f2)
        
        lay2.addStretch()
        tab2.setWidget(con2)
        self.settings_tabs.addTab(tab2, "إدارة الأرقام")

        # --- TAB 3: Cycles & Installments Management ---
        self.page_cycles = self.init_cycles_page()
        self.settings_tabs.addTab(self.page_cycles, "إدارة الدورات والأقساط")

        self.settings_tabs.currentChanged.connect(self._on_category_settings_subtab_changed)
        
        layout.addWidget(self.settings_tabs)
        self.refresh_seasons_list()
        self.refresh_cat_list()
        if hasattr(self, 'refresh_cycles_cat_list'):
            self.refresh_cycles_cat_list()
        return page

    def _on_category_settings_subtab_changed(self, idx):
        if idx == 3 and hasattr(self, 'refresh_cycles_cat_list'):
            self.refresh_cycles_cat_list()

    def init_company_settings_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(40, 40, 40, 40)
        layout.setSpacing(20)

        title = QLabel("إعدادات الشركة والمستخدمين")
        title.setObjectName("PageTitle")
        layout.addWidget(title)

        self.company_settings_tabs = QTabWidget()

        # --- TAB 1: Company Info ---
        tab_info = QScrollArea()
        tab_info.setWidgetResizable(True)
        con_info = QWidget()
        lay_info = QVBoxLayout(con_info)
        lay_info.setContentsMargins(20, 20, 20, 20)
        lay_info.setSpacing(20)

        # Theme Switch
        theme_card = QFrame(); theme_card.setObjectName("StatCard"); theme_lay = QHBoxLayout(theme_card); theme_lay.setContentsMargins(20, 20, 20, 20)
        theme_lay.addWidget(QLabel("ثيم لوحة التحكم (داكن / فاتح):"))
        self.theme_combo = QComboBox()
        self.theme_combo.addItems(["الوضع الداكن", "الوضع الفاتح"])
        theme_setting = self.db.query(db_mod.Setting).filter(db_mod.Setting.key == "admin_theme").first()
        if theme_setting and theme_setting.value == "light": self.theme_combo.setCurrentIndex(1)
        self.theme_combo.currentIndexChanged.connect(lambda i: self.set_theme("dark" if i == 0 else "light"))
        theme_lay.addStretch(); theme_lay.addWidget(self.theme_combo)
        lay_info.addWidget(theme_card)

        form = QFormLayout()
        self.company_name_input = QLineEdit()
        self.company_legal_name_input = QLineEdit()
        self.company_record_input = QLineEdit()
        self.company_est_date = QDateEdit()
        self.company_est_date.setCalendarPopup(True)
        self.company_est_date.setDisplayFormat("yyyy-MM-dd")
        form.addRow("اسم الشركة:", self.company_name_input)
        form.addRow("الاسم القانوني:", self.company_legal_name_input)
        form.addRow("السجل التجاري:", self.company_record_input)
        form.addRow("تاريخ التأسيس:", self.company_est_date)
        lay_info.addLayout(form)

        logo_layout = QHBoxLayout()
        self.company_logo_label = QLabel("لا يوجد شعار بعد")
        self.company_logo_label.setFixedSize(220, 220)
        self.company_logo_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.company_logo_label.setStyleSheet("border: 1px solid #cbd5e1; background: #ffffff;")
        logo_layout.addWidget(self.company_logo_label)

        logo_button_layout = QVBoxLayout()
        logo_button_layout.setSpacing(10)
        btn_logo = QPushButton("إضافة شعار الشركة")
        btn_logo.setObjectName("PrimaryBtn")
        btn_logo.clicked.connect(self.select_company_logo)
        logo_button_layout.addWidget(btn_logo)

        btn_wheel_logo = QPushButton("🎡 وضع شعار الشركة في منتصف عجلة القرعة")
        btn_wheel_logo.setStyleSheet("background-color: #ca8a04; color: #052e16; font-weight: bold; padding: 8px 14px; border-radius: 6px;")
        btn_wheel_logo.clicked.connect(self.apply_company_logo_to_wheel)
        logo_button_layout.addWidget(btn_wheel_logo)
        logo_button_layout.addStretch()
        logo_layout.addLayout(logo_button_layout)
        lay_info.addLayout(logo_layout)

        btn_save_company = QPushButton("حفظ بيانات الشركة")
        btn_save_company.setObjectName("PrimaryBtn")
        btn_save_company.setFixedHeight(45)
        btn_save_company.clicked.connect(self.save_company_info)
        lay_info.addWidget(btn_save_company)

        # بطاقة إعدادات رسالة تأكيد السداد النصية (SMS) للموظفين في الموقع
        sms_card = QFrame()
        sms_card.setObjectName("StatCard")
        sms_lay = QVBoxLayout(sms_card)
        sms_lay.setContentsMargins(18, 16, 18, 16)
        sms_lay.setSpacing(10)

        sms_hdr = QLabel("📱 إعدادات رسالة تأكيد السداد النصية (SMS) للموظفين في الموقع")
        sms_hdr.setStyleSheet("font-size: 14px; font-weight: bold; color: #059669;")
        sms_lay.addWidget(sms_hdr)

        self.chk_staff_sms_prompt = QCheckBox("تفعيل سؤال الموظف بعد السداد في الموقع لفتح تطبيق الرسائل في هاتفه")
        self.chk_staff_sms_prompt.setChecked(True)
        sms_lay.addWidget(self.chk_staff_sms_prompt)

        vars_lay = QHBoxLayout()
        vars_lay.setSpacing(6)
        vars_lay.addWidget(QLabel("إدراج متغير:"))
        for tok, lbl_t in [
            ("{name}", "الاسم"),
            ("{amount}", "المبلغ"),
            ("{number}", "رقم الحساب"),
            ("{category}", "الفئة"),
            ("{staff}", "الموظف"),
            ("{date}", "التاريخ"),
        ]:
            b_var = QPushButton(f"{tok} {lbl_t}")
            b_var.setObjectName("SecondaryBtn")
            b_var.setStyleSheet("padding: 3px 8px; font-size: 11px;")
            b_var.clicked.connect(lambda checked, t=tok: self.ent_staff_sms_template.insertPlainText(t))
            vars_lay.addWidget(b_var)
        vars_lay.addStretch()
        sms_lay.addLayout(vars_lay)

        self.ent_staff_sms_template = QTextEdit()
        self.ent_staff_sms_template.setFixedHeight(85)
        self.ent_staff_sms_template.setPlaceholderText("اكتب نص رسالة تأكيد السداد هنا...")
        sms_lay.addWidget(self.ent_staff_sms_template)

        sms_btns = QHBoxLayout()
        btn_reset_sms = QPushButton("↺ استعادة الافتراضي")
        btn_reset_sms.setObjectName("SecondaryBtn")
        btn_reset_sms.clicked.connect(lambda: self.ent_staff_sms_template.setPlainText(db_mod.DEFAULT_PAYMENT_SMS_TEMPLATE))
        btn_save_sms = QPushButton("💾 حفظ قالب الرسالة")
        btn_save_sms.setObjectName("PrimaryBtn")
        btn_save_sms.clicked.connect(self.save_payment_sms_settings)
        sms_btns.addWidget(btn_reset_sms)
        sms_btns.addStretch()
        sms_btns.addWidget(btn_save_sms)
        sms_lay.addLayout(sms_btns)

        lay_info.addWidget(sms_card)
        lay_info.addStretch()

        tab_info.setWidget(con_info)
        self.company_settings_tabs.addTab(tab_info, "معلومات الشركة")

        # --- TAB 2: Users and Permissions ---
        tab_users = QScrollArea()
        tab_users.setWidgetResizable(True)
        con_users = QWidget()
        lay_users = QVBoxLayout(con_users)
        lay_users.setContentsMargins(20, 20, 20, 20)
        lay_users.setSpacing(16)

        # بطاقة ملخص الأدوار ومصفوفة الصلاحيات
        roles_info_card = QFrame()
        roles_info_card.setObjectName("StatCard")
        ri_lay = QVBoxLayout(roles_info_card)
        ri_lay.setSpacing(8)

        ri_hdr = QHBoxLayout()
        lbl_ri_title = QLabel("🛡️ دليل الصلاحيات وتوزيع المستخدمين")
        lbl_ri_title.setStyleSheet("font-weight: bold; font-size: 14px; color: #0369a1;")
        ri_hdr.addWidget(lbl_ri_title)
        ri_hdr.addStretch()
        self.lbl_users_summary_stats = QLabel("")
        self.lbl_users_summary_stats.setStyleSheet("font-size: 12px; font-weight: bold; color: #0f766e;")
        ri_hdr.addWidget(self.lbl_users_summary_stats)
        ri_lay.addLayout(ri_hdr)

        lbl_matrix = QLabel(
            "• <b>مدير:</b> وصول كامل لجميع الأقسام والإعدادات والسحوبات والنسخ الاحتياطي وإدارة المستخدمين.<br>"
            "• <b>محاسب:</b> لوحة التحكم، المشتركون، رأس المال والمصاريف، التقارير، وعُهد الموظفين.<br>"
            "• <b>موظف:</b> لوحة التحكم والمشتركون (إضافة وعرض وتحصيل الأقساط فقط).<br>"
            "• <b>مشاهد:</b> عرض وقراءة اللوحات والتقارير فقط (ممنوع من السداد أو التعديل أو الحذف)."
        )
        lbl_matrix.setWordWrap(True)
        lbl_matrix.setStyleSheet("font-size: 12px; color: #475569; line-height: 1.5;")
        ri_lay.addWidget(lbl_matrix)
        lay_users.addWidget(roles_info_card)

        header = QHBoxLayout()
        lbl_u_hdr = QLabel("المستخدمين والصلاحيات")
        lbl_u_hdr.setStyleSheet("font-weight: bold; font-size: 15px;")
        header.addWidget(lbl_u_hdr)
        header.addStretch()
        self.user_search_input = QLineEdit()
        self.user_search_input.setPlaceholderText("ابحث باسم الموظف، الهاتف، أو رقم الموظف...")
        self.user_search_input.textChanged.connect(self.refresh_user_permissions_table)
        header.addWidget(self.user_search_input, 1)
        btn_add_user = QPushButton("➕ إضافة مستخدم")
        btn_add_user.setObjectName("PrimaryBtn")
        btn_add_user.clicked.connect(self.add_user_from_settings)
        header.addWidget(btn_add_user)
        lay_users.addLayout(header)

        self.table_user_permissions = QTableWidget()
        self.table_user_permissions.setColumnCount(5)
        self.table_user_permissions.setHorizontalHeaderLabels([
            "اسم الموظف", "الهاتف", "رقم الموظف", "الصلاحية", "إجراء"
        ])
        self.table_user_permissions.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table_user_permissions.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table_user_permissions.setMinimumHeight(420)
        self.table_user_permissions.cellDoubleClicked.connect(self.on_user_permissions_double_clicked)
        lay_users.addWidget(self.table_user_permissions)
        lay_users.addStretch()

        tab_users.setWidget(con_users)
        self.company_settings_tabs.addTab(tab_users, "المستخدمين والصلاحيات")

        # --- TAB 3: Backup and Restore ---
        tab_backup = QScrollArea(); tab_backup.setWidgetResizable(True)
        con_backup = QWidget(); lay_backup = QVBoxLayout(con_backup); lay_backup.setContentsMargins(20, 20, 20, 20); lay_backup.setSpacing(25)
        
        f_backup = QFrame(); f_backup.setObjectName("StatCard"); l_backup = QVBoxLayout(f_backup)
        l_backup.setSpacing(10)
        lbl_loc_bk = QLabel("💾 النسخ الاحتياطي المحلي واستعادة البيانات")
        lbl_loc_bk.setStyleSheet("font-weight: bold; font-size: 15px; color: #1e3a8a;")
        l_backup.addWidget(lbl_loc_bk)
        
        loc_btns = QHBoxLayout()
        btn_backup = QPushButton("إنشاء نسخة احتياطية محلية")
        btn_backup.setObjectName("PrimaryBtn")
        btn_backup.clicked.connect(self.create_backup)
        loc_btns.addWidget(btn_backup)
        
        btn_restore = QPushButton("استعادة نسخة احتياطية محلية")
        btn_restore.setObjectName("DangerBtn")
        btn_restore.clicked.connect(self.restore_backup)
        loc_btns.addWidget(btn_restore)
        l_backup.addLayout(loc_btns)
        
        lay_backup.addWidget(f_backup)

        # --- بطاقة النسخ الاحتياطي السحابي إلى Google Drive ---
        f_gdrive = QFrame(); f_gdrive.setObjectName("StatCard")
        l_gd = QVBoxLayout(f_gdrive)
        l_gd.setSpacing(12)

        gd_hdr = QHBoxLayout()
        lbl_gd_title = QLabel("☁️ النسخ الاحتياطي والاسترجاع عبر Google Drive")
        lbl_gd_title.setStyleSheet("font-weight: bold; font-size: 15px; color: #0369a1;")
        gd_hdr.addWidget(lbl_gd_title)
        gd_hdr.addStretch()
        self.lbl_gdrive_status = QLabel("⚪ غير مربوط")
        self.lbl_gdrive_status.setStyleSheet("font-weight: bold; font-size: 12px; color: #64748b; padding: 3px 10px; border-radius: 8px; background: #f1f5f9;")
        gd_hdr.addWidget(self.lbl_gdrive_status)
        l_gd.addLayout(gd_hdr)

        self.lbl_gdrive_last_info = QLabel("آخر نسخة سحابية: لم يتم الرفع بعد")
        self.lbl_gdrive_last_info.setStyleSheet("font-size: 12px; color: #475569;")
        l_gd.addWidget(self.lbl_gdrive_last_info)

        # البريد الإلكتروني وملف الاعتماد
        gd_form = QFormLayout()
        gd_form.setSpacing(10)

        email_row = QHBoxLayout()
        self.ent_gdrive_email = QLineEdit()
        self.ent_gdrive_email.setPlaceholderText("مثال: yourname@gmail.com")
        email_row.addWidget(self.ent_gdrive_email, 1)

        btn_save_gd_email = QPushButton("حفظ البريد")
        btn_save_gd_email.setObjectName("PrimaryBtn")
        btn_save_gd_email.clicked.connect(self.save_gdrive_settings)
        email_row.addWidget(btn_save_gd_email)
        gd_form.addRow("البريد الإلكتروني (Google Drive):", email_row)

        cred_row = QHBoxLayout()
        self.lbl_gdrive_cred_status = QLabel("⚠️ ملف credentials.json غير محدد")
        self.lbl_gdrive_cred_status.setStyleSheet("font-size: 12px; color: #b45309; font-weight: bold;")
        cred_row.addWidget(self.lbl_gdrive_cred_status, 1)

        btn_pick_cred = QPushButton("📂 اختيار ملف credentials.json")
        btn_pick_cred.setObjectName("PrimaryBtn")
        btn_pick_cred.setStyleSheet("background-color: #475569; color: white; font-size: 12px; padding: 5px 12px;")
        btn_pick_cred.clicked.connect(self.select_gdrive_credentials_file)
        cred_row.addWidget(btn_pick_cred)
        gd_form.addRow("ملف اعتماد Google:", cred_row)
        l_gd.addLayout(gd_form)

        # أزرار الربط والتشغيل التلقائي اليومي
        gd_conn_row = QHBoxLayout()
        self.btn_gdrive_connect = QPushButton("🔗 ربط حساب Google Drive")
        self.btn_gdrive_connect.setObjectName("PrimaryBtn")
        self.btn_gdrive_connect.setStyleSheet("background-color: #0284c7; color: white; font-weight: bold; padding: 7px 14px;")
        self.btn_gdrive_connect.clicked.connect(self.connect_gdrive_account)
        gd_conn_row.addWidget(self.btn_gdrive_connect)

        self.btn_gdrive_disconnect = QPushButton("فصل الحساب")
        self.btn_gdrive_disconnect.setObjectName("DangerBtn")
        self.btn_gdrive_disconnect.clicked.connect(self.disconnect_gdrive_account)
        gd_conn_row.addWidget(self.btn_gdrive_disconnect)

        self.chk_gdrive_auto_daily = QCheckBox("تفعيل النسخ الاحتياطي التلقائي اليومي إلى Google Drive")
        self.chk_gdrive_auto_daily.setStyleSheet("font-weight: bold; color: #0f766e;")
        self.chk_gdrive_auto_daily.stateChanged.connect(self.save_gdrive_settings)
        gd_conn_row.addWidget(self.chk_gdrive_auto_daily)
        gd_conn_row.addStretch()
        l_gd.addLayout(gd_conn_row)

        # أزرار الرفع والتحديث
        gd_act_row = QHBoxLayout()
        self.btn_gdrive_upload_now = QPushButton("⬆️ رفع نسخة احتياطية إلى Google Drive الآن")
        self.btn_gdrive_upload_now.setObjectName("PrimaryBtn")
        self.btn_gdrive_upload_now.setStyleSheet("background-color: #059669; color: white; font-weight: bold; padding: 8px 16px;")
        self.btn_gdrive_upload_now.clicked.connect(self.upload_backup_to_gdrive_now)
        gd_act_row.addWidget(self.btn_gdrive_upload_now)

        self.btn_gdrive_refresh = QPushButton("🔄 تحديث قائمة النسخ")
        self.btn_gdrive_refresh.setObjectName("PrimaryBtn")
        self.btn_gdrive_refresh.clicked.connect(self.refresh_gdrive_backups_table)
        gd_act_row.addWidget(self.btn_gdrive_refresh)
        gd_act_row.addStretch()
        l_gd.addLayout(gd_act_row)

        # جدول النسخ الاحتياطية على Google Drive
        self.table_gdrive_backups = QTableWidget()
        self.table_gdrive_backups.setColumnCount(4)
        self.table_gdrive_backups.setHorizontalHeaderLabels(["اسم النسخة الاحتياطية", "تاريخ الرفع", "الحجم", "استرجاع"])
        self.table_gdrive_backups.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table_gdrive_backups.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.table_gdrive_backups.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table_gdrive_backups.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self.table_gdrive_backups.setColumnWidth(3, 130)
        self.table_gdrive_backups.setMinimumHeight(210)
        self.table_gdrive_backups.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        l_gd.addWidget(self.table_gdrive_backups)

        lay_backup.addWidget(f_gdrive)
        self.load_gdrive_ui_state()
        lay_backup.addStretch()
        tab_backup.setWidget(con_backup)
        self.company_settings_tabs.addTab(tab_backup, "النسخ الاحتياطي")

        # --- TAB 4: Server & Central Database Connection ---
        tab_db = QScrollArea()
        tab_db.setWidgetResizable(True)
        con_db = QWidget()
        lay_db = QVBoxLayout(con_db)
        lay_db.setContentsMargins(20, 20, 20, 20)
        lay_db.setSpacing(20)

        f_db = QFrame()
        f_db.setObjectName("StatCard")
        l_db = QVBoxLayout(f_db)
        l_db.setSpacing(15)

        title_db = QLabel("إعدادات الربط الشبكي وقاعدة البيانات المركزية (PostgreSQL / SQLite)")
        title_db.setStyleSheet("font-weight: bold; font-size: 16px; color: #1e293b;")
        l_db.addWidget(title_db)

        lbl_desc = QLabel(
            "تتيح لك هذه الشاشة تحويل التطبيق للعمل مع قاعدة بيانات مركزية PostgreSQL على سيرفر خارجي (VPS)\n"
            "أو العمل المحلي المفرد عبر ملف SQLite."
        )
        lbl_desc.setWordWrap(True)
        lbl_desc.setStyleSheet("color: #64748b; font-size: 13px;")
        l_db.addWidget(lbl_desc)

        form_db = QFormLayout()
        form_db.setSpacing(12)

        self.db_mode_combo = QComboBox()
        self.db_mode_combo.addItems(["محلي (SQLite - hakbah.db)", "سيرفر خارجي (PostgreSQL مركزي)"])
        self.db_mode_combo.currentIndexChanged.connect(self.on_db_mode_changed)
        form_db.addRow("نوع قاعدة البيانات:", self.db_mode_combo)

        self.db_host_input = QLineEdit()
        self.db_host_input.setPlaceholderText("مثال: 123.45.67.89 أو db.hakbah.com")
        form_db.addRow("عنوان السيرفر (IP / Host):", self.db_host_input)

        self.db_port_input = QLineEdit("5432")
        self.db_port_input.setPlaceholderText("5432")
        form_db.addRow("منفذ الاتصال (Port):", self.db_port_input)

        self.db_name_input = QLineEdit("hakbah_db")
        self.db_name_input.setPlaceholderText("hakbah_db")
        form_db.addRow("اسم قاعدة البيانات:", self.db_name_input)

        self.db_user_input = QLineEdit("hakbah_user")
        self.db_user_input.setPlaceholderText("hakbah_user")
        form_db.addRow("اسم المستخدم:", self.db_user_input)

        self.db_pass_input = QLineEdit()
        self.db_pass_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.db_pass_input.setPlaceholderText("كلمة المرور")
        form_db.addRow("كلمة المرور:", self.db_pass_input)

        l_db.addLayout(form_db)

        # Status indicator
        self.lbl_db_status = QLabel("حالة الاتصال الحالية: غير محدد")
        self.lbl_db_status.setStyleSheet("font-weight: bold; font-size: 13px; color: #0284c7;")
        l_db.addWidget(self.lbl_db_status)

        # Buttons
        btn_box = QHBoxLayout()
        btn_box.setSpacing(10)

        btn_test_db = QPushButton("اختبار الاتصال بالسيرفر")
        btn_test_db.setObjectName("PrimaryBtn")
        btn_test_db.setStyleSheet("background-color: #3b82f6; color: white;")
        btn_test_db.clicked.connect(self.test_db_connection)
        btn_box.addWidget(btn_test_db)

        btn_save_db = QPushButton("حفظ وإعادة الاتصال")
        btn_save_db.setObjectName("PrimaryBtn")
        btn_save_db.setStyleSheet("background-color: #10b981; color: white;")
        btn_save_db.clicked.connect(self.save_db_connection)
        btn_box.addWidget(btn_save_db)

        l_db.addLayout(btn_box)
        lay_db.addWidget(f_db)
        lay_db.addStretch()

        tab_db.setWidget(con_db)
        self.company_settings_tabs.addTab(tab_db, "الاتصال بالسيرفر")

        # --- TAB 5: Hosting & Deployment Settings ---
        tab_hosting = QScrollArea()
        tab_hosting.setWidgetResizable(True)
        con_hosting = QWidget()
        lay_hosting = QVBoxLayout(con_hosting)
        lay_hosting.setContentsMargins(20, 20, 20, 20)
        lay_hosting.setSpacing(20)

        # --- Card 1: Hosting Provider ---
        f_provider = QFrame()
        f_provider.setObjectName("StatCard")
        l_provider = QVBoxLayout(f_provider)
        l_provider.setSpacing(12)

        title_hosting = QLabel("إعدادات الاستضافة ونشر الموقع")
        title_hosting.setStyleSheet("font-weight: bold; font-size: 16px; color: #1e293b;")
        l_provider.addWidget(title_hosting)

        lbl_hosting_desc = QLabel(
            "من هنا يمكنك ضبط إعدادات استضافة الموقع الإلكتروني (FastAPI Web App) على سيرفر خارجي أو منصة استضافة سحابية.\n"
            "عند حفظ الإعدادات يتم تخزينها محلياً ويمكنك استخدامها لاحقاً للنشر أو إدارة السيرفر."
        )
        lbl_hosting_desc.setWordWrap(True)
        lbl_hosting_desc.setStyleSheet("color: #64748b; font-size: 13px;")
        l_provider.addWidget(lbl_hosting_desc)

        form_hosting = QFormLayout()
        form_hosting.setSpacing(12)

        self.hosting_provider_combo = QComboBox()
        self.hosting_provider_combo.addItems([
            "VPS / سيرفر خاص (SSH)",
            "Render",
            "Railway",
            "Heroku",
            "DigitalOcean App Platform",
            "استضافة أخرى"
        ])
        self.hosting_provider_combo.currentIndexChanged.connect(self.on_hosting_provider_changed)
        form_hosting.addRow("منصة الاستضافة:", self.hosting_provider_combo)

        self.hosting_domain_input = QLineEdit()
        self.hosting_domain_input.setPlaceholderText("مثال: hmillionair.com أو myapp.onrender.com")
        form_hosting.addRow("اسم النطاق / رابط الموقع:", self.hosting_domain_input)

        self.hosting_port_input = QLineEdit("8000")
        self.hosting_port_input.setPlaceholderText("8000")
        form_hosting.addRow("منفذ التطبيق (Port):", self.hosting_port_input)

        l_provider.addLayout(form_hosting)
        lay_hosting.addWidget(f_provider)

        # --- Card 2: VPS / SSH Settings ---
        self.f_vps = QFrame()
        self.f_vps.setObjectName("StatCard")
        l_vps = QVBoxLayout(self.f_vps)
        l_vps.setSpacing(12)

        title_vps = QLabel("إعدادات السيرفر الخاص (VPS / SSH)")
        title_vps.setStyleSheet("font-weight: bold; font-size: 15px; color: #1e293b;")
        l_vps.addWidget(title_vps)

        form_vps = QFormLayout()
        form_vps.setSpacing(10)

        self.vps_host_input = QLineEdit()
        self.vps_host_input.setPlaceholderText("مثال: 123.45.67.89")
        form_vps.addRow("عنوان السيرفر (IP):", self.vps_host_input)

        self.vps_ssh_port_input = QLineEdit("22")
        self.vps_ssh_port_input.setPlaceholderText("22")
        form_vps.addRow("منفذ SSH:", self.vps_ssh_port_input)

        self.vps_user_input = QLineEdit("root")
        self.vps_user_input.setPlaceholderText("root")
        form_vps.addRow("اسم المستخدم (SSH):", self.vps_user_input)

        self.vps_password_input = QLineEdit()
        self.vps_password_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.vps_password_input.setPlaceholderText("كلمة مرور SSH (اختياري إذا تستخدم مفتاح)")
        form_vps.addRow("كلمة مرور SSH:", self.vps_password_input)

        self.vps_project_path_input = QLineEdit("/var/www/project-hakbah")
        self.vps_project_path_input.setPlaceholderText("/var/www/project-hakbah")
        form_vps.addRow("مسار المشروع على السيرفر:", self.vps_project_path_input)

        self.vps_service_name_input = QLineEdit("hakbah-web")
        self.vps_service_name_input.setPlaceholderText("hakbah-web")
        form_vps.addRow("اسم خدمة Systemd:", self.vps_service_name_input)

        l_vps.addLayout(form_vps)
        lay_hosting.addWidget(self.f_vps)

        # --- Card 3: Cloud Platform Settings ---
        self.f_cloud = QFrame()
        self.f_cloud.setObjectName("StatCard")
        l_cloud = QVBoxLayout(self.f_cloud)
        l_cloud.setSpacing(12)

        title_cloud = QLabel("إعدادات المنصة السحابية")
        title_cloud.setStyleSheet("font-weight: bold; font-size: 15px; color: #1e293b;")
        l_cloud.addWidget(title_cloud)

        lbl_cloud_desc = QLabel(
            "أدخل بيانات الاتصال بمنصة الاستضافة السحابية المختارة.\n"
            "يمكنك العثور على هذه البيانات في لوحة تحكم المنصة."
        )
        lbl_cloud_desc.setWordWrap(True)
        lbl_cloud_desc.setStyleSheet("color: #64748b; font-size: 12px;")
        l_cloud.addWidget(lbl_cloud_desc)

        form_cloud = QFormLayout()
        form_cloud.setSpacing(10)

        self.cloud_api_key_input = QLineEdit()
        self.cloud_api_key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.cloud_api_key_input.setPlaceholderText("API Key أو Token الخاص بالمنصة")
        form_cloud.addRow("مفتاح API / Token:", self.cloud_api_key_input)

        self.cloud_project_id_input = QLineEdit()
        self.cloud_project_id_input.setPlaceholderText("معرف المشروع أو اسم التطبيق على المنصة")
        form_cloud.addRow("معرف المشروع / اسم التطبيق:", self.cloud_project_id_input)

        self.cloud_region_combo = QComboBox()
        self.cloud_region_combo.addItems([
            "تلقائي (Auto)",
            "أوروبا (EU - Frankfurt)",
            "أمريكا الشمالية (US - Oregon)",
            "آسيا (Asia - Singapore)",
            "الشرق الأوسط (ME - Bahrain)"
        ])
        form_cloud.addRow("المنطقة الجغرافية:", self.cloud_region_combo)

        l_cloud.addLayout(form_cloud)
        lay_hosting.addWidget(self.f_cloud)

        # --- Card 4: Status & Actions ---
        f_actions = QFrame()
        f_actions.setObjectName("StatCard")
        l_actions = QVBoxLayout(f_actions)
        l_actions.setSpacing(12)

        title_actions = QLabel("حالة الموقع والإجراءات السريعة")
        title_actions.setStyleSheet("font-weight: bold; font-size: 15px; color: #1e293b;")
        l_actions.addWidget(title_actions)

        self.lbl_hosting_status = QLabel("حالة الموقع: غير محدد")
        self.lbl_hosting_status.setStyleSheet("font-weight: bold; font-size: 13px; color: #64748b;")
        l_actions.addWidget(self.lbl_hosting_status)

        btn_box_hosting = QHBoxLayout()
        btn_box_hosting.setSpacing(10)

        btn_check_site = QPushButton("فحص حالة الموقع")
        btn_check_site.setObjectName("PrimaryBtn")
        btn_check_site.setStyleSheet("background-color: #3b82f6; color: white;")
        btn_check_site.clicked.connect(self.check_hosting_status)
        btn_box_hosting.addWidget(btn_check_site)

        btn_open_site = QPushButton("فتح الموقع في المتصفح")
        btn_open_site.setObjectName("PrimaryBtn")
        btn_open_site.setStyleSheet("background-color: #8b5cf6; color: white;")
        btn_open_site.clicked.connect(self.open_hosted_website)
        btn_box_hosting.addWidget(btn_open_site)

        l_actions.addLayout(btn_box_hosting)

        btn_box_hosting2 = QHBoxLayout()
        btn_box_hosting2.setSpacing(10)

        btn_save_hosting = QPushButton("حفظ إعدادات الاستضافة")
        btn_save_hosting.setObjectName("PrimaryBtn")
        btn_save_hosting.setStyleSheet("background-color: #10b981; color: white;")
        btn_save_hosting.clicked.connect(self.save_hosting_settings)
        btn_box_hosting2.addWidget(btn_save_hosting)

        btn_copy_deploy_guide = QPushButton("عرض دليل النشر")
        btn_copy_deploy_guide.setObjectName("PrimaryBtn")
        btn_copy_deploy_guide.setStyleSheet("background-color: #f59e0b; color: white;")
        btn_copy_deploy_guide.clicked.connect(self.show_deploy_guide)
        btn_box_hosting2.addWidget(btn_copy_deploy_guide)

        l_actions.addLayout(btn_box_hosting2)
        lay_hosting.addWidget(f_actions)

        lay_hosting.addStretch()
        tab_hosting.setWidget(con_hosting)
        self.company_settings_tabs.addTab(tab_hosting, "الاستضافة والنشر")

        layout.addWidget(self.company_settings_tabs)
        return page

    def refresh_cat_list(self):
        self.com.clear()
        filter_season_id = getattr(self, 'com_filter_season', None)
        selected_sid = filter_season_id.currentData() if filter_season_id else None
        
        query = self.db.query(db_mod.Category)
        if selected_sid and selected_sid != -1:
            query = query.filter(db_mod.Category.season_id == selected_sid)
        cats = query.all()

        for c in cats:
            self.com.addItem(c.name, c.id)
        self.refresh_numbers_list()
        self.refresh_cat_table(cats)

    def load_company_settings(self):
        keys = [
            "company_name",
            "company_legal_name",
            "company_commercial_record",
            "company_establishment_date",
            "company_logo_path"
        ]
        settings = {s.key: s.value for s in self.db.query(db_mod.Setting).filter(db_mod.Setting.key.in_(keys)).all()}
        self.company_name_input.setText(settings.get("company_name", ""))
        self.company_legal_name_input.setText(settings.get("company_legal_name", ""))
        self.company_record_input.setText(settings.get("company_commercial_record", ""))
        est_date = settings.get("company_establishment_date", "")
        if est_date:
            try:
                dt = datetime.datetime.strptime(est_date, "%Y-%m-%d").date()
                self.company_est_date.setDate(QDate(dt.year, dt.month, dt.day))
            except Exception:
                pass
        logo_path = settings.get("company_logo_path", "")
        self.company_logo_path = logo_path
        self.update_company_logo_preview(logo_path)
        if hasattr(self, "ent_staff_sms_template"):
            sms_cfg = db_mod.get_payment_sms_settings(self.db)
            self.ent_staff_sms_template.setPlainText(sms_cfg["template"])
            self.chk_staff_sms_prompt.setChecked(sms_cfg["prompt_enabled"])
        self.refresh_user_permissions_table()
        if hasattr(self, "load_db_connection_settings"):
            self.load_db_connection_settings()
        if hasattr(self, "load_hosting_settings"):
            self.load_hosting_settings()

    def set_setting(self, key, value):
        setting = self.db.query(db_mod.Setting).filter(db_mod.Setting.key == key).first()
        if not setting:
            setting = db_mod.Setting(key=key, value=value)
            self.db.add(setting)
        else:
            setting.value = value
        self.db.commit()

    def save_payment_sms_settings(self):
        if not hasattr(self, "ent_staff_sms_template"):
            return
        tpl = self.ent_staff_sms_template.toPlainText().strip() or db_mod.DEFAULT_PAYMENT_SMS_TEMPLATE
        enabled_val = "1" if self.chk_staff_sms_prompt.isChecked() else "0"
        self.set_setting("staff_payment_sms_template", tpl)
        self.set_setting("staff_payment_sms_prompt_enabled", enabled_val)
        self.ent_staff_sms_template.setPlainText(tpl)
        ModernDialog(self, "نجاح", "تم حفظ إعدادات رسالة تأكيد السداد النصية بنجاح.").exec()

    def save_company_info(self):
        self.set_setting("company_name", self.company_name_input.text().strip())
        self.set_setting("company_legal_name", self.company_legal_name_input.text().strip())
        self.set_setting("company_commercial_record", self.company_record_input.text().strip())
        self.set_setting("company_establishment_date", self.company_est_date.date().toString("yyyy-MM-dd"))
        if hasattr(self, "company_logo_path") and self.company_logo_path:
            self.set_setting("company_logo_path", self.company_logo_path)
        if hasattr(self, "ent_staff_sms_template"):
            tpl = self.ent_staff_sms_template.toPlainText().strip() or db_mod.DEFAULT_PAYMENT_SMS_TEMPLATE
            self.set_setting("staff_payment_sms_template", tpl)
            self.set_setting("staff_payment_sms_prompt_enabled", "1" if self.chk_staff_sms_prompt.isChecked() else "0")
        ModernDialog(self, "نجاح", "تم حفظ بيانات الشركة بنجاح.").exec()

    def select_company_logo(self):
        file_path, _ = QFileDialog.getOpenFileName(self, "اختر شعار الشركة", "", "صور (*.png *.jpg *.jpeg)")
        if not file_path:
            return
        import sys
        if getattr(sys, 'frozen', False):
            base_dir = os.path.dirname(sys.executable)
        else:
            base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        uploads_dir = os.path.join(base_dir, "uploads")
        os.makedirs(uploads_dir, exist_ok=True)
        ext = os.path.splitext(file_path)[1]
        dest = os.path.join(uploads_dir, f"company_logo{ext}")
        try:
            shutil.copy(file_path, dest)
            self.company_logo_path = dest
            self.update_company_logo_preview(dest)
            self.set_setting("company_logo_path", dest)
            ModernDialog(self, "نجاح", "تم حفظ شعار الشركة بنجاح.").exec()
        except Exception as e:
            ModernDialog(self, "خطأ", f"حدث خطأ أثناء حفظ الشعار: {e}").exec()

    def apply_company_logo_to_wheel(self):
        comp_setting = self.db.query(db_mod.Setting).filter(db_mod.Setting.key == "company_logo_path").first()
        logo_p = (comp_setting.value or "").strip() if comp_setting else getattr(self, "company_logo_path", "")
        if not logo_p or not os.path.exists(logo_p):
            ModernDialog(self, "تنبيه", "يرجى إضافة شعار الشركة أولاً ثم الضغط على هذا الزر.").exec()
            return
        self.set_setting("wheel_hub_logo_path", "__company_logo__")
        self.set_setting("wheel_hub_mode", "logo_with_text")
        ModernDialog(
            self, "تم التفعيل بنجاح ✅",
            "تم وضع شعار الشركة في القرص الذهبي بمنتصف عجلة القرعة!\n"
            "ويمكنك تخصيص طريقة عرضه ونصوص القرص من تبويب (إدارة السحوبات > إعداد القرعات)."
        ).exec()

    def update_company_logo_preview(self, logo_path):
        if logo_path and os.path.exists(logo_path):
            pix = QPixmap(logo_path)
            if not pix.isNull():
                self.company_logo_label.setPixmap(pix.scaled(self.company_logo_label.width(), self.company_logo_label.height(), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
                return
        self.company_logo_label.setText("لا يوجد شعار بعد")
        self.company_logo_label.setPixmap(QPixmap())

    def refresh_user_permissions_table(self):
        search_txt = self.user_search_input.text().strip()
        all_staff = self.db.query(db_mod.Staff).all()
        if hasattr(self, "lbl_users_summary_stats"):
            c_mgr = sum(1 for st in all_staff if (st.role or "") == "مدير")
            c_acc = sum(1 for st in all_staff if (st.role or "") == "محاسب")
            c_emp = sum(1 for st in all_staff if (st.role or "") == "موظف")
            c_viw = sum(1 for st in all_staff if (st.role or "") == "مشاهد")
            self.lbl_users_summary_stats.setText(
                f"الإجمالي: {len(all_staff)}  |  مدير: {c_mgr}  |  محاسب: {c_acc}  |  موظف: {c_emp}  |  مشاهد: {c_viw}"
            )

        query = self.db.query(db_mod.Staff)
        if search_txt:
            query = query.filter(
                (db_mod.Staff.name.like(f"%{search_txt}%"))
                | (db_mod.Staff.phone.like(f"%{search_txt}%"))
                | (db_mod.Staff.staff_id_code.like(f"%{search_txt}%"))
            )
        staff_members = query.order_by(db_mod.Staff.created_at.desc()).all()
        self.table_user_permissions.setRowCount(len(staff_members))
        roles = ["مدير", "محاسب", "موظف", "مشاهد"]
        current_logged_id = getattr(getattr(self, "logged_in_staff", None), "id", None)

        for i, s in enumerate(staff_members):
            item_name = QTableWidgetItem(s.name or "")
            item_name.setData(Qt.ItemDataRole.UserRole, s.id)
            self.table_user_permissions.setItem(i, 0, item_name)
            self.table_user_permissions.setItem(i, 1, QTableWidgetItem(s.phone or ""))
            self.table_user_permissions.setItem(i, 2, QTableWidgetItem(s.staff_id_code or ""))

            role_combo = QComboBox()
            role_combo.addItems(roles)
            if s.role and s.role in roles:
                role_combo.setCurrentText(s.role)
            else:
                role_combo.setCurrentText("موظف")
            role_combo.currentIndexChanged.connect(lambda _, sid=s.id, combo=role_combo: self.update_staff_role(sid, combo.currentText()))
            self.table_user_permissions.setCellWidget(i, 3, role_combo)

            # صفحة الإجراءات: زر تعديل + زر حذف
            actions_w = QWidget()
            actions_lay = QHBoxLayout(actions_w)
            actions_lay.setContentsMargins(4, 2, 4, 2)
            actions_lay.setSpacing(6)

            btn_edit = QPushButton("تعديل")
            btn_edit.setStyleSheet("background-color: #0284c7; color: white; border-radius: 4px; padding: 4px 10px; font-weight: bold;")
            btn_edit.clicked.connect(lambda _, sid=s.id: self.edit_user_from_settings(sid))

            btn_delete = QPushButton("حذف")
            btn_delete.setObjectName("DangerBtn")
            btn_delete.setStyleSheet("padding: 4px 10px;")
            if current_logged_id and s.id == current_logged_id:
                btn_delete.setEnabled(False)
                btn_delete.setToolTip("لا يمكنك حذف حسابك المسجل دخوله حالياً")
            btn_delete.clicked.connect(lambda _, sid=s.id: self.delete_staff_from_settings(sid))

            actions_lay.addWidget(btn_edit)
            actions_lay.addWidget(btn_delete)
            self.table_user_permissions.setCellWidget(i, 4, actions_w)

    def on_user_permissions_double_clicked(self, row, column):
        item = self.table_user_permissions.item(row, 0)
        if item:
            sid = item.data(Qt.ItemDataRole.UserRole)
            if sid:
                self.edit_user_from_settings(sid)

    def edit_user_from_settings(self, sid):
        staff = self.db.get(db_mod.Staff, sid)
        if not staff:
            ModernDialog(self, "خطأ", "لم يتم العثور على سجل الموظف").exec()
            return

        dlg = AddStaffDialog(self, is_edit=True)
        dlg.ent_name.setText(staff.name or "")
        dlg.ent_phone.setText(staff.phone or "")
        dlg.ent_staff_id.setText(staff.staff_id_code or "")
        if staff.role:
            dlg.role_combo.setCurrentText(staff.role)

        if dlg.exec():
            new_name = dlg.ent_name.text().strip()
            new_phone = dlg.ent_phone.text().strip()
            new_id = dlg.ent_staff_id.text().strip()
            new_pwd = dlg.ent_pwd.text().strip()
            new_role = dlg.role_combo.currentText()

            if not new_name or not new_id:
                ModernDialog(self, "خطأ", "يجب إدخال اسم الموظف ورقم الموظف الخاص").exec()
                return

            if new_pwd and len(new_pwd) < 6:
                ModernDialog(self, "خطأ", "يجب أن تكون كلمة المرور الجديدة 6 أحرف على الأقل.").exec()
                return

            if new_id != staff.staff_id_code:
                exists = self.db.query(db_mod.Staff).filter(
                    db_mod.Staff.staff_id_code == new_id,
                    db_mod.Staff.id != sid
                ).first()
                if exists:
                    ModernDialog(self, "خطأ", "رقم الموظف الجديد مسجل مسبقاً لموظف آخر").exec()
                    return

            if staff.role == "مدير" and new_role != "مدير":
                mgr_cnt = self.db.query(db_mod.Staff).filter(db_mod.Staff.role == "مدير").count()
                if mgr_cnt <= 1:
                    ModernDialog(self, "تنبيه", "لا يمكن تخفيض صلاحية آخر مدير في النظام.").exec()
                    return

            try:
                staff.name = new_name
                staff.phone = new_phone
                staff.staff_id_code = new_id
                staff.role = new_role
                if new_pwd:
                    staff.password = security.hash_password(new_pwd)
                self.db.commit()
                if getattr(self, "logged_in_staff", None) and self.logged_in_staff.id == staff.id:
                    self.logged_in_staff = staff
                    if hasattr(self, "update_logged_in_user"):
                        self.update_logged_in_user()
                self.refresh_user_permissions_table()
                if hasattr(self, 'load_staff_list'):
                    try:
                        self.load_staff_list()
                    except Exception:
                        pass
                ModernDialog(self, "نجاح", f"تم تعديل بيانات الموظف ({new_name}) بنجاح").exec()
            except Exception as e:
                self.db.rollback()
                ModernDialog(self, "خطأ", f"حدث خطأ أثناء حفظ التعديلات: {e}").exec()

    def update_staff_role(self, sid, role):
        staff = self.db.get(db_mod.Staff, sid)
        if not staff:
            return
        if staff.role == "مدير" and role != "مدير":
            mgr_cnt = self.db.query(db_mod.Staff).filter(db_mod.Staff.role == "مدير").count()
            if mgr_cnt <= 1:
                ModernDialog(self, "تنبيه", "لا يمكن تخفيض صلاحية آخر مدير في النظام.").exec()
                self.refresh_user_permissions_table()
                return
        staff.role = role
        self.db.commit()
        if getattr(self, "logged_in_staff", None) and self.logged_in_staff.id == staff.id:
            self.logged_in_staff = staff
            if hasattr(self, "update_logged_in_user"):
                self.update_logged_in_user()
        self.refresh_user_permissions_table()

    def delete_staff_from_settings(self, sid):
        current_logged_id = getattr(getattr(self, "logged_in_staff", None), "id", None)
        if current_logged_id and current_logged_id == sid:
            ModernDialog(self, "تنبيه", "لا يمكنك حذف حسابك المسجل دخوله حالياً.").exec()
            return
        staff = self.db.get(db_mod.Staff, sid)
        if not staff:
            return
        if staff.role == "مدير":
            mgr_cnt = self.db.query(db_mod.Staff).filter(db_mod.Staff.role == "مدير").count()
            if mgr_cnt <= 1:
                ModernDialog(self, "تنبيه", "لا يمكن حذف آخر مدير في النظام.").exec()
                return
        if ModernDialog(self, "تأكيد", f"هل أنت متأكد من حذف الموظف ({staff.name})؟", is_confirm=True).exec():
            self.db.delete(staff)
            self.db.commit()
            self.refresh_user_permissions_table()
            if hasattr(self, 'load_staff_list'):
                try:
                    self.load_staff_list()
                except Exception:
                    pass

    def add_user_from_settings(self):
        dlg = AddStaffDialog(self)
        if dlg.exec():
            name = dlg.ent_name.text().strip()
            phone = dlg.ent_phone.text().strip()
            s_id = dlg.ent_staff_id.text().strip()
            pwd = dlg.ent_pwd.text().strip()
            role = dlg.role_combo.currentText() if hasattr(dlg, 'role_combo') else "موظف"
            exists = self.db.query(db_mod.Staff).filter(db_mod.Staff.staff_id_code == s_id).first()
            if exists:
                ModernDialog(self, "خطأ", "رقم الموظف هذا مسجل مسبقاً").exec()
                return
            try:
                new_staff = db_mod.Staff(
                    name=name,
                    phone=phone,
                    staff_id_code=s_id,
                    password=security.hash_password(pwd),
                    role=role
                )
                self.db.add(new_staff)
                self.db.commit()
                self.refresh_user_permissions_table()
                ModernDialog(self, "نجاح", "تم إنشاء حساب الموظف بنجاح").exec()
            except Exception as e:
                self.db.rollback()
                ModernDialog(self, "خطأ", str(e)).exec()
    def refresh_cat_table(self, cats):
        self.table_cats.setRowCount(len(cats))
        for i, c in enumerate(cats):
            self.table_cats.setItem(i, 0, QTableWidgetItem(c.name))

            # Season Name
            s_name = c.season.name if (hasattr(c, 'season') and c.season) else "—"
            s_item = QTableWidgetItem(s_name)
            s_item.setForeground(QColor("#0369a1"))
            self.table_cats.setItem(i, 1, s_item)

            self.table_cats.setItem(i, 2, QTableWidgetItem(f"{c.amount:,.2f}"))
            
            prize = getattr(c, 'prize_amount', 0.0)
            self.table_cats.setItem(i, 3, QTableWidgetItem(f"{prize:,.2f}"))
            
            # Number count & reservations
            nums = c.available_numbers if hasattr(c, 'available_numbers') and c.available_numbers else []
            total_n = len(nums)
            res_n = sum(1 for n in nums if n.is_reserved)
            num_item = QTableWidgetItem(f"{total_n} رقم ({res_n} محجوز)" if total_n > 0 else "لا توجد أرقام")
            if total_n > 0 and res_n >= total_n:
                num_item.setForeground(QColor("#ef4444")) # Red if full
            elif total_n > 0:
                num_item.setForeground(QColor("#059669")) # Green if has capacity
            else:
                num_item.setForeground(QColor("#94a3b8"))
            self.table_cats.setItem(i, 4, num_item)

            # Action buttons container
            container = QWidget()
            btn_layout = QHBoxLayout(container)
            btn_layout.setContentsMargins(4, 2, 4, 2)
            btn_layout.setSpacing(6)

            btn_grp = QPushButton("➕ مجموعة جديدة")
            btn_grp.setObjectName("PrimaryBtn")
            btn_grp.setStyleSheet("background-color: #059669; color: white; border: none; font-size: 11px; padding: 4px 8px; font-weight: bold;")
            btn_grp.setToolTip("فتح وتوليد مجموعة جديدة فوراً بنفس إعدادات هذه الفئة")
            btn_grp.clicked.connect(lambda checked, cid=c.id: self.create_new_group_batch(cid))
            btn_layout.addWidget(btn_grp)

            btn_edit = QPushButton("تعديل")
            btn_edit.setObjectName("PrimaryBtn")
            btn_edit.setStyleSheet("background-color: #f1f5f9; color: #334155; border: 1px solid #cbd5e1; font-size: 11px;")
            btn_edit.clicked.connect(lambda checked, cid=c.id: self.edit_category(cid))
            btn_layout.addWidget(btn_edit)

            btn_del = QPushButton("حذف")
            btn_del.setObjectName("DangerBtn")
            btn_del.setStyleSheet("font-size: 11px;")
            btn_del.clicked.connect(lambda checked, cid=c.id: self.delete_category(cid))
            btn_layout.addWidget(btn_del)

            self.table_cats.setCellWidget(i, 5, container)

    def create_new_group_batch_from_top(self):
        cats = self.db.query(db_mod.Category).all()
        selected_cat = cats[0] if cats else None
        self.create_new_group_batch(selected_cat.id if selected_cat else None)
    def refresh_numbers_list(self):
        cat_id = self.com.currentData()
        if not cat_id:
            self.table_nums.setRowCount(0)
            return
            
        nums = self.db.query(db_mod.SubscriberNumber).filter(db_mod.SubscriberNumber.category_id == cat_id).all()
        self.table_nums.setRowCount(len(nums))
        for i, n in enumerate(nums):
            self.table_nums.setItem(i, 0, QTableWidgetItem(n.number))
            
            status = "محجوز" if n.is_reserved else "متاح"
            st_item = QTableWidgetItem(status)
            if n.is_reserved: st_item.setForeground(QColor("#ef4444"))
            else: st_item.setForeground(QColor("#2e7d32"))
            self.table_nums.setItem(i, 1, st_item)
            
            btn_del = QPushButton("حذف")
            btn_del.setObjectName("DangerBtn")
            btn_del.setEnabled(not n.is_reserved)
            btn_del.clicked.connect(lambda checked, nid=n.id: self.delete_number(nid))
            self.table_nums.setCellWidget(i, 2, btn_del)
    def add_category(self):
        name = self.en1.text().strip()
        amount_str = self.en2.text().strip()
        prize_str = self.en3.text().strip()
        
        if not name or not amount_str:
            ModernDialog(self, "خطأ", "يرجى ملء الحقول المطلوبة").exec()
            return
            
        try:
            amount = float(amount_str)
            prize = float(prize_str) if prize_str else 0.0
            if amount <= 0:
                ModernDialog(self, "خطأ", "المبلغ اليومي يجب أن يكون أكبر من صفر").exec()
                return
            if prize < 0:
                ModernDialog(self, "خطأ", "مبلغ الجائزة لا يمكن أن يكون سالباً").exec()
                return

            season_id = self.com_add_cat_season.currentData() if hasattr(self, 'com_add_cat_season') else None
            if not season_id or season_id == -1:
                curr_s = db_mod.get_current_season(self.db)
                season_id = curr_s.id if curr_s else None

            # منع تكرار الاسم داخل نفس الموسم فقط (يُسمح بنفس الاسم في موسم آخر)
            q_exists = self.db.query(db_mod.Category).filter(db_mod.Category.name == name)
            if season_id:
                q_exists = q_exists.filter(db_mod.Category.season_id == season_id)
            if q_exists.first():
                ModernDialog(self, "خطأ", "هذا الاسم موجود بالفعل في نفس الموسم").exec()
                return

            self.db.add(db_mod.Category(name=name, amount=amount, prize_amount=prize, season_id=season_id))
            self.db.commit()
            self.en1.clear(); self.en2.clear(); self.en3.clear()
            self._refresh_after_category_change()
            ModernDialog(self, "نجاح", "تمت إضافة الفئة بنجاح").exec()
        except ValueError:
            ModernDialog(self, "خطأ", "المبلغ يجب أن يكون رقماً").exec()
        except Exception as e:
            self.db.rollback()
            ModernDialog(self, "خطأ", f"حدث خطأ أثناء إضافة الفئة: {e}").exec()

    def _refresh_after_category_change(self):
        """تحديث شامل وآمن لكل الشاشات المرتبطة بالفئات بعد أي إضافة/تعديل/حذف."""
        if hasattr(self, 'refresh_all_category_views'):
            try:
                self.refresh_all_category_views()
                return
            except Exception:
                pass
        for m_name in ('refresh_cat_list', 'refresh_seasons_list', 'refresh_cycles_cat_list'):
            if hasattr(self, m_name):
                try:
                    getattr(self, m_name)()
                except Exception:
                    pass
    def edit_category(self, cid):
        cat = self.db.get(db_mod.Category, cid)
        if not cat: return
        
        dialog = CategoryEditDialog(self, cat)
        if dialog.exec():
            try:
                old_name = cat.name
                new_name = dialog.ent_name.text().strip()
                new_amount_str = dialog.ent_amount.text().strip()
                new_prize_str = dialog.ent_prize.text().strip()
                new_season_id = dialog.combo_season.currentData()
                
                if not new_name or not new_amount_str:
                    ModernDialog(self, "خطأ", "يرجى ملء الحقول المطلوبة").exec()
                    return
                    
                new_amount = float(new_amount_str)
                new_prize = float(new_prize_str) if new_prize_str else 0.0
                if new_amount <= 0:
                    ModernDialog(self, "خطأ", "المبلغ اليومي يجب أن يكون أكبر من صفر").exec()
                    return
                if new_prize < 0:
                    ModernDialog(self, "خطأ", "مبلغ الجائزة لا يمكن أن يكون سالباً").exec()
                    return

                old_season_id = cat.season_id
                target_season_id = new_season_id if (new_season_id and new_season_id != -1) else old_season_id

                # منع تغيير موسم فئة فيها مشتركون (حتى لا ينفصل المشتركون عن فئتهم)
                if target_season_id != old_season_id:
                    q_has_subs = self.db.query(db_mod.Subscriber).filter(db_mod.Subscriber.category == old_name)
                    if old_season_id:
                        q_has_subs = q_has_subs.filter(db_mod.Subscriber.season_id == old_season_id)
                    if q_has_subs.count() > 0:
                        ModernDialog(self, "خطأ", "لا يمكن نقل فئة تحتوي على مشتركين إلى موسم آخر.").exec()
                        return

                if new_name != old_name or target_season_id != old_season_id:
                    q_exists = self.db.query(db_mod.Category).filter(
                        db_mod.Category.name == new_name,
                        db_mod.Category.id != cat.id
                    )
                    if target_season_id:
                        q_exists = q_exists.filter(db_mod.Category.season_id == target_season_id)
                    if q_exists.first():
                        ModernDialog(self, "خطأ", "هذا الاسم موجود بالفعل في نفس الموسم").exec()
                        return

                if new_name != old_name:
                    # تحديث اسم الفئة لمشتركي ومصاريف نفس الموسم فقط (عدم المساس بالمواسم الأخرى)
                    q_upd_subs = self.db.query(db_mod.Subscriber).filter(db_mod.Subscriber.category == old_name)
                    q_upd_exp = self.db.query(db_mod.Expense).filter(db_mod.Expense.subscriber_category == old_name)
                    if old_season_id:
                        q_upd_subs = q_upd_subs.filter(db_mod.Subscriber.season_id == old_season_id)
                        q_upd_exp = q_upd_exp.filter(db_mod.Expense.season_id == old_season_id)
                    q_upd_subs.update({db_mod.Subscriber.category: new_name}, synchronize_session=False)
                    q_upd_exp.update({db_mod.Expense.subscriber_category: new_name}, synchronize_session=False)

                cat.name = new_name
                cat.amount = new_amount
                cat.prize_amount = new_prize
                if target_season_id:
                    cat.season_id = target_season_id
                self.db.commit()
                self._refresh_after_category_change()
                ModernDialog(self, "نجاح", "تم تعديل الفئة بنجاح").exec()
            except ValueError:
                ModernDialog(self, "خطأ", "المبلغ يجب أن يكون رقماً").exec()
            except Exception as e:
                self.db.rollback()
                ModernDialog(self, "خطأ", f"حدث خطأ: {e}").exec()
    def create_new_group_batch(self, cid):
        cat = self.db.get(db_mod.Category, cid)
        if not cat: return
        dlg = CreateGroupBatchDialog(self, cat)
        if dlg.exec():
            try:
                name = dlg.ent_name.text().strip()
                amount = float(dlg.ent_amount.text().strip())
                prize = float(dlg.ent_prize.text().strip())
                cycles = int(dlg.ent_cycles.text().strip())
                inst = int(dlg.ent_inst.text().strip())
                start_date_q = dlg.dt_start.date()
                start_date = datetime.datetime(start_date_q.year(), start_date_q.month(), start_date_q.day())
                season_id = dlg.combo_season.currentData() if hasattr(dlg, 'combo_season') else None
                if not season_id and cat:
                    season_id = cat.season_id
                if not season_id and hasattr(self, 'get_active_season_id'):
                    act_sid = self.get_active_season_id()
                    if act_sid and act_sid != -1:
                        season_id = act_sid
                if not season_id:
                    curr_s = db_mod.get_current_season(self.db)
                    season_id = curr_s.id if curr_s else None
                
                prefix = dlg.ent_prefix.text().strip()
                num_start = int(dlg.ent_num_start.text().strip())
                num_end = int(dlg.ent_num_end.text().strip())
                
                if num_start > num_end:
                    ModernDialog(self, "خطأ", "رقم البداية يجب أن يكون أصغر من رقم النهاية").exec()
                    return

                exists = self.db.query(db_mod.Category).filter(db_mod.Category.name == name).first()
                if exists:
                    ModernDialog(self, "خطأ", "هذا الاسم موجود بالفعل، يرجى اختيار اسم مختلف للمجموعة.").exec()
                    return
                
                new_cat = db_mod.Category(
                    name=name,
                    amount=amount,
                    prize_amount=prize,
                    max_cycles=cycles,
                    max_installments=inst,
                    start_date=start_date,
                    is_active=True,
                    season_id=season_id
                )
                self.db.add(new_cat)
                self.db.flush()
                
                nums_to_add = []
                for i in range(num_start, num_end + 1):
                    formatted_num = f"{prefix}{i:02d}" if (num_end >= 10 and len(str(i)) < 2) else f"{prefix}{i}"
                    nums_to_add.append(db_mod.SubscriberNumber(
                        number=formatted_num,
                        category_id=new_cat.id,
                        is_reserved=False
                    ))
                self.db.bulk_save_objects(nums_to_add)
                self.db.commit()
                
                if hasattr(self, 'refresh_all_category_views'):
                    self.refresh_all_category_views()
                else:
                    self.refresh_cat_list()
                    if hasattr(self, 'refresh_seasons_list'):
                        self.refresh_seasons_list()
                ModernDialog(self, "نجاح", f"تم إنشاء المجموعة '{name}' بنجاح وتوليد {len(nums_to_add)} رقماً لها.").exec()
            except Exception as e:
                self.db.rollback()
                ModernDialog(self, "خطأ", f"حدث خطأ أثناء إنشاء المجموعة: {e}").exec()

    # --- SEASONS MANAGEMENT METHODS ---
    def save_public_registration_season_settings(self):
        """حفظ إعدادات الموسم المعروض للتسجيل في الواجهة الرئيسية للموقع وعدد أيام التسجيل المبكر."""
        try:
            sel_val = self.com_public_reg_season.currentData() if hasattr(self, 'com_public_reg_season') else "auto"
            days_txt = self.ent_early_reg_days.text().strip() if hasattr(self, 'ent_early_reg_days') else "30"
            if not days_txt.isdigit() or int(days_txt) < 0 or int(days_txt) > 365:
                ModernDialog(self, "تنبيه", "يرجى إدخال عدد أيام صحيح بين 0 و 365.").exec()
                return

            for k, v in (
                ("public_registration_season_id", str(sel_val or "auto")),
                ("early_registration_days", str(int(days_txt))),
            ):
                row = self.db.query(db_mod.Setting).filter(db_mod.Setting.key == k).first()
                if row:
                    row.value = v
                else:
                    self.db.add(db_mod.Setting(key=k, value=v))
            self.db.commit()
            self.refresh_seasons_list()
            pub_s, is_early = db_mod.get_public_registration_season(self.db)
            pub_name = pub_s.name if pub_s else "غير محدد"
            extra = " (تسجيل مبكر)" if is_early else ""
            ModernDialog(
                self,
                "نجاح",
                f"تم حفظ إعدادات عرض الموقع بنجاح.\nالموسم الظاهر حالياً للزوار في الموقع: {pub_name}{extra}"
            ).exec()
        except Exception as e:
            self.db.rollback()
            ModernDialog(self, "خطأ", f"تعذر حفظ الإعدادات: {e}").exec()

    def refresh_seasons_list(self):
        seasons = db_mod.get_all_seasons(self.db)
        pub_season, pub_is_early = db_mod.get_public_registration_season(self.db)
        pub_season_id = pub_season.id if pub_season else None

        if hasattr(self, 'com_public_reg_season'):
            override_row = self.db.query(db_mod.Setting).filter(db_mod.Setting.key == "public_registration_season_id").first()
            days_row = self.db.query(db_mod.Setting).filter(db_mod.Setting.key == "early_registration_days").first()
            saved_override = str(override_row.value or "auto").strip() if override_row else "auto"
            saved_days = str(days_row.value or "30").strip() if days_row else "30"

            if hasattr(self, 'ent_early_reg_days'):
                self.ent_early_reg_days.setText(saved_days if saved_days.isdigit() else "30")

            self.com_public_reg_season.blockSignals(True)
            self.com_public_reg_season.clear()
            self.com_public_reg_season.addItem(f"تلقائي (قبل البدء بـ {saved_days} يوماً)", "auto")
            for s in seasons:
                self.com_public_reg_season.addItem(f"{s.name} (يدوي)", str(s.id))
            idx_ov = self.com_public_reg_season.findData(saved_override)
            self.com_public_reg_season.setCurrentIndex(idx_ov if idx_ov >= 0 else 0)
            self.com_public_reg_season.blockSignals(False)

        if hasattr(self, 'table_seasons'):
            self.table_seasons.setRowCount(len(seasons))
            for i, s in enumerate(seasons):
                self.table_seasons.setItem(i, 0, QTableWidgetItem(s.name or ""))
                self.table_seasons.setItem(i, 1, QTableWidgetItem(str(s.season_number or i + 1)))
                
                st_map = {"active": "نشط 🟢", "upcoming": "قريباً 🟡", "completed": "مكتمل 🔵", "archived": "مؤرشف ⚪"}
                self.table_seasons.setItem(i, 2, QTableWidgetItem(st_map.get(s.status, s.status or "")))

                badges = []
                if s.is_current:
                    badges.append("الموسم الحالي ⭐")
                if pub_season_id and s.id == pub_season_id:
                    badges.append("🌐 بالموقع (مبكر)" if pub_is_early else "🌐 بالموقع")
                curr_item = QTableWidgetItem(" | ".join(badges) if badges else "—")
                if s.is_current:
                    curr_item.setForeground(QColor("#059669"))
                    curr_item.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
                elif pub_season_id and s.id == pub_season_id:
                    curr_item.setForeground(QColor("#0284c7"))
                    curr_item.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
                self.table_seasons.setItem(i, 3, curr_item)

                cat_count = self.db.query(db_mod.Category).filter(db_mod.Category.season_id == s.id).count()
                self.table_seasons.setItem(i, 4, QTableWidgetItem(f"{cat_count} فئات"))

                d_str = s.start_date.strftime("%Y-%m-%d") if s.start_date else "غير محدد"
                self.table_seasons.setItem(i, 5, QTableWidgetItem(d_str))

                container = QWidget()
                btn_lay = QHBoxLayout(container)
                btn_lay.setContentsMargins(4, 2, 4, 2)
                btn_lay.setSpacing(6)

                if not s.is_current:
                    btn_curr = QPushButton("تحديد كنشط")
                    btn_curr.setObjectName("PrimaryBtn")
                    btn_curr.setStyleSheet("background-color: #0d9488; color: white; border: none; font-size: 11px; padding: 4px 8px;")
                    btn_curr.clicked.connect(lambda checked, sid=s.id: self.set_season_as_current(sid))
                    btn_lay.addWidget(btn_curr)

                btn_edit = QPushButton("تعديل")
                btn_edit.setObjectName("PrimaryBtn")
                btn_edit.setStyleSheet("background-color: #f1f5f9; color: #334155; border: 1px solid #cbd5e1; font-size: 11px;")
                btn_edit.clicked.connect(lambda checked, sid=s.id: self.edit_season(sid))
                btn_lay.addWidget(btn_edit)

                btn_del = QPushButton("حذف")
                btn_del.setObjectName("DangerBtn")
                btn_del.setStyleSheet("font-size: 11px;")
                btn_del.setEnabled(not s.is_current and cat_count == 0)
                btn_del.clicked.connect(lambda checked, sid=s.id: self.delete_season(sid))
                btn_lay.addWidget(btn_del)

                self.table_seasons.setCellWidget(i, 6, container)

        if hasattr(self, 'com_add_cat_season'):
            curr_id = self.com_add_cat_season.currentData()
            self.com_add_cat_season.blockSignals(True)
            self.com_add_cat_season.clear()
            for s in seasons:
                label = f"{s.name} (الحالي)" if s.is_current else s.name
                self.com_add_cat_season.addItem(label, s.id)
            if curr_id:
                idx = self.com_add_cat_season.findData(curr_id)
                if idx >= 0: self.com_add_cat_season.setCurrentIndex(idx)
            else:
                curr_s = next((s for s in seasons if s.is_current), None)
                if curr_s:
                    idx = self.com_add_cat_season.findData(curr_s.id)
                    if idx >= 0: self.com_add_cat_season.setCurrentIndex(idx)
            self.com_add_cat_season.blockSignals(False)

        if hasattr(self, 'com_filter_season'):
            curr_filter = self.com_filter_season.currentData()
            self.com_filter_season.blockSignals(True)
            self.com_filter_season.clear()
            self.com_filter_season.addItem("جميع المواسم", -1)
            for s in seasons:
                label = f"{s.name} (الحالي)" if s.is_current else s.name
                self.com_filter_season.addItem(label, s.id)
            if curr_filter is not None and curr_filter != -1:
                idx = self.com_filter_season.findData(curr_filter)
                if idx >= 0: self.com_filter_season.setCurrentIndex(idx)
            self.com_filter_season.blockSignals(False)

        if hasattr(self, 'update_header_season_selector'):
            self.update_header_season_selector()

    def add_season(self):
        dlg = SeasonDialog(self)
        if dlg.exec():
            name = dlg.ent_name.text().strip()
            num_str = dlg.ent_number.text().strip()
            code = dlg.ent_code.text().strip()
            status = dlg.combo_status.currentData()
            is_current = dlg.chk_current.isChecked()
            start_q = dlg.dt_start.date()
            start_date = datetime.datetime(start_q.year(), start_q.month(), start_q.day())
            end_q = dlg.dt_end.date()
            end_date = datetime.datetime(end_q.year(), end_q.month(), end_q.day())
            desc = dlg.ent_desc.toPlainText().strip()

            try:
                num = int(num_str) if num_str else 1
            except ValueError:
                num = 1

            if is_current:
                self.db.query(db_mod.Season).update({db_mod.Season.is_current: False})

            new_season = db_mod.Season(
                name=name,
                season_number=num,
                code=code,
                status=status,
                is_current=is_current,
                start_date=start_date,
                end_date=end_date,
                description=desc
            )
            self.db.add(new_season)
            self.db.commit()
            self.refresh_seasons_list()
            self.refresh_cat_list()
            ModernDialog(self, "نجاح", f"تم إنشاء الموسم '{name}' بنجاح.").exec()

    def edit_season(self, season_id):
        s = self.db.get(db_mod.Season, season_id)
        if not s: return
        dlg = SeasonDialog(self, season=s)
        if dlg.exec():
            name = dlg.ent_name.text().strip()
            num_str = dlg.ent_number.text().strip()
            code = dlg.ent_code.text().strip()
            status = dlg.combo_status.currentData()
            is_current = dlg.chk_current.isChecked()
            start_q = dlg.dt_start.date()
            start_date = datetime.datetime(start_q.year(), start_q.month(), start_q.day())
            end_q = dlg.dt_end.date()
            end_date = datetime.datetime(end_q.year(), end_q.month(), end_q.day())
            desc = dlg.ent_desc.toPlainText().strip()

            try:
                num = int(num_str) if num_str else s.season_number
            except ValueError:
                num = s.season_number

            if is_current and not s.is_current:
                self.db.query(db_mod.Season).update({db_mod.Season.is_current: False})

            s.name = name
            s.season_number = num
            s.code = code
            s.status = status
            s.is_current = is_current
            s.start_date = start_date
            s.end_date = end_date
            s.description = desc
            self.db.commit()
            self.refresh_seasons_list()
            self.refresh_cat_list()
            ModernDialog(self, "نجاح", f"تم تعديل بيانات الموسم '{name}' بنجاح.").exec()

    def set_season_as_current(self, season_id):
        res = db_mod.set_current_season(self.db, season_id)
        if res:
            if hasattr(self, 'update_header_season_selector'):
                try:
                    self.update_header_season_selector()
                except Exception:
                    pass
            self._refresh_after_category_change()
            ModernDialog(self, "نجاح", f"تم تعيين '{res.name}' كموسم نشط حالي بنجاح.").exec()

    def delete_season(self, season_id):
        s = self.db.get(db_mod.Season, season_id)
        if not s: return
        if s.is_current:
            ModernDialog(self, "خطأ", "لا يمكن حذف الموسم النشط الحالي.").exec()
            return
        cat_count = self.db.query(db_mod.Category).filter(db_mod.Category.season_id == season_id).count()
        if cat_count > 0:
            ModernDialog(self, "خطأ", f"لا يمكن حذف هذا الموسم لاحتوائه على {cat_count} فئات.").exec()
            return
        sub_count = self.db.query(db_mod.Subscriber).filter(db_mod.Subscriber.season_id == season_id).count()
        exp_count = self.db.query(db_mod.Expense).filter(db_mod.Expense.season_id == season_id).count()
        win_count = self.db.query(db_mod.Winner).filter(db_mod.Winner.season_id == season_id).count()
        if sub_count > 0 or exp_count > 0 or win_count > 0:
            ModernDialog(
                self,
                "خطأ",
                f"لا يمكن حذف هذا الموسم لوجود سجلات مرتبطة به (مشتركون: {sub_count} | مصاريف: {exp_count} | فائزون: {win_count})."
            ).exec()
            return
        if ModernDialog(self, "تأكيد", f"هل أنت متأكد من حذف الموسم '{s.name}'؟", is_confirm=True).exec():
            self.db.delete(s)
            self.db.commit()
            if hasattr(self, 'update_header_season_selector'):
                try:
                    self.update_header_season_selector()
                except Exception:
                    pass
            self.refresh_seasons_list()
            ModernDialog(self, "نجاح", "تم حذف الموسم بنجاح.").exec()

    def delete_category(self, cid):
        # Check if category has subscribers
        cat = self.db.get(db_mod.Category, cid)
        if not cat: return
        
        q_sub_cnt = self.db.query(db_mod.Subscriber).filter(db_mod.Subscriber.category == cat.name)
        if cat.season_id:
            q_sub_cnt = q_sub_cnt.filter(db_mod.Subscriber.season_id == cat.season_id)
        sub_count = q_sub_cnt.count()
        if sub_count > 0:
            ModernDialog(self, "خطأ", f"لا يمكن حذف هذه الفئة لوجود {sub_count} مشترك فيها").exec()
            return

        reserved_cnt = self.db.query(db_mod.SubscriberNumber).filter(
            db_mod.SubscriberNumber.category_id == cid,
            db_mod.SubscriberNumber.is_reserved == True
        ).count()
        if reserved_cnt > 0:
            ModernDialog(self, "خطأ", f"لا يمكن حذف هذه الفئة لوجود {reserved_cnt} رقم محجوز فيها").exec()
            return
            
        if ModernDialog(self, "تأكيد", f"هل أنت متأكد من حذف الفئة '{cat.name}'؟ سيتم حذف جميع الأرقام المرتبطة بها أيضاً.", is_confirm=True).exec():
            try:
                # Delete numbers first
                self.db.query(db_mod.SubscriberNumber).filter(db_mod.SubscriberNumber.category_id == cid).delete(synchronize_session=False)
                self.db.delete(cat)
                self.db.commit()
                self._refresh_after_category_change()
            except Exception as e:
                self.db.rollback()
                ModernDialog(self, "خطأ", f"تعذر حذف الفئة: {e}").exec()
    def add_numbers(self):
        cat_id = self.com.currentData()
        if not cat_id: return
        
        prefix = self.en_prefix.text().strip()
        try:
            start = int(self.en_start.text().strip())
            end = int(self.en_end.text().strip())
            
            if start <= 0 or end <= 0:
                ModernDialog(self, "خطأ", "يجب أن تكون أرقام البداية والنهاية أكبر من صفر").exec()
                return
            if start > end:
                ModernDialog(self, "خطأ", "رقم البداية يجب أن يكون أصغر من أو يساوي رقم النهاية").exec()
                return
            total_req = end - start + 1
            if total_req > 2000:
                ModernDialog(self, "خطأ", "الحد الأقصى للتوليد في الدفعة الواحدة هو 2000 رقم لضمان سرعة النظام.").exec()
                return

            # فحص تنبيهي لتعارض البادئة مع فئة/مجموعة أخرى في نفس الموسم
            target_cat = self.db.get(db_mod.Category, cat_id)
            if prefix and target_cat:
                q_other_cats = self.db.query(db_mod.Category.id, db_mod.Category.name).filter(db_mod.Category.id != cat_id)
                if target_cat.season_id:
                    q_other_cats = q_other_cats.filter(db_mod.Category.season_id == target_cat.season_id)
                other_cats = q_other_cats.all()
                other_ids = [r[0] for r in other_cats]
                if other_ids:
                    conflict_num = self.db.query(db_mod.SubscriberNumber).filter(
                        db_mod.SubscriberNumber.category_id.in_(other_ids),
                        db_mod.SubscriberNumber.number.like(f"{prefix}%")
                    ).first()
                    if conflict_num:
                        other_name = next((r[1] for r in other_cats if r[0] == conflict_num.category_id), "فئة أخرى")
                        warn_msg = (
                            f"تنبيه: البادئة '{prefix}' مستخدمة مسبقاً في ({other_name}) ضمن نفس الموسم "
                            f"(مثل: {conflict_num.number}).\nهل تريد المتابعة رغم ذلك؟"
                        )
                        if not ModernDialog(self, "تحذير تعارض بادئة", warn_msg, is_confirm=True).exec():
                            return

            existing_nums = {
                r[0] for r in self.db.query(db_mod.SubscriberNumber.number)
                .filter(db_mod.SubscriberNumber.category_id == cat_id).all()
            }

            new_objs = []
            for i in range(start, end + 1):
                num_str = f"{prefix}{i}"
                if num_str not in existing_nums:
                    new_objs.append(db_mod.SubscriberNumber(number=num_str, category_id=cat_id))
                    existing_nums.add(num_str)
            
            if new_objs:
                self.db.add_all(new_objs)
            self.db.commit()
            self.refresh_numbers_list()
            ModernDialog(self, "نجاح", f"تمت إضافة {len(new_objs)} رقم جديد").exec()
            self.en_start.clear(); self.en_end.clear()
        except ValueError:
            ModernDialog(self, "خطأ", "يرجى إدخال أرقام صحيحة للبداية والنهاية").exec()
        except Exception as e:
            self.db.rollback()
            ModernDialog(self, "خطأ", f"حدث خطأ أثناء توليد الأرقام: {e}").exec()

    def delete_all_unreserved_numbers(self):
        cat_id = self.com.currentData() if hasattr(self, 'com') else None
        if not cat_id:
            return
        unreserved_cnt = self.db.query(db_mod.SubscriberNumber).filter(
            db_mod.SubscriberNumber.category_id == cat_id,
            db_mod.SubscriberNumber.is_reserved == False
        ).count()
        if unreserved_cnt == 0:
            ModernDialog(self, "تنبيه", "لا توجد أرقام غير محجوزة لحذفها في هذه الفئة.").exec()
            return
        cat_name = self.com.currentText()
        if ModernDialog(
            self,
            "تأكيد الحذف الجماعي",
            f"هل أنت متأكد من حذف جميع الأرقام غير المحجوزة ({unreserved_cnt} رقم) في ({cat_name})؟\n(لن يتم المساس بأي رقم محجوز لمشترك)",
            is_confirm=True
        ).exec():
            try:
                self.db.query(db_mod.SubscriberNumber).filter(
                    db_mod.SubscriberNumber.category_id == cat_id,
                    db_mod.SubscriberNumber.is_reserved == False
                ).delete(synchronize_session=False)
                self.db.commit()
                self.refresh_numbers_list()
                self.refresh_cat_list()
                ModernDialog(self, "نجاح", f"تم حذف {unreserved_cnt} رقم غير محجوز بنجاح.").exec()
            except Exception as e:
                self.db.rollback()
                ModernDialog(self, "خطأ", f"حدث خطأ أثناء الحذف: {e}").exec()
    def delete_number(self, nid):
        if ModernDialog(self, "تأكيد", "هل أنت متأكد من حذف هذا الرقم؟", is_confirm=True).exec():
            n = self.db.get(db_mod.SubscriberNumber, nid)
            if n and not n.is_reserved:
                self.db.delete(n)
                self.db.commit()
                self.refresh_numbers_list()

    def create_backup(self):
        try:
            import sys
            import sqlite3
            if getattr(sys, 'frozen', False):
                base_dir = os.path.dirname(sys.executable)
            else:
                base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

            default_name = f"hakbah_backup_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.db"
            file_path, _ = QFileDialog.getSaveFileName(self, "حفظ النسخة الاحتياطية", default_name, "Database Files (*.db)")
            if not file_path:
                return

            # إذا كان التطبيق متصلاً بقاعدة بيانات PostgreSQL على السيرفر
            db_mode = os.getenv("DB_MODE", "").lower().strip()
            is_postgres = db_mod.DATABASE_URL.startswith("postgresql") or db_mod.DATABASE_URL.startswith("postgres") or db_mode == "server"

            if is_postgres:
                from scripts.backup_postgres import backup_postgres_to_local
                success, msg = backup_postgres_to_local(custom_dest_file=file_path)
                if success:
                    ModernDialog(self, "نجاح", "تم إنشاء النسخة الاحتياطية بنجاح من قاعدة بيانات السيرفر السحابية وحفظها محلياً.").exec()
                else:
                    ModernDialog(self, "خطأ", f"تعذر إتمام النسخ الاحتياطي من السيرفر:\n{msg}").exec()
                return

            # في حالة قاعدة البيانات المحلية SQLite
            db_path = db_mod.get_local_db_path()
            if not os.path.exists(db_path):
                ModernDialog(self, "خطأ", "قاعدة البيانات المحلية غير موجودة").exec()
                return
                
            # استخدام مكتبة sqlite3 لعمل نسخة احتياطية آمنة (متوافقة مع وضع WAL)
            source = sqlite3.connect(db_path)
            dest = sqlite3.connect(file_path)
            with source:
                source.backup(dest)
            dest.close()
            source.close()
            
            ModernDialog(self, "نجاح", "تم إنشاء النسخة الاحتياطية المحلية بنجاح").exec()
        except Exception as e:
            ModernDialog(self, "خطأ", f"حدث خطأ أثناء إنشاء النسخة الاحتياطية: {e}").exec()

    def restore_backup(self):
        if not ModernDialog(self, "تأكيد", "هل أنت متأكد من استعادة النسخة الاحتياطية؟ سيتم مسح البيانات الحالية. التطبيق سيحتاج لإعادة التشغيل.", is_confirm=True).exec():
            return
            
        try:
            file_path, _ = QFileDialog.getOpenFileName(self, "اختر ملف النسخة الاحتياطية", "", "Database Files (*.db)")
            if not file_path:
                return
    
            import sys
            import sqlite3
            if getattr(sys, 'frozen', False):
                base_dir = os.path.dirname(sys.executable)
            else:
                base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
                
            # 1. التحقق الصارم من سلامة ملف النسخة الاحتياطية قبل المساس بالقاعدة الحالية
            try:
                from gdrive_backup import verify_sqlite_backup_file
                is_valid, valid_msg = verify_sqlite_backup_file(file_path)
            except Exception:
                # فحص احتياطي مباشر بـ sqlite3
                chk_conn = None
                try:
                    chk_conn = sqlite3.connect(file_path, timeout=10.0)
                    res_chk = chk_conn.execute("PRAGMA integrity_check").fetchone()
                    is_valid = bool(res_chk and str(res_chk[0]).lower() == "ok")
                    valid_msg = "سليمة" if is_valid else f"فشل فحص السلامة: {res_chk}"
                except Exception as chk_err:
                    is_valid, valid_msg = False, f"ملف غير صالح: {chk_err}"
                finally:
                    if chk_conn is not None:
                        try: chk_conn.close()
                        except Exception: pass

            if not is_valid:
                ModernDialog(
                    self,
                    "ملف نسخة غير صالح",
                    f"تم إيقاف الاستعادة لحماية بياناتك الحالية:\n{valid_msg}"
                ).exec()
                return

            db_path = db_mod.get_local_db_path()

            # 2. حفظ نسخة أمان تلقائية من القاعدة الحالية قبل الاستبدال
            if os.path.exists(db_path):
                try:
                    safety_dir = os.path.join(base_dir, "backups")
                    os.makedirs(safety_dir, exist_ok=True)
                    safety_file = os.path.join(
                        safety_dir,
                        f"pre_restore_safety_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.db"
                    )
                    s_src = sqlite3.connect(db_path, timeout=10.0)
                    s_dst = sqlite3.connect(safety_file, timeout=10.0)
                    try:
                        with s_src:
                            s_src.backup(s_dst)
                    finally:
                        s_dst.close()
                        s_src.close()
                except Exception as safe_err:
                    print(f"[Restore] تحذير: تعذر أخذ نسخة أمان مسبقة: {safe_err}")
            
            # Close db session before overwrite
            try:
                self.db.close()
                db_mod.engine.dispose()
            except Exception as e:
                print(f"Could not close DB session before restore: {e}")
            
            # إزالة ملفات WAL المؤقتة لتجنب تعارض البيانات
            wal_path = db_path + "-wal"
            shm_path = db_path + "-shm"
            if os.path.exists(wal_path):
                try:
                    os.remove(wal_path)
                except OSError as e:
                    print(f"Error removing WAL file: {e}")
            if os.path.exists(shm_path):
                try:
                    os.remove(shm_path)
                except OSError as e:
                    print(f"Error removing SHM file: {e}")

            # استخدام sqlite3.backup لاستعادة النسخة بدلاً من النسخ المباشر
            # لضمان توافقية أفضل مع WAL وعدم تعارض الملفات
            import sqlite3
            source = sqlite3.connect(file_path)
            dest = sqlite3.connect(db_path)
            with dest:
                source.backup(dest)
            dest.close()
            source.close()
            
            ModernDialog(self, "نجاح", "تم استعادة النسخة الاحتياطية بنجاح. سيتم إعادة تشغيل التطبيق تلقائياً الآن لتحديث البيانات.").exec()
            
            import subprocess
            import sys
            if getattr(sys, 'frozen', False):
                subprocess.Popen([sys.executable] + sys.argv[1:])
            else:
                subprocess.Popen([sys.executable] + sys.argv)
                
            QApplication.quit()
        except Exception as e:
            ModernDialog(self, "خطأ", f"حدث خطأ أثناء استعادة النسخة الاحتياطية: {e}").exec()

    # =========================================================================
    #  النسخ الاحتياطي والاسترجاع السحابي عبر Google Drive
    # =========================================================================
    def _run_gdrive_bg(self, fn, on_done, loading_title="Google Drive", loading_msg="جاري الاتصال بـ Google Drive..."):
        """تشغيل عملية Google Drive في خيط خلفي لمنع تجميد الواجهة."""
        from PyQt6.QtCore import QThread, pyqtSignal

        class _GDWorker(QThread):
            done = pyqtSignal(object)

            def __init__(self, target_fn):
                super().__init__()
                self._target_fn = target_fn

            def run(self):
                try:
                    self.done.emit((True, self._target_fn()))
                except Exception as exc:
                    self.done.emit((False, str(exc)))

        if hasattr(self, "show_loading"):
            self.show_loading(loading_title, loading_msg)

        w = _GDWorker(fn)
        self._active_gdrive_worker = w

        def _finish(payload):
            if hasattr(self, "hide_loading"):
                self.hide_loading()
            ok_run, result = payload
            if not ok_run:
                ModernDialog(self, "خطأ", f"حدث خطأ غير متوقع:\n{result}").exec()
                return
            on_done(result)

        w.done.connect(_finish)
        w.start()

    def load_gdrive_ui_state(self):
        """تحديث حالة واجهة Google Drive (البريد، ملف الاعتماد، الاتصال، النسخ التلقائي اليومي)."""
        try:
            import gdrive_backup as gd
        except Exception:
            return

        def _get_s(key, default=""):
            row = self.db.query(db_mod.Setting).filter(db_mod.Setting.key == key).first()
            return str(row.value).strip() if (row and row.value is not None) else default

        saved_email = _get_s("gdrive_email", "")
        saved_auto = _get_s("gdrive_auto_daily_backup", "0") in ("1", "true", "yes")
        last_info = _get_s("gdrive_last_backup_info", "")

        if hasattr(self, "ent_gdrive_email"):
            self.ent_gdrive_email.setText(saved_email)
        if hasattr(self, "chk_gdrive_auto_daily"):
            self.chk_gdrive_auto_daily.blockSignals(True)
            self.chk_gdrive_auto_daily.setChecked(saved_auto)
            self.chk_gdrive_auto_daily.blockSignals(False)
        if hasattr(self, "lbl_gdrive_last_info"):
            self.lbl_gdrive_last_info.setText(f"آخر نسخة سحابية: {last_info}" if last_info else "آخر نسخة سحابية: لم يتم الرفع بعد")

        has_cred = gd.has_credentials_file()
        if hasattr(self, "lbl_gdrive_cred_status"):
            if has_cred:
                self.lbl_gdrive_cred_status.setText("✅ ملف credentials.json جاهز ومربوط")
                self.lbl_gdrive_cred_status.setStyleSheet("font-size: 12px; color: #059669; font-weight: bold;")
            else:
                self.lbl_gdrive_cred_status.setText("⚠️ ملف credentials.json غير محدد بعد")
                self.lbl_gdrive_cred_status.setStyleSheet("font-size: 12px; color: #b45309; font-weight: bold;")

        connected = gd.is_connected()
        if hasattr(self, "lbl_gdrive_status"):
            if connected:
                disp_email = saved_email or "حساب جوجل مرتبط"
                self.lbl_gdrive_status.setText(f"🟢 متصل: {disp_email}")
                self.lbl_gdrive_status.setStyleSheet("font-weight: bold; font-size: 12px; color: #065f46; padding: 3px 10px; border-radius: 8px; background: #d1fae5;")
            else:
                self.lbl_gdrive_status.setText("⚪ غير مربوط")
                self.lbl_gdrive_status.setStyleSheet("font-weight: bold; font-size: 12px; color: #64748b; padding: 3px 10px; border-radius: 8px; background: #f1f5f9;")

        if hasattr(self, "btn_gdrive_disconnect"):
            self.btn_gdrive_disconnect.setEnabled(connected)
        if hasattr(self, "btn_gdrive_upload_now"):
            self.btn_gdrive_upload_now.setEnabled(connected)
        if hasattr(self, "btn_gdrive_refresh"):
            self.btn_gdrive_refresh.setEnabled(connected)

    def save_gdrive_settings(self):
        """حفظ البريد الإلكتروني وإعداد النسخ التلقائي اليومي في جدول settings."""
        try:
            email_val = self.ent_gdrive_email.text().strip() if hasattr(self, "ent_gdrive_email") else ""
            auto_val = "1" if (hasattr(self, "chk_gdrive_auto_daily") and self.chk_gdrive_auto_daily.isChecked()) else "0"
            for k, v in (
                ("gdrive_email", email_val),
                ("gdrive_auto_daily_backup", auto_val),
            ):
                row = self.db.query(db_mod.Setting).filter(db_mod.Setting.key == k).first()
                if row:
                    row.value = v
                else:
                    self.db.add(db_mod.Setting(key=k, value=v))
            self.db.commit()
            self.load_gdrive_ui_state()
        except Exception as e:
            self.db.rollback()
            ModernDialog(self, "خطأ", f"تعذر حفظ إعدادات Google Drive: {e}").exec()

    def select_gdrive_credentials_file(self):
        """اختيار ملف credentials.json من الجهاز ونسخه لمجلد التطبيق."""
        import gdrive_backup as gd
        path, _ = QFileDialog.getOpenFileName(self, "اختر ملف credentials.json من Google Cloud", "", "JSON Files (*.json)")
        if not path:
            return
        ok, msg = gd.import_credentials_file(path)
        if ok:
            self.load_gdrive_ui_state()
            ModernDialog(self, "نجاح", "تم اعتماد ملف credentials.json بنجاح.\nيمكنك الآن الضغط على «ربط حساب Google Drive».").exec()
        else:
            ModernDialog(self, "خطأ", msg).exec()

    def connect_gdrive_account(self):
        """ربط حساب Google Drive عبر المتصفح (OAuth 2.0)."""
        import gdrive_backup as gd
        self.save_gdrive_settings()
        expected_email = self.ent_gdrive_email.text().strip() if hasattr(self, "ent_gdrive_email") else ""

        def _after_connect(res):
            ok, msg, actual_email = res
            if ok:
                if actual_email and hasattr(self, "ent_gdrive_email"):
                    self.ent_gdrive_email.setText(actual_email)
                    self.save_gdrive_settings()
                self.load_gdrive_ui_state()
                ModernDialog(self, "نجاح", msg).exec()
                self.refresh_gdrive_backups_table()
            else:
                ModernDialog(self, "تنبيه", msg).exec()

        self._run_gdrive_bg(
            lambda: gd.connect_google_drive(expected_email=expected_email),
            _after_connect,
            loading_title="ربط Google Drive",
            loading_msg="يرجى إتمام تسجيل الدخول والموافقة في نافذة المتصفح التي ستفتح الآن...",
        )

    def disconnect_gdrive_account(self):
        import gdrive_backup as gd
        if not ModernDialog(self, "تأكيد", "هل أنت متأكد من فصل حساب Google Drive؟", is_confirm=True).exec():
            return
        ok, msg = gd.disconnect_google_drive()
        self.load_gdrive_ui_state()
        if hasattr(self, "table_gdrive_backups"):
            self.table_gdrive_backups.setRowCount(0)
        ModernDialog(self, "نجاح" if ok else "خطأ", msg).exec()

    def upload_backup_to_gdrive_now(self):
        """رفع نسخة احتياطية فورية ومضغوطة إلى Google Drive."""
        import gdrive_backup as gd
        db_path = db_mod.get_local_db_path()

        def _after_upload(res):
            ok, msg, meta = res
            if ok:
                fname = (meta or {}).get("name", "backup.zip")
                gd.mark_daily_backup_done(self.db, fname)
                self.load_gdrive_ui_state()
                ModernDialog(self, "نجاح", msg).exec()
                self.refresh_gdrive_backups_table()
            else:
                ModernDialog(self, "خطأ", msg).exec()

        self._run_gdrive_bg(
            lambda: gd.upload_backup_to_drive(db_path, keep_last=30),
            _after_upload,
            loading_title="رفع نسخة احتياطية",
            loading_msg="جاري تجهيز وضغط قاعدة البيانات ورفعها إلى Google Drive...",
        )

    def refresh_gdrive_backups_table(self):
        """تحديث جدول النسخ الاحتياطية المحفوظة في Google Drive."""
        import gdrive_backup as gd

        def _after_list(res):
            ok, msg, files = res
            if not ok:
                ModernDialog(self, "تنبيه", msg).exec()
                return
            if not hasattr(self, "table_gdrive_backups"):
                return
            self.table_gdrive_backups.setRowCount(len(files))
            for i, f in enumerate(files):
                fid = f.get("id", "")
                fname = f.get("name", "-")
                ctime = str(f.get("createdTime", "-")).replace("T", " ").replace("Z", "")[:19]
                try:
                    sz_mb = float(f.get("size", 0)) / (1024 * 1024)
                    sz_txt = f"{sz_mb:.2f} MB"
                except Exception:
                    sz_txt = "-"
                self.table_gdrive_backups.setItem(i, 0, QTableWidgetItem(fname))
                self.table_gdrive_backups.setItem(i, 1, QTableWidgetItem(ctime))
                self.table_gdrive_backups.setItem(i, 2, QTableWidgetItem(sz_txt))

                btn_res = QPushButton("⬇️ استرجاع")
                btn_res.setObjectName("DangerBtn")
                btn_res.setStyleSheet("font-size: 11px; padding: 4px 10px;")
                btn_res.clicked.connect(lambda checked, _id=fid, _n=fname: self.restore_from_gdrive(_id, _n))
                self.table_gdrive_backups.setCellWidget(i, 3, btn_res)

        self._run_gdrive_bg(
            lambda: gd.list_drive_backups(limit=50),
            _after_list,
            loading_title="تحديث القائمة",
            loading_msg="جاري جلب قائمة النسخ الاحتياطية من Google Drive...",
        )

    def restore_from_gdrive(self, file_id: str, file_name: str):
        """تنزيل وفحص واسترجاع نسخة احتياطية من Google Drive بأمان كامل."""
        import gdrive_backup as gd
        if not ModernDialog(
            self,
            "تأكيد الاسترجاع من Google Drive",
            f"هل أنت متأكد من استرجاع النسخة:\n({file_name})؟\n\n"
            f"سيتم فحص سلامة النسخة وأخذ نسخة أمان تلقائية من بياناتك الحالية قبل الاستبدال، ثم إعادة تشغيل التطبيق.",
            is_confirm=True,
        ).exec():
            return

        def _after_download(res):
            ok, msg, verified_db_path, tmp_dir = res
            if not ok:
                ModernDialog(self, "خطأ", msg).exec()
                return
            try:
                import sqlite3 as _sqlite3
                import subprocess as _subprocess
                import sys as _sys

                target_db = db_mod.get_local_db_path()
                # 1. نسخة أمان تلقائية قبل الاستبدال
                if os.path.exists(target_db):
                    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
                    safety_copy = f"{target_db}.before_restore_{ts}.db"
                    try:
                        s_c = _sqlite3.connect(target_db, timeout=10.0)
                        d_c = _sqlite3.connect(safety_copy, timeout=10.0)
                        with s_c:
                            s_c.backup(d_c)
                        d_c.close()
                        s_c.close()
                    except Exception:
                        pass

                # 2. إغلاق اتصال قاعدة البيانات الحالية وحذف WAL/SHM
                try:
                    self.db.close()
                    db_mod.engine.dispose()
                except Exception:
                    pass
                for suffix in ("-wal", "-shm"):
                    p = target_db + suffix
                    if os.path.exists(p):
                        try:
                            os.remove(p)
                        except OSError:
                            pass

                # 3. استعادة النسخة عبر sqlite3.backup
                src = _sqlite3.connect(verified_db_path, timeout=15.0)
                dst = _sqlite3.connect(target_db, timeout=15.0)
                with dst:
                    src.backup(dst)
                dst.close()
                src.close()

                ModernDialog(
                    self,
                    "نجاح الاسترجاع",
                    f"تم استرجاع النسخة ({file_name}) بنجاح بعد فحص سلامتها.\nسيتم إعادة تشغيل التطبيق الآن تلقائياً.",
                ).exec()

                if getattr(_sys, "frozen", False):
                    _subprocess.Popen([_sys.executable] + _sys.argv[1:])
                else:
                    _subprocess.Popen([_sys.executable] + _sys.argv)
                QApplication.quit()
            except Exception as e:
                ModernDialog(self, "خطأ", f"حدث خطأ أثناء استبدال قاعدة البيانات:\n{e}").exec()
            finally:
                if tmp_dir:
                    shutil.rmtree(tmp_dir, ignore_errors=True)

        self._run_gdrive_bg(
            lambda: gd.download_and_verify_backup(file_id, file_name),
            _after_download,
            loading_title="استرجاع من Google Drive",
            loading_msg=f"جاري تنزيل وفحص سلامة النسخة ({file_name})...",
        )

    def on_db_mode_changed(self, index):
        is_remote = (index == 1)
        self.db_host_input.setEnabled(is_remote)
        self.db_port_input.setEnabled(is_remote)
        self.db_name_input.setEnabled(is_remote)
        self.db_user_input.setEnabled(is_remote)
        self.db_pass_input.setEnabled(is_remote)

    def load_db_connection_settings(self):
        # 1. استخراج بيانات السيرفر المحفوظة مسبقاً وتعبئتها في الحقول حتى لا يضطر المستخدم لكتابتها كل مرة
        server_url = db_mod.get_server_database_url()
        if server_url:
            import re
            m = re.match(r"postgres(?:ql)?://([^:]+):([^@]+)@([^:/]+)(?::(\d+))?/(.+)", server_url)
            if m:
                user, password, host, port, dbname = m.groups()
                self.db_user_input.setText(user or "hakbah_user")
                self.db_pass_input.setText(password or "")
                self.db_host_input.setText(host or "")
                self.db_port_input.setText(port or "5432")
                self.db_name_input.setText(dbname or "hakbah_db")

        # 2. تحديد نوع الاتصال الحالي الفعال
        current_url = db_mod.DATABASE_URL or ""
        if current_url.startswith("postgresql://") or current_url.startswith("postgres://"):
            self.db_mode_combo.setCurrentIndex(1)
            host_name = self.db_host_input.text() or "سيرفر خارجي"
            self.lbl_db_status.setText(f"حالة الاتصال الفعالة الآن: متصل بالسيرفر الخارجي (PostgreSQL: {host_name}) 🟢")
            self.lbl_db_status.setStyleSheet("font-weight: bold; font-size: 13px; color: #16a34a;")
        else:
            self.db_mode_combo.setCurrentIndex(0)
            self.lbl_db_status.setText("حالة الاتصال الفعالة الآن: متصل بقاعدة البيانات المحلية (SQLite - hakbah.db) 🟢")
            self.lbl_db_status.setStyleSheet("font-weight: bold; font-size: 13px; color: #0284c7;")
        self.on_db_mode_changed(self.db_mode_combo.currentIndex())

    def get_configured_db_url(self):
        if self.db_mode_combo.currentIndex() == 0:
            return db_mod.get_local_database_url()
        else:
            host = self.db_host_input.text().strip()
            port = self.db_port_input.text().strip() or "5432"
            dbname = self.db_name_input.text().strip() or "hakbah_db"
            user = self.db_user_input.text().strip() or "hakbah_user"
            password = self.db_pass_input.text().strip()
            return f"postgresql://{user}:{password}@{host}:{port}/{dbname}"

    def test_db_connection(self):
        url = self.get_configured_db_url()
        if self.db_mode_combo.currentIndex() == 0:
            ModernDialog(self, "نجاح الاتصال", "قاعدة البيانات المحلية (SQLite) جاهزة ومتصلة بنجاح!").exec()
            return

        try:
            from sqlalchemy import create_engine, text
            test_engine = create_engine(url, connect_args={"connect_timeout": 5})
            with test_engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            test_engine.dispose()
            ModernDialog(self, "نجاح الاتصال", "تم الاتصال بالسيرفر بنجاح! السيرفر يعمل واستجاب للطلب.").exec()
        except Exception as e:
            ModernDialog(self, "فشل الاتصال بالسيرفر", f"تعذر الاتصال بالسيرفر المحدد:\n{e}").exec()

    def update_env_file(self, env_vars):
        if getattr(sys, 'frozen', False):
            base_dir = os.path.dirname(sys.executable)
        else:
            base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        env_path = os.path.join(base_dir, ".env")
        
        existing = {}
        if os.path.exists(env_path):
            with open(env_path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#") and "=" in line:
                        k, v = line.split("=", 1)
                        existing[k.strip()] = v.strip()
                        
        existing.update(env_vars)
        
        with open(env_path, "w", encoding="utf-8") as f:
            for k, v in existing.items():
                f.write(f"{k}={v}\n")
        
        for k, v in env_vars.items():
            os.environ[k] = v

    def save_db_connection(self):
        if self.db_mode_combo.currentIndex() == 0:
            # التحويل إلى قاعدة البيانات المحلية SQLite
            try:
                local_url = db_mod.get_local_database_url()
                self.update_env_file({"DB_MODE": "local"})
                db_mod.reconnect_engine(local_url)
                self.db = db_mod.SessionLocal()
                db_mod.init_db()
                self.load_db_connection_settings()
                ModernDialog(self, "نجاح", "تم التبديل بنجاح إلى قاعدة البيانات المحلية (SQLite).").exec()
            except Exception as e:
                ModernDialog(self, "خطأ", f"حدث خطأ أثناء التبديل للقاعدة المحلية:\n{e}").exec()
            return

        # التحويل إلى السيرفر الخارجي PostgreSQL
        host = self.db_host_input.text().strip()
        port = self.db_port_input.text().strip() or "5432"
        dbname = self.db_name_input.text().strip() or "hakbah_db"
        user = self.db_user_input.text().strip() or "hakbah_user"
        password = self.db_pass_input.text().strip()

        if not host:
            ModernDialog(self, "خطأ", "يرجى إدخال عنوان السيرفر (IP أو Host).").exec()
            return
        if not password:
            ModernDialog(self, "خطأ", "يرجى إدخال كلمة مرور قاعدة البيانات.").exec()
            return

        new_pg_url = f"postgresql://{user}:{password}@{host}:{port}/{dbname}"

        # اختبار الاتصال أولاً قبل الحفظ والتطبيق
        try:
            from sqlalchemy import create_engine, text
            test_engine = create_engine(new_pg_url, connect_args={"connect_timeout": 5})
            with test_engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            test_engine.dispose()
        except Exception as e:
            ModernDialog(self, "خطأ الاتصال بالسيرفر", f"فشل الاتصال بالسيرفر، يرجى التأكد من تشغيل السيرفر وصحة البيانات:\n{e}").exec()
            return

        try:
            self.update_env_file({
                "SERVER_DATABASE_URL": new_pg_url,
                "DB_MODE": "server"
            })
            db_mod.reconnect_engine(new_pg_url)
            self.db = db_mod.SessionLocal()
            db_mod.init_db()
            self.load_db_connection_settings()
            ModernDialog(self, "نجاح الاتصال", f"تم الاتصال بالسيرفر بنجاح ({host}) وتحديث قاعدة البيانات!").exec()
        except Exception as e:
            ModernDialog(self, "خطأ", f"حدث خطأ أثناء إعادة ضبط الاتصال:\n{e}").exec()

    # ==================== Hosting & Deployment Settings ====================

    def on_hosting_provider_changed(self, index):
        """إظهار/إخفاء حقول الإعدادات حسب نوع منصة الاستضافة"""
        is_vps = (index == 0)  # VPS / SSH
        is_cloud = (index in (1, 2, 3, 4))  # Render, Railway, Heroku, DigitalOcean
        self.f_vps.setVisible(is_vps)
        self.f_cloud.setVisible(is_cloud)

    def load_hosting_settings(self):
        """تحميل إعدادات الاستضافة المحفوظة من قاعدة البيانات"""
        keys = [
            "hosting_provider", "hosting_domain", "hosting_port",
            "vps_host", "vps_ssh_port", "vps_user", "vps_password",
            "vps_project_path", "vps_service_name",
            "cloud_api_key", "cloud_project_id", "cloud_region"
        ]
        settings = {s.key: s.value for s in self.db.query(db_mod.Setting).filter(db_mod.Setting.key.in_(keys)).all()}

        provider_index = int(settings.get("hosting_provider", "0") or "0")
        if 0 <= provider_index < self.hosting_provider_combo.count():
            self.hosting_provider_combo.setCurrentIndex(provider_index)

        self.hosting_domain_input.setText(settings.get("hosting_domain", ""))
        self.hosting_port_input.setText(settings.get("hosting_port", "8000"))

        self.vps_host_input.setText(settings.get("vps_host", ""))
        self.vps_ssh_port_input.setText(settings.get("vps_ssh_port", "22"))
        self.vps_user_input.setText(settings.get("vps_user", "root"))
        self.vps_password_input.setText(settings.get("vps_password", ""))
        self.vps_project_path_input.setText(settings.get("vps_project_path", "/var/www/project-hakbah"))
        self.vps_service_name_input.setText(settings.get("vps_service_name", "hakbah-web"))

        self.cloud_api_key_input.setText(settings.get("cloud_api_key", ""))
        self.cloud_project_id_input.setText(settings.get("cloud_project_id", ""))

        region_index = int(settings.get("cloud_region", "0") or "0")
        if 0 <= region_index < self.cloud_region_combo.count():
            self.cloud_region_combo.setCurrentIndex(region_index)

        self.on_hosting_provider_changed(provider_index)

        # تحديث حالة الموقع
        domain = settings.get("hosting_domain", "")
        if domain:
            self.lbl_hosting_status.setText(f"الموقع المسجل: {domain}")
            self.lbl_hosting_status.setStyleSheet("font-weight: bold; font-size: 13px; color: #0284c7;")
        else:
            self.lbl_hosting_status.setText("لم يتم ضبط إعدادات الاستضافة بعد")
            self.lbl_hosting_status.setStyleSheet("font-weight: bold; font-size: 13px; color: #64748b;")

    def save_hosting_settings(self):
        """حفظ جميع إعدادات الاستضافة في قاعدة البيانات"""
        settings_to_save = {
            "hosting_provider": str(self.hosting_provider_combo.currentIndex()),
            "hosting_domain": self.hosting_domain_input.text().strip(),
            "hosting_port": self.hosting_port_input.text().strip() or "8000",
            "vps_host": self.vps_host_input.text().strip(),
            "vps_ssh_port": self.vps_ssh_port_input.text().strip() or "22",
            "vps_user": self.vps_user_input.text().strip() or "root",
            "vps_password": self.vps_password_input.text().strip(),
            "vps_project_path": self.vps_project_path_input.text().strip() or "/var/www/project-hakbah",
            "vps_service_name": self.vps_service_name_input.text().strip() or "hakbah-web",
            "cloud_api_key": self.cloud_api_key_input.text().strip(),
            "cloud_project_id": self.cloud_project_id_input.text().strip(),
            "cloud_region": str(self.cloud_region_combo.currentIndex()),
        }

        try:
            for key, value in settings_to_save.items():
                self.set_setting(key, value)
            self.load_hosting_settings()
            ModernDialog(self, "نجاح", "تم حفظ إعدادات الاستضافة بنجاح!").exec()
        except Exception as e:
            ModernDialog(self, "خطأ", f"حدث خطأ أثناء حفظ إعدادات الاستضافة:\n{e}").exec()

    def check_hosting_status(self):
        """فحص حالة الموقع عبر إرسال طلب HTTP للتأكد من أنه يعمل"""
        domain = self.hosting_domain_input.text().strip()
        if not domain:
            ModernDialog(self, "تنبيه", "يرجى إدخال اسم النطاق أو رابط الموقع أولاً.").exec()
            return

        # تنظيف الرابط
        if not domain.startswith("http"):
            url = f"https://{domain}"
        else:
            url = domain

        self.lbl_hosting_status.setText("جاري فحص حالة الموقع...")
        self.lbl_hosting_status.setStyleSheet("font-weight: bold; font-size: 13px; color: #f59e0b;")
        QApplication.processEvents()

        try:
            import urllib.request
            import urllib.error
            req = urllib.request.Request(url, method='GET')
            req.add_header('User-Agent', 'HakbahAdmin/1.0')
            response = urllib.request.urlopen(req, timeout=10)
            status_code = response.getcode()

            if status_code == 200:
                self.lbl_hosting_status.setText(f"الموقع يعمل بنجاح! ({url}) - الحالة: {status_code}")
                self.lbl_hosting_status.setStyleSheet("font-weight: bold; font-size: 13px; color: #16a34a;")
            else:
                self.lbl_hosting_status.setText(f"الموقع يستجيب لكن بكود: {status_code}")
                self.lbl_hosting_status.setStyleSheet("font-weight: bold; font-size: 13px; color: #f59e0b;")
        except urllib.error.HTTPError as e:
            if e.code in (301, 302, 307, 308):
                self.lbl_hosting_status.setText(f"الموقع يستجيب (إعادة توجيه: {e.code})")
                self.lbl_hosting_status.setStyleSheet("font-weight: bold; font-size: 13px; color: #0284c7;")
            else:
                self.lbl_hosting_status.setText(f"خطأ HTTP: {e.code} - {e.reason}")
                self.lbl_hosting_status.setStyleSheet("font-weight: bold; font-size: 13px; color: #dc2626;")
        except Exception as e:
            # محاولة ثانية مع http بدلاً من https
            try:
                url_http = url.replace("https://", "http://")
                req = urllib.request.Request(url_http, method='GET')
                req.add_header('User-Agent', 'HakbahAdmin/1.0')
                response = urllib.request.urlopen(req, timeout=10)
                status_code = response.getcode()
                self.lbl_hosting_status.setText(f"الموقع يعمل عبر HTTP ({url_http}) - الحالة: {status_code}")
                self.lbl_hosting_status.setStyleSheet("font-weight: bold; font-size: 13px; color: #f59e0b;")
            except Exception:
                self.lbl_hosting_status.setText(f"الموقع لا يستجيب: {e}")
                self.lbl_hosting_status.setStyleSheet("font-weight: bold; font-size: 13px; color: #dc2626;")

    def open_hosted_website(self):
        """فتح الموقع المستضاف في المتصفح الافتراضي"""
        domain = self.hosting_domain_input.text().strip()
        if not domain:
            ModernDialog(self, "تنبيه", "يرجى إدخال اسم النطاق أو رابط الموقع أولاً.").exec()
            return

        if not domain.startswith("http"):
            url = f"https://{domain}"
        else:
            url = domain

        try:
            import webbrowser
            webbrowser.open(url)
        except Exception as e:
            ModernDialog(self, "خطأ", f"تعذر فتح المتصفح:\n{e}").exec()

    def show_deploy_guide(self):
        """عرض دليل النشر في نافذة حوار مفصلة"""
        provider_index = self.hosting_provider_combo.currentIndex()
        provider_name = self.hosting_provider_combo.currentText()

        domain = self.hosting_domain_input.text().strip() or "example.com"
        port = self.hosting_port_input.text().strip() or "8000"
        vps_host = self.vps_host_input.text().strip() or "YOUR_SERVER_IP"
        vps_user = self.vps_user_input.text().strip() or "root"
        vps_path = self.vps_project_path_input.text().strip() or "/var/www/project-hakbah"
        service_name = self.vps_service_name_input.text().strip() or "hakbah-web"

        if provider_index == 0:  # VPS
            guide = (
                f"===  دليل نشر الموقع على VPS  ===\n\n"
                f"1. الاتصال بالسيرفر:\n"
                f"   ssh {vps_user}@{vps_host}\n\n"
                f"2. رفع ملفات المشروع إلى:\n"
                f"   {vps_path}\n\n"
                f"3. تثبيت المتطلبات:\n"
                f"   cd {vps_path}\n"
                f"   python3 -m venv .venv\n"
                f"   source .venv/bin/activate\n"
                f"   pip install -r requirements.txt\n\n"
                f"4. إنشاء ملف .env على السيرفر بإعدادات PostgreSQL:\n"
                f"   DB_MODE=server\n"
                f"   SERVER_DATABASE_URL=postgresql://hakbah_user:PASSWORD@localhost:5432/hakbah_db\n\n"
                f"5. إنشاء خدمة Systemd ({service_name}.service):\n"
                f"   ExecStart={vps_path}/.venv/bin/uvicorn main:app --host 0.0.0.0 --port {port}\n\n"
                f"6. تفعيل الخدمة:\n"
                f"   sudo systemctl enable {service_name}\n"
                f"   sudo systemctl start {service_name}\n\n"
                f"7. إعداد Nginx وشهادة SSL لنطاق {domain}\n\n"
                f"للتفاصيل الكاملة راجع ملف deploy_vps_guide.md"
            )
        elif provider_index == 1:  # Render
            guide = (
                f"===  دليل نشر الموقع على Render  ===\n\n"
                f"1. أنشئ حساباً على render.com\n"
                f"2. اربط مستودع GitHub الخاص بالمشروع\n"
                f"3. أنشئ Web Service جديد:\n"
                f"   - Build Command: pip install -r requirements.txt\n"
                f"   - Start Command: uvicorn main:app --host 0.0.0.0 --port $PORT\n\n"
                f"4. أضف متغيرات البيئة في Render Dashboard:\n"
                f"   DB_MODE=server\n"
                f"   SERVER_DATABASE_URL=postgresql://...\n"
                f"   SECRET_KEY=...\n\n"
                f"5. أضف قاعدة بيانات PostgreSQL من Render\n"
                f"6. سيعمل الموقع تلقائياً على رابط .onrender.com\n"
                f"7. لربط نطاق مخصص ({domain}) اذهب إلى Settings > Custom Domains"
            )
        elif provider_index == 2:  # Railway
            guide = (
                f"===  دليل نشر الموقع على Railway  ===\n\n"
                f"1. أنشئ حساباً على railway.app\n"
                f"2. أنشئ مشروعاً جديداً واربط GitHub\n"
                f"3. أضف Plugin: PostgreSQL\n"
                f"4. أضف متغيرات البيئة:\n"
                f"   DB_MODE=server\n"
                f"   SERVER_DATABASE_URL=${{DATABASE_URL}}\n\n"
                f"5. سيتعرف Railway تلقائياً على Procfile\n"
                f"6. لربط نطاق ({domain}): Settings > Domains > Custom Domain"
            )
        elif provider_index == 3:  # Heroku
            guide = (
                f"===  دليل نشر الموقع على Heroku  ===\n\n"
                f"1. ثبت Heroku CLI وسجل الدخول:\n"
                f"   heroku login\n\n"
                f"2. أنشئ تطبيقاً:\n"
                f"   heroku create hakbah-app\n\n"
                f"3. أضف PostgreSQL:\n"
                f"   heroku addons:create heroku-postgresql:mini\n\n"
                f"4. ضبط متغيرات البيئة:\n"
                f"   heroku config:set DB_MODE=server\n"
                f"   heroku config:set SECRET_KEY=...\n\n"
                f"5. انشر المشروع:\n"
                f"   git push heroku main\n\n"
                f"6. لربط نطاق ({domain}):\n"
                f"   heroku domains:add {domain}"
            )
        elif provider_index == 4:  # DigitalOcean
            guide = (
                f"===  دليل نشر على DigitalOcean App Platform  ===\n\n"
                f"1. أنشئ حساباً على digitalocean.com\n"
                f"2. اذهب إلى App Platform > Create App\n"
                f"3. اربط مستودع GitHub\n"
                f"4. اختر Resources > Add Database (PostgreSQL)\n"
                f"5. أضف متغيرات البيئة:\n"
                f"   DB_MODE=server\n"
                f"   SERVER_DATABASE_URL=${{DATABASE_URL}}\n\n"
                f"6. Run Command: uvicorn main:app --host 0.0.0.0 --port {port}\n"
                f"7. لربط نطاق ({domain}): Settings > Domains"
            )
        else:
            guide = (
                f"===  دليل نشر عام  ===\n\n"
                f"المتطلبات الأساسية لنشر الموقع على أي منصة:\n\n"
                f"1. Python 3.10+ مع المكتبات في requirements.txt\n"
                f"2. قاعدة بيانات PostgreSQL\n"
                f"3. متغيرات البيئة:\n"
                f"   DB_MODE=server\n"
                f"   SERVER_DATABASE_URL=postgresql://user:pass@host:5432/dbname\n"
                f"   SECRET_KEY=your_secret_key\n\n"
                f"4. أمر التشغيل:\n"
                f"   uvicorn main:app --host 0.0.0.0 --port {port}\n\n"
                f"5. الملفات المتوفرة: Procfile, Dockerfile\n"
                f"6. لربط النطاق ({domain}) راجع وثائق المنصة"
            )

        ModernDialog(self, f"دليل النشر - {provider_name}", guide).exec()
