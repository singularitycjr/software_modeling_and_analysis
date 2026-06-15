let trajectoryChart = null;

document.addEventListener("DOMContentLoaded", () => {
    loadTrace();
    loadQuestions();
    loadResults();
    loadMemory();
    document.getElementById("runAnalysisBtn").addEventListener("click", runAnalysis);
    const replayBtn = document.getElementById("runReplayBtn");
    if (replayBtn) replayBtn.addEventListener("click", runReplay);
});

async function loadTrace() {
    try {
        const resp = await fetch('/api/trace');
        if (!resp.ok) throw new Error("Failed");
        const data = await resp.json();

        const profile = data.student_profile;
        document.getElementById("studentProfile").innerHTML = `
            <strong>ID:</strong> ${profile.student_id} &nbsp;|&nbsp;
            <strong>Subject:</strong> ${profile.subject} &nbsp;|&nbsp;
            <strong>Style:</strong> ${profile.learning_style}`;

        const notes = data.learning_trace.notes || [];
        document.getElementById("studentNotes").innerHTML = notes.map(n => `
            <div class="border-bottom mb-2 pb-2">
                <span class="badge bg-secondary">${n.topic_tag}</span>
                <small class="text-muted">${new Date(n.timestamp).toLocaleString()}</small>
                <p class="mt-1 mb-0">${n.content}</p>
                <small>Rating: ${n.self_rated_understanding}/5</small>
            </div>`).join('') || "No notes";

        const errors = data.learning_trace.error_history || [];
        document.getElementById("studentErrors").innerHTML = errors.map(e => `
            <div class="border-bottom mb-2 pb-2">
                <div class="d-flex justify-content-between">
                    <strong>${e.linked_exercise_id}</strong>
                    <span class="badge ${e.review_status === 'resolved' ? 'bg-success' : 'bg-danger'}">${e.review_status}</span>
                </div>
                <div class="mt-1 p-2 bg-light rounded border border-danger">
                    <small class="text-danger"><b>${e.error_category}</b></small>
                    <p class="mb-0">${e.specific_issue}</p>
                </div>
            </div>`).join('') || "No errors";
    } catch (e) { console.error(e); }
}

async function loadQuestions() {
    try {
        const resp = await fetch('/api/questions');
        if (!resp.ok) throw new Error("Failed");
        const data = await resp.json();
        document.getElementById("questionsTableBody").innerHTML = data.map(q => {
            let dc = "bg-secondary", di = "bi-bar-chart";
            if (q.difficulty === "Easy") { dc = "bg-success"; di = "bi-thermometer-low"; }
            else if (q.difficulty === "Medium") { dc = "bg-warning text-dark"; di = "bi-thermometer-half"; }
            else if (q.difficulty === "Hard") { dc = "bg-danger"; di = "bi-thermometer-high"; }
            return `<tr>
                <td class="ps-4"><span class="badge bg-light text-secondary font-monospace">${q.id}</span></td>
                <td><span class="badge bg-primary bg-opacity-10 text-primary">${q.tag}</span></td>
                <td><span class="badge ${dc} rounded-pill"><i class="bi ${di}"></i> ${q.difficulty}</span></td>
                <td>${q.description}</td>
                <td class="pe-4"><small class="text-muted">${q.expected_concept}</small></td>
            </tr>`;
        }).join('');
    } catch (e) { console.error(e); }
}

async function loadResults() {
    try {
        const resp = await fetch('/api/results');
        if (!resp.ok) return;
        const data = await resp.json();

        renderAgentLog(data.agent_log);
        renderMassSummary(data.mas_summary);
        renderStudentIndex(data.student_index);
        renderGapAnalysis(data.gap_analysis);
        renderNudges(data.nudges);
        renderEvaluations(data.gap_analysis, data.nudges);
    } catch (e) { console.error(e); }
}

