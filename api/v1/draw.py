import datetime
import random
from typing import List, Optional, Any, Dict
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel
from sqlalchemy.orm import Session
from sqlalchemy import func, or_
import database as db_mod
from api.auth import get_db, verify_admin_api_key
from api.schemas import (
    DrawCategoryStatItem, DrawStatsSummaryOut, 
    QualifiedDrawSubscriber, PerformDrawRequest, WinnerOut
)

router = APIRouter(prefix="/draw", tags=["Draw"], dependencies=[Depends(verify_admin_api_key)])

class DrawExcludedItem(BaseModel):
    id: int
    name: str
    subscriber_number: str
    category: str
    phone: str
    reason: str
    status_badge: str
    status: str

class WinnerReceiptUpdate(BaseModel):
    is_received: bool
    payout_amount: Optional[float] = 0.0

_incentive_cache = {"time": 0.0, "val": 0}

def _get_incentive_max_late(db: Session) -> int:
    import time
    now_ts = time.time()
    if now_ts - _incentive_cache["time"] < 60.0:
        return _incentive_cache["val"]
    try:
        keys = ["incentive_allow_late_3", "incentive_allow_late_2", "incentive_allow_late_1"]
        settings = {s.key: s.value for s in db.query(db_mod.Setting).filter(db_mod.Setting.key.in_(keys)).all()}
        val = 0
        if settings.get("incentive_allow_late_3") == "1":
            val = 3
        elif settings.get("incentive_allow_late_2") == "1":
            val = 2
        elif settings.get("incentive_allow_late_1") == "1":
            val = 1
        _incentive_cache["val"] = val
        _incentive_cache["time"] = now_ts
        return val
    except Exception:
        return _incentive_cache["val"]

def _resolve_draw_season_id(request: Request, db: Session, season_id: Optional[int] = None) -> Optional[int]:
    """تحديد الموسم المستهدف للقرعة: إما من معامل الرابط أو من اختيار المدير في الجلسة أو الموسم النشط."""
    if season_id:
        return int(season_id)
    try:
        if request is not None and hasattr(request, "session"):
            sess_sid = request.session.get("admin_selected_season_id")
            if sess_sid:
                s_obj = db.get(db_mod.Season, int(sess_sid))
                if s_obj:
                    return s_obj.id
    except Exception:
        pass
    curr_s = db_mod.get_current_season(db)
    return curr_s.id if curr_s else None


@router.get("/stats", response_model=DrawStatsSummaryOut)
def get_draw_stats(
    request: Request,
    season_id: Optional[int] = Query(None),
    db: Session = Depends(get_db)
):
    """حساب إحصائيات التأهل للسحب لفئات الموسم المختار فقط دفعة واحدة على الخادم"""
    today = datetime.datetime.now()
    today_date = today.date()
    season_id = _resolve_draw_season_id(request, db, season_id)

    q_cats = db.query(db_mod.Category)
    q_subs = db.query(db_mod.Subscriber).filter(db_mod.Subscriber.status == "accepted")
    if season_id:
        q_cats = q_cats.filter(db_mod.Category.season_id == season_id)
        q_subs = q_subs.filter(db_mod.Subscriber.season_id == season_id)

    categories = q_cats.order_by(db_mod.Category.id.asc()).all()
    all_accepted_subs = q_subs.all()
    fin_status_map = db_mod.calculate_financial_status_batch(all_accepted_subs, db)

    disciplined_subs = [s for s in all_accepted_subs if fin_status_map.get(s.id) not in ["late", "suspended"]]
    sub_ids = [s.id for s in disciplined_subs]

    active_cycles = dict(
        db.query(db_mod.Payment.subscriber_id, func.max(db_mod.Payment.cycle_number))
        .filter(db_mod.Payment.subscriber_id.in_(sub_ids), db_mod.Payment.due_date <= today)
        .group_by(db_mod.Payment.subscriber_id).all()
    ) if sub_ids else {}

    needed_cycles = set(active_cycles.values()) if active_cycles else {1}
    payments_data = db.query(
        db_mod.Payment.subscriber_id,
        db_mod.Payment.cycle_number,
        db_mod.Payment.amount,
        db_mod.Payment.due_date,
        db_mod.Payment.paid_date,
        db_mod.Payment.is_paid
    ).filter(
        db_mod.Payment.subscriber_id.in_(sub_ids),
        db_mod.Payment.cycle_number.in_(needed_cycles)
    ).all() if sub_ids else []

    payments_by_sub = {}
    for p in payments_data:
        payments_by_sub.setdefault(p[0], []).append(p)

    subs_by_cat = {}
    for s in disciplined_subs:
        subs_by_cat.setdefault(s.category, []).append(s)

    max_late_allowed = _get_incentive_max_late(db)
    q_win_s = db.query(db_mod.Winner.subscriber_number).filter(
        or_(
            db_mod.Winner.draw_type.contains("الاسبوعية"),
            db_mod.Winner.draw_type.contains("الأسبوعية")
        )
    )
    if season_id:
        q_win_s = q_win_s.filter(db_mod.Winner.season_id == season_id)
    weekly_won_subs = {w[0] for w in q_win_s.all() if w[0]}
    results = []

    for cat in categories:
        subs_in_cat = subs_by_cat.get(cat.name, [])
        completed_cycle_count = 0
        incentive_count = 0
        max_inst = cat.max_installments or 12
        total_expected_for_cycle = (cat.amount or 0.0) * max_inst

        for sub in subs_in_cat:
            sub_current_cycle = active_cycles.get(sub.id, 1)
            all_s_p = payments_by_sub.get(sub.id, [])
            cycle_payments = [p for p in all_s_p if p[1] == sub_current_cycle]
            if not cycle_payments:
                continue

            total_paid_in_cycle = sum(p[2] for p in cycle_payments if p[5])
            is_cycle_finished = (total_paid_in_cycle >= total_expected_for_cycle - 0.01) and all(p[5] for p in cycle_payments)

            is_incentive = True
            has_paid_something = False
            late_count = 0

            for p in cycle_payments:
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

            if is_cycle_finished and (sub.subscriber_number not in weekly_won_subs):
                completed_cycle_count += 1
            if is_incentive and has_paid_something:
                incentive_count += 1

        results.append(
            DrawCategoryStatItem(
                category_name=cat.name,
                active_cycle=1,
                total_cycles=cat.max_cycles or 1,
                selected_cycle="auto",
                completed_cycle_count=completed_cycle_count,
                incentive_count=incentive_count
            )
        )

    return DrawStatsSummaryOut(categories=results)

