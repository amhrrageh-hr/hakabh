/* إدارة رأس المال في لوحة المدير بالموقع (معزولة ومخصصة للمدير فقط) */
(function () {
    function fmtMoney(val) {
        const num = Number(val || 0);
        return num.toLocaleString('en-US', { maximumFractionDigits: 2 }) + ' ر.ي';
    }

    function escHtml(str) {
        return String(str == null ? '' : str)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;');
    }

    window.switchCapitalSubTab = function (viewId, btn) {
        document.querySelectorAll('.cap-subtab-view').forEach(el => {
            el.style.display = 'none';
        });
        document.querySelectorAll('.cap-subtab-btn').forEach(b => b.classList.remove('active'));
        const target = document.getElementById(viewId);
        if (target) target.style.display = 'block';
        if (btn) btn.classList.add('active');
    };

    window.loadCapitalTab = async function () {
        const catSel = document.getElementById('cap-cat-filter');
        const selectedCat = catSel ? catSel.value : '';
        const url = '/api/admin/capital/overview' + (selectedCat ? ('?category=' + encodeURIComponent(selectedCat)) : '');

        try {
            const res = await fetch(url);
            const data = await res.json();
            if (!res.ok || !data.success) {
                alert(data.error || 'تعذر تحميل بيانات إدارة رأس المال');
                return;
            }

            const seasonBadge = document.getElementById('cap-season-badge');
            if (seasonBadge) seasonBadge.textContent = '🏷️ ' + (data.season_name || 'الموسم الحالي');

            // تعبئة فلتر الفئات مرة واحدة أو عند التحديث
            if (catSel && Array.isArray(data.categories)) {
                const prev = catSel.value;
                catSel.innerHTML = '<option value="">كل الفئات</option>' +
                    data.categories.map(c => `<option value="${escHtml(c)}">${escHtml(c)}</option>`).join('');
                if (prev) catSel.value = prev;
            }

            const s = data.stats || {};
            const setTxt = (id, v) => { const el = document.getElementById(id); if (el) el.textContent = fmtMoney(v); };
            setTxt('cap-kpi-expected', s.total_expected);
            setTxt('cap-kpi-collected', s.total_collected);
            setTxt('cap-kpi-payouts', s.total_payouts);
            setTxt('cap-kpi-expenses', s.total_expenses);
            setTxt('cap-kpi-net', s.net_cash);
            setTxt('cap-kpi-remaining', s.total_remaining);

            // 1. جدول ملخص الفئات
            const catsBody = document.getElementById('cap-cats-tbody');
            if (catsBody) {
                const rows = data.categories_summary || [];
                if (rows.length === 0) {
                    catsBody.innerHTML = '<tr><td colspan="6" style="text-align:center;color:var(--text-muted);padding:20px;">لا توجد فئات في هذا الموسم</td></tr>';
                } else {
                    catsBody.innerHTML = rows.map(c => `
                        <tr>
                            <td style="font-weight:700;">${escHtml(c.name)}</td>
                            <td>${c.sub_count}</td>
                            <td>${fmtMoney(c.amount)}</td>
                            <td style="color:#059669;font-weight:700;">${fmtMoney(c.collected)}</td>
                            <td style="color:#dc2626;font-weight:700;">${fmtMoney(c.remaining)}</td>
                            <td><span style="background:#e0f2fe;color:#0369a1;padding:3px 8px;border-radius:8px;font-weight:700;">${c.rate}%</span></td>
                        </tr>
                    `).join('');
                }
            }

            // 2. جدول المصاريف التشغيلية
            const expBody = document.getElementById('cap-expenses-tbody');
            if (expBody) {
                const rows = data.expenses || [];
                if (rows.length === 0) {
                    expBody.innerHTML = '<tr><td colspan="6" style="text-align:center;color:var(--text-muted);padding:20px;">لا توجد مصاريف مسجلة في هذا الموسم</td></tr>';
                } else {
                    expBody.innerHTML = rows.map(e => `
                        <tr>
                            <td style="font-weight:700;">${escHtml(e.title)}</td>
                            <td>${escHtml(e.category)}</td>
                            <td style="color:#dc2626;font-weight:700;">${fmtMoney(e.amount)}</td>
                            <td>${escHtml(e.date)}</td>
                            <td>${escHtml(e.note || '—')}</td>
                            <td>
                                <button type="button" onclick="deleteCapitalExpense(${e.id})" style="background:#fee2e2;color:#b91c1c;border:1px solid #fecaca;border-radius:6px;padding:4px 10px;cursor:pointer;font-weight:700;">حذف</button>
                            </td>
                        </tr>
                    `).join('');
                }
            }

            // 3. جدول تسليم الجوائز للفائزين
            const winBody = document.getElementById('cap-winners-tbody');
            if (winBody) {
                const rows = data.winners || [];
                if (rows.length === 0) {
                    winBody.innerHTML = '<tr><td colspan="7" style="text-align:center;color:var(--text-muted);padding:20px;">لا يوجد فائزون مسجلون في هذا الموسم</td></tr>';
                } else {
                    winBody.innerHTML = rows.map(w => `
                        <tr>
                            <td style="font-weight:800;">#${escHtml(w.subscriber_number)}</td>
                            <td style="font-weight:700;">${escHtml(w.sub_name)}</td>
                            <td>${escHtml(w.category)}</td>
                            <td>${escHtml(w.draw_type)}${w.cycle_number ? ' (د' + w.cycle_number + ')' : ''}</td>
                            <td style="font-weight:700;color:#059669;">${fmtMoney(w.payout_amount)}</td>
                            <td>${w.is_received
                                ? '<span style="background:#dcfce7;color:#166534;padding:3px 8px;border-radius:8px;font-weight:700;">تم التسليم ✅</span>'
                                : '<span style="background:#fef3c7;color:#92400e;padding:3px 8px;border-radius:8px;font-weight:700;">لم يُسلّم ⏳</span>'
                            }</td>
                            <td style="display:flex;gap:6px;flex-wrap:wrap;">
                                <button type="button" onclick="confirmWinnerPayout(${w.id}, ${Number(w.payout_amount || 0)}, ${w.is_received ? 'true' : 'false'})" style="background:#0284c7;color:white;border:none;border-radius:6px;padding:4px 10px;cursor:pointer;font-weight:700;">
                                    ${w.is_received ? 'تعديل الصرف' : '✅ تسليم الجائزة'}
                                </button>
                                ${w.is_received ? `<button type="button" onclick="cancelWinnerPayout(${w.id})" style="background:#64748b;color:white;border:none;border-radius:6px;padding:4px 10px;cursor:pointer;font-weight:700;">إلغاء التسليم</button>` : ''}
                            </td>
                        </tr>
                    `).join('');
                }
            }
        } catch (err) {
            console.error('Capital load error:', err);
        }
    };

    window.addCapitalExpense = async function (event) {
        if (event) event.preventDefault();
        const titleEl = document.getElementById('cap-exp-title');
        const amtEl = document.getElementById('cap-exp-amount');
        const catEl = document.getElementById('cap-exp-cat');
        const noteEl = document.getElementById('cap-exp-note');

        const title = (titleEl?.value || '').trim();
        const amount = parseFloat(amtEl?.value || '0');
        if (!title || isNaN(amount) || amount <= 0) {
            alert('يرجى إدخال بيان المصروف ومبلغ صحيح أكبر من صفر');
            return;
        }
        try {
            const res = await fetch('/api/admin/capital/expenses', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    title,
                    amount,
                    category: catEl?.value || 'أخرى',
                    note: (noteEl?.value || '').trim(),
                }),
            });
            const data = await res.json();
            if (!res.ok || !data.success) {
                alert(data.error || 'تعذر إضافة المصروف');
                return;
            }
            if (titleEl) titleEl.value = '';
            if (amtEl) amtEl.value = '';
            if (noteEl) noteEl.value = '';
            loadCapitalTab();
        } catch (err) {
            alert('حدث خطأ أثناء إضافة المصروف');
        }
    };

    window.deleteCapitalExpense = async function (expId) {
        if (!confirm('هل أنت متأكد من حذف هذا المصروف؟')) return;
        try {
            const res = await fetch('/api/admin/capital/expenses/' + expId, { method: 'DELETE' });
            const data = await res.json();
            if (!res.ok || !data.success) {
                alert(data.error || 'تعذر حذف المصروف');
                return;
            }
            loadCapitalTab();
        } catch (err) {
            alert('حدث خطأ أثناء الحذف');
        }
    };

    window.confirmWinnerPayout = async function (winnerId, currentAmount, isReceived) {
        const amtStr = prompt('أدخل المبلغ الفعلي المصروف للفائز (ر.ي):', String(currentAmount || 0));
        if (amtStr === null) return;
        const amt = parseFloat(amtStr);
        if (isNaN(amt) || amt < 0) {
            alert('يرجى إدخال مبلغ صحيح');
            return;
        }
        const note = prompt('ملاحظة التسليم (اختياري):', '') || '';
        try {
            const res = await fetch('/api/admin/capital/winners/' + winnerId + '/payout', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ payout_amount: amt, is_received: true, payout_note: note }),
            });
            const data = await res.json();
            if (!res.ok || !data.success) {
                alert(data.error || 'تعذر تحديث التسليم');
                return;
            }
            loadCapitalTab();
        } catch (err) {
            alert('حدث خطأ أثناء حفظ التسليم');
        }
    };

    window.cancelWinnerPayout = async function (winnerId) {
        if (!confirm('هل تريد تأكيد إلغاء تسليم الجائزة لهذا الفائز وإعادة المبلغ لصافي السيولة؟')) return;
        try {
            const res = await fetch('/api/admin/capital/winners/' + winnerId + '/payout', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ is_received: false }),
            });
            const data = await res.json();
            if (!res.ok || !data.success) {
                alert(data.error || 'تعذر إلغاء التسليم');
                return;
            }
            loadCapitalTab();
        } catch (err) {
            alert('حدث خطأ أثناء إلغاء التسليم');
        }
    };
})();