function renderAgentLog(log) {
    if (!log || log.length === 0) return;
    const el = document.getElementById("agentLog");
    const colorMap = {
        TraceAnalyzer: "agent-tag-trace",
        GapDetector: "agent-tag-gap",
        NudgeGenerator: "agent-tag-nudge",
        Evaluator: "agent-tag-evaluator",
        Orchestrator: "agent-tag-orchestrator",
    };
    el.innerHTML = log.map(m => {
        const agent = m.sender || "?";
        const cls = colorMap[agent] || "";
        const payload = m.payload || {};
        const status = payload.status || "";
        const stage = payload.stage || "";
        const extra = payload.error ? ` <span class="text-danger">ERR: ${payload.error}</span>` :
                      payload.count !== undefined ? ` (${payload.count})` :
                      payload.topics_found !== undefined ? ` (${payload.topics_found} topics)` : "";
        return `<div class="agent-log-item">
            <span class="log-time">${m.timestamp ? m.timestamp.split('T')[1]?.substring(0,8) || '' : ''}</span>
            <span class="log-agent ${cls}">${agent}</span>
            <span class="log-msg">${status} ${stage ? '('+stage+')' : ''}${extra}</span>
        </div>`;
    }).join('');
}

function renderMassSummary(summary) {
    if (!summary) return;
    const el = document.getElementById("masSummary");
    const gapEval = summary.gap_evaluation || {};
    const nudgeEval = summary.nudge_evaluation || {};
    el.innerHTML = `
        <div class="mb-2"><strong>Messages exchanged:</strong> ${summary.total_messages || 0}</div>
        <div class="mb-2"><strong>Agents:</strong> ${(summary.agents||[]).map(a => `<span class="badge bg-dark me-1">${a}</span>`).join('')}</div>
        <div class="mb-2"><strong>Reflection enabled:</strong> ${summary.reflection_enabled ? '<span class="text-success">Yes</span>' : 'No'}</div>
        <hr>
        <div class="mb-1"><strong>Gap Evaluation:</strong> Score ${gapEval.score || '?'}/10 ${gapEval.approved ? '<span class="badge bg-success">Approved</span>' : '<span class="badge bg-warning text-dark">Needs work</span>'}</div>
        <div><strong>Nudge Evaluation:</strong> Score ${nudgeEval.score || '?'}/10 ${nudgeEval.approved ? '<span class="badge bg-success">Approved</span>' : '<span class="badge bg-warning text-dark">Needs work</span>'}</div>
    `;
}

function renderStudentIndex(data) {
    if (!data) return;
    let html = '';
    const profile = data.student_profile || {};
    const topics = data.topics || {};
    const summary = data.summary || {};

    html += `<div class="row text-center mb-3">
        <div class="col-3"><div class="p-2 bg-light rounded"><h6>ID</h6><span class="fs-5 fw-bold">${profile.student_id || 'N/A'}</span></div></div>
        <div class="col-3"><div class="p-2 bg-light rounded"><h6>Style</h6><span class="fw-bold">${profile.learning_style || '?'}</span></div></div>
        <div class="col-3"><div class="p-2 bg-light rounded"><h6>Topics</h6><span class="fs-5 fw-bold">${Object.keys(topics).length}</span></div></div>
        <div class="col-3"><div class="p-2 bg-light rounded"><h6>Unresolved</h6><span class="fs-5 fw-bold text-danger">${Object.values(topics).reduce((s,t)=>s+(t.unresolved_errors?t.unresolved_errors.length:0),0)}</span></div></div>
    </div>`;

    if (summary && typeof summary === 'object' && summary.overall_assessment) {
        html += `<div class="alert alert-primary border-start border-primary border-4 mb-3">
            <strong>LLM Summary:</strong> ${summary.overall_assessment}
            ${summary.risk_signals ? '<br><small class="text-danger">Risks: ' + summary.risk_signals.join('; ') + '</small>' : ''}
        </div>`;
    }

    // Topic table
    html += `<table class="table table-sm table-hover"><thead><tr><th>Topic</th><th>Accuracy</th><th>Exercises</th><th>Errors</th><th>Last Active</th></tr></thead><tbody>`;
    for (let tag in topics) {
        const t = topics[tag];
        const accColor = t.accuracy >= 0.7 ? 'text-success' : (t.accuracy >= 0.4 ? 'text-warning' : 'text-danger');
        html += `<tr>
            <td>${tag}</td>
            <td class="${accColor} fw-bold">${(t.accuracy*100).toFixed(0)}%</td>
            <td>${t.correct_count}/${t.total_exercises}</td>
            <td>${t.error_count}</td>
            <td>${t.days_since_last_activity !== null ? t.days_since_last_activity + 'd ago' : 'N/A'}</td>
        </tr>`;
    }
    html += `</tbody></table>`;
    document.getElementById("resStudentIndex").innerHTML = html;
}