@router.get("/candidates", response_model=List[QualifiedDrawSubscriber])
def get_draw_candidates(
    request: Request,
    draw_type: str = Query("القرعة الاسبوعية"),
    category: Optional[str] = None,
    cycle: Optional[str] = "auto",
    season_id: Optional[int] = Query(None),
    db: Session = Depends(get_db)
):
    """جلب قائمة المشتركين المؤهلين للقرعة المحددة ضمن الموسم المختار فقط"""
    today = datetime.datetime.now()
    season_id = _resolve_draw_season_id(request, db, season_id)

    # --- قرعة المستبعدين: فصل تام عن القرعات الثلاث ---
    # يدخلها فقط المستبعدون (status == 'excluded') الذين لم يفوزوا مسبقاً في أي سحب
    if draw_type == "قرعة المستبعدين":
        q_ex = db.query(db_mod.Subscriber).filter(db_mod.Subscriber.status == "excluded")
        if season_id:
            q_ex = q_ex.filter(db_mod.Subscriber.season_id == season_id)
        if category and category != "الكل":
            q_ex = q_ex.filter(db_mod.Subscriber.category == category)
        ex_subs = q_ex.all()
        if not ex_subs:
            return []

        q_prior_w = db.query(db_mod.Winner.subscriber_number)
        if season_id:
            q_prior_w = q_prior_w.filter(db_mod.Winner.season_id == season_id)
        prior_won = {w[0] for w in q_prior_w.all() if w[0]}

        ex_ids = [s.id for s in ex_subs]
        paid_map = dict(
            db.query(db_mod.Payment.subscriber_id, func.coalesce(func.sum(db_mod.Payment.amount), 0.0))
            .filter(db_mod.Payment.subscriber_id.in_(ex_ids), db_mod.Payment.is_paid == True)
            .group_by(db_mod.Payment.subscriber_id).all()
        )
        total_map = dict(
            db.query(db_mod.Payment.subscriber_id, func.coalesce(func.sum(db_mod.Payment.amount), 0.0))
            .filter(db_mod.Payment.subscriber_id.in_(ex_ids))
            .group_by(db_mod.Payment.subscriber_id).all()
        )

        ex_candidates = []
        for s in ex_subs:
            if s.subscriber_number and s.subscriber_number in prior_won:
                continue
            t_paid = float(paid_map.get(s.id, 0.0) or 0.0)
            t_exp = float(total_map.get(s.id, 0.0) or 0.0)
            ratio = (t_paid / t_exp * 100.0) if t_exp > 0 else 0.0
            ex_candidates.append(
                QualifiedDrawSubscriber(
                    sub_id=s.id,
                    name=s.name or "-",
                    phone=s.phone or "-",
                    category=s.category or "-",
                    number=s.subscriber_number or "",
                    draw_type="قرعة المستبعدين",
                    cycle=0,
                    pay_ratio=round(ratio, 2),
                    total_paid=t_paid,
                    total_expected=t_exp,
                    fin_status="excluded",
                    is_qualified=True,
                )
            )
        return ex_candidates

    query = db.query(db_mod.Subscriber).filter(db_mod.Subscriber.status == "accepted")
    if season_id:
        query = query.filter(db_mod.Subscriber.season_id == season_id)
    if category and category != "الكل":
        query = query.filter(db_mod.Subscriber.category == category)
    
    subs = query.all()
    if not subs:
        return []

    fin_status_map = db_mod.calculate_financial_status_batch(subs, db)
    disciplined_subs = [s for s in subs if fin_status_map.get(s.id) not in ["late", "suspended"]]
    sub_ids = [s.id for s in disciplined_subs]

    active_cycles = dict(
        db.query(db_mod.Payment.subscriber_id, func.max(db_mod.Payment.cycle_number))
        .filter(db_mod.Payment.subscriber_id.in_(sub_ids), db_mod.Payment.due_date <= today)
        .group_by(db_mod.Payment.subscriber_id).all()
    ) if sub_ids else {}

    q_cats_c = db.query(db_mod.Category)
    if season_id:
        q_cats_c = q_cats_c.filter(db_mod.Category.season_id == season_id)
    cats_map = {c.name: c for c in q_cats_c.all()}
    max_late_allowed = _get_incentive_max_late(db)

    # جلب دفعات هؤلاء المشتركين
    needed_cycles = set(active_cycles.values()) if active_cycles else {1}
    payments_data = db.query(
        db_mod.Payment.subscriber_id,
        db_mod.Payment.cycle_number,
        db_mod.Payment.amount,
        db_mod.Payment.due_date,
        db_mod.Payment.paid_date,
        db_mod.Payment.is_paid
    ).filter(
        db_mod.Payment.subscriber_id.in_(sub_ids),
        db_mod.Payment.cycle_number.in_(needed_cycles)
    ).all() if sub_ids else []

    payments_by_sub = {}
    for p in payments_data:
        payments_by_sub.setdefault(p[0], []).append(p)

    # استبعاد المشتركين الفائزين سابقاً حسب نوع السحب ضمن نفس الموسم
    weekly_won_subs = set()
    grand_won_subs = set()
    if "اسبوعية" in draw_type or "أسبوعية" in draw_type:
        winners_q_obj = db.query(db_mod.Winner.subscriber_number).filter(
            or_(
                db_mod.Winner.draw_type.contains("الاسبوعية"),
                db_mod.Winner.draw_type.contains("الأسبوعية")
            )
        )
        if season_id:
            winners_q_obj = winners_q_obj.filter(db_mod.Winner.season_id == season_id)
        for (w_num,) in winners_q_obj.all():
            if w_num:
                weekly_won_subs.add(w_num)
    elif draw_type == "الجائزة الكبرى":
        winners_q_obj = db.query(db_mod.Winner.subscriber_number).filter(
            db_mod.Winner.draw_type.contains("الجائزة الكبرى")
        )
        if season_id:
            winners_q_obj = winners_q_obj.filter(db_mod.Winner.season_id == season_id)
        for (w_num,) in winners_q_obj.all():
            if w_num:
                grand_won_subs.add(w_num)

    candidates = []
    for sub in disciplined_subs:
        sub_cycle = active_cycles.get(sub.id, 1)
        sub_payments = [p for p in payments_by_sub.get(sub.id, []) if p[1] == sub_cycle]
        if not sub_payments:
            continue

        cat = cats_map.get(sub.category)
        max_inst = cat.max_installments if cat else 12
        total_expected = (cat.amount * max_inst) if cat else 0.0
        total_paid = sum(p[2] for p in sub_payments if p[5])
        is_cycle_finished = (total_paid >= total_expected - 0.01) and all(p[5] for p in sub_payments)

        is_incentive = True
        has_paid_something = False
        late_count = 0
        for p in sub_payments:
            if not p[3]:
                continue
            p_due = p[3].date()
            is_p = p[5]
            p_paid = p[4].date() if p[4] else None

            if p_due <= today.date():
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

        is_qualified = False
        if "اسبوعية" in draw_type or "أسبوعية" in draw_type:
            if sub.subscriber_number in weekly_won_subs:
                continue
            if is_cycle_finished:
                is_qualified = True
        elif draw_type == "الجائزة التحفيزية" and is_incentive and has_paid_something:
            is_qualified = True
        elif draw_type == "الجائزة الكبرى" and is_cycle_finished:
            if sub.subscriber_number in grand_won_subs:
                continue
            is_qualified = True

        if is_qualified:
            ratio = (total_paid / total_expected * 100) if total_expected > 0 else 0.0
            candidates.append(
                QualifiedDrawSubscriber(
                    sub_id=sub.id,
                    name=sub.name,
                    phone=sub.phone,
                    category=sub.category or "-",
                    number=sub.subscriber_number or "",
                    draw_type=draw_type,
                    cycle=sub_cycle,
                    pay_ratio=round(ratio, 2),
                    total_paid=total_paid,
                    total_expected=total_expected,
                    fin_status=fin_status_map.get(sub.id, "active"),
                    is_qualified=True
                )
            )

    return candidates

