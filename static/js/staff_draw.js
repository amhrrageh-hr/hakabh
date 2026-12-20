/* staff_draw.js - محرك إدارة القرعة والسحوبات - مستخرج تلقائياً */

// --- Manager Only: Complete Draw Management Engine (Desktop Qt Emulation) ---
        let drawState = {
            activeSubTab: 'draw-run-view',
            selectedDrawType: 'القرعة الاسبوعية',
            selectedCategory: 'الكل',
            currentCandidates: [],
            currentExcluded: [],
            currentWinners: [],
            categoriesStats: [],
            settings: {},
            lastPerformedWinner: null,
            winnersSearchTimer: null,
            excludedSearchTimer: null
        };

        function showDrawAlert(message, type = 'info') {
            const box = document.getElementById('draw-alert-box');
            if (!box) return;
            box.textContent = message;
            box.className = 'alert ' + (type === 'success' ? 'alert-success' : type === 'info' ? 'alert-info' : 'alert-danger');
            box.style.display = 'block';
            setTimeout(() => {
                if (box) box.style.display = 'none';
            }, 6000);
        }

        // Sub-Tab Switching
        function switchDrawSubTab(viewId, btn) {
            document.querySelectorAll('.draw-subtab-view').forEach(v => v.classList.remove('active'));
            document.querySelectorAll('.draw-subtab-btn').forEach(b => b.classList.remove('active'));
            const targetView = document.getElementById(viewId);
            if (targetView) targetView.classList.add('active');
            if (btn) btn.classList.add('active');
            drawState.activeSubTab = viewId;
        }

        // 1. --- Category Statistics & Action Cards Loading ---
        async function loadAllDrawStats(showPrompt = false) {
            try {
                // Fetch Category Statistics summary
                const statsRes = await fetch('/api/v1/draw/stats');
                if (statsRes.ok) {
                    const statsData = await statsRes.json();
                    drawState.categoriesStats = statsData.categories || [];
                    renderCategoryStatsCards(drawState.categoriesStats);
                }

                // Fetch candidates counts for the 3 draw types
                await updateDrawCardCounts();

                // Fetch candidates for current filter
                await loadCandidatesList();

                if (showPrompt) {
                    showDrawAlert("تم تحديث إحصائيات السحب والتأهل بنجاح.", "success");
                }
            } catch (err) {
                console.error("Load draw stats error:", err);
                showDrawAlert("تعذر تحديث إحصائيات السحب من الخادم.", "danger");
            }
        }

        function renderCategoryStatsCards(categories) {
            const container = document.getElementById('categories-stats-cards');
            if (!container) return;

            if (!categories || categories.length === 0) {
                container.innerHTML = '<div style="grid-column: 1/-1; text-align: center; color: #94a3b8; padding: 15px; font-size: 0.82rem;">لا توجد فئات مسجلة حالياً.</div>';
                return;
            }

            container.innerHTML = categories.map(c => `
                <div class="cat-stat-card">
                    <div class="cat-stat-header">
                        <span>📊 ${c.category_name}</span>
                        <span style="font-size: 0.72rem; color: #64748b; font-weight: normal;">(دورة ${c.active_cycle || 1} من ${c.total_cycles || 1})</span>
                    </div>
                    <div class="cat-stat-boxes">
                        <div class="mini-stat-box" style="border: 1px solid #dcfce7;">
                            <div class="mini-stat-val text-green">${c.completed_cycle_count}</div>
                            <div class="mini-stat-lbl">أتموا الدورة 🎯</div>
                        </div>
                        <div class="mini-stat-box" style="border: 1px solid #dbeafe;">
                            <div class="mini-stat-val text-blue">${c.incentive_count}</div>
                            <div class="mini-stat-lbl">مؤهلين التحفيزية ⭐</div>
                        </div>
                    </div>
                </div>
            `).join('');
        }

        async function updateDrawCardCounts() {
            const cat = drawState.selectedCategory;
            const catParam = cat === 'الكل' ? '' : `&category=${encodeURIComponent(cat)}`;

            try {
                // Fetch candidates count for all 4 draws (including Excluded Draw)
                const [weeklyRes, incentiveRes, grandRes, excludedRes] = await Promise.all([
                    fetch(`/api/v1/draw/candidates?draw_type=${encodeURIComponent('القرعة الاسبوعية')}${catParam}`),
                    fetch(`/api/v1/draw/candidates?draw_type=${encodeURIComponent('الجائزة التحفيزية')}${catParam}`),
                    fetch(`/api/v1/draw/candidates?draw_type=${encodeURIComponent('الجائزة الكبرى')}${catParam}`),
                    fetch(`/api/v1/draw/candidates?draw_type=${encodeURIComponent('قرعة المستبعدين')}${catParam}`)
                ]);

                const weeklyList = weeklyRes.ok ? await weeklyRes.json() : [];
                const incentiveList = incentiveRes.ok ? await incentiveRes.json() : [];
                const grandList = grandRes.ok ? await grandRes.json() : [];
                const excludedList = excludedRes.ok ? await excludedRes.json() : [];

                document.getElementById('card-weekly-count').textContent = weeklyList.length;
                document.getElementById('card-incentive-count').textContent = incentiveList.length;
                document.getElementById('card-grand-count').textContent = grandList.length;
                const exCountEl = document.getElementById('card-excluded-count');
                if (exCountEl) exCountEl.textContent = excludedList.length;
            } catch (e) {
                console.error("Update draw card counts error:", e);
            }
        }

        async function loadCandidatesList() {
            const cat = drawState.selectedCategory;
            const drawType = drawState.selectedDrawType || 'القرعة الاسبوعية';
            const catParam = cat === 'الكل' ? '' : `&category=${encodeURIComponent(cat)}`;

            try {
                const res = await fetch(`/api/v1/draw/candidates?draw_type=${encodeURIComponent(drawType)}${catParam}`);
                if (res.ok) {
                    drawState.currentCandidates = await res.json();
                } else {
                    drawState.currentCandidates = [];
                }
                document.getElementById('count-cand-badge').textContent = drawState.currentCandidates.length;
                renderCandidatesTable(drawState.currentCandidates);
            } catch (e) {
                console.error("Load candidates error:", e);
            }
        }

        function renderCandidatesTable(items) {
            const tbody = document.getElementById('candidates-tbody');
            if (!tbody) return;

            if (!items || items.length === 0) {
                tbody.innerHTML = '<tr><td colspan="8" style="text-align: center; color: #94a3b8; padding: 18px;">لا يوجد مشتركون مؤهلون لهذه القرعة في الفئة المحددة حالياً.</td></tr>';
                return;
            }

            tbody.innerHTML = items.map((c, i) => `
                <tr>
                    <td>${i + 1}</td>
                    <td><strong>${c.number}</strong></td>
                    <td>${c.name}</td>
                    <td><span class="role-badge staff" style="font-size: 0.75rem; padding: 2px 6px;">${c.category}</span></td>
                    <td>${c.phone || '-'}</td>
                    <td>الدورة ${c.cycle || 1}</td>
                    <td><strong class="text-green">${c.pay_ratio}%</strong></td>
                    <td><span class="badge-status" style="background: #dcfce7; color: #166534;">مؤهل ✅</span></td>
                </tr>
            `).join('');
        }

        function filterCandidatesTable(query) {
            if (!drawState.currentCandidates) return;
            const q = (query || '').trim().toLowerCase();
            if (!q) {
                renderCandidatesTable(drawState.currentCandidates);
                return;
            }
            const filtered = drawState.currentCandidates.filter(c =>
                (c.name && c.name.toLowerCase().includes(q)) ||
                (c.number && c.number.toLowerCase().includes(q)) ||
                (c.phone && c.phone.includes(q)) ||
                (c.category && c.category.toLowerCase().includes(q))
            );
            renderCandidatesTable(filtered);
        }

        function onCategoryFilterChange() {
            const sel = document.getElementById('draw_category_filter');
            if (sel) {
                drawState.selectedCategory = sel.value;
                loadAllDrawStats(false);
            }
        }

        // 2. --- Perform Draw & Animation Engine ---
        async function initiateDraw(drawType) {
            drawState.selectedDrawType = drawType;
            const cat = drawState.selectedCategory;
            const catParam = cat === 'الكل' ? '' : `&category=${encodeURIComponent(cat)}`;

            // Ensure fresh candidates before asking confirmation
            try {
                const res = await fetch(`/api/v1/draw/candidates?draw_type=${encodeURIComponent(drawType)}${catParam}`);
                if (!res.ok) throw new Error("فشل جلب المؤهلين");
                drawState.currentCandidates = await res.json();
            } catch (err) {
                showDrawAlert("تعذر جلب قائمة المؤهلين للسحب.", "danger");
                return;
            }

            if (!drawState.currentCandidates || drawState.currentCandidates.length === 0) {
                showDrawAlert(`لا يوجد أي مشتركين مؤهلين ومستوفين لشروط '${drawType}' حالياً لإجراء السحب!`, 'danger');
                return;
            }

            // If Grand Prize, check if multiple periods configured
            if (drawType === 'الجائزة الكبرى') {
                const periodsCount = parseInt(drawState.settings.grand_prize_periods_count || '1', 10);
                const weeksCount = parseInt(drawState.settings.grand_prize_weeks_per_period || '12', 10);

                if (periodsCount > 1) {
                    openGrandPeriodModal(periodsCount, weeksCount);
                    return;
                }
            }

            if (drawType === 'قرعة المستبعدين') {
                // عرض تقرير المستبعدين الداخلين في السحب في الجدول وفي رسالة التأكيد قبل دوران العجلة
                const badgeEl = document.getElementById('count-cand-badge');
                if (badgeEl) badgeEl.textContent = drawState.currentCandidates.length;
                renderCandidatesTable(drawState.currentCandidates);

                const previewLines = drawState.currentCandidates.slice(0, 10).map(
                    c => `• #${c.number} — ${c.name} (${c.category}) | مدفوع: ${Number(c.total_paid || 0).toLocaleString('en-US')} ر.ي`
                ).join('\n');
                const moreTxt = drawState.currentCandidates.length > 10
                    ? `\n... و (${drawState.currentCandidates.length - 10}) مستبعدين آخرين`
                    : '';

                if (!confirm(
                    `⚖️ تقرير المستبعدين الداخلين في قرعة المستبعدين (${drawState.currentCandidates.length} مستبعد):\n\n` +
                    `${previewLines}${moreTxt}\n\n` +
                    `هل تريد تدوير العجلة الآن واختيار مستبعد واحد عشوائياً؟`
                )) {
                    return;
                }
                startDrawAnimation(drawType, 1);
                return;
            }

            if (!confirm(`هل أنت متأكد من بدء '${drawType}' الآن؟\nعدد المؤهلين: ${drawState.currentCandidates.length} مشترك.`)) {
                return;
            }

            startDrawAnimation(drawType, 1);
        }

        function openGrandPeriodModal(periodsCount, weeksCount) {
            const modal = document.getElementById('grand-period-modal');
            const select = document.getElementById('grand-period-select');
            const desc = document.getElementById('grand-period-modal-desc');

            desc.textContent = `تم إعداد الجائزة الكبرى على ${periodsCount} فترات (${weeksCount} أسابيع لكل فترة). يرجى تحديد الفترة المراد إجراء السحب لها:`;
            select.innerHTML = '';
            for (let i = 1; i <= periodsCount; i++) {
                const wStart = (i - 1) * weeksCount + 1;
                const wEnd = i * weeksCount;
                const opt = document.createElement('option');
                opt.value = i;
                opt.textContent = `الفترة ${i} (الأسابيع ${wStart} إلى ${wEnd})`;
                select.appendChild(opt);
            }

            modal.style.display = 'flex';
        }

        function closeGrandPeriodModal() {
            document.getElementById('grand-period-modal').style.display = 'none';
        }

        function proceedGrandDrawWithPeriod() {
            const select = document.getElementById('grand-period-select');
            const period = parseInt(select.value, 10) || 1;
            closeGrandPeriodModal();
            startDrawAnimation('الجائزة الكبرى', period);
        }

        // --- Luxury Prize Wheel Renderer (Dynamic Qualified Numbers Wheel) ---
        let WHEEL_SEGMENTS = ['49', '49', ...Array.from({ length: 48 }, (_, i) => String(i + 1))];
        let WHEEL_SEG_ANGLE = (Math.PI * 2) / WHEEL_SEGMENTS.length;
        let currentWheelRotationDeg = 0;

        function setWheelSegments(labels) {
            const clean = (labels || []).map(x => String(x || '').trim()).filter(Boolean);
            WHEEL_SEGMENTS = clean.length > 0 ? clean : ['---'];
            WHEEL_SEG_ANGLE = (Math.PI * 2) / WHEEL_SEGMENTS.length;
        }

        function getSegmentIndexForSubNumber(subNum) {
            const target = String(subNum || '').trim();
            const exactIdx = WHEEL_SEGMENTS.indexOf(target);
            if (exactIdx !== -1) return exactIdx;
            const digits = target.replace(/\D/g, '');
            const digitIdx = digits ? WHEEL_SEGMENTS.indexOf(digits) : -1;
            if (digitIdx !== -1) return digitIdx;
            return 0;
        }

        function drawLuxuryPrizeWheel(angleDeg, ptrDeflectDeg = 0, winningSegIdx = -1) {
            const canvas = document.getElementById('luxury-prize-wheel-canvas');
            if (!canvas) return;
            const ctx = canvas.getContext('2d');
            const w = canvas.width;
            const h = canvas.height;
            const cx = w / 2;
            const cy = h / 2;

            ctx.clearRect(0, 0, w, h);

            // 1. Studio Dark Emerald & Gold Bokeh Background
            const bgGrad = ctx.createRadialGradient(cx, cy, 10, cx, cy, w * 0.55);
            bgGrad.addColorStop(0, 'rgba(212, 175, 55, 0.22)');
            bgGrad.addColorStop(0.55, '#063a22');
            bgGrad.addColorStop(0.85, '#031c10');
            bgGrad.addColorStop(1, '#010b06');
            ctx.fillStyle = bgGrad;
            ctx.fillRect(0, 0, w, h);

            // Subtle Bokeh Particles
            for (let i = 0; i < 24; i++) {
                const ang = (i * 137.5 * Math.PI) / 180;
                const dist = 175 + (i % 5) * 11;
                const bx = cx + Math.cos(ang) * dist;
                const by = cy + Math.sin(ang) * dist;
                const br = 3 + (i % 4) * 3.5;
                const bGrad = ctx.createRadialGradient(bx, by, 0, bx, by, br);
                bGrad.addColorStop(0, i % 3 === 0 ? 'rgba(74, 222, 128, 0.22)' : 'rgba(254, 240, 138, 0.28)');
                bGrad.addColorStop(1, 'rgba(0,0,0,0)');
                ctx.fillStyle = bGrad;
                ctx.beginPath();
                ctx.arc(bx, by, br, 0, Math.PI * 2);
                ctx.fill();
            }

            // 2. Elevated Perspective Rim & Outer Fine-Toothed Gears
            ctx.save();
            ctx.beginPath();
            ctx.arc(cx, cy + 5, 202, 0, Math.PI * 2);
            ctx.fillStyle = '#451a03';
            ctx.shadowColor = 'rgba(0,0,0,0.75)';
            ctx.shadowBlur = 18;
            ctx.shadowOffsetY = 6;
            ctx.fill();
            ctx.restore();

            const numTeeth = 96;
            const rGearOuter = 204;
            const rGearInner = 196;
            ctx.save();
            ctx.beginPath();
            for (let i = 0; i < numTeeth; i++) {
                const a1 = (i * 2 * Math.PI) / numTeeth;
                const a2 = ((i + 0.28) * 2 * Math.PI) / numTeeth;
                const a3 = ((i + 0.62) * 2 * Math.PI) / numTeeth;
                const a4 = ((i + 0.90) * 2 * Math.PI) / numTeeth;
                if (i === 0) ctx.moveTo(cx + rGearInner * Math.cos(a1), cy + rGearInner * Math.sin(a1));
                else ctx.lineTo(cx + rGearInner * Math.cos(a1), cy + rGearInner * Math.sin(a1));
                ctx.lineTo(cx + rGearOuter * Math.cos(a2), cy + rGearOuter * Math.sin(a2));
                ctx.lineTo(cx + rGearOuter * Math.cos(a3), cy + rGearOuter * Math.sin(a3));
                ctx.lineTo(cx + rGearInner * Math.cos(a4), cy + rGearInner * Math.sin(a4));
            }
            ctx.closePath();
            const gearGrad = ctx.createLinearGradient(0, 0, w, h);
            gearGrad.addColorStop(0, '#fef08a');
            gearGrad.addColorStop(0.3, '#ca8a04');
            gearGrad.addColorStop(0.5, '#78350f');
            gearGrad.addColorStop(0.75, '#facc15');
            gearGrad.addColorStop(1, '#92400e');
            ctx.fillStyle = gearGrad;
            ctx.strokeStyle = '#451a03';
            ctx.lineWidth = 1;
            ctx.fill();
            ctx.stroke();
            ctx.restore();

            // 3. Slim Metallic Gold Frame with Classical Geometric Lattice & Filigree
            const rFrameOuter = 196;
            const rFrameInner = 176;
            const frameGrad = ctx.createLinearGradient(cx - rFrameOuter, cy - rFrameOuter, cx + rFrameOuter, cy + rFrameOuter);
            frameGrad.addColorStop(0, '#fef9c3');
            frameGrad.addColorStop(0.22, '#eab308');
            frameGrad.addColorStop(0.45, '#78350f');
            frameGrad.addColorStop(0.68, '#fde047');
            frameGrad.addColorStop(0.85, '#b45309');
            frameGrad.addColorStop(1, '#fef08a');

            ctx.beginPath();
            ctx.arc(cx, cy, rFrameOuter, 0, Math.PI * 2);
            ctx.fillStyle = frameGrad;
            ctx.fill();
            ctx.lineWidth = 1.6;
            ctx.strokeStyle = '#fef08a';
            ctx.stroke();

            // Slim Filigree & Classical Geometric Band
            const rBandOut = 192;
            const rBandIn = 181;
            const rBandMid = (rBandOut + rBandIn) / 2;
            ctx.beginPath();
            ctx.arc(cx, cy, rBandOut, 0, Math.PI * 2);
            ctx.arc(cx, cy, rBandIn, 0, Math.PI * 2, true);
            ctx.fillStyle = '#3b1704';
            ctx.fill();

            const motifs = 48;
            for (let i = 0; i < motifs; i++) {
                const a1 = (i * 2 * Math.PI) / motifs;
                const a2 = ((i + 1) * 2 * Math.PI) / motifs;
                const amid = (a1 + a2) / 2;
                ctx.beginPath();
                ctx.moveTo(cx + (rBandOut - 1) * Math.cos(amid), cy + (rBandOut - 1) * Math.sin(amid));
                ctx.lineTo(cx + rBandMid * Math.cos(a2), cy + rBandMid * Math.sin(a2));
                ctx.lineTo(cx + (rBandIn + 1) * Math.cos(amid), cy + (rBandIn + 1) * Math.sin(amid));
                ctx.lineTo(cx + rBandMid * Math.cos(a1), cy + rBandMid * Math.sin(a1));
                ctx.closePath();
                ctx.strokeStyle = '#fde047';
                ctx.lineWidth = 0.85;
                ctx.fillStyle = 'rgba(234, 179, 8, 0.28)';
                ctx.fill();
                ctx.stroke();

                ctx.beginPath();
                ctx.arc(cx + rBandMid * Math.cos(amid), cy + rBandMid * Math.sin(amid), 1.3, 0, Math.PI * 2);
                ctx.fillStyle = '#fef08a';
                ctx.fill();
            }

            // 50 Gold Studs around inner bezel
            const rStuds = (rBandIn + rFrameInner) / 2;
            const numStuds = 50;
            for (let i = 0; i < numStuds; i++) {
                const sa = (i * (Math.PI * 2) / numStuds) - Math.PI / 2;
                ctx.beginPath();
                ctx.arc(cx + rStuds * Math.cos(sa), cy + rStuds * Math.sin(sa), 1.5, 0, Math.PI * 2);
                ctx.fillStyle = '#fef9c3';
                ctx.fill();
            }

            // 4. Rotating Dynamic Qualified Numbers Dark Emerald Wheel Disc
            ctx.save();
            ctx.translate(cx, cy);
            ctx.rotate((angleDeg * Math.PI) / 180);

            const nSegs = Math.max(1, WHEEL_SEGMENTS.length);
            const segFontPx = nSegs <= 8 ? 21 : nSegs <= 16 ? 17 : nSegs <= 28 ? 14 : nSegs <= 40 ? 11 : 9.5;

            for (let i = 0; i < nSegs; i++) {
                const startRad = -Math.PI / 2 + (i - 1) * WHEEL_SEG_ANGLE;
                const endRad = startRad + WHEEL_SEG_ANGLE;
                const midRad = (startRad + endRad) / 2;

                ctx.beginPath();
                if (nSegs === 1) {
                    ctx.arc(0, 0, rFrameInner, 0, Math.PI * 2);
                } else {
                    ctx.moveTo(0, 0);
                    ctx.arc(0, 0, rFrameInner, startRad, endRad);
                    ctx.closePath();
                }

                if (i === winningSegIdx) {
                    ctx.fillStyle = '#eab308';
                } else {
                    ctx.fillStyle = i % 2 === 0 ? '#053b2a' : '#03281b';
                }
                ctx.fill();
                ctx.lineWidth = nSegs <= 12 ? 1.4 : 1;
                ctx.strokeStyle = '#eab308';
                ctx.stroke();

                // Gold Qualified Subscriber Number (Radial / Vertical along slice)
                ctx.save();
                ctx.rotate(midRad);
                ctx.font = `900 ${segFontPx}px Arial`;
                ctx.textAlign = 'right';
                ctx.textBaseline = 'middle';
                ctx.fillStyle = 'rgba(0, 0, 0, 0.75)';
                ctx.fillText(WHEEL_SEGMENTS[i], rFrameInner - 11, 1);
                ctx.fillStyle = i === winningSegIdx ? '#052e16' : '#fde047';
                ctx.fillText(WHEEL_SEGMENTS[i], rFrameInner - 12, 0);
                ctx.restore();
            }

            // Fine inner gold circles
            ctx.beginPath();
            ctx.arc(0, 0, rFrameInner - 22, 0, Math.PI * 2);
            ctx.strokeStyle = 'rgba(250, 204, 21, 0.65)';
            ctx.lineWidth = 1;
            ctx.stroke();
            ctx.restore();

            // 5. Central Metallic Gold Hub ("M" + "MILLION" + "هكبة المليون الأسبوعية")
            const rHub = 64;
            const hubGrad = ctx.createRadialGradient(cx - 14, cy - 18, 4, cx, cy, rHub);
            hubGrad.addColorStop(0, '#fffbeb');
            hubGrad.addColorStop(0.35, '#fde047');
            hubGrad.addColorStop(0.7, '#d97706');
            hubGrad.addColorStop(1, '#78350f');

            ctx.save();
            ctx.beginPath();
            ctx.arc(cx, cy, rHub, 0, Math.PI * 2);
            ctx.fillStyle = hubGrad;
            ctx.shadowColor = 'rgba(0,0,0,0.65)';
            ctx.shadowBlur = 12;
            ctx.fill();
            ctx.lineWidth = 2.5;
            ctx.strokeStyle = '#fef08a';
            ctx.stroke();
            ctx.restore();

            ctx.beginPath();
            ctx.arc(cx, cy, rHub - 6, 0, Math.PI * 2);
            ctx.strokeStyle = '#78350f';
            ctx.lineWidth = 1.2;
            ctx.stroke();

            ctx.textAlign = 'center';
            ctx.fillStyle = '#451a03';
            ctx.font = '900 28px Georgia, serif';
            ctx.fillText('M', cx, cy - 16);
            ctx.fillStyle = '#fef9c3';
            ctx.fillText('M', cx - 0.8, cy - 16.8);

            ctx.fillStyle = '#fffbeb';
            ctx.font = '900 11px Arial';
            ctx.fillText('MILLION', cx, cy + 1);

            ctx.fillStyle = '#fef08a';
            ctx.font = '700 10px Tajawal, Tahoma, Arial';
            ctx.fillText('هكبة المليون الأسبوعية', cx, cy + 18);

            // 6. Top-Center Gold & Diamond-Encrusted Pointer
            ctx.save();
            ctx.translate(cx, cy - 186);
            ctx.rotate((ptrDeflectDeg * Math.PI) / 180);

            ctx.beginPath();
            ctx.moveTo(0, 48);
            ctx.quadraticCurveTo(18, 12, 16, -10);
            ctx.quadraticCurveTo(0, -22, -16, -10);
            ctx.quadraticCurveTo(-18, 12, 0, 48);
            ctx.closePath();
            ctx.fillStyle = '#eab308';
            ctx.strokeStyle = '#fef9c3';
            ctx.lineWidth = 1.6;
            ctx.fill();
            ctx.stroke();

            const diamonds = [[0, -2, 6.5], [0, 12, 3.8], [0, 23, 2.6], [-9, -4, 3], [9, -4, 3], [0, -13, 2.8]];
            for (const [dx, dy, dr] of diamonds) {
                ctx.beginPath();
                ctx.arc(dx, dy, dr, 0, Math.PI * 2);
                ctx.fillStyle = '#e0f2fe';
                ctx.fill();
                ctx.strokeStyle = '#ffffff';
                ctx.lineWidth = 1;
                ctx.stroke();
            }
            ctx.restore();
        }

        let _webDrawFlow = {
            drawType: '',
            period: 1,
            categories: [],
            currentIndex: 0,
            allWinners: []
        };

        async function startDrawAnimation(drawType, period = 1) {
            const overlay = document.getElementById('draw-modal-overlay');
            const modalTitle = document.getElementById('draw-modal-title');
            const reportStage = document.getElementById('draw-report-stage');
            const wheelStage = document.getElementById('draw-wheel-stage');
            const finalStage = document.getElementById('draw-final-stage');
            const modalFooter = document.getElementById('draw-modal-footer');
            const closeBtn = document.getElementById('btn-close-draw-modal');

            overlay.style.display = 'flex';
            modalTitle.textContent = `📋 تجهيز تقرير السحب: ${drawType}`;
            if (reportStage) {
                reportStage.style.display = 'block';
                reportStage.innerHTML = '<p style="text-align:center;color:#a7f3d0;padding:30px 0;">⏳ جاري تجهيز تقارير الفئات والمجموعات...</p>';
            }
            if (wheelStage) wheelStage.style.display = 'none';
            if (finalStage) finalStage.style.display = 'none';
            if (modalFooter) modalFooter.style.display = 'none';
            if (closeBtn) closeBtn.style.display = 'block';

            try {
                const selectedCat = drawState.selectedCategory === 'الكل' ? '' : (drawState.selectedCategory || '');
                const qs = new URLSearchParams({ draw_type: drawType, period: String(period || 1) });
                if (selectedCat) qs.set('category', selectedCat);

                const res = await fetch(`/api/v1/draw/pre-report?${qs.toString()}`);
                const data = await res.json();
                if (!res.ok) {
                    overlay.style.display = 'none';
                    showDrawAlert(data.detail || 'تعذر تجهيز تقرير السحب', 'danger');
                    return;
                }

                const cats = data.categories || [];
                if (cats.length === 0) {
                    overlay.style.display = 'none';
                    showDrawAlert(`لا توجد فئات أو مجموعات متاحة لإجراء '${drawType}' حالياً.`, 'info');
                    return;
                }

                _webDrawFlow = {
                    drawType: drawType,
                    period: period || 1,
                    categories: cats,
                    currentIndex: 0,
                    allWinners: []
                };

                renderDrawReportStep();
            } catch (err) {
                overlay.style.display = 'none';
                showDrawAlert('حدث خطأ في الاتصال أثناء تجهيز تقرير السحب.', 'danger');
            }
        }

        function renderDrawReportStep() {
            const reportStage = document.getElementById('draw-report-stage');
            const wheelStage = document.getElementById('draw-wheel-stage');
            const finalStage = document.getElementById('draw-final-stage');
            const modalTitle = document.getElementById('draw-modal-title');
            const modalFooter = document.getElementById('draw-modal-footer');
            const printCertBtn = document.getElementById('btn-draw-print-cert');
            const nextBtn = document.getElementById('btn-draw-next-step');
            const closeBtn = document.getElementById('btn-close-draw-modal');

            const idx = _webDrawFlow.currentIndex;
            const total = _webDrawFlow.categories.length;
            const cat = _webDrawFlow.categories[idx];
            if (!cat) {
                renderDrawFinalSummary();
                return;
            }

            if (reportStage) reportStage.style.display = 'block';
            if (wheelStage) wheelStage.style.display = 'none';
            if (finalStage) finalStage.style.display = 'none';
            if (closeBtn) closeBtn.style.display = 'block';
            if (modalFooter) modalFooter.style.display = 'flex';
            if (printCertBtn) printCertBtn.style.display = 'none';

            const periodSuffix = (_webDrawFlow.drawType === 'الجائزة الكبرى' && _webDrawFlow.period > 1)
                ? ` — الفترة ${_webDrawFlow.period}` : '';
            modalTitle.textContent = `📋 تقرير ما قبل السحب (${idx + 1} / ${total}): ${cat.category_name}${periodSuffix}`;

            const qual = cat.qualified || [];
            const prev = cat.previous_winners || [];
            const excl = cat.excluded || [];
            const winnersCount = cat.winners_per_category || 1;
            const isExcludedDraw = _webDrawFlow.drawType === 'قرعة المستبعدين';
            const displayDrawType = isExcludedDraw ? 'قرعة الإدارة' : _webDrawFlow.drawType;

            const qualHtml = qual.length > 0
                ? qual.map(s => `<span style="display:inline-block;background:rgba(16,185,129,0.2);border:1px solid #10b981;color:#a7f3d0;border-radius:8px;padding:4px 10px;margin:3px;font-size:0.82rem;font-weight:700;">${isExcludedDraw ? `#${_escHtml(s.number)}` : `${_escHtml(s.number)} — ${_escHtml(s.name)}`}</span>`).join('')
                : '<p style="color:#94a3b8;font-size:0.85rem;margin:6px 0;">لا يوجد مشتركون مؤهلون في هذه الفئة/المجموعة.</p>';

            const prevHtml = prev.length > 0
                ? prev.map(s => `<div style="font-size:0.82rem;color:#fde68a;padding:3px 0;border-bottom:1px dashed rgba(255,255,255,0.08);">🏆 <strong>${_escHtml(s.number)}</strong> — ${_escHtml(s.name)} <span style="color:#cbd5e1;">(${_escHtml(s.won_info)})</span></div>`).join('')
                : '<p style="color:#94a3b8;font-size:0.82rem;margin:4px 0;">لا يوجد فائزون سابقون.</p>';

            const exclHtml = excl.length > 0
                ? excl.map(s => `<div style="font-size:0.82rem;color:#fca5a5;padding:3px 0;border-bottom:1px dashed rgba(255,255,255,0.08);">❌ <strong>${_escHtml(s.number)}</strong> — ${_escHtml(s.name)} <span style="color:#cbd5e1;">(${_escHtml(s.reason)})</span></div>`).join('')
                : '<p style="color:#94a3b8;font-size:0.82rem;margin:4px 0;">لا يوجد مستبعدون.</p>';

            reportStage.innerHTML = `
                <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:12px;">
                    <div style="font-size:0.95rem;font-weight:800;color:#fde047;">
                        🎯 ${_escHtml(displayDrawType)} — ${_escHtml(cat.category_name)}
                        <span style="font-size:0.8rem;color:#a7f3d0;margin-right:8px;">(عدد الفائزين المطلوب: ${winnersCount})</span>
                    </div>
                    <button type="button" onclick="printCurrentCategoryPreReport()" style="background:rgba(255,255,255,0.12);color:#fde047;border:1px solid rgba(250,204,21,0.4);border-radius:8px;padding:5px 12px;font-size:0.8rem;font-weight:700;cursor:pointer;">🖨️ طباعة التقرير</button>
                </div>
                <div style="display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin-bottom:14px;text-align:center;">
                    <div style="background:rgba(16,185,129,0.16);border:1px solid #10b981;border-radius:10px;padding:10px;">
                        <div style="font-size:1.35rem;font-weight:900;color:#4ade80;">${qual.length}</div>
                        <div style="font-size:0.78rem;color:#a7f3d0;">مؤهلون للسحب</div>
                    </div>
                    <div style="background:rgba(245,158,11,0.16);border:1px solid #f59e0b;border-radius:10px;padding:10px;">
                        <div style="font-size:1.35rem;font-weight:900;color:#fbbf24;">${prev.length}</div>
                        <div style="font-size:0.78rem;color:#fde68a;">فائزون سابقاً</div>
                    </div>
                    <div style="background:rgba(239,68,68,0.16);border:1px solid #ef4444;border-radius:10px;padding:10px;">
                        <div style="font-size:1.35rem;font-weight:900;color:#f87171;">${excl.length}</div>
                        <div style="font-size:0.78rem;color:#fca5a5;">خارج القرعة</div>
                    </div>
                </div>
                <div style="background:rgba(0,0,0,0.28);border:1px solid rgba(16,185,129,0.35);border-radius:12px;padding:10px 12px;margin-bottom:10px;max-height:140px;overflow-y:auto;">
                    <div style="font-size:0.85rem;font-weight:800;color:#4ade80;margin-bottom:6px;">✅ المؤهلون للدخول في العجلة (${qual.length}):</div>
                    <div>${qualHtml}</div>
                </div>
                <div style="display:grid;grid-template-columns:1fr 1fr;gap:10px;">
                    <div style="background:rgba(0,0,0,0.25);border:1px solid rgba(245,158,11,0.3);border-radius:12px;padding:10px 12px;max-height:130px;overflow-y:auto;">
                        <div style="font-size:0.82rem;font-weight:800;color:#fbbf24;margin-bottom:4px;">🏆 الفائزون سابقاً (${prev.length}):</div>
                        ${prevHtml}
                    </div>
                    <div style="background:rgba(0,0,0,0.25);border:1px solid rgba(239,68,68,0.3);border-radius:12px;padding:10px 12px;max-height:130px;overflow-y:auto;">
                        <div style="font-size:0.82rem;font-weight:800;color:#f87171;margin-bottom:4px;">🚫 الخارجون من القرعة (${excl.length}):</div>
                        ${exclHtml}
                    </div>
                </div>
            `;

            if (nextBtn) {
                nextBtn.style.display = 'inline-flex';
                if (qual.length > 0) {
                    nextBtn.textContent = `🎡 بدء السحب لـ (${cat.category_name})`;
                    nextBtn.onclick = () => spinWheelForCurrentCategory();
                } else if (idx + 1 < total) {
                    nextBtn.textContent = '⏭️ لا يوجد مؤهلون — الفئة/المجموعة التالية';
                    nextBtn.onclick = () => advanceDrawFlowStep();
                } else {
                    nextBtn.textContent = '📋 عرض التقرير النهائي';
                    nextBtn.onclick = () => renderDrawFinalSummary();
                }
            }
        }

        async function spinWheelForCurrentCategory() {
            const idx = _webDrawFlow.currentIndex;
            const total = _webDrawFlow.categories.length;
            const cat = _webDrawFlow.categories[idx];
            if (!cat) return;

            const reportStage = document.getElementById('draw-report-stage');
            const wheelStage = document.getElementById('draw-wheel-stage');
            const finalStage = document.getElementById('draw-final-stage');
            const modalTitle = document.getElementById('draw-modal-title');
            const rollerNum = document.getElementById('roller-number');
            const rollerName = document.getElementById('roller-name');
            const rollerCat = document.getElementById('roller-cat');
            const statusText = document.getElementById('roller-status-text');
            const resultCard = document.getElementById('winner-result-card');
            const modalFooter = document.getElementById('draw-modal-footer');
            const closeBtn = document.getElementById('btn-close-draw-modal');
            const printCertBtn = document.getElementById('btn-draw-print-cert');
            const nextBtn = document.getElementById('btn-draw-next-step');

            if (reportStage) reportStage.style.display = 'none';
            if (finalStage) finalStage.style.display = 'none';
            if (wheelStage) wheelStage.style.display = 'block';
            const displayDrawType = _getLiveDrawDisplayName(_webDrawFlow.drawType);
            modalTitle.textContent = `🎡 السحب (${idx + 1}/${total}): ${displayDrawType} — ${cat.category_name}`;
            statusText.textContent = `يتم الآن تدوير العجلة لاختيار الفائز في (${cat.category_name})...`;
            statusText.style.color = '#a7f3d0';
            resultCard.style.display = 'none';
            resultCard.innerHTML = '';
            modalFooter.style.display = 'none';
            closeBtn.style.display = 'none';

            // تعبئة العجلة بأرقام مؤهلي هذه الفئة/المجموعة فقط
            const catCandidates = cat.qualified || [];
            const candNums = catCandidates.map(c => String(c.number || '').trim()).filter(Boolean);
            if (candNums.length > 0) {
                setWheelSegments(candNums);
            }
            drawLuxuryPrizeWheel(currentWheelRotationDeg, 0, -1);

            try {
                const res = await fetch('/api/v1/draw/perform', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({
                        draw_type: _webDrawFlow.drawType,
                        category: cat.category_name,
                        period: _webDrawFlow.period
                    })
                });
                const data = await res.json();
                if (!res.ok) {
                    showDrawAlert(data.detail || 'تعذر إجراء السحب لهذه الفئة', 'danger');
                    renderDrawReportStep();
                    return;
                }

                const winners = data.winners || [];
                if (winners.length > 0) {
                    const firstW = winners[0];
                    drawState.lastPerformedWinner = firstW;
                    _webDrawFlow.allWinners.push(...winners);

                    const winNumStr = String(firstW.subscriber_number || '').trim();
                    if (winNumStr && !WHEEL_SEGMENTS.includes(winNumStr)) {
                        setWheelSegments([...WHEEL_SEGMENTS.filter(x => x !== '---'), winNumStr]);
                    }
                    const winSegIdx = getSegmentIndexForSubNumber(winNumStr);
                    const segDeg = 360 / WHEEL_SEGMENTS.length;
                    const targetMod = (-(winSegIdx - 0.5) * segDeg % 360 + 360) % 360;
                    const startDeg = currentWheelRotationDeg % 360;
                    const delta = (targetMod - startDeg + 360) % 360;
                    const totalTargetDeg = startDeg + 360 * 6 + delta;
                    const spinDurationMs = 4000;
                    const t0 = performance.now();
                    let lastTickSeg = -1;

                    await new Promise((resolve) => {
                        function stepFrame(now) {
                            const p = Math.min(1, Math.max(0, (now - t0) / spinDurationMs));
                            const eased = 1 - Math.pow(1 - p, 4);
                            const curDeg = startDeg + (totalTargetDeg - startDeg) * eased;
                            currentWheelRotationDeg = curDeg;

                            const segUnderPtr = (Math.floor(((-curDeg % 360) + 360) % 360 / segDeg) + 1) % WHEEL_SEGMENTS.length;
                            let ptrDeflect = 0;
                            if (segUnderPtr !== lastTickSeg && p < 0.985) {
                                lastTickSeg = segUnderPtr;
                                ptrDeflect = -14 * Math.min(1, (1 - eased) * 2.4 + 0.18);
                                const shownNum = WHEEL_SEGMENTS[segUnderPtr];
                                const matchedCand = catCandidates.find(c => String(c.number || '').trim() === shownNum);
                                rollerNum.textContent = shownNum;
                                rollerName.textContent = matchedCand ? matchedCand.name : `رقم المشترك: ${shownNum}`;
                                rollerCat.textContent = `الفئة/المجموعة: ${cat.category_name}`;
                            }

                            drawLuxuryPrizeWheel(curDeg, ptrDeflect, p >= 1 ? winSegIdx : -1);
                            if (p < 1) {
                                requestAnimationFrame(stepFrame);
                            } else {
                                resolve();
                            }
                        }
                        requestAnimationFrame(stepFrame);
                    });

                    rollerNum.textContent = winners.map(w => w.subscriber_number).join(' ، ');
                    rollerName.textContent = winners.map(w => w.subscriber_name).join(' ، ');
                    rollerCat.textContent = `الفئة/المجموعة: ${cat.category_name}`;
                    statusText.textContent = `🎉 مبروك! تم اختيار ${winners.length} فائز(ين) لـ (${cat.category_name}) وحفظ النتيجة.`;
                    statusText.style.color = '#4ade80';

                    triggerConfetti();

                    resultCard.innerHTML = `
                        <div style="background: rgba(16, 185, 129, 0.14); border: 1px solid #10b981; border-radius: 12px; padding: 14px; text-align: right; margin-top: 10px;">
                            <div style="color: #facc15; font-size: 1.05rem; font-weight: 800; margin-bottom: 8px; text-align: center;">
                                🏆 فائزو (${_escHtml(cat.category_name)})
                            </div>
                            ${winners.map(w => `
                                <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 6px; font-size: 0.85rem; border-bottom: 1px solid rgba(255,255,255,0.08); padding-bottom: 6px; margin-bottom: 6px;">
                                    <div><span style="color: #94a3b8;">الاسم:</span> <strong style="color: #f8fafc;">${_escHtml(w.subscriber_name)}</strong></div>
                                    <div><span style="color: #94a3b8;">رقم المشترك:</span> <strong style="color: #4ade80;">${_escHtml(w.subscriber_number)}</strong></div>
                                    <div><span style="color: #94a3b8;">الفئة/المجموعة:</span> <span>${_escHtml(w.category)}</span></div>
                                    <div><span style="color: #94a3b8;">نوع السحب:</span> <span style="color: #facc15;">${_escHtml(_getLiveDrawDisplayName(w.draw_name))}</span></div>
                                </div>
                            `).join('')}
                        </div>
                    `;
                    resultCard.style.display = 'block';
                    modalFooter.style.display = 'flex';
                    closeBtn.style.display = 'block';
                    if (printCertBtn) printCertBtn.style.display = 'inline-flex';
                    if (nextBtn) {
                        nextBtn.style.display = 'inline-flex';
                        if (idx + 1 < total) {
                            nextBtn.textContent = `➡️ الفئة/المجموعة التالية (${idx + 2}/${total})`;
                            nextBtn.onclick = () => advanceDrawFlowStep();
                        } else {
                            nextBtn.textContent = '📋 عرض التقرير النهائي للفائزين';
                            nextBtn.onclick = () => renderDrawFinalSummary();
                        }
                    }

                    loadAllDrawStats(false);
                }
            } catch (err) {
                showDrawAlert('حدث خطأ في الاتصال أثناء إجراء السحب.', 'danger');
                renderDrawReportStep();
            }
        }

        function advanceDrawFlowStep() {
            _webDrawFlow.currentIndex += 1;
            if (_webDrawFlow.currentIndex < _webDrawFlow.categories.length) {
                renderDrawReportStep();
            } else {
                renderDrawFinalSummary();
            }
        }

        function renderDrawFinalSummary() {
            const reportStage = document.getElementById('draw-report-stage');
            const wheelStage = document.getElementById('draw-wheel-stage');
            const finalStage = document.getElementById('draw-final-stage');
            const modalTitle = document.getElementById('draw-modal-title');
            const modalFooter = document.getElementById('draw-modal-footer');
            const printCertBtn = document.getElementById('btn-draw-print-cert');
            const nextBtn = document.getElementById('btn-draw-next-step');
            const closeBtn = document.getElementById('btn-close-draw-modal');

            if (reportStage) reportStage.style.display = 'none';
            if (wheelStage) wheelStage.style.display = 'none';
            if (finalStage) finalStage.style.display = 'block';
            if (modalFooter) modalFooter.style.display = 'flex';
            if (closeBtn) closeBtn.style.display = 'block';
            if (printCertBtn) printCertBtn.style.display = _webDrawFlow.allWinners.length > 0 ? 'inline-flex' : 'none';
            if (nextBtn) nextBtn.style.display = 'none';

            modalTitle.textContent = `🏆 التقرير النهائي للفائزين — ${_getLiveDrawDisplayName(_webDrawFlow.drawType)}`;

            const winners = _webDrawFlow.allWinners || [];
            if (winners.length === 0) {
                finalStage.innerHTML = '<p style="text-align:center;color:#cbd5e1;padding:30px 0;">لم يتم اختيار أي فائزين في هذه الجولة.</p>';
                return;
            }

            finalStage.innerHTML = `
                <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;">
                    <div style="color:#4ade80;font-weight:800;font-size:0.95rem;">إجمالي الفائزين في هذا السحب: ${winners.length}</div>
                    <button type="button" onclick="printFinalDrawReport()" style="background:rgba(255,255,255,0.12);color:#fde047;border:1px solid rgba(250,204,21,0.4);border-radius:8px;padding:6px 14px;font-size:0.82rem;font-weight:700;cursor:pointer;">🖨️ طباعة التقرير النهائي</button>
                </div>
                <table style="width:100%;border-collapse:collapse;font-size:0.86rem;background:rgba(0,0,0,0.25);border-radius:10px;overflow:hidden;">
                    <thead>
                        <tr style="background:rgba(250,204,21,0.16);color:#fde047;">
                            <th style="padding:8px 10px;">الفئة / المجموعة</th>
                            <th style="padding:8px 10px;">رقم المشترك</th>
                            <th style="padding:8px 10px;">الاسم</th>
                            <th style="padding:8px 10px;">نوع السحب</th>
                        </tr>
                    </thead>
                    <tbody>
                        ${winners.map(w => `
                            <tr style="border-bottom:1px solid rgba(255,255,255,0.08);">
                                <td style="padding:8px 10px;color:#a7f3d0;font-weight:700;">${_escHtml(w.category)}</td>
                                <td style="padding:8px 10px;color:#4ade80;font-weight:800;">${_escHtml(w.subscriber_number)}</td>
                                <td style="padding:8px 10px;color:#f8fafc;">${_escHtml(w.subscriber_name)}</td>
                                <td style="padding:8px 10px;color:#fde68a;">${_escHtml(_getLiveDrawDisplayName(w.draw_name))}</td>
                            </tr>
                        `).join('')}
                    </tbody>
                </table>
            `;
        }

        function _getLiveDrawDisplayName(name) {
            const s = String(name || '');
            return s.includes('قرعة المستبعدين') ? s.replace(/قرعة المستبعدين/g, 'قرعة الإدارة') : s;
        }

        function printCurrentCategoryPreReport() {
            const cat = _webDrawFlow.categories[_webDrawFlow.currentIndex];
            if (!cat) return;
            const isExcludedDraw = _webDrawFlow.drawType === 'قرعة المستبعدين';
            const displayDrawType = _getLiveDrawDisplayName(_webDrawFlow.drawType);
            const w = window.open('', '', 'width=820,height=650');
            if (!w) return;
            w.document.write(`
                <html lang="ar" dir="rtl"><head><title>تقرير ما قبل السحب - ${_escHtml(cat.category_name)}</title>
                <style>body{font-family:Tajawal,Arial,sans-serif;padding:24px;color:#0f172a;} h2{color:#065f46;} .sec{margin-top:16px;border:1px solid #cbd5e1;border-radius:10px;padding:12px;} li{margin:4px 0;}</style>
                </head><body>
                <h2>تقرير ما قبل السحب — ${_escHtml(displayDrawType)}</h2>
                <p><strong>الفئة / المجموعة:</strong> ${_escHtml(cat.category_name)} | <strong>المؤهلون:</strong> ${(cat.qualified || []).length} | <strong>فازوا سابقاً:</strong> ${(cat.previous_winners || []).length} | <strong>خارج القرعة:</strong> ${(cat.excluded || []).length}</p>
                <div class="sec"><h3>✅ المؤهلون للسحب</h3><ul>${(cat.qualified || []).map(s => `<li>${isExcludedDraw ? `#${_escHtml(s.number)}` : `${_escHtml(s.number)} — ${_escHtml(s.name)}`}</li>`).join('') || '<li>لا يوجد</li>'}</ul></div>
                <div class="sec"><h3>🏆 الفائزون سابقاً</h3><ul>${(cat.previous_winners || []).map(s => `<li>${_escHtml(s.number)} — ${_escHtml(s.name)} (${_escHtml(s.won_info)})</li>`).join('') || '<li>لا يوجد</li>'}</ul></div>
                <div class="sec"><h3>🚫 الخارجون من القرعة</h3><ul>${(cat.excluded || []).map(s => `<li>${_escHtml(s.number)} — ${_escHtml(s.name)} (${_escHtml(s.reason)})</li>`).join('') || '<li>لا يوجد</li>'}</ul></div>
                <script>window.print();</script></body></html>
            `);
            w.document.close();
        }

        function printFinalDrawReport() {
            const winners = _webDrawFlow.allWinners || [];
            if (!winners.length) return;
            const w = window.open('', '', 'width=820,height=600');
            if (!w) return;
            w.document.write(`
                <html lang="ar" dir="rtl"><head><title>التقرير النهائي للفائزين</title>
                <style>body{font-family:Tajawal,Arial,sans-serif;padding:24px;color:#0f172a;} table{width:100%;border-collapse:collapse;margin-top:14px;} th,td{border:1px solid #cbd5e1;padding:8px 10px;text-align:right;} th{background:#f1f5f9;}</style>
                </head><body>
                <h2>🏆 التقرير النهائي للفائزين — ${_escHtml(_getLiveDrawDisplayName(_webDrawFlow.drawType))}</h2>
                <table><thead><tr><th>الفئة / المجموعة</th><th>رقم المشترك</th><th>الاسم</th><th>نوع السحب</th><th>التاريخ</th></tr></thead><tbody>
                ${winners.map(x => `<tr><td>${_escHtml(x.category)}</td><td>${_escHtml(x.subscriber_number)}</td><td>${_escHtml(x.subscriber_name)}</td><td>${_escHtml(_getLiveDrawDisplayName(x.draw_name))}</td><td>${_escHtml(x.draw_date || '')}</td></tr>`).join('')}
                </tbody></table>
                <script>window.print();</script></body></html>
            `);
            w.document.close();
        }

        function closeDrawModal() {
            document.getElementById('draw-modal-overlay').style.display = 'none';
        }

        function printWinnerCertificate() {
            if (!drawState.lastPerformedWinner) return;
            const w = drawState.lastPerformedWinner;
            const printWin = window.open('', '', 'width=750,height=550');
            printWin.document.write(`
                <html lang="ar" dir="rtl">
                <head>
                    <title>إشعار فوز - ${w.subscriber_name}</title>
                    <style>
                        body { font-family: 'Tajawal', sans-serif; text-align: center; padding: 40px; background: #fff; color: #1e293b; }
                        .cert { border: 4px double #d97706; border-radius: 16px; padding: 30px; max-width: 600px; margin: 0 auto; }
                        h1 { color: #166534; font-size: 26px; margin-bottom: 10px; }
                        h2 { color: #d97706; font-size: 20px; margin-top: 0; }
                        .info { font-size: 16px; margin: 20px 0; line-height: 1.8; text-align: right; }
                        .footer { margin-top: 30px; display: flex; justify-content: space-between; font-size: 14px; }
                    </style>
                </head>
                <body>
                    <div class="cert">
                        <h1>🏆 إشعار الفوز بالقرعة 🏆</h1>
                        <h2>هكبة المليون الاستثمارية</h2>
                        <div class="info">
                            <p>تشهد إدارة المنصة بأن المشترك: <strong>${w.subscriber_name}</strong></p>
                            <p>رقم الحساب: <strong>${w.subscriber_number}</strong> | الفئة: <strong>${w.category}</strong></p>
                            <p>قد فاز بـ: <strong>${w.draw_name}</strong></p>
                            <p>بتاريخ: <strong>${w.draw_date || new Date().toLocaleDateString('ar-SA')}</strong></p>
                        </div>
                        <div class="footer">
                            <div>الختم الرسمي: ....................</div>
                            <div>توقيع الإدارة: ....................</div>
                        </div>
                    </div>
                    <script>window.print();<\/script>
                </body>
                </html>
            `);
            printWin.document.close();
        }

        // 3. --- Winners Log Tab ---
        async function loadWinnersTab() {
            const tbody = document.getElementById('winners-tbody');
            if (!tbody) return;

            const drawType = document.getElementById('filter-winner-draw-type')?.value || 'الكل';
            const cat = document.getElementById('filter-winner-cat')?.value || 'الكل';
            const search = document.getElementById('filter-winner-search')?.value || '';

            const params = new URLSearchParams();
            if (drawType !== 'الكل') params.append('draw_type', drawType);
            if (cat !== 'الكل') params.append('category', cat);
            if (search.trim()) params.append('search', search.trim());
            params.append('limit', '100');

            try {
                const res = await fetch(`/api/v1/draw/winners?${params.toString()}`);
                if (res.ok) {
                    drawState.currentWinners = await res.json();
                } else {
                    drawState.currentWinners = [];
                }
                renderWinnersTable(drawState.currentWinners);
            } catch (e) {
                console.error("Load winners error:", e);
                tbody.innerHTML = '<tr><td colspan="10" style="text-align: center; color: #ef4444; padding: 18px;">حدث خطأ أثناء تحميل سجل الفائزين.</td></tr>';
            }
        }

        function renderWinnersTable(items) {
            const tbody = document.getElementById('winners-tbody');
            if (!tbody) return;

            if (!items || items.length === 0) {
                tbody.innerHTML = '<tr><td colspan="10" style="text-align: center; color: #94a3b8; padding: 18px;">لا يوجد فائزون مطابقون لخيارات التصفية الحالية.</td></tr>';
                return;
            }

            tbody.innerHTML = items.map((w, i) => `
                <tr>
                    <td>${i + 1}</td>
                    <td><strong>${w.subscriber_name}</strong></td>
                    <td>${w.subscriber_number}</td>
                    <td><span class="role-badge staff" style="font-size: 0.75rem; padding: 2px 6px;">${w.category || '-'}</span></td>
                    <td>${w.phone || '-'}</td>
                    <td>الدورة ${w.cycle_number || 1}</td>
                    <td><strong style="color: #b45309;">🏆 ${w.draw_name}</strong></td>
                    <td>${w.draw_date || '-'}</td>
                    <td>
                        <button type="button" class="badge-status" style="border: none; cursor: pointer; ${w.is_received ? 'background: #dcfce7; color: #166534;' : 'background: #fef3c7; color: #b45309;'}" onclick="toggleWinnerReceipt(${w.id}, ${w.is_received})">
                            ${w.is_received ? 'مستلم ✅' : 'قيد الانتظار ⏳'}
                        </button>
                    </td>
                    <td>
                        <button type="button" class="btn-compact btn-danger" style="height: 26px; padding: 2px 8px; font-size: 0.75rem;" onclick="deleteWinnerRecord(${w.id})" title="حذف الفائز">
                            🗑️
                        </button>
                    </td>
                </tr>
            `).join('');
        }

        function debounceWinnersSearch() {
            clearTimeout(drawState.winnersSearchTimer);
            drawState.winnersSearchTimer = setTimeout(() => {
                loadWinnersTab();
            }, 300);
        }

        async function toggleWinnerReceipt(winnerId, currentStatus) {
            try {
                const res = await fetch(`/api/v1/draw/winners/${winnerId}/receipt`, {
                    method: 'PUT',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({ is_received: !currentStatus })
                });
                if (res.ok) {
                    loadWinnersTab();
                } else {
                    showDrawAlert("تعذر تحديث حالة استلام الفائز.", "danger");
                }
            } catch (e) {
                showDrawAlert("خطأ في الاتصال بالخادم.", "danger");
            }
        }

        async function deleteWinnerRecord(winnerId) {
            if (!confirm("هل أنت متأكد من حذف سجل الفائز هذا من قاعدة البيانات؟ لا يمكن التراجع عن هذا الإجراء.")) {
                return;
            }
            try {
                const res = await fetch(`/api/v1/draw/winners/${winnerId}`, {
                    method: 'DELETE'
                });
                if (res.ok) {
                    showDrawAlert("تم حذف سجل الفائز بنجاح.", "success");
                    loadWinnersTab();
                    loadAllDrawStats(false);
                } else {
                    showDrawAlert("تعذر حذف سجل الفائز.", "danger");
                }
            } catch (e) {
                showDrawAlert("خطأ في الاتصال أثناء الحذف.", "danger");
            }
        }

        function exportWinnersCSV() {
            if (!drawState.currentWinners || drawState.currentWinners.length === 0) {
                showDrawAlert("لا توجد بيانات فائزين للتصدير.", "info");
                return;
            }
            const headers = ["م", "اسم المشترك", "رقم الحساب", "الفئة المالية", "رقم الهاتف", "رقم الدورة", "نوع الجائزة", "تاريخ السحب", "حالة الاستلام"];
            const rows = drawState.currentWinners.map((w, idx) => [
                idx + 1,
                `"${(w.subscriber_name || '').replace(/"/g, '""')}"`,
                `"${w.subscriber_number || ''}"`,
                `"${w.category || ''}"`,
                `"${w.phone || ''}"`,
                w.cycle_number || 1,
                `"${(w.draw_name || '').replace(/"/g, '""')}"`,
                `"${w.draw_date || ''}"`,
                w.is_received ? "مستلم" : "قيد الانتظار"
            ]);
            downloadCSV("سجل_الفائزين_هكبة_المليون.csv", headers, rows);
        }

        // 4. --- Excluded Members Tab ---
        async function loadExcludedTab() {
            const tbody = document.getElementById('excluded-tbody');
            if (!tbody) return;

            const cat = document.getElementById('filter-excluded-cat')?.value || 'الكل';
            const search = document.getElementById('filter-excluded-search')?.value || '';

            const params = new URLSearchParams();
            if (cat !== 'الكل') params.append('category', cat);
            if (search.trim()) params.append('search', search.trim());

            try {
                const res = await fetch(`/api/v1/draw/excluded?${params.toString()}`);
                if (res.ok) {
                    drawState.currentExcluded = await res.json();
                } else {
                    drawState.currentExcluded = [];
                }
                renderExcludedTable(drawState.currentExcluded);
            } catch (e) {
                console.error("Load excluded error:", e);
                tbody.innerHTML = '<tr><td colspan="7" style="text-align: center; color: #ef4444; padding: 18px;">حدث خطأ أثناء تحميل قائمة المستبعدين.</td></tr>';
            }
        }

        function renderExcludedTable(items) {
            const tbody = document.getElementById('excluded-tbody');
            if (!tbody) return;

            if (!items || items.length === 0) {
                tbody.innerHTML = '<tr><td colspan="7" style="text-align: center; color: #94a3b8; padding: 18px;">لا يوجد مستبعدون مطابقون لخيارات التصفية.</td></tr>';
                return;
            }

            tbody.innerHTML = items.map((e, i) => `
                <tr>
                    <td>${i + 1}</td>
                    <td><strong>${e.name}</strong></td>
                    <td>${e.subscriber_number}</td>
                    <td><span class="role-badge staff" style="font-size: 0.75rem; padding: 2px 6px;">${e.category}</span></td>
                    <td>${e.phone || '-'}</td>
                    <td style="color: #b91c1c; font-weight: 600;">${e.reason}</td>
                    <td><span class="badge-status" style="background: #fee2e2; color: #991b1b;">${e.status_badge || 'مستبعد'}</span></td>
                </tr>
            `).join('');
        }

        function debounceExcludedSearch() {
            clearTimeout(drawState.excludedSearchTimer);
            drawState.excludedSearchTimer = setTimeout(() => {
                loadExcludedTab();
            }, 300);
        }

        function exportExcludedCSV() {
            if (!drawState.currentExcluded || drawState.currentExcluded.length === 0) {
                showDrawAlert("لا توجد بيانات مستبعدين للتصدير.", "info");
                return;
            }
            const headers = ["م", "اسم المشترك", "رقم الحساب", "الفئة المالية", "رقم الهاتف", "سبب الاستبعاد", "الحالة"];
            const rows = drawState.currentExcluded.map((e, idx) => [
                idx + 1,
                `"${(e.name || '').replace(/"/g, '""')}"`,
                `"${e.subscriber_number || ''}"`,
                `"${e.category || ''}"`,
                `"${e.phone || ''}"`,
                `"${(e.reason || '').replace(/"/g, '""')}"`,
                `"${e.status_badge || ''}"`
            ]);
            downloadCSV("المستبعدين_من_السحب.csv", headers, rows);
        }

        // 5. --- Draw Settings Tab ---
        async function loadDrawSettingsTab() {
            try {
                const res = await fetch('/api/v1/draw/settings');
                if (res.ok) {
                    drawState.settings = await res.json();
                } else {
                    drawState.settings = {};
                }

                // Checkboxes
                document.getElementById('chk_late_1').checked = drawState.settings.incentive_allow_late_1 === '1';
                document.getElementById('chk_late_2').checked = drawState.settings.incentive_allow_late_2 === '1';
                document.getElementById('chk_late_3').checked = drawState.settings.incentive_allow_late_3 === '1';

                // Grand Prize
                document.getElementById('spin_grand_periods').value = parseInt(drawState.settings.grand_prize_periods_count || '1', 10);
                document.getElementById('spin_grand_weeks').value = parseInt(drawState.settings.grand_prize_weeks_per_period || '12', 10);
                document.getElementById('spin_grand_winners').value = parseInt(drawState.settings.grand_prize_winners_count || '1', 10);

                if (drawState.settings.grand_prize_start_date) {
                    document.getElementById('dt_grand_start').value = drawState.settings.grand_prize_start_date;
                }
                if (drawState.settings.grand_prize_end_date) {
                    document.getElementById('dt_grand_end').value = drawState.settings.grand_prize_end_date;
                }

                updateGrandPeriodSummary();
            } catch (e) {
                console.error("Load draw settings error:", e);
            }
        }

        function updateGrandPeriodSummary() {
            const periods = parseInt(document.getElementById('spin_grand_periods').value || '1', 10);
            const weeks = parseInt(document.getElementById('spin_grand_weeks').value || '12', 10);
            const total = periods * weeks;
            const banner = document.getElementById('grand-calc-summary');
            if (banner) {
                banner.textContent = `👑 نظام فترات الجائزة الكبرى: تم ضبط ${periods} فترات، وكل فترة مدتها ${weeks} أسابيع (إجمالي مدة الدورة: ${total} أسبوعاً). يتم السحب بنهاية كل فترة للمستوفين.`;
            }
        }

        async function saveIncentiveSettings() {
            const payload = {
                incentive_allow_late_1: document.getElementById('chk_late_1').checked ? '1' : '0',
                incentive_allow_late_2: document.getElementById('chk_late_2').checked ? '1' : '0',
                incentive_allow_late_3: document.getElementById('chk_late_3').checked ? '1' : '0'
            };
            try {
                const res = await fetch('/api/v1/draw/settings', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify(payload)
                });
                if (res.ok) {
                    showDrawAlert("تم حفظ إعدادات الجائزة التحفيزية بنجاح.", "success");
                    loadAllDrawStats(false);
                } else {
                    showDrawAlert("تعذر حفظ إعدادات التحفيزية.", "danger");
                }
            } catch (e) {
                showDrawAlert("خطأ في الاتصال بالخادم أثناء الحفظ.", "danger");
            }
        }

        async function saveGrandPrizeSettings() {
            const payload = {
                grand_prize_periods_count: String(document.getElementById('spin_grand_periods').value || '1'),
                grand_prize_weeks_per_period: String(document.getElementById('spin_grand_weeks').value || '12'),
                grand_prize_winners_count: String(document.getElementById('spin_grand_winners').value || '1'),
                grand_prize_start_date: document.getElementById('dt_grand_start').value,
                grand_prize_end_date: document.getElementById('dt_grand_end').value
            };
            try {
                const res = await fetch('/api/v1/draw/settings', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify(payload)
                });
                if (res.ok) {
                    showDrawAlert("تم حفظ إعدادات الجائزة الكبرى بنجاح.", "success");
                    loadAllDrawStats(false);
                } else {
                    showDrawAlert("تعذر حفظ إعدادات الجائزة الكبرى.", "danger");
                }
            } catch (e) {
                showDrawAlert("خطأ في الاتصال بالخادم أثناء الحفظ.", "danger");
            }
        }

        // CSV Downloader with UTF-8 BOM
        function downloadCSV(filename, headers, rows) {
            const csvContent = "\uFEFF" + [headers.join(",")].concat(rows.map(r => r.join(","))).join("\n");
            const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' });
            const link = document.createElement("a");
            const url = URL.createObjectURL(blob);
            link.setAttribute("href", url);
            link.setAttribute("download", filename);
            link.style.visibility = 'hidden';
            document.body.appendChild(link);
            link.click();
            document.body.removeChild(link);
        }

        // Confetti Fireworks Animation
        function triggerConfetti() {
            const canvas = document.getElementById('confetti-canvas');
            if (!canvas) return;
            const ctx = canvas.getContext('2d');
            canvas.width = window.innerWidth;
            canvas.height = window.innerHeight;

            const pieces = [];
            const colors = ['#f59e0b', '#10b981', '#3b82f6', '#ec4899', '#facc15', '#ffffff'];
            for (let i = 0; i < 150; i++) {
                pieces.push({
                    x: Math.random() * canvas.width,
                    y: Math.random() * canvas.height - canvas.height,
                    size: Math.random() * 8 + 4,
                    color: colors[Math.floor(Math.random() * colors.length)],
                    speed: Math.random() * 4 + 2,
                    angle: Math.random() * 360,
                    spin: Math.random() * 0.2 - 0.1
                });
            }

            let animationFrame;
            let start = Date.now();
            function draw() {
                ctx.clearRect(0, 0, canvas.width, canvas.height);
                pieces.forEach(p => {
                    ctx.save();
                    ctx.translate(p.x, p.y);
                    ctx.rotate(p.angle);
                    ctx.fillStyle = p.color;
                    ctx.fillRect(-p.size / 2, -p.size / 2, p.size, p.size);
                    ctx.restore();

                    p.y += p.speed;
                    p.angle += p.spin;
                    if (p.y > canvas.height) p.y = -10;
                });

                if (Date.now() - start < 4500) {
                    animationFrame = requestAnimationFrame(draw);
                } else {
                    ctx.clearRect(0, 0, canvas.width, canvas.height);
                    cancelAnimationFrame(animationFrame);
                }
            }
            draw();
        }

        // ==============================================
        // --- Cycles & Installments Logic (Manager Only) ---
        // ==============================================
        let categoriesCyclesData = [];
        try {
            categoriesCyclesData = window.CATEGORIES_CYCLES_DATA || [];
        } catch (e) {
            categoriesCyclesData = [];
        }

        function showCyclesAlert(message, type = 'info') {
            const box = document.getElementById('cycles-alert');
            if (!box) return;
            box.textContent = message;
            box.className = 'alert ' + (type === 'success' ? 'alert-success' : type === 'info' ? 'alert-info' : 'alert-danger');
            box.style.display = 'block';
            box.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
            setTimeout(() => {
                if (box) box.style.display = 'none';
            }, 6000);
        }

        function onCyclesTabOpened() {
            const cycSel = document.getElementById('cyc_cat');
            if (cycSel && !cycSel.value && cycSel.options.length > 1) {
                cycSel.selectedIndex = 1;
                loadCategoryCycleSettings();
            }
        }

        function loadCategoryCycleSettings() {
            const catId = Number(document.getElementById('cyc_cat').value);
            if (!catId) return;

            const cat = categoriesCyclesData.find(c => c.id === catId);
            if (!cat) return;

            document.getElementById('cyc_count').value = cat.max_cycles || 1;
            document.getElementById('cyc_inst_count').value = cat.max_installments || 12;

            if (cat.start_date) {
                document.getElementById('cyc_start').value = cat.start_date;
            } else {
                const today = new Date().toISOString().split('T')[0];
                document.getElementById('cyc_start').value = today;
            }

            if (cat.end_date) {
                document.getElementById('cyc_end').value = cat.end_date;
            }

            updateAutoEndDate();
        }

        function updateAutoEndDate() {
            const countInput = document.getElementById('cyc_count');
            const instInput = document.getElementById('cyc_inst_count');
            const startInput = document.getElementById('cyc_start');
            const endInput = document.getElementById('cyc_end');

            const previewTotal = document.getElementById('cyc-preview-total');
            const previewDays = document.getElementById('cyc-preview-days');

            const cycles = parseInt(countInput.value) || 0;
            const inst = parseInt(instInput.value) || 0;
            const totalInst = cycles * inst;

            if (previewTotal) previewTotal.textContent = `${totalInst} قسط`;
            if (previewDays) previewDays.textContent = `${totalInst} يوماً`;

            if (!startInput.value || totalInst <= 0) return;

            try {
                const start = new Date(startInput.value);
                if (isNaN(start.getTime())) return;

                // Daily Hakbah logic: 1 day per installment -> (totalInst - 1) days added
                const days = Math.max(0, totalInst - 1);
                const end = new Date(start.getTime() + days * 24 * 60 * 60 * 1000);
                endInput.value = end.toISOString().split('T')[0];
            } catch (e) {
                console.error("Auto end date error:", e);
            }
        }

        async function saveCycleSettings() {
            const catId = Number(document.getElementById('cyc_cat').value);
            if (!catId) {
                showCyclesAlert('يرجى اختيار الفئة أولاً', 'danger');
                return;
            }

            const cycles = parseInt(document.getElementById('cyc_count').value);
            const inst = parseInt(document.getElementById('cyc_inst_count').value);
            const startDate = document.getElementById('cyc_start').value;
            const endDate = document.getElementById('cyc_end').value;

            if (!cycles || cycles < 1 || !inst || inst < 1) {
                showCyclesAlert('يرجى إدخال أرقام صحيحة لعدد الدورات والأقساط (1 على الأقل)', 'danger');
                return;
            }

            const btn = document.getElementById('btn-save-cycle');
            const originalText = btn.innerHTML;
            btn.innerHTML = '<span>⏳</span> جاري الحفظ...';
            btn.disabled = true;

            try {
                const res = await fetch('/api/cycles/save-settings', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        category_id: catId,
                        max_cycles: cycles,
                        max_installments: inst,
                        start_date: startDate,
                        end_date: endDate
                    })
                });

                const data = await res.json();
                if (res.ok && data.success) {
                    showCyclesAlert(data.message, 'success');
                    const idx = categoriesCyclesData.findIndex(c => c.id === catId);
                    if (idx !== -1) {
                        categoriesCyclesData[idx].max_cycles = cycles;
                        categoriesCyclesData[idx].max_installments = inst;
                        categoriesCyclesData[idx].start_date = startDate;
                        categoriesCyclesData[idx].end_date = endDate;
                    }
                } else {
                    showCyclesAlert(data.message || 'فشل حفظ الإعدادات', 'danger');
                }
            } catch (err) {
                showCyclesAlert('حدث خطأ في الاتصال بالخادم', 'danger');
            } finally {
                btn.innerHTML = originalText;
                btn.disabled = false;
            }
        }

        async function generateCycleSchedule() {
            const catId = Number(document.getElementById('cyc_cat').value);
            if (!catId) {
                showCyclesAlert('يرجى اختيار الفئة أولاً', 'danger');
                return;
            }

            const cycles = parseInt(document.getElementById('cyc_count').value);
            const inst = parseInt(document.getElementById('cyc_inst_count').value);
            const startDate = document.getElementById('cyc_start').value;

            if (!cycles || cycles < 1 || !inst || inst < 1) {
                showCyclesAlert('يرجى إدخال أرقام صحيحة لعدد الدورات والأقساط', 'danger');
                return;
            }

            const totalInst = cycles * inst;
            const catSelect = document.getElementById('cyc_cat');
            const catName = catSelect.options[catSelect.selectedIndex].text;

            const confirmMsg = `سيتم إنشاء ${totalInst} سجل دفع (بمعدل قسط واحد يومياً) لكل مشترك في:\n${catName}\n\nهل أنت متأكد من المتابعة وتوليد الأقساط؟`;
            if (!confirm(confirmMsg)) {
                return;
            }

            const btn = document.getElementById('btn-gen-cycle');
            const originalText = btn.innerHTML;
            btn.innerHTML = '<span>⚡</span> جاري توليد جدول الأقساط...';
            btn.disabled = true;

            try {
                const res = await fetch('/api/cycles/generate-schedule', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        category_id: catId,
                        max_cycles: cycles,
                        max_installments: inst,
                        start_date: startDate
                    })
                });

                const data = await res.json();
                if (res.ok && data.success) {
                    showCyclesAlert(data.message, 'success');
                    const idx = categoriesCyclesData.findIndex(c => c.id === catId);
                    if (idx !== -1) {
                        categoriesCyclesData[idx].max_cycles = cycles;
                        categoriesCyclesData[idx].max_installments = inst;
                        categoriesCyclesData[idx].start_date = startDate;
                    }
                } else {
                    showCyclesAlert(data.message || 'فشل توليد جدول الأقساط', 'danger');
                }
            } catch (err) {
                showCyclesAlert('حدث خطأ في الاتصال بالخادم', 'danger');
            } finally {
                btn.innerHTML = originalText;
                btn.disabled = false;
            }
        }

        // Initialize Draw data when Manager views draw tab
        document.addEventListener('DOMContentLoaded', () => {
            loadAllDrawStats(false);
            loadDrawSettingsTab();
        });

        // =========================================================================
        // Messaging & Awareness Management JavaScript
        // =========================================================================
        let allMsgData = [];
        let editingMsgId = null;

        let _defaultPaymentSmsTpl = 'عزيزي {name}، تم استلام مبلغ {amount} ر.ي بنجاح لحسابك رقم {number} ({category}) في هكبة المليون. شكراً لك.';

        async function loadSmsTemplateSettings() {
            const txtEl = document.getElementById('sms-template-textarea');
            const chkEl = document.getElementById('sms-prompt-enabled-chk');
            if (!txtEl) return;
            try {
                const res = await fetch('/api/admin/sms-template');
                if (!res.ok) return;
                const data = await res.json();
                if (data.default_template) _defaultPaymentSmsTpl = data.default_template;
                txtEl.value = data.template || _defaultPaymentSmsTpl;
                if (chkEl) chkEl.checked = (data.prompt_enabled !== false);
            } catch (e) {}
        }

        function insertSmsTemplateVar(token) {
            const txtEl = document.getElementById('sms-template-textarea');
            if (!txtEl) return;
            const start = txtEl.selectionStart ?? txtEl.value.length;
            const end = txtEl.selectionEnd ?? txtEl.value.length;
            txtEl.value = txtEl.value.slice(0, start) + token + txtEl.value.slice(end);
            txtEl.focus();
            txtEl.selectionStart = txtEl.selectionEnd = start + token.length;
        }

        function resetSmsTemplateDefault() {
            const txtEl = document.getElementById('sms-template-textarea');
            if (txtEl) txtEl.value = _defaultPaymentSmsTpl;
        }

        async function saveSmsTemplateSettings() {
            const txtEl = document.getElementById('sms-template-textarea');
            const chkEl = document.getElementById('sms-prompt-enabled-chk');
            const statusEl = document.getElementById('sms-template-status');
            if (!txtEl) return;
            try {
                const res = await fetch('/api/admin/sms-template', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        template: txtEl.value.trim(),
                        prompt_enabled: chkEl ? chkEl.checked : true
                    })
                });
                const data = await res.json();
                if (res.ok && data.success) {
                    if (statusEl) statusEl.textContent = '✅ تم حفظ القالب بنجاح';
                    setTimeout(() => { if (statusEl) statusEl.textContent = ''; }, 3500);
                } else {
                    alert(data.error || 'تعذر حفظ قالب الرسالة');
                }
            } catch (e) {
                alert('حدث خطأ أثناء الحفظ');
            }
        }

        async function loadMessagesTab() {
            loadSmsTemplateSettings();
            try {
                const res = await fetch('/api/admin/messages');
                if (!res.ok) {
                    showMsgAlert('فشل تحميل الرسائل. تأكد من صلاحيات المدير.', 'danger');
                    return;
                }
                const data = await res.json();
                allMsgData = data.messages || [];

                // Update stats
                document.getElementById('msg-stat-total').textContent = data.stats.total;
                document.getElementById('msg-stat-active').textContent = data.stats.active;
                document.getElementById('msg-stat-expired').textContent = data.stats.expired;

                applyMsgFilters();
            } catch(e) {
                showMsgAlert('خطأ في الاتصال بالخادم', 'danger');
            }
        }

        function applyMsgFilters() {
            const typeFilter = document.getElementById('msg-filter-type').value;
            const statusFilter = document.getElementById('msg-filter-status').value;

            let filtered = allMsgData.filter(m => {
                const typeMatch = (typeFilter === 'all') || (m.msg_type === typeFilter);
                let statusMatch = true;
                if (statusFilter === 'active') statusMatch = m.is_effectively_active;
                else if (statusFilter === 'inactive') statusMatch = !m.is_active;
                else if (statusFilter === 'expired') statusMatch = m.is_expired;
                return typeMatch && statusMatch;
            });

            renderMsgTable(filtered);
        }

        const MSG_TYPE_MAP = {
            awareness:   { label: '💡 توعوية',      color: '#10b981', bg: '#d1fae5' },
            educational: { label: '📚 تعليمية',      color: '#3b82f6', bg: '#dbeafe' },
            reminder:    { label: '⏰ تذكيرية',      color: '#f59e0b', bg: '#fef3c7' },
            urgent:      { label: '⚠️ تنبيه هام',   color: '#ef4444', bg: '#fee2e2' },
            general:     { label: '📢 إعلان عام',    color: '#8b5cf6', bg: '#ede9fe' }
        };

        function renderMsgTable(messages) {
            const tbody = document.getElementById('msg-table-body');
            const emptyState = document.getElementById('msg-empty-state');

            if (!messages || messages.length === 0) {
                tbody.innerHTML = '';
                emptyState.style.display = 'block';
                return;
            }
            emptyState.style.display = 'none';

            tbody.innerHTML = messages.map((m, idx) => {
                const typeInfo = MSG_TYPE_MAP[m.msg_type] || { label: m.msg_type, color: '#64748b', bg: '#f1f5f9' };
                const contentPreview = (m.content || '').length > 55 ? m.content.substring(0, 52) + '...' : m.content;
                const endDateStr = m.end_date
                    ? `<span style="color: ${m.is_expired ? '#ef4444' : '#64748b'};">${m.is_expired ? '⌛ ' : ''}${m.end_date.replace('T', ' ')}</span>`
                    : '<span style="color: #94a3b8;">♾️ دائمة</span>';

                let statusBadge;
                if (!m.is_active) {
                    statusBadge = '<span class="badge-status" style="background: #f1f5f9; color: #64748b;">⚪ معطلة</span>';
                } else if (m.is_expired) {
                    statusBadge = '<span class="badge-status" style="background: #fee2e2; color: #991b1b;">⌛ منتهية</span>';
                } else {
                    statusBadge = '<span class="badge-status" style="background: #d1fae5; color: #065f46;">🟢 نشطة</span>';
                }

                return `<tr>
                    <td style="text-align:center; color:#64748b;">${idx + 1}</td>
                    <td style="text-align:center;">
                        <span style="background:${typeInfo.bg}; color:${typeInfo.color}; padding:2px 7px; border-radius:6px; font-size:0.78rem; font-weight:700;">${typeInfo.label}</span>
                    </td>
                    <td style="font-weight:700; color:#0f172a;" title="${m.title}">${m.title}</td>
                    <td style="color:#475569;" title="${m.content}">${contentPreview}</td>
                    <td style="text-align:center; color:#64748b;">${m.display_duration} ث</td>
                    <td style="text-align:center; color:#64748b;">${m.priority}</td>
                    <td style="text-align:center; font-size:0.78rem;">${endDateStr}</td>
                    <td style="text-align:center;">${statusBadge}</td>
                    <td style="text-align:center;">
                        <div style="display:flex; gap:5px; justify-content:center;">
                            <button onclick="toggleMsg(${m.id})"
                                style="background:${m.is_active ? '#fef3c7' : '#d1fae5'}; color:${m.is_active ? '#b45309' : '#065f46'}; border:none; padding:3px 8px; border-radius:5px; font-size:0.75rem; cursor:pointer; font-family:inherit;">
                                ${m.is_active ? 'تعطيل' : 'تفعيل'}
                            </button>
                            <button onclick="editMsg(${m.id})"
                                style="background:#dbeafe; color:#1e40af; border:none; padding:3px 8px; border-radius:5px; font-size:0.75rem; cursor:pointer; font-family:inherit;">
                                تعديل
                            </button>
                            <button onclick="deleteMsg(${m.id}, '${m.title.replace(/'/g, "\\'")}')"
                                style="background:#fee2e2; color:#991b1b; border:none; padding:3px 8px; border-radius:5px; font-size:0.75rem; cursor:pointer; font-family:inherit;">
                                حذف
                            </button>
                        </div>
                    </td>
                </tr>`;
            }).join('');
        }

        function showMsgAlert(text, type = 'info') {
            const box = document.getElementById('msg-alert-box');
            box.className = `alert alert-${type}`;
            box.textContent = text;
            box.style.display = 'flex';
            setTimeout(() => { box.style.display = 'none'; }, 4000);
        }

        // --- Modal Management ---
        function openMessageModal(msgData = null) {
            editingMsgId = msgData ? msgData.id : null;
            const modal = document.getElementById('msg-modal');
            const title = document.getElementById('msg-modal-title');

            if (msgData) {
                title.textContent = '✏️ تعديل الرسالة';
                document.getElementById('msg-in-title').value = msgData.title || '';
                document.getElementById('msg-in-content').value = msgData.content || '';
                document.getElementById('msg-in-type').value = msgData.msg_type || 'awareness';
                document.getElementById('msg-in-category').value = msgData.target_category || 'all';
                document.getElementById('msg-in-duration').value = msgData.display_duration || 7;
                document.getElementById('msg-in-priority').value = msgData.priority || 1;
                document.getElementById('msg-in-active').checked = msgData.is_active !== false;

                const hasExpiry = !!msgData.end_date;
                document.getElementById('msg-has-expiry').checked = hasExpiry;
                document.getElementById('msg-expiry-inputs').style.display = hasExpiry ? 'block' : 'none';
                if (hasExpiry && msgData.end_date) {
                    document.getElementById('msg-in-enddate').value = msgData.end_date;
                }
            } else {
                title.textContent = '➕ إضافة رسالة جديدة';
                document.getElementById('msg-in-title').value = '';
                document.getElementById('msg-in-content').value = '';
                document.getElementById('msg-in-type').value = 'awareness';
                document.getElementById('msg-in-category').value = 'all';
                document.getElementById('msg-in-duration').value = 7;
                document.getElementById('msg-in-priority').value = 1;
                document.getElementById('msg-in-active').checked = true;
                document.getElementById('msg-has-expiry').checked = false;
                document.getElementById('msg-expiry-inputs').style.display = 'none';
                document.getElementById('msg-in-enddate').value = '';
            }

            modal.style.display = 'flex';
        }

        function closeMsgModal() {
            document.getElementById('msg-modal').style.display = 'none';
            editingMsgId = null;
        }

        function toggleMsgExpiry(checked) {
            document.getElementById('msg-expiry-inputs').style.display = checked ? 'block' : 'none';
        }

        function setMsgExpiry(days) {
            const dt = new Date();
            dt.setDate(dt.getDate() + days);
            const pad = n => String(n).padStart(2, '0');
            const val = `${dt.getFullYear()}-${pad(dt.getMonth()+1)}-${pad(dt.getDate())}T${pad(dt.getHours())}:${pad(dt.getMinutes())}`;
            document.getElementById('msg-in-enddate').value = val;
        }

        async function saveMsgForm() {
            const title = document.getElementById('msg-in-title').value.trim();
            const content = document.getElementById('msg-in-content').value.trim();

            if (!title) { showMsgAlert('يرجى كتابة عنوان الرسالة', 'danger'); return; }
            if (!content) { showMsgAlert('يرجى كتابة نص ومحتوى الرسالة', 'danger'); return; }

            const hasExpiry = document.getElementById('msg-has-expiry').checked;
            let end_date = null;
            if (hasExpiry) {
                end_date = document.getElementById('msg-in-enddate').value || null;
                if (end_date && new Date(end_date) <= new Date()) {
                    showMsgAlert('تاريخ الانتهاء يجب أن يكون في المستقبل', 'danger');
                    return;
                }
            }

            const payload = {
                title,
                content,
                msg_type: document.getElementById('msg-in-type').value,
                target_category: document.getElementById('msg-in-category').value,
                display_duration: parseInt(document.getElementById('msg-in-duration').value) || 7,
                priority: parseInt(document.getElementById('msg-in-priority').value) || 1,
                is_active: document.getElementById('msg-in-active').checked,
                end_date
            };

            const saveBtn = document.getElementById('msg-modal-save-btn');
            saveBtn.disabled = true;
            saveBtn.textContent = 'جاري الحفظ...';

            try {
                const url = editingMsgId ? `/api/admin/messages/${editingMsgId}` : '/api/admin/messages';
                const method = editingMsgId ? 'PUT' : 'POST';
                const res = await fetch(url, {
                    method,
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(payload)
                });
                const data = await res.json();
                if (res.ok && data.success) {
                    closeMsgModal();
                    showMsgAlert(data.message || 'تم الحفظ بنجاح ✅', 'success');
                    await loadMessagesTab();
                } else {
                    showMsgAlert(data.error || 'فشل حفظ الرسالة', 'danger');
                }
            } catch(e) {
                showMsgAlert('خطأ في الاتصال بالخادم', 'danger');
            } finally {
                saveBtn.disabled = false;
                saveBtn.textContent = '💾 حفظ الرسالة';
            }
        }

        function editMsg(id) {
            const msg = allMsgData.find(m => m.id === id);
            if (msg) openMessageModal(msg);
        }

        async function toggleMsg(id) {
            try {
                const res = await fetch(`/api/admin/messages/${id}/toggle`, { method: 'PATCH' });
                const data = await res.json();
                if (res.ok && data.success) {
                    showMsgAlert(data.message, 'success');
                    await loadMessagesTab();
                } else {
                    showMsgAlert(data.error || 'فشل تغيير حالة الرسالة', 'danger');
                }
            } catch(e) {
                showMsgAlert('خطأ في الاتصال', 'danger');
            }
        }

        async function deleteMsg(id, title) {
            if (!confirm(`هل أنت متأكد من حذف الرسالة:\n«${title}»\n\nهذا الإجراء لا يمكن التراجع عنه.`)) return;
            try {
                const res = await fetch(`/api/admin/messages/${id}`, { method: 'DELETE' });
                const data = await res.json();
                if (res.ok && data.success) {
                    showMsgAlert(data.message || 'تم حذف الرسالة بنجاح', 'success');
                    await loadMessagesTab();
                } else {
                    showMsgAlert(data.error || 'فشل حذف الرسالة', 'danger');
                }
            } catch(e) {
                showMsgAlert('خطأ في الاتصال', 'danger');
            }
        }

        // Close msg modal on overlay click
        document.getElementById('msg-modal').addEventListener('click', function(e) {
            if (e.target === this) closeMsgModal();
        });

        // --- Viewport Mode Toggle (Desktop View vs Mobile View) ---
        function toggleDesktopView() {
            const meta = document.getElementById('viewport-meta') || document.querySelector('meta[name="viewport"]');
            const isDesktop = localStorage.getItem('hakbah_desktop_mode') === 'true';
            const icon = document.getElementById('viewport-toggle-icon');
            const text = document.getElementById('viewport-toggle-text');

            if (!isDesktop) {
                // Switch to authentic Desktop view as seen on PC
                if (meta) meta.setAttribute('content', 'width=1280, initial-scale=0.32, minimum-scale=0.2, maximum-scale=3.0, user-scalable=yes');
                localStorage.setItem('hakbah_desktop_mode', 'true');
                if (icon) icon.textContent = '📱';
                if (text) text.textContent = 'عرض كالهاتف';
            } else {
                // Switch back to responsive Mobile view
                if (meta) meta.setAttribute('content', 'width=device-width, initial-scale=1.0');
                localStorage.setItem('hakbah_desktop_mode', 'false');
                if (icon) icon.textContent = '🖥️';
                if (text) text.textContent = 'عرض كالحاسوب';
            }
        }


        // ── Visitors Stats & Registration Toggle Functions ──
        function _escHtml(v) {
            return String(v ?? '')
                .replace(/&/g, '&amp;')
                .replace(/</g, '&lt;')
                .replace(/>/g, '&gt;')
                .replace(/"/g, '&quot;')
                .replace(/'/g, '&#39;');
        }

        let _onlineSubscribersCache = [];
        let _onlineModalTimer = null;
        let _visitingSearchTimer = null;

        async function toggleWebRegistration() {
            const btn = document.getElementById('btn-toggle-reg-web');
            const txt = document.getElementById('reg-web-text');
            const icon = document.getElementById('reg-web-icon');
            if (!btn) return;
            const currentlyOpen = txt && txt.textContent.includes('مفتوح');
            const confirmMsg = currentlyOpen
                ? 'هل تريد إغلاق التسجيل العام للمشتركين في الموقع؟'
                : 'هل تريد فتح التسجيل العام للمشتركين في الموقع؟';
            if (!confirm(confirmMsg)) return;
            btn.disabled = true;
            try {
                const res = await fetch('/api/admin/toggle-registration', { method: 'POST' });
                const data = await res.json();
                if (res.ok && data.success) {
                    const isOpen = !!data.registration_open;
                    if (icon) icon.textContent = isOpen ? '🔓' : '🔒';
                    if (txt) txt.textContent = isOpen ? 'التسجيل مفتوح' : 'التسجيل مغلق';
                    btn.classList.toggle('is-open', isOpen);
                    btn.classList.toggle('is-closed', !isOpen);
                } else {
                    alert(data.error || 'تعذر تحديث حالة التسجيل');
                }
            } catch (e) {
                alert('حدث خطأ في الاتصال بالخادم');
            } finally {
                btn.disabled = false;
            }
        }

        function loadVisitorsStats(force = false) {
            if (!force && document.hidden) return;
            fetch('/api/stats/visitors?period=10m&scope=season')
                .then(r => r.ok ? r.json() : null)
                .then(data => {
                    if (!data) return;
                    const onlineEl = document.getElementById('stat-online-count');
                    const visitsEl = document.getElementById('stat-total-visits');
                    const visitingEl = document.getElementById('stat-visiting-subs');
                    const todayEl = document.getElementById('stat-today-visits');
                    const scopeLbl = document.getElementById('stat-visits-scope-label');
                    if (onlineEl) onlineEl.textContent = data.online_count ?? '—';
                    if (visitsEl) {
                        const combined = (data.combined_total_visits !== undefined)
                            ? data.combined_total_visits
                            : ((data.total_subscriber_visits || 0) + (data.anonymous_site_visits || 0));
                        visitsEl.textContent = combined;
                    }
                    if (visitingEl) visitingEl.textContent = data.visiting_subscribers_count ?? '—';
                    if (todayEl) todayEl.textContent = data.today_site_visits ?? '—';
                    if (scopeLbl && data.season_name) {
                        scopeLbl.textContent = `مشتركو ${data.season_name} + الزوار`;
                    }
                })
                .catch(() => {});
        }

        function openOnlineSubscribersModal() {
            const modal = document.getElementById('online-subs-modal');
            if (!modal) return;
            modal.style.display = 'flex';
            loadOnlineSubscribers();
            if (_onlineModalTimer) clearInterval(_onlineModalTimer);
            _onlineModalTimer = setInterval(() => {
                if (!document.hidden && modal.style.display === 'flex') {
                    loadOnlineSubscribers(true);
                }
            }, 30000);
        }

        function closeOnlineSubscribersModal() {
            const modal = document.getElementById('online-subs-modal');
            if (modal) modal.style.display = 'none';
            if (_onlineModalTimer) {
                clearInterval(_onlineModalTimer);
                _onlineModalTimer = null;
            }
        }

        function loadOnlineSubscribers(silent = false) {
            const modal = document.getElementById('online-subs-modal');
            if (!modal) return;
            if (modal.style.display !== 'flex') modal.style.display = 'flex';
            const wrap = document.getElementById('online-subs-table-wrap');
            if (wrap && !silent) {
                wrap.innerHTML = '<p style="text-align:center;color:#94a3b8;padding:30px 0;">جاري التحميل...</p>';
            }

            const period = (document.getElementById('online-period-filter') || {}).value || '10m';
            const scope = (document.getElementById('online-scope-filter') || {}).value || 'season';

            fetch(`/api/stats/visitors?period=${encodeURIComponent(period)}&scope=${encodeURIComponent(scope)}`)
                .then(r => r.ok ? r.json() : null)
                .then(data => {
                    if (!data || !wrap) return;
                    _onlineSubscribersCache = data.online_subscribers || [];

                    // تعبئة قائمة الفئات المتاحة مع الحفاظ على الاختيار الحالي
                    const catSel = document.getElementById('online-category-filter');
                    if (catSel) {
                        const prev = catSel.value;
                        const cats = Array.from(new Set(_onlineSubscribersCache.map(s => s.category).filter(Boolean)));
                        catSel.innerHTML = '<option value="">كل الفئات</option>' +
                            cats.map(c => `<option value="${_escHtml(c)}">${_escHtml(c)}</option>`).join('');
                        if (prev && cats.includes(prev)) catSel.value = prev;
                    }

                    const summaryEl = document.getElementById('online-modal-summary');
                    if (summaryEl) {
                        const periodLabels = { '10m': 'آخر 10 دقائق', '1h': 'آخر ساعة', '24h': 'آخر 24 ساعة' };
                        summaryEl.textContent = `النطاق: ${data.season_name || 'الموسم المختار'} • الفترة: ${periodLabels[period] || period} • العدد: ${_onlineSubscribersCache.length} مشترك (يتجدد تلقائياً كل 30 ثانية)`;
                    }

                    renderOnlineSubscribersTable();
                })
                .catch(() => {
                    if (wrap) wrap.innerHTML = '<p style="text-align:center;color:#ef4444;padding:30px 0;">تعذر تحميل البيانات</p>';
                });
        }

        function renderOnlineSubscribersTable() {
            const wrap = document.getElementById('online-subs-table-wrap');
            if (!wrap) return;
            const catFilter = (document.getElementById('online-category-filter') || {}).value || '';
            const q = ((document.getElementById('online-search-input') || {}).value || '').trim().toLowerCase();

            const list = _onlineSubscribersCache.filter(s => {
                if (catFilter && (s.category || '') !== catFilter) return false;
                if (q) {
                    const hay = `${s.name || ''} ${s.subscriber_number || ''} ${s.phone || ''} ${s.category || ''}`.toLowerCase();
                    if (!hay.includes(q)) return false;
                }
                return true;
            });

            if (list.length === 0) {
                wrap.innerHTML = '<div style="text-align:center;padding:44px 0;"><div style="font-size:2.8rem;margin-bottom:10px;">😴</div><p style="color:#94a3b8;font-size:0.95rem;">لا يوجد مشتركون مطابقون للفلاتر المحددة</p></div>';
                return;
            }

            let html = '<table style="width:100%;border-collapse:collapse;font-size:0.88rem;text-align:right;">';
            html += '<thead><tr style="background:#f8fafc;border-bottom:2px solid #e2e8f0;">';
            html += '<th style="padding:10px 12px;font-weight:700;color:#475569;">الاسم</th>';
            html += '<th style="padding:10px 12px;font-weight:700;color:#475569;">رقم الحساب</th>';
            html += '<th style="padding:10px 12px;font-weight:700;color:#475569;">رقم الهاتف</th>';
            html += '<th style="padding:10px 12px;font-weight:700;color:#475569;">الفئة</th>';
            html += '<th style="padding:10px 12px;font-weight:700;color:#475569;">آخر نشاط</th>';
            html += '<th style="padding:10px 12px;font-weight:700;color:#475569;">الزيارات</th>';
            html += '</tr></thead><tbody>';
            list.forEach((s, i) => {
                const bg = i % 2 === 0 ? '#fff' : '#f8fafc';
                let timeStr = '';
                if (s.minutes_ago === 0) {
                    timeStr = '<span style="color:#059669;font-weight:700;">الآن 🟢</span>';
                } else if (s.minutes_ago < 60) {
                    timeStr = `<span style="color:#0284c7;font-weight:600;">منذ ${s.minutes_ago} د</span>`;
                } else {
                    const hrs = Math.floor(s.minutes_ago / 60);
                    timeStr = `<span style="color:#64748b;">منذ ${hrs} س</span>`;
                }
                const dot = s.minutes_ago <= 10 ? '🟢' : '🔵';
                html += `<tr style="background:${bg};border-bottom:1px solid #f1f5f9;">`;
                html += `<td style="padding:10px 12px;font-weight:700;color:#1e293b;">${dot} ${_escHtml(s.name)}</td>`;
                html += `<td style="padding:10px 12px;color:#475569;">${_escHtml(s.subscriber_number || '—')}</td>`;
                html += `<td style="padding:10px 12px;color:#475569;">${_escHtml(s.phone || '—')}</td>`;
                html += `<td style="padding:10px 12px;color:#475569;">${_escHtml(s.category || '—')}</td>`;
                html += `<td style="padding:10px 12px;">${timeStr}</td>`;
                html += `<td style="padding:10px 12px;font-weight:700;color:#7c3aed;">${Number(s.visit_count || 0)}</td>`;
                html += '</tr>';
            });
            html += '</tbody></table>';
            wrap.innerHTML = html;
        }

        function openVisitingSubscribersModal() {
            const modal = document.getElementById('visiting-subs-modal');
            if (!modal) return;
            modal.style.display = 'flex';
            loadVisitingSubscribers();
        }

        function closeVisitingSubscribersModal() {
            const modal = document.getElementById('visiting-subs-modal');
            if (modal) modal.style.display = 'none';
        }

        function debounceVisitingSearch() {
            if (_visitingSearchTimer) clearTimeout(_visitingSearchTimer);
            _visitingSearchTimer = setTimeout(loadVisitingSubscribers, 250);
        }

        function loadVisitingSubscribers() {
            const wrap = document.getElementById('visiting-subs-table-wrap');
            if (!wrap) return;
            wrap.innerHTML = '<p style="text-align:center;color:#94a3b8;padding:30px 0;">جاري التحميل...</p>';

            const mode = (document.getElementById('visiting-mode-filter') || {}).value || 'visited';
            const scope = (document.getElementById('visiting-scope-filter') || {}).value || 'season';
            const category = (document.getElementById('visiting-category-filter') || {}).value || '';
            const search = ((document.getElementById('visiting-search-input') || {}).value || '').trim();

            const qs = new URLSearchParams({ mode, scope, category, search });
            fetch(`/api/stats/visiting-subscribers?${qs.toString()}`)
                .then(r => r.ok ? r.json() : null)
                .then(data => {
                    if (!data) {
                        wrap.innerHTML = '<p style="text-align:center;color:#ef4444;padding:30px 0;">تعذر تحميل البيانات</p>';
                        return;
                    }

                    // تحديث قائمة الفئات مع الحفاظ على الاختيار
                    const catSel = document.getElementById('visiting-category-filter');
                    if (catSel && Array.isArray(data.categories)) {
                        const prev = catSel.value;
                        catSel.innerHTML = '<option value="">كل الفئات</option>' +
                            data.categories.map(c => `<option value="${_escHtml(c)}">${_escHtml(c)}</option>`).join('');
                        if (prev && data.categories.includes(prev)) catSel.value = prev;
                    }

                    const summaryEl = document.getElementById('visiting-modal-summary');
                    if (summaryEl) {
                        summaryEl.textContent = `${data.season_name || ''} • الإجمالي: ${data.total_all} | زاروا: ${data.visited_count} | لم يزوروا: ${data.never_visited_count} • المعروض: ${data.total_matching}`;
                    }

                    const list = data.subscribers || [];
                    if (list.length === 0) {
                        wrap.innerHTML = '<div style="text-align:center;padding:44px 0;"><div style="font-size:2.8rem;margin-bottom:10px;">🔎</div><p style="color:#94a3b8;font-size:0.95rem;">لا توجد نتائج مطابقة للفلتر المحدد</p></div>';
                        return;
                    }

                    let html = '<table style="width:100%;border-collapse:collapse;font-size:0.88rem;text-align:right;">';
                    html += '<thead><tr style="background:#f8fafc;border-bottom:2px solid #e2e8f0;">';
                    html += '<th style="padding:10px 12px;font-weight:700;color:#475569;">الاسم</th>';
                    html += '<th style="padding:10px 12px;font-weight:700;color:#475569;">رقم الحساب</th>';
                    html += '<th style="padding:10px 12px;font-weight:700;color:#475569;">الهاتف</th>';
                    html += '<th style="padding:10px 12px;font-weight:700;color:#475569;">الفئة</th>';
                    html += '<th style="padding:10px 12px;font-weight:700;color:#475569;">عدد الزيارات</th>';
                    html += '<th style="padding:10px 12px;font-weight:700;color:#475569;">آخر تواجد</th>';
                    html += '</tr></thead><tbody>';
                    list.forEach((s, i) => {
                        const bg = i % 2 === 0 ? '#fff' : '#f8fafc';
                        const badge = s.has_visited
                            ? `<span style="color:#059669;font-weight:700;">${_escHtml(s.last_seen || 'زار الموقع')}</span>`
                            : '<span style="color:#dc2626;font-weight:700;">لم يزر الموقع</span>';
                        html += `<tr style="background:${bg};border-bottom:1px solid #f1f5f9;">`;
                        html += `<td style="padding:10px 12px;font-weight:700;color:#1e293b;">${_escHtml(s.name)}</td>`;
                        html += `<td style="padding:10px 12px;color:#475569;">${_escHtml(s.subscriber_number || '—')}</td>`;
                        html += `<td style="padding:10px 12px;color:#475569;">${_escHtml(s.phone || '—')}</td>`;
                        html += `<td style="padding:10px 12px;color:#475569;">${_escHtml(s.category || '—')}</td>`;
                        html += `<td style="padding:10px 12px;font-weight:700;color:#7c3aed;">${Number(s.visit_count || 0)}</td>`;
                        html += `<td style="padding:10px 12px;">${badge}</td>`;
                        html += '</tr>';
                    });
                    html += '</tbody></table>';
                    wrap.innerHTML = html;
                })
                .catch(() => {
                    wrap.innerHTML = '<p style="text-align:center;color:#ef4444;padding:30px 0;">تعذر تحميل البيانات</p>';
                });
        }

        // Load stats on page load, then every 30s (only while tab is visible)
        document.addEventListener('DOMContentLoaded', function() {
            if (document.getElementById('stat-online-count')) {
                loadVisitorsStats(true);
                setInterval(() => loadVisitorsStats(false), 30000);
            }
        });

        // Close modals on outside click
        document.addEventListener('click', function(e) {
            const onlineModal = document.getElementById('online-subs-modal');
            if (onlineModal && e.target === onlineModal) closeOnlineSubscribersModal();
            const visitingModal = document.getElementById('visiting-subs-modal');
            if (visitingModal && e.target === visitingModal) closeVisitingSubscribersModal();
        });

        // Apply saved preference immediately on page load
        (function() {
            try {
                if (localStorage.getItem('hakbah_desktop_mode') === 'true') {
                    const meta = document.getElementById('viewport-meta') || document.querySelector('meta[name="viewport"]');
                    if (meta) meta.setAttribute('content', 'width=1280, initial-scale=0.32, minimum-scale=0.2, maximum-scale=3.0, user-scalable=yes');
                    document.addEventListener('DOMContentLoaded', function() {
                        const icon = document.getElementById('viewport-toggle-icon');
                        const text = document.getElementById('viewport-toggle-text');
                        if (icon) icon.textContent = '📱';
                        if (text) text.textContent = 'عرض كالهاتف';
                    });
                }
            } catch(e) {}
        })();