function renderGapAnalysis(data) {
    if (!data) return;
    let html = '';
    const gapReport = data.gap_report || {};

    if (gapReport.overall_diagnosis) {
        html += `<div class="alert alert-danger border-start border-danger border-4 mb-3">
            <strong>Diagnosis:</strong> ${gapReport.overall_diagnosis}</div>`;
    }

    if (gapReport.confirmed_gaps && gapReport.confirmed_gaps.length > 0) {
        html += `<h6 class="fw-bold mb-2">Confirmed Gaps (${gapReport.confirmed_gaps.length})</h6><div class="row">`;
        gapReport.confirmed_gaps.forEach(g => {
            const sc = g.severity === 'critical' ? 'bg-danger' : (g.severity === 'high' ? 'bg-warning text-dark' : 'bg-secondary');
            html += `<div class="col-md-6 mb-2">
                <div class="card h-100 border-0 shadow-sm border-start border-danger border-3">
                    <div class="card-body py-2">
                        <div class="d-flex justify-content-between"><strong>${g.topic}</strong><span class="badge ${sc}">${g.severity}</span></div>
                        <p class="mb-1 small">${g.description}</p>
                        <small class="text-muted"><b>Root:</b> ${g.root_cause}</small>
                        ${g.evidence ? `<div class="mt-1 p-1 bg-white rounded border"><small class="text-primary"><i class="bi bi-link-45deg"></i> <b>Evidence:</b> ${g.evidence}</small></div>` : ''}
                    </div>
                </div>
            </div>`;
        });
        html += `</div>`;
    }

    const rg = data.rule_based_gaps || [];
    if (rg.length > 0) {
        html += `<h6 class="fw-bold mt-3 mb-2">Rule-based Flags (${rg.length})</h6><ul class="list-group">`;
        rg.forEach(g => {
            html += `<li class="list-group-item py-2"><strong>${g.topic}</strong>:
                ${g.flags.map(f => `<span class="badge ${f.severity==='high'?'bg-danger':f.severity==='medium'?'bg-warning text-dark':'bg-secondary'} me-1">${f.type}</span>`).join('')}
            </li>`;
        });
        html += `</ul>`;
    }

    if (data.reflection_rounds) {
        html += `<div class="mt-3"><span class="badge bg-warning text-dark"><i class="bi bi-arrow-repeat"></i> Reflection rounds: ${data.reflection_rounds}</span></div>`;
    }

    document.getElementById("resGapAnalysis").innerHTML = html || '<span class="text-muted">No data</span>';
}