@router.get("/pre-report")
def get_draw_pre_report(
    request: Request,
    draw_type: str = Query(...),
    category: Optional[str] = None,
    period: int = Query(1),
    season_id: Optional[int] = Query(None),
    db: Session = Depends(get_db)
):
    """تقرير ما قبل السحب المفصّل لكل فئة ومجموعة على حدة (مطابق لتطبيق سطح المكتب)"""
    today = datetime.datetime.now()
    today_date = today.date()
    season_id = _resolve_draw_season_id(request, db, season_id)

    q_cats = db.query(db_mod.Category)
    if season_id:
        q_cats = q_cats.filter(db_mod.Category.season_id == season_id)
    if category and category != "الكل":
        q_cats = q_cats.filter(db_mod.Category.name == category)
    categories = q_cats.order_by(db_mod.Category.id.asc()).all()

    count_setting = db.query(db_mod.Setting).filter(db_mod.Setting.key == "grand_prize_winners_count").first()
    grand_num_winners = int(count_setting.value) if count_setting and str(count_setting.value or "").isdigit() else 1
    grand_num_winners = max(1, grand_num_winners)
    winners_per_cat = grand_num_winners if draw_type == "الجائزة الكبرى" else 1

    # جلب الفائزين السابقين ضمن نفس الموسم
    q_win = db.query(
        db_mod.Winner.subscriber_number,
        db_mod.Winner.draw_type,
        db_mod.Winner.cycle_number
    )
    if season_id:
        q_win = q_win.filter(db_mod.Winner.season_id == season_id)
    all_wins = q_win.all()

    weekly_won_map = {}
    grand_won_map = {}
    any_won_map = {}
    for w_num, w_type, w_cycle in all_wins:
        if not w_num:
            continue
        wt = str(w_type or "")
        lbl = f"{wt} (د{w_cycle})" if w_cycle else wt
        any_won_map.setdefault(w_num, []).append(lbl)
        if "الاسبوعية" in wt or "الأسبوعية" in wt:
            weekly_won_map.setdefault(w_num, []).append(f"دورة {w_cycle}" if w_cycle else "دورة سابقة")
        if "الجائزة الكبرى" in wt:
            grand_won_map.setdefault(w_num, []).append(lbl)

    cat_reports = []

    if draw_type == "قرعة المستبعدين":
        q_ex = db.query(db_mod.Subscriber).filter(db_mod.Subscriber.status == "excluded")
        if season_id:
            q_ex = q_ex.filter(db_mod.Subscriber.season_id == season_id)
        if category and category != "الكل":
            q_ex = q_ex.filter(db_mod.Subscriber.category == category)
        ex_subs = q_ex.all()
        ex_ids = [s.id for s in ex_subs]
        paid_map = dict(
            db.query(db_mod.Payment.subscriber_id, func.coalesce(func.sum(db_mod.Payment.amount), 0.0))
            .filter(db_mod.Payment.subscriber_id.in_(ex_ids), db_mod.Payment.is_paid == True)
            .group_by(db_mod.Payment.subscriber_id).all()
        ) if ex_ids else {}

        subs_by_cat = {}
        for s in ex_subs:
            subs_by_cat.setdefault(s.category or "", []).append(s)

        for cat in categories:
            c_subs = subs_by_cat.get(cat.name, [])
            qualified, prev_winners, excluded = [], [], []
            for s in c_subs:
                paid_amt = float(paid_map.get(s.id, 0.0) or 0.0)
                if s.subscriber_number and s.subscriber_number in any_won_map:
                    prev_winners.append({
                        "sub_id": s.id,
                        "number": s.subscriber_number or "-",
                        "name": s.name or "-",
                        "won_info": "، ".join(any_won_map[s.subscriber_number])
                    })
                else:
                    qualified.append({
                        "sub_id": s.id,
                        "number": s.subscriber_number or "-",
                        "name": s.name or "-",
                        "phone": s.phone or "-",
                        "category": cat.name,
                        "paid_amount": paid_amt
                    })
            if c_subs or (category and category != "الكل"):
                cat_reports.append({
                    "category_name": cat.name,
                    "winners_per_category": 1,
                    "total_subscribers": len(c_subs),
                    "qualified": qualified,
                    "previous_winners": prev_winners,
                    "excluded": excluded
                })
        return {
            "draw_type": draw_type,
            "period": period,
            "season_id": season_id,
            "winners_per_category": 1,
            "categories": cat_reports
        }

    # القرعات الثلاث الأخرى (أسبوعية / تحفيزية / كبرى)
    q_subs = db.query(db_mod.Subscriber).filter(db_mod.Subscriber.status == "accepted")
    if season_id:
        q_subs = q_subs.filter(db_mod.Subscriber.season_id == season_id)
    if category and category != "الكل":
        q_subs = q_subs.filter(db_mod.Subscriber.category == category)
    all_subs = q_subs.all()

    fin_status_map = db_mod.calculate_financial_status_batch(all_subs, db) if all_subs else {}
    sub_ids = [s.id for s in all_subs]

    active_cycles = dict(
        db.query(db_mod.Payment.subscriber_id, func.max(db_mod.Payment.cycle_number))
        .filter(db_mod.Payment.subscriber_id.in_(sub_ids), db_mod.Payment.due_date <= today)
        .group_by(db_mod.Payment.subscriber_id).all()
    ) if sub_ids else {}

    needed_cycles = set(active_cycles.values()) if active_cycles else {1}
    payments_data = db.query(
        db_mod.Payment.subscriber_id,
        db_mod.Payment.cycle_number,
        db_mod.Payment.amount,
        db_mod.Payment.due_date,
        db_mod.Payment.paid_date,
        db_mod.Payment.is_paid
    ).filter(
        db_mod.Payment.subscriber_id.in_(sub_ids),
        db_mod.Payment.cycle_number.in_(needed_cycles)
    ).all() if sub_ids else []

    payments_by_sub = {}
    for p in payments_data:
        payments_by_sub.setdefault(p[0], []).append(p)

    subs_by_cat = {}
    for s in all_subs:
        subs_by_cat.setdefault(s.category or "", []).append(s)

    max_late_allowed = _get_incentive_max_late(db)

    for cat in categories:
        c_subs = subs_by_cat.get(cat.name, [])
        max_inst = cat.max_installments or 12
        total_expected = (cat.amount or 0.0) * max_inst
        qualified, prev_winners, excluded = [], [], []

        for s in c_subs:
            s_num = s.subscriber_number or "-"
            s_name = s.name or "-"

            if ("اسبوعية" in draw_type or "أسبوعية" in draw_type) and s.subscriber_number in weekly_won_map:
                prev_winners.append({
                    "sub_id": s.id,
                    "number": s_num,
                    "name": s_name,
                    "won_info": "، ".join(weekly_won_map[s.subscriber_number])
                })
                continue

            if draw_type == "الجائزة الكبرى" and s.subscriber_number in grand_won_map:
                prev_winners.append({
                    "sub_id": s.id,
                    "number": s_num,
                    "name": s_name,
                    "won_info": "، ".join(grand_won_map[s.subscriber_number])
                })
                continue

            f_st = fin_status_map.get(s.id, "active")
            if f_st in ("late", "suspended"):
                excluded.append({
                    "sub_id": s.id,
                    "number": s_num,
                    "name": s_name,
                    "reason": "موقوف مالياً" if f_st == "suspended" else "متأخر عن السداد"
                })
                continue

            sub_cycle = active_cycles.get(s.id, 1)
            sub_payments = [p for p in payments_by_sub.get(s.id, []) if p[1] == sub_cycle]
            if not sub_payments:
                excluded.append({
                    "sub_id": s.id,
                    "number": s_num,
                    "name": s_name,
                    "reason": "لا توجد أقساط مستحقة في الدورة الحالية"
                })
                continue

            total_paid = sum(p[2] for p in sub_payments if p[5])
            is_cycle_finished = (total_paid >= total_expected - 0.01) and all(p[5] for p in sub_payments)

            late_count = 0
            has_paid_something = False
            for p in sub_payments:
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

            is_q = False
            reason = ""
            if "اسبوعية" in draw_type or "أسبوعية" in draw_type:
                if is_cycle_finished:
                    is_q = True
                else:
                    reason = "لم يكمل سداد كامل أقساط الدورة"
            elif draw_type == "الجائزة التحفيزية":
                if has_paid_something and late_count <= max_late_allowed:
                    is_q = True
                elif not has_paid_something:
                    reason = "لم يسدد أي قسط في الدورة"
                else:
                    reason = f"تأخر في ({late_count}) أقساط (المسموح {max_late_allowed})"
            elif draw_type == "الجائزة الكبرى":
                if is_cycle_finished:
                    is_q = True
                else:
                    reason = "لم يكمل سداد أقساط الدورة الحالية"

            if is_q:
                qualified.append({
                    "sub_id": s.id,
                    "number": s_num,
                    "name": s_name,
                    "phone": s.phone or "-",
                    "category": cat.name,
                    "paid_amount": float(total_paid)
                })
            else:
                excluded.append({
                    "sub_id": s.id,
                    "number": s_num,
                    "name": s_name,
                    "reason": reason
                })

        cat_reports.append({
            "category_name": cat.name,
            "winners_per_category": winners_per_cat,
            "total_subscribers": len(c_subs),
            "qualified": qualified,
            "previous_winners": prev_winners,
            "excluded": excluded
        })

    return {
        "draw_type": draw_type,
        "period": period,
        "season_id": season_id,
        "winners_per_category": winners_per_cat,
        "categories": cat_reports
    }


@router.post("/perform")
def perform_draw_api(
    req: PerformDrawRequest,
    request: Request,
    db: Session = Depends(get_db)
):
    """إجراء السحب الآلي للقرعة وحفظ الفائزين لكل فئة ومجموعة على حدة (مطابق لسطح المكتب)"""
    draw_type = req.draw_type
    category = req.category if req.category and req.category != "الكل" else None
    season_id = _resolve_draw_season_id(request, db, None)

    # 1. جلب المرشحين المؤهلين
    candidates = get_draw_candidates(
        request=request,
        draw_type=draw_type,
        category=category,
        cycle=req.cycle or "auto",
        season_id=season_id,
        db=db,
    )
    if not candidates:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"لا يوجد مشتركون مؤهلون ومستوفون لشروط '{draw_type}' حالياً في الفئة المحددة."
        )

    # تجميع المرشحين حسب الفئة/المجموعة
    cand_by_cat = {}
    for c in candidates:
        cand_by_cat.setdefault(c.category, []).append(c)

    winners_created = []
    now = datetime.datetime.now()

    if draw_type == "قرعة المستبعدين":
        # اختيار مستبعد واحد عشوائياً من كل فئة/مجموعة على حدة وبالمبلغ الفعلي المدفوع فقط
        for cat_name, cat_candidates in cand_by_cat.items():
            chosen = random.choice(cat_candidates)
            sub_obj = db.get(db_mod.Subscriber, chosen.sub_id)
            s_id = sub_obj.season_id if sub_obj else season_id
            actual_paid = float(chosen.total_paid or 0.0)
            draw_label = f"قرعة المستبعدين - {cat_name}"
            new_w = db_mod.Winner(
                subscriber_number=chosen.number,
                draw_type=draw_label,
                draw_date=now,
                cycle_number=None,
                payout_amount=actual_paid,
                is_received=False,
                payout_note="قرعة المستبعدين — بانتظار التسوية المالية",
                season_id=s_id
            )
            db.add(new_w)
            winners_created.append({
                "sub_id": chosen.sub_id,
                "subscriber_number": chosen.number,
                "subscriber_name": chosen.name,
                "phone": chosen.phone,
                "category": cat_name,
                "draw_name": draw_label,
                "draw_date": now.strftime("%Y-%m-%d %H:%M"),
                "cycle_number": None,
                "payout_amount": actual_paid,
                "instance": new_w
            })
    elif draw_type in ["القرعة الاسبوعية", "الجائزة التحفيزية"]:
        # اختيار فائز واحد لكل فئة/مجموعة مؤهلة
        for cat_name, cat_candidates in cand_by_cat.items():
            chosen = random.choice(cat_candidates)
            draw_label = f"{draw_type} - {cat_name}"
            sub_obj = db.get(db_mod.Subscriber, chosen.sub_id)
            s_id = sub_obj.season_id if sub_obj else season_id
            new_w = db_mod.Winner(
                subscriber_number=chosen.number,
                draw_type=draw_label,
                draw_date=now,
                cycle_number=chosen.cycle,
                payout_amount=0.0,
                is_received=False,
                season_id=s_id
            )
            db.add(new_w)
            winners_created.append({
                "sub_id": chosen.sub_id,
                "subscriber_number": chosen.number,
                "subscriber_name": chosen.name,
                "phone": chosen.phone,
                "category": cat_name,
                "draw_name": draw_label,
                "draw_date": now.strftime("%Y-%m-%d %H:%M"),
                "cycle_number": chosen.cycle,
                "instance": new_w
            })
    else:
        # الجائزة الكبرى: كل فئة ومجموعة تُقرع على حدة بعدد الفائزين المحدد في الإعدادات
        count_setting = db.query(db_mod.Setting).filter(db_mod.Setting.key == "grand_prize_winners_count").first()
        cfg_winners = int(count_setting.value) if count_setting and str(count_setting.value or "").isdigit() else 1
        cfg_winners = max(1, cfg_winners)
        period = req.period or 1

        for cat_name, cat_candidates in cand_by_cat.items():
            num_for_cat = min(cfg_winners, len(cat_candidates))
            chosen_list = random.sample(cat_candidates, num_for_cat)
            draw_label = (
                f"الجائزة الكبرى - الفترة {period} - {cat_name}"
                if period > 1
                else f"الجائزة الكبرى - {cat_name}"
            )
            for chosen in chosen_list:
                sub_obj = db.get(db_mod.Subscriber, chosen.sub_id)
                s_id = sub_obj.season_id if sub_obj else season_id
                new_w = db_mod.Winner(
                    subscriber_number=chosen.number,
                    draw_type=draw_label,
                    draw_date=now,
                    cycle_number=chosen.cycle,
                    payout_amount=0.0,
                    is_received=False,
                    season_id=s_id
                )
                db.add(new_w)
                winners_created.append({
                    "sub_id": chosen.sub_id,
                    "subscriber_number": chosen.number,
                    "subscriber_name": chosen.name,
                    "phone": chosen.phone,
                    "category": cat_name,
                    "draw_name": draw_label,
                    "draw_date": now.strftime("%Y-%m-%d %H:%M"),
                    "cycle_number": chosen.cycle,
                    "instance": new_w
                })

    db.commit()

    # تحديث المعرفات بعد الحفظ
    result = []
    for w in winners_created:
        result.append({
            "id": w["instance"].id,
            "sub_id": w["sub_id"],
            "subscriber_number": w["subscriber_number"],
            "subscriber_name": w["subscriber_name"],
            "phone": w["phone"],
            "category": w["category"],
            "draw_name": w["draw_name"],
            "draw_date": w["draw_date"],
            "cycle_number": w["cycle_number"],
            "payout_amount": w.get("payout_amount", 0.0)
        })

    # إشعار عبر الـ WebSocket إذا كان المشترك متصلاً
    try:
        from main import manager
        import asyncio
        for res_w in result:
            if res_w.get("sub_id"):
                asyncio.create_task(manager.send_personal_message(f"🎉 ألف مبروك! لقد فزت بـ {res_w['draw_name']}", res_w["sub_id"]))
    except Exception:
        pass

    return {
        "success": True,
        "message": f"تم إجراء السحب بنجاح واختيار {len(result)} فائز(ين)",
        "winners": result
    }