function renderNudges(data) {
    if (!data) return;
    let nudgesList = [];
    const nudges = data.nudges;
    if (nudges && nudges.nudges && Array.isArray(nudges.nudges.nudges)) nudgesList = nudges.nudges.nudges;
    else if (nudges && nudges.nudges && Array.isArray(nudges.nudges)) nudgesList = nudges.nudges;
    else if (Array.isArray(nudges)) nudgesList = nudges;

    if (nudgesList.length === 0) {
        document.getElementById("resNudges").innerHTML = '<span class="text-muted">No nudges generated</span>';
        return;
    }

    document.getElementById("resNudges").innerHTML = nudgesList.map(n => `
        <div class="nudge-item card border-0 shadow-sm mb-3">
            <div class="card-body p-3">
                <h5 class="text-primary fw-bold border-bottom pb-2 mb-2">
                    <i class="bi bi-chat-right-quote-fill"></i> ${n.gap_topic || '?'}
                </h5>
                <div class="alert alert-warning border-start border-warning border-4 mb-2 py-2">
                    <strong><i class="bi bi-exclamation-triangle"></i> Provocation:</strong> ${n.provocation || '?'}
                </div>
                <div class="row">
                    <div class="col-md-6 mb-2">
                        <div class="alert alert-info border-start border-info border-4 py-2 mb-0">
                            <strong><i class="bi bi-lightbulb"></i> Reflection:</strong> ${n.reflection_nudge || '?'}
                        </div>
                    </div>
                    <div class="col-md-6 mb-2">
                        <div class="alert alert-success border-start border-success border-4 py-2 mb-0">
                            <strong><i class="bi bi-play-circle"></i> Practice:</strong> ${n.practice_nudge || '?'}
                        </div>
                    </div>
                </div>
                <div class="text-end">
                    <span class="badge bg-secondary">Questions: ${(n.recommended_question_ids||[]).join(', ')||'N/A'}</span>
                </div>
            </div>
        </div>`).join('');
}

function renderEvaluations(gapData, nudgeData) {
    let html = '';
    const gapEval = gapData ? gapData.gap_evaluation : null;
    const nudgeEval = nudgeData ? nudgeData.nudge_evaluation : null;

    if (gapEval) {
        html += `<div class="card border-0 shadow-sm mb-3 border-start border-warning border-4">
            <div class="card-body">
                <h6 class="fw-bold"><i class="bi bi-shield-check text-warning"></i> Gap Detection Evaluation</h6>
                <div>Score: <span class="badge ${gapEval.score >= 7 ? 'bg-success' : 'bg-warning text-dark'} fs-6">${gapEval.score}/10</span>
                ${gapEval.approved ? '<span class="badge bg-success ms-1">Approved</span>' : '<span class="badge bg-warning text-dark ms-1">Needs Improvement</span>'}</div>
                ${gapEval.feedback ? `<p class="mt-2 mb-0 text-muted">${gapEval.feedback}</p>` : ''}
            </div>
        </div>`;
    }
    if (nudgeEval) {
        html += `<div class="card border-0 shadow-sm mb-3 border-start border-warning border-4">
            <div class="card-body">
                <h6 class="fw-bold"><i class="bi bi-shield-check text-warning"></i> Nudge Generation Evaluation</h6>
                <div>Score: <span class="badge ${nudgeEval.score >= 7 ? 'bg-success' : 'bg-warning text-dark'} fs-6">${nudgeEval.score}/10</span>
                ${nudgeEval.approved ? '<span class="badge bg-success ms-1">Approved</span>' : '<span class="badge bg-warning text-dark ms-1">Needs Improvement</span>'}</div>
                ${nudgeEval.feedback ? `<p class="mt-2 mb-0 text-muted">${nudgeEval.feedback}</p>` : ''}
            </div>
        </div>`;
    }

    document.getElementById("resEvaluations").innerHTML = html || '<span class="text-muted">No evaluation data</span>';
}