@router.get("/excluded", response_model=List[DrawExcludedItem])
def get_draw_excluded(
    request: Request,
    category: Optional[str] = None,
    search: Optional[str] = None,
    season_id: Optional[int] = Query(None),
    db: Session = Depends(get_db)
):
    """جلب قائمة المستبعدين من السحب ضمن الموسم المختار فقط مع توضيح سبب الاستبعاد بدقة وبأداء عالٍ"""
    season_id = _resolve_draw_season_id(request, db, season_id)

    query = db.query(db_mod.Subscriber)
    if season_id:
        query = query.filter(db_mod.Subscriber.season_id == season_id)
    if category and category != "الكل":
        query = query.filter(db_mod.Subscriber.category == category)
    if search:
        s_term = f"%{search.strip()}%"
        query = query.filter(
            or_(
                db_mod.Subscriber.name.ilike(s_term),
                db_mod.Subscriber.subscriber_number.ilike(s_term),
                db_mod.Subscriber.phone.ilike(s_term)
            )
        )

    target_subs = query.all()
    if not target_subs:
        return []

    fin_status_map = db_mod.calculate_financial_status_batch(target_subs, db)

    excluded_list = []
    for sub in target_subs:
        sub_cat = sub.category or "-"
        fin_status = fin_status_map.get(sub.id, "pending")
        is_excluded = False
        reason = ""
        badge = ""

        if sub.status == "excluded":
            is_excluded = True
            reason = sub.exclusion_reason or "استبعاد إداري مباشر"
            badge = "مستبعد 🚫"
        elif fin_status == "suspended":
            is_excluded = True
            reason = "إيقاف آلي بسبب تراكم الأقساط المتأخرة"
            badge = "موقوف ⚫"
        elif fin_status == "late":
            is_excluded = True
            reason = "تأخر وتعثر عن سداد الأقساط المستحقة"
            badge = "متأخر 🔴"
        elif sub.status == "pending":
            is_excluded = True
            reason = "طلب اشتراك معلق لم يتم اعتماده بعد"
            badge = "معلق ⏳"

        if is_excluded:
            excluded_list.append(
                DrawExcludedItem(
                    id=sub.id,
                    name=sub.name,
                    subscriber_number=sub.subscriber_number or "-",
                    category=sub_cat,
                    phone=sub.phone,
                    reason=reason,
                    status_badge=badge,
                    status=sub.status
                )
            )

    return excluded_list

@router.get("/winners")
def list_winners(
    request: Request,
    draw_type: Optional[str] = None,
    category: Optional[str] = None,
    search: Optional[str] = None,
    skip: int = 0,
    limit: int = 100,
    season_id: Optional[int] = Query(None),
    db: Session = Depends(get_db)
):
    """جلب سجل الفائزين ضمن الموسم المختار فقط مع تفاصيل المشتركين والتصفية السريعة"""
    season_id = _resolve_draw_season_id(request, db, season_id)

    query = db.query(db_mod.Winner)
    if season_id:
        query = query.filter(db_mod.Winner.season_id == season_id)
    if draw_type and draw_type != "الكل":
        query = query.filter(db_mod.Winner.draw_type.contains(draw_type))

    winners = query.order_by(db_mod.Winner.draw_date.desc()).offset(skip).limit(limit).all()
    if not winners:
        return []

    # جلب المشتركين الفائزين فقط بدلاً من جلب قاعدة البيانات كاملة
    sub_numbers = [w.subscriber_number for w in winners if w.subscriber_number]
    if sub_numbers:
        q_ws = db.query(db_mod.Subscriber).filter(db_mod.Subscriber.subscriber_number.in_(sub_numbers))
        if season_id:
            q_ws = q_ws.filter(db_mod.Subscriber.season_id == season_id)
        subs = q_ws.all()
        sub_map = {s.subscriber_number: s for s in subs}
    else:
        sub_map = {}

    items = []
    for w in winners:
        sub = sub_map.get(w.subscriber_number)
        sub_name = sub.name if sub else "غير مسجل"
        sub_cat = sub.category if sub else "-"
        sub_phone = sub.phone if sub else "-"

        if category and category != "الكل" and sub_cat != category:
            continue

        if search:
            st = search.strip().lower()
            name_m = st in sub_name.lower()
            acc_m = st in (w.subscriber_number or "").lower()
            ph_m = st in sub_phone.lower()
            if not (name_m or acc_m or ph_m):
                continue

        items.append({
            "id": w.id,
            "draw_name": w.draw_type or "-",
            "subscriber_number": w.subscriber_number or "-",
            "subscriber_name": sub_name,
            "phone": sub_phone,
            "category": sub_cat,
            "cycle_number": w.cycle_number,
            "draw_date": w.draw_date.strftime("%Y-%m-%d %H:%M") if w.draw_date else "-",
            "payout_amount": getattr(w, "payout_amount", 0.0) or 0.0,
            "is_received": getattr(w, "is_received", False)
        })

    return items