async function runAnalysis() {
    const btn = document.getElementById("runAnalysisBtn");
    const status = document.getElementById("analysisStatus");
    btn.disabled = true;
    status.innerHTML = '<span class="spinner-border spinner-border-sm"></span> Running MAS pipeline (simulation mode)...';
    try {
        const resp = await fetch('/api/analyze', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({simulation: true}),
        });
        const data = await resp.json();
        if (data.success) {
            status.innerHTML = '<span class="text-success">Done! Refreshing...</span>';
            await loadResults();
            setTimeout(() => status.innerText = "", 4000);
        } else {
            status.innerHTML = `<span class="text-danger">Failed: ${(data.stderr || data.error || '').substring(0, 200)}</span>`;
        }
    } catch (e) {
        status.innerHTML = '<span class="text-danger">Request failed</span>';
    } finally { btn.disabled = false; }
}

// ===================== Task 3: Longitudinal Memory =====================
async function loadMemory() {
    try {
        const resp = await fetch('/api/memory');
        if (!resp.ok) return;
        const data = await resp.json();
        const ltm = data.ltm;
        if (!ltm) {
            document.getElementById("memoryStatus").innerText =
                "No long-term memory yet — run the multi-session replay to build a longitudinal profile.";
            return;
        }
        document.getElementById("memoryStatus").innerHTML =
            `Student <b>${ltm.student_id}</b> &middot; ${ltm.total_sessions} sessions &middot; risk <b>${ltm.global_risk_level || '?'}</b> &middot; tags: ${(ltm.behavioral_tags || []).join(', ') || '—'}`;
        renderTrajectory(ltm);
        renderEffectiveness(ltm.nudge_effectiveness || {});
        renderRisk(ltm);
        renderSessions(ltm.session_index || []);
        renderDelta(ltm.session_index || []);
    } catch (e) { console.error(e); }
}

function renderTrajectory(ltm) {
    const traj = ltm.mastery_trajectory || {};
    const topics = Object.keys(traj).sort((a, b) => traj[b].length - traj[a].length).slice(0, 9);
    if (topics.length === 0) return;
    const n = Math.max(...topics.map(t => traj[t].length));
    const labels = Array.from({ length: n }, (_, i) => `S${i + 1}`);
    const palette = ["#0d6efd", "#dc3545", "#198754", "#ffc107", "#6610f2", "#0dcaf0", "#fd7e14", "#20c997", "#d63384"];
    const datasets = topics.map((t, i) => ({
        label: t,
        data: Array.from({ length: n }, (_, j) => traj[t][j] != null ? +(traj[t][j].accuracy * 100).toFixed(0) : null),
        borderColor: palette[i % palette.length],
        backgroundColor: 'transparent', tension: 0.25, spanGaps: true,
        pointRadius: 3,
    }));
    const ctx = document.getElementById('trajectoryChart');
    if (!ctx) return;
    if (trajectoryChart) trajectoryChart.destroy();
    trajectoryChart = new Chart(ctx, {
        type: 'line', data: { labels, datasets },
        options: {
            responsive: true,
            plugins: { legend: { labels: { boxWidth: 12, font: { size: 10 } } }, tooltip: { callbacks: { label: c => `${c.dataset.label}: ${c.parsed.y}%` } } },
            scales: { y: { min: 0, max: 100, title: { display: true, text: 'Accuracy %' } } },
        },
    });
}

function renderDelta(sessionIndex) {
    const el = document.getElementById('memoryDelta');
    const last = sessionIndex[sessionIndex.length - 1];
    if (!last) { el.innerHTML = '<span class="text-muted">No data</span>'; return; }
    const chip = (arr, cls) => (arr && arr.length)
        ? arr.map(x => `<span class="badge ${cls} me-1">${x}</span>`).join('') : '<span class="text-muted">none</span>';
    el.innerHTML = `
        <div class="mb-2"><b>${last.session}</b> &middot; avg accuracy <b>${((last.avg_accuracy || 0) * 100).toFixed(0)}%</b>
        &middot; gaps ${last.gaps_found} &middot; nudges ${last.nudges_sent}</div>
        <div class="row g-2">
            <div class="col-md-6"><h6 class="text-success small">Improved topics (+10pp)</h6><div>${chip(last.improved_topics, 'bg-success')}</div></div>
            <div class="col-md-6"><h6 class="text-danger small">Regressed topics (-10pp)</h6><div>${chip(last.regressed_topics, 'bg-danger')}</div></div>
            <div class="col-md-6"><h6 class="text-primary small">Resolved errors</h6><div>${chip(last.resolved_errors, 'bg-primary')}</div></div>
            <div class="col-md-6"><h6 class="text-warning text-dark small">New errors</h6><div>${chip(last.new_errors, 'bg-warning text-dark')}</div></div>
        </div>`;
}