@router.put("/winners/{winner_id}/receipt")
def update_winner_receipt(winner_id: int, req: WinnerReceiptUpdate, db: Session = Depends(get_db)):
    """تحديث حالة استلام مستحقات الفائز والمبلغ المستلم"""
    w = db.get(db_mod.Winner, winner_id)
    if not w:
        raise HTTPException(status_code=404, detail="سجل الفائز غير موجود")

    w.is_received = req.is_received
    w.payout_amount = req.payout_amount
    db.commit()
    return {"success": True, "winner_id": winner_id, "is_received": w.is_received, "payout_amount": w.payout_amount}

class DrawSettingsIn(BaseModel):
    grand_prize_start_date: Optional[str] = None
    grand_prize_end_date: Optional[str] = None
    grand_prize_winners_count: Optional[str] = "1"
    grand_prize_periods_count: Optional[str] = "1"
    grand_prize_weeks_per_period: Optional[str] = "12"
    incentive_allow_late_1: Optional[str] = "0"
    incentive_allow_late_2: Optional[str] = "0"
    incentive_allow_late_3: Optional[str] = "0"

@router.get("/settings")
def get_draw_settings_api(db: Session = Depends(get_db)):
    """جلب إعدادات القرعة والجوائز الحالية من قاعدة البيانات باستعلام موحد فائق السرعة"""
    keys = [
        "grand_prize_start_date", "grand_prize_end_date", "grand_prize_winners_count",
        "grand_prize_periods_count", "grand_prize_weeks_per_period",
        "incentive_allow_late_1", "incentive_allow_late_2", "incentive_allow_late_3"
    ]
    rows = db.query(db_mod.Setting).filter(db_mod.Setting.key.in_(keys)).all()
    found = {r.key: r.value for r in rows}
    return {k: found.get(k, "") for k in keys}

@router.post("/settings")
def save_draw_settings_api(data: DrawSettingsIn, db: Session = Depends(get_db)):
    """حفظ إعدادات القرعة وقواعد الجوائز"""
    payload = data.dict(exclude_unset=False)
    keys_to_save = [k for k, v in payload.items() if v is not None]
    if keys_to_save:
        existing = {s.key: s for s in db.query(db_mod.Setting).filter(db_mod.Setting.key.in_(keys_to_save)).all()}
        for k in keys_to_save:
            v = payload[k]
            if k in existing:
                existing[k].value = str(v)
            else:
                db.add(db_mod.Setting(key=k, value=str(v)))
        db.commit()
        # إبطال الـ cache
        _incentive_cache["time"] = 0.0
    return {"success": True, "message": "تم حفظ الإعدادات بنجاح"}

@router.delete("/winners/{winner_id}")
def delete_winner_api(winner_id: int, db: Session = Depends(get_db)):
    """حذف سجل فائز من القرعة (صلاحية المدير)"""
    w = db.get(db_mod.Winner, winner_id)
    if not w:
        raise HTTPException(status_code=404, detail="سجل الفائز غير موجود")
    db.delete(w)
    db.commit()
    return {"success": True, "message": "تم حذف سجل الفائز بنجاح"}