function renderEffectiveness(eff) {
    const el = document.getElementById('memoryEffectiveness');
    const types = Object.keys(eff);
    if (!types.length || types.every(t => eff[t].sent === 0)) {
        el.innerHTML = '<span class="text-muted">No nudges resolved yet</span>'; return;
    }
    el.innerHTML = types.map(t => {
        const v = eff[t]; const rate = (v.rate || 0) * 100;
        return `<div class="mb-2">
            <div class="d-flex justify-content-between"><span class="text-capitalize fw-bold">${t}</span>
            <small>sent ${v.sent} &middot; acted_on ${v.acted_on}</small></div>
            <div class="progress" style="height:14px;"><div class="progress-bar bg-success" style="width:${rate}%">${rate.toFixed(0)}%</div></div>
        </div>`;
    }).join('');
}

function renderRisk(ltm) {
    const el = document.getElementById('memoryRisk');
    const risk = (ltm.mastery_estimates) ? Object.entries(ltm.mastery_estimates).filter(([, e]) => e.regression_risk) : [];
    if (!risk.length) {
        el.innerHTML = '<span class="text-muted">No regression risk (no mastered topic has decayed below proficiency).</span>'; return;
    }
    el.innerHTML = risk.map(([t, e]) => `<div class="border-start border-danger border-3 ps-2 mb-2">
        <strong>${t}</strong><br><small class="text-muted">mastered ${(e.mastery_base * 100).toFixed(0)}% &rarr; decayed ${(e.mastery * 100).toFixed(0)}% (${e.mastery_level}), ${e.days_since_last_activity}d unvisited</small>
    </div>`).join('');
}

function renderSessions(sessionIndex) {
    const el = document.getElementById('memorySessions');
    if (!sessionIndex.length) { el.innerHTML = '<span class="text-muted">No data</span>'; return; }
    el.innerHTML = `<table class="table table-sm mb-0"><thead><tr><th>Sess</th><th>Avg acc</th><th>↑</th><th>↓</th></tr></thead><tbody>` +
        sessionIndex.map(s => `<tr><td>${s.session}</td>
            <td>${((s.avg_accuracy || 0) * 100).toFixed(0)}%</td>
            <td class="text-success">${s.topics_improved || 0}</td>
            <td class="text-danger">${s.topics_regressed || 0}</td></tr>`).join('') +
        `</tbody></table>`;
}

async function runReplay() {
    const btn = document.getElementById("runReplayBtn");
    const status = document.getElementById("replayStatus");
    btn.disabled = true;
    status.innerHTML = '<span class="spinner-border spinner-border-sm"></span> Running 9-session replay (simulation mode, ~30s)...';
    try {
        const resp = await fetch('/api/replay', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
        const data = await resp.json();
        if (data.success) {
            status.innerHTML = '<span class="text-success">Replay complete — loading longitudinal memory...</span>';
            await loadMemory();
            await loadResults();
            setTimeout(() => status.innerText = "", 6000);
        } else {
            status.innerHTML = `<span class="text-danger">Failed: ${(data.stderr || data.error || '').substring(0, 300)}</span>`;
        }
    } catch (e) {
        status.innerHTML = '<span class="text-danger">Request failed</span>';
    } finally { btn.disabled = false; }
}
