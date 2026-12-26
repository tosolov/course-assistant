const WEEKDAYS = ["", "周一", "周二", "周三", "周四", "周五", "周六", "周日"];
const SOURCE_LABELS = {
  filename: "文件名",
  metadata: "元数据",
  mtime: "修改时间",
  manual: "手动",
};
const KIND_LABELS = {
  assignment: "作业",
  exam: "考试",
  quiz: "测验",
  presentation: "汇报",
  reading: "阅读",
  other: "其他",
};

let pollTimer = null;

function esc(s) {
  return String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function toast(msg) {
  const box = document.getElementById("toast-container");
  const el = document.createElement("div");
  el.className = "toast";
  el.textContent = msg;
  box.appendChild(el);
  setTimeout(() => el.remove(), 3200);
}

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    toast("已复制指令到剪贴板，请粘贴到 Antigravity 对话中");
  } catch {
    prompt("复制以下指令到 Antigravity：", text);
  }
}

async function api(url, opts = {}) {
  const res = await fetch(url, opts);
  if (!res.ok) {
    let msg = `请求失败 (${res.status})`;
    try {
      const data = await res.json();
      if (data && data.detail) msg = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
    } catch {
      const txt = await res.text();
      if (txt) msg = txt;
    }
    throw new Error(msg);
  }
  const ct = res.headers.get("content-type") || "";
  if (ct.includes("application/json")) return res.json();
  return res.text();
}

function renderMarkdown(md) {
  if (!md) return `<p class="muted">暂无内容</p>`;
  if (window.marked && window.DOMPurify) {
    const html = window.marked.parse(md);
    return `<div class="md-body">${window.DOMPurify.sanitize(html)}</div>`;
  }
  return `<pre style="white-space:pre-wrap;font-family:inherit;">${esc(md)}</pre>`;
}

function fmtDuration(sec) {
  if (!sec && sec !== 0) return "-";
  const total = Math.round(sec);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  if (h > 0) return `${h}h ${m}m`;
  if (m > 0) return `${m}m ${s}s`;
  return `${s}s`;
}

function countdownBadge(dueAt, done) {
  if (done) return `<span class="badge badge-ok">已完成</span>`;
  if (!dueAt) return `<span class="badge">时间待定</span>`;
  const due = new Date(dueAt);
  const now = new Date();
  const diffMs = due - now;
  const diffDays = diffMs / (1000 * 3600 * 24);
  if (diffMs < 0) {
    const overH = Math.ceil(-diffMs / (1000 * 3600));
    const txt = overH >= 24 ? `已逾期 ${Math.floor(overH / 24)} 天` : `已逾期 ${overH} 小时`;
    return `<span class="badge badge-danger">${txt}</span>`;
  }
  if (diffDays <= 3) {
    const remH = Math.ceil(diffMs / (1000 * 3600));
    const txt = remH >= 24 ? `剩余 ${Math.ceil(diffDays)} 天` : `剩余 ${remH} 小时`;
    return `<span class="badge badge-warn">${txt}</span>`;
  }
  return `<span class="badge badge-info">剩余 ${Math.ceil(diffDays)} 天</span>`;
}

function currentWeekOf(semesterStart) {
  if (!semesterStart) return 1;
  const d = new Date(semesterStart + "T00:00:00");
  const day = d.getDay() || 7;
  d.setDate(d.getDate() - (day - 1));
  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const w = Math.floor((today - d) / (1000 * 3600 * 24 * 7)) + 1;
  return Math.max(1, w);
}

function stopPoll() {
  if (pollTimer) {
    clearInterval(pollTimer);
    pollTimer = null;
  }
}

function setActiveNav(route) {
  document.querySelectorAll(".nav a").forEach((a) => {
    a.classList.toggle("active", a.dataset.route === route);
  });
}

// ==================== Dashboard ====================
async function renderDashboard() {
  setActiveNav("dashboard");
  const appEl = document.getElementById("app");
  appEl.innerHTML = `<div class="card">加载中...</div>`;

  const [courses, tasks] = await Promise.all([
    api("/api/courses"),
    api("/api/tasks?include_done=1"),
  ]);

  let filterCourse = "";
  let showDone = false;

  function draw() {
    const filtered = tasks.filter((t) => {
      if (!showDone && t.done) return false;
      if (filterCourse && String(t.course_id) !== filterCourse) return false;
      return true;
    });

    appEl.innerHTML = `
      <div class="card">
        <div class="row-between">
          <h2>待办与任务</h2>
          <div class="row">
            <select id="dash-course-filter">
              <option value="">全部课程</option>
              ${courses.map((c) => `<option value="${c.id}" ${filterCourse === String(c.id) ? "selected" : ""}>${esc(c.name)}</option>`).join("")}
            </select>
            <label class="row" style="gap:5px;font-size:13px;">
              <input type="checkbox" id="dash-show-done" ${showDone ? "checked" : ""} /> 显示已完成
            </label>
            <a class="btn" href="/api/tasks.ics" download="tasks.ics">导出到日历 (.ics)</a>
            <button class="btn btn-primary" id="dash-add-btn">手动添加任务</button>
          </div>
        </div>
        <div id="dash-add-box" style="display:none;margin-top:14px;padding-top:14px;border-top:1px solid var(--border);">
          <div class="grid-2">
            <div class="form-field"><label>所属课程</label>
              <select id="nt-course">${courses.map((c) => `<option value="${c.id}">${esc(c.name)}</option>`).join("")}</select>
            </div>
            <div class="form-field"><label>类型</label>
              <select id="nt-kind">${Object.entries(KIND_LABELS).map(([k, v]) => `<option value="${k}">${v}</option>`).join("")}</select>
            </div>
            <div class="form-field"><label>任务标题</label><input id="nt-title" placeholder="例如：第三章习题" /></div>
            <div class="form-field"><label>截止时间</label><input id="nt-due" type="datetime-local" /></div>
            <div class="form-field"><label>提交方式</label><input id="nt-sub" placeholder="例如：超星学习通" /></div>
            <div class="form-field"><label>说明</label><input id="nt-desc" /></div>
          </div>
          <div class="row">
            <button class="btn btn-primary" id="nt-save">保存任务</button>
            <button class="btn" id="nt-cancel">取消</button>
          </div>
        </div>
      </div>

      <div class="card">
        ${filtered.length === 0 ? `<p class="muted">暂无符合条件的任务。</p>` : `
          <table>
            <thead>
              <tr>
                <th style="width:36px;">完成</th>
                <th>任务</th>
                <th>课程</th>
                <th>类型</th>
                <th>截止时间</th>
                <th>状态</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              ${filtered.map((t) => `
                <tr style="${t.done ? "opacity:0.58;" : ""}">
                  <td><input type="checkbox" class="task-done-cb" data-id="${t.id}" ${t.done ? "checked" : ""} /></td>
                  <td>
                    <div><strong>${esc(t.title)}</strong></div>
                    ${t.description ? `<div class="muted">${esc(t.description)}</div>` : ""}
                    ${t.submission ? `<div class="muted">提交：${esc(t.submission)}</div>` : ""}
                  </td>
                  <td>${t.course_id ? `<a href="#/course/${t.course_id}">${esc(t.course_name || "")}</a>` : "-"}</td>
                  <td><span class="badge">${KIND_LABELS[t.kind] || esc(t.kind)}</span></td>
                  <td>
                    <div>${t.due_at ? esc(t.due_at.replace("T", " ")) : "-"}</div>
                    ${t.due_text ? `<div class="muted">${esc(t.due_text)}</div>` : ""}
                  </td>
                  <td>${countdownBadge(t.due_at, t.done)}</td>
                  <td><button class="btn btn-sm btn-danger task-del-btn" data-id="${t.id}">删除</button></td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        `}
      </div>
    `;

    document.getElementById("dash-course-filter").onchange = (e) => {
      filterCourse = e.target.value;
      draw();
    };
    document.getElementById("dash-show-done").onchange = (e) => {
      showDone = e.target.checked;
      draw();
    };
    document.getElementById("dash-add-btn").onclick = () => {
      if (courses.length === 0) {
        toast("请先在「课程表」页面添加课程");
        return;
      }
      document.getElementById("dash-add-box").style.display = "block";
    };
    document.getElementById("nt-cancel").onclick = () => {
      document.getElementById("dash-add-box").style.display = "none";
    };
    document.getElementById("nt-save").onclick = async () => {
      const title = document.getElementById("nt-title").value.trim();
      if (!title) return toast("请填写任务标题");
      const due = document.getElementById("nt-due").value;
      await api("/api/tasks", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          course_id: Number(document.getElementById("nt-course").value),
          kind: document.getElementById("nt-kind").value,
          title,
          due_at: due ? due.slice(0, 16) : null,
          due_text: due ? due.replace("T", " ") : "",
          submission: document.getElementById("nt-sub").value.trim(),
          description: document.getElementById("nt-desc").value.trim(),
        }),
      });
      toast("任务已添加");
      renderDashboard();
    };

    document.querySelectorAll(".task-done-cb").forEach((cb) => {
      cb.onchange = async () => {
        const id = cb.dataset.id;
        await api(`/api/tasks/${id}`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ done: cb.checked }),
        });
        const item = tasks.find((x) => String(x.id) === String(id));
        if (item) item.done = cb.checked ? 1 : 0;
        draw();
      };
    });

    document.querySelectorAll(".task-del-btn").forEach((btn) => {
      btn.onclick = async () => {
        await api(`/api/tasks/${btn.dataset.id}`, { method: "DELETE" });
        toast("已删除任务");
        renderDashboard();
      };
    });
  }

  draw();
}

// ==================== Schedule ====================
async function renderSchedule() {
  setActiveNav("schedule");
  const appEl = document.getElementById("app");
  appEl.innerHTML = `<div class="card">加载中...</div>`;

  const [courses, settings] = await Promise.all([api("/api/courses"), api("/api/settings")]);
  let viewWeek = currentWeekOf(settings.semester_start);
  let draftRows = [];
  let screenshotPrompt = "";
  let screenshotPath = "";

  function slotVisibleInWeek(slot, w) {
    if (!slot.weeks || slot.weeks.length === 0) return true;
    return slot.weeks.includes(w);
  }

  function draw() {
    // Collect distinct time rows across all courses for the grid
    const timeKeySet = new Set();
    courses.forEach((c) => {
      c.slots.forEach((s) => {
        if (slotVisibleInWeek(s, viewWeek)) timeKeySet.add(`${s.start_time}-${s.end_time}`);
      });
    });
    const timeRows = Array.from(timeKeySet).sort();

    appEl.innerHTML = `
      <div class="card">
        <div class="row-between">
          <h2>课程表（第 ${viewWeek} 周）</h2>
          <div class="row">
            <button class="btn" id="wk-prev">上一周</button>
            <button class="btn" id="wk-next">下一周</button>
            <label class="btn btn-primary" style="cursor:pointer;">
              上传课程表截图
              <input type="file" id="sched-file" accept=".png,.jpg,.jpeg,.webp,.heic" style="display:none;" />
            </label>
            <button class="btn" id="open-draft-btn">表格批量导入</button>
            <button class="btn" id="add-course-btn">手动添加课程</button>
          </div>
        </div>
        ${!settings.semester_start ? `<p class="muted">提示：尚未设置「学期第一周日期」，请前往 <a href="#/settings">设置</a> 填写以准确计算周次。</p>` : ""}
        ${screenshotPrompt ? `
          <div class="prompt-box">
            <div class="row-between">
              <div>
                <strong>截图已保存：</strong><span class="muted">${esc(screenshotPath)}</span>
                <div style="margin-top:4px;">${esc(screenshotPrompt)}</div>
              </div>
              <button class="btn btn-primary" id="copy-sched-prompt">复制给 Antigravity 的指令</button>
            </div>
          </div>
        ` : ""}

        <div id="draft-editor" style="display:${draftRows.length ? "block" : "none"};margin-top:12px;">
          <h3>批量导入草稿</h3>
          <table>
            <thead>
              <tr><th>课程名</th><th>教师</th><th>地点</th><th>星期(1-7)</th><th>开始</th><th>结束</th><th>周次</th><th></th></tr>
            </thead>
            <tbody>
              ${draftRows.map((r, i) => `
                <tr>
                  <td><input class="dr-in" data-i="${i}" data-k="name" value="${esc(r.name)}" style="width:120px;" /></td>
                  <td><input class="dr-in" data-i="${i}" data-k="teacher" value="${esc(r.teacher)}" style="width:80px;" /></td>
                  <td><input class="dr-in" data-i="${i}" data-k="location" value="${esc(r.location)}" style="width:90px;" /></td>
                  <td><input class="dr-in" data-i="${i}" data-k="weekday" type="number" min="1" max="7" value="${r.weekday}" style="width:55px;" /></td>
                  <td><input class="dr-in" data-i="${i}" data-k="start_time" value="${esc(r.start_time)}" style="width:72px;" /></td>
                  <td><input class="dr-in" data-i="${i}" data-k="end_time" value="${esc(r.end_time)}" style="width:72px;" /></td>
                  <td><input class="dr-in" data-i="${i}" data-k="weeks_text" value="${esc(r.weeks_text)}" style="width:90px;" /></td>
                  <td><button class="btn btn-sm btn-danger dr-del" data-i="${i}">删</button></td>
                </tr>
              `).join("")}
            </tbody>
          </table>
          <div class="row" style="margin-top:10px;">
            <button class="btn" id="dr-add-row">+ 增加一行</button>
            <select id="dr-mode">
              <option value="merge">合并导入（保留现有课程）</option>
              <option value="replace">替换导入（清空现有课程）</option>
            </select>
            <button class="btn btn-primary" id="dr-submit">确认导入</button>
            <button class="btn" id="dr-close">收起</button>
          </div>
        </div>

        <div id="add-course-box" style="display:none;margin-top:12px;padding-top:12px;border-top:1px solid var(--border);">
          <h3>添加课程</h3>
          <div class="grid-2">
            <div class="form-field"><label>课程名称</label><input id="nc-name" /></div>
            <div class="form-field"><label>教师</label><input id="nc-teacher" /></div>
            <div class="form-field"><label>默认地点</label><input id="nc-loc" /></div>
            <div class="form-field"><label>颜色</label><input id="nc-color" type="color" value="#3b82f6" /></div>
          </div>
          <div class="row">
            <button class="btn btn-primary" id="nc-save">保存课程</button>
            <button class="btn" id="nc-cancel">取消</button>
          </div>
        </div>
      </div>

      <div class="card">
        <h3>本周课表网格</h3>
        ${timeRows.length === 0 ? `<p class="muted">第 ${viewWeek} 周暂无排课。</p>` : `
          <div class="schedule-grid">
            <div class="sg-head">时间</div>
            ${[1, 2, 3, 4, 5, 6, 7].map((d) => `<div class="sg-head">${WEEKDAYS[d]}</div>`).join("")}
            ${timeRows.map((tr) => {
              const [st, et] = tr.split("-");
              return `
                <div class="sg-time">${st}<br/>~<br/>${et}</div>
                ${[1, 2, 3, 4, 5, 6, 7].map((d) => {
                  const hits = [];
                  courses.forEach((c) => {
                    c.slots.forEach((s) => {
                      if (s.weekday === d && `${s.start_time}-${s.end_time}` === tr && slotVisibleInWeek(s, viewWeek)) {
                        hits.push({ c, s });
                      }
                    });
                  });
                  return `<div class="sg-cell">
                    ${hits.map(({ c, s }) => `
                      <a class="sg-chip" href="#/course/${c.id}" style="background:${esc(c.color || "#3b82f6")};">
                        ${esc(c.name)}
                        <small>${esc(s.location || c.location || "")} ${s.weeks_text ? `(${esc(s.weeks_text)})` : ""}</small>
                      </a>
                    `).join("")}
                  </div>`;
                }).join("")}
              `;
            }).join("")}
          </div>
        `}
      </div>

      <div class="card">
        <h3>全部课程列表 (${courses.length})</h3>
        ${courses.length === 0 ? `<p class="muted">暂无课程。</p>` : courses.map((c) => `
          <div style="border:1px solid var(--border);border-radius:8px;padding:12px;margin-bottom:10px;">
            <div class="row-between">
              <div>
                <span style="display:inline-block;width:10px;height:10px;border-radius:50%;background:${esc(c.color)};margin-right:6px;"></span>
                <a href="#/course/${c.id}" style="font-weight:600;font-size:15px;">${esc(c.name)}</a>
                <span class="muted" style="margin-left:8px;">${esc(c.teacher)} ${c.location ? "· " + esc(c.location) : ""}</span>
              </div>
              <div class="row">
                <button class="btn btn-sm add-slot-btn" data-cid="${c.id}">+ 添加时间段</button>
                <button class="btn btn-sm btn-danger del-course-btn" data-cid="${c.id}">删除课程</button>
              </div>
            </div>
            <div style="margin-top:8px;">
              ${c.slots.map((s) => `
                <div class="row" style="font-size:13px;margin:4px 0;">
                  <span>${WEEKDAYS[s.weekday]} ${esc(s.start_time)}-${esc(s.end_time)}</span>
                  <span class="muted">${s.weeks_text ? `[${esc(s.weeks_text)}]` : "[每周]"} ${esc(s.location)}</span>
                  <button class="btn btn-sm btn-danger del-slot-btn" data-sid="${s.id}">删除时段</button>
                </div>
              `).join("") || `<span class="muted">暂无上课时间段</span>`}
            </div>
            <div class="slot-form" id="slot-form-${c.id}" style="display:none;margin-top:8px;padding-top:8px;border-top:1px dashed var(--border);">
              <div class="row">
                <select class="sf-wd">
                  ${[1, 2, 3, 4, 5, 6, 7].map((d) => `<option value="${d}">${WEEKDAYS[d]}</option>`).join("")}
                </select>
                <input class="sf-st" type="time" value="08:00" />
                <input class="sf-et" type="time" value="09:40" />
                <input class="sf-wt" placeholder="周次如 1-16 或 1-16单" style="width:140px;" />
                <input class="sf-loc" placeholder="地点" style="width:110px;" />
                <button class="btn btn-sm btn-primary sf-save" data-cid="${c.id}">保存</button>
              </div>
            </div>
          </div>
        `).join("")}
      </div>
    `;

    document.getElementById("wk-prev").onclick = () => { if (viewWeek > 1) { viewWeek--; draw(); } };
    document.getElementById("wk-next").onclick = () => { viewWeek++; draw(); };
    if (document.getElementById("copy-sched-prompt")) {
      document.getElementById("copy-sched-prompt").onclick = () => copyText(screenshotPrompt);
    }

    document.getElementById("sched-file").onchange = async (e) => {
      const f = e.target.files[0];
      if (!f) return;
      const fd = new FormData();
      fd.append("file", f);
      try {
        const res = await api("/api/schedule/screenshot", { method: "POST", body: fd });
        screenshotPrompt = res.prompt;
        screenshotPath = res.path;
        toast("课程表截图已保存");
        draw();
      } catch (err) {
        toast(err.message);
      }
    };

    document.getElementById("open-draft-btn").onclick = () => {
      if (draftRows.length === 0) {
        draftRows.push({ name: "", teacher: "", location: "", weekday: 1, start_time: "08:00", end_time: "09:40", weeks_text: "1-16" });
      }
      draw();
    };
    document.getElementById("dr-add-row").onclick = () => {
      draftRows.push({ name: "", teacher: "", location: "", weekday: 1, start_time: "08:00", end_time: "09:40", weeks_text: "1-16" });
      draw();
    };
    document.getElementById("dr-close").onclick = () => { draftRows = []; draw(); };
    document.querySelectorAll(".dr-in").forEach((inp) => {
      inp.onchange = () => {
        const i = Number(inp.dataset.i);
        const k = inp.dataset.k;
        draftRows[i][k] = k === "weekday" ? Number(inp.value) : inp.value;
      };
    });
    document.querySelectorAll(".dr-del").forEach((btn) => {
      btn.onclick = () => { draftRows.splice(Number(btn.dataset.i), 1); draw(); };
    });
    document.getElementById("dr-submit").onclick = async () => {
      const mode = document.getElementById("dr-mode").value;
      const valid = draftRows.filter((r) => r.name.trim());
      if (valid.length === 0) return toast("请至少填写一行课程");
      await api("/api/schedule/import", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ mode, courses: valid }),
      });
      toast("课表导入成功");
      renderSchedule();
    };

    document.getElementById("add-course-btn").onclick = () => {
      document.getElementById("add-course-box").style.display = "block";
    };
    document.getElementById("nc-cancel").onclick = () => {
      document.getElementById("add-course-box").style.display = "none";
    };
    document.getElementById("nc-save").onclick = async () => {
      const name = document.getElementById("nc-name").value.trim();
      if (!name) return toast("请输入课程名称");
      await api("/api/courses", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name,
          teacher: document.getElementById("nc-teacher").value.trim(),
          location: document.getElementById("nc-loc").value.trim(),
          color: document.getElementById("nc-color").value,
        }),
      });
      toast("已添加课程");
      renderSchedule();
    };

    document.querySelectorAll(".add-slot-btn").forEach((b) => {
      b.onclick = () => {
        const el = document.getElementById(`slot-form-${b.dataset.cid}`);
        el.style.display = el.style.display === "none" ? "block" : "none";
      };
    });
    document.querySelectorAll(".sf-save").forEach((b) => {
      b.onclick = async () => {
        const box = document.getElementById(`slot-form-${b.dataset.cid}`);
        await api(`/api/courses/${b.dataset.cid}/slots`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            weekday: Number(box.querySelector(".sf-wd").value),
            start_time: box.querySelector(".sf-st").value,
            end_time: box.querySelector(".sf-et").value,
            weeks_text: box.querySelector(".sf-wt").value.trim(),
            location: box.querySelector(".sf-loc").value.trim(),
          }),
        });
        toast("时间段已添加");
        renderSchedule();
      };
    });
    document.querySelectorAll(".del-slot-btn").forEach((b) => {
      b.onclick = async () => {
        await api(`/api/slots/${b.dataset.sid}`, { method: "DELETE" });
        toast("时间段已删除");
        renderSchedule();
      };
    });
    document.querySelectorAll(".del-course-btn").forEach((b) => {
      b.onclick = async () => {
        if (!confirm("确定删除这门课程及其时间段、任务和资料吗？")) return;
        await api(`/api/courses/${b.dataset.cid}`, { method: "DELETE" });
        toast("课程已删除");
        renderSchedule();
      };
    });
  }

  draw();
}

// ==================== Recordings ====================
async function renderRecordings() {
  setActiveNav("recordings");
  stopPoll();
  const appEl = document.getElementById("app");
  appEl.innerHTML = `<div class="card">加载中...</div>`;

  let [lectures, courses] = await Promise.all([api("/api/lectures"), api("/api/courses")]);

  function prepStatusHtml(l) {
    const segs = l.audio_segments || [];
    if (l.audio_prep_status === "done") {
      return `<span class="badge badge-ok">已切片 ${segs.length} 段</span>`;
    }
    if (l.audio_prep_status === "running") return `<span class="badge badge-info">切片中</span>`;
    if (l.audio_prep_status === "error") {
      return `<span class="badge badge-danger" title="${esc(l.audio_prep_error)}">切片失败</span>`;
    }
    return `<span class="badge">待切片</span>`;
  }

  function tStatusHtml(l) {
    if (l.transcript_status === "done") return `<span class="badge badge-ok">已转写</span>`;
    if (l.transcript_status === "queued") return `<span class="badge badge-info">排队中</span>`;
    if (l.transcript_status === "running") {
      const pct = Math.round((l.transcript_progress || 0) * 100);
      return `<span class="badge badge-info">转写中 ${pct}%</span> <span class="progress-bar"><span style="width:${pct}%"></span></span>`;
    }
    if (l.transcript_status === "error") {
      return `<span class="badge badge-danger" title="${esc(l.transcript_error)}">转写失败</span>`;
    }
    return `<span class="badge">未转写(可选)</span>`;
  }

  function aStatusHtml(l) {
    if (l.analysis_status === "done") return `<span class="badge badge-ok">已分析</span>`;
    return `<span class="badge badge-warn">待 Antigravity 分析</span>`;
  }

  function draw() {
    appEl.innerHTML = `
      <div class="card">
        <div class="row-between">
          <h2>课堂录音管理</h2>
          <button class="btn btn-primary" id="copy-all-pending">复制：分析所有待处理课次</button>
        </div>
        <div class="dropzone" id="rec-dropzone" style="margin-top:12px;">
          <div><strong>拖拽多个录音文件到这里</strong>，或点击选择文件（支持 m4a / mp3 / wav / aac / ogg）</div>
          <div class="muted" style="margin-top:4px;">系统将自动识别录音开始时间、匹配课程，并快速压缩切片供 Antigravity (Gemini) 直接听录音分析</div>
          <input type="file" id="rec-file-input" multiple accept="audio/*" style="display:none;" />
        </div>
      </div>

      <div class="card">
        ${lectures.length === 0 ? `<p class="muted">还没有导入任何录音。</p>` : `
          <table>
            <thead>
              <tr>
                <th>录音 / 课次</th>
                <th>开始时间 & 来源</th>
                <th>时长</th>
                <th>所属课程</th>
                <th>音频预处理</th>
                <th>分析状态</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              ${lectures.map((l) => `
                <tr>
                  <td>
                    <a href="#/lecture/${l.id}"><strong>${esc(l.title || l.original_name)}</strong></a>
                    <div class="muted">${esc(l.original_name)}</div>
                    ${l.audio_prep_error ? `<div class="muted" style="color:var(--danger);">${esc(l.audio_prep_error)}</div>` : ""}
                    ${l.transcript_error ? `<div class="muted" style="color:var(--danger);">${esc(l.transcript_error)}</div>` : ""}
                  </td>
                  <td>
                    <input type="datetime-local" class="lec-time-in" data-id="${l.id}" value="${l.start_at ? esc(l.start_at.slice(0, 16)) : ""}" />
                    <div><span class="badge">${SOURCE_LABELS[l.start_source] || "未识别"}</span></div>
                  </td>
                  <td>${fmtDuration(l.duration_sec)}</td>
                  <td>
                    <select class="lec-course-sel" data-id="${l.id}">
                      <option value="">-- 未匹配 --</option>
                      ${courses.map((c) => `<option value="${c.id}" ${l.course_id === c.id ? "selected" : ""}>${esc(c.name)}</option>`).join("")}
                    </select>
                  </td>
                  <td>
                    <div>${prepStatusHtml(l)}</div>
                    <div style="margin-top:4px;">${tStatusHtml(l)}</div>
                  </td>
                  <td>${aStatusHtml(l)}</td>
                  <td>
                    <div class="row" style="gap:6px;">
                      <button class="btn btn-sm btn-primary lec-prompt-btn" data-id="${l.id}">复制分析指令</button>
                      <button class="btn btn-sm lec-transcribe-btn" data-id="${l.id}">本地转写</button>
                      <button class="btn btn-sm btn-danger lec-del-btn" data-id="${l.id}">删除</button>
                    </div>
                  </td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        `}
      </div>
    `;

    const dz = document.getElementById("rec-dropzone");
    const fi = document.getElementById("rec-file-input");
    dz.onclick = () => fi.click();
    dz.ondragover = (e) => { e.preventDefault(); dz.classList.add("dragover"); };
    dz.ondragleave = () => dz.classList.remove("dragover");
    dz.ondrop = (e) => {
      e.preventDefault();
      dz.classList.remove("dragover");
      if (e.dataTransfer.files.length) uploadFiles(e.dataTransfer.files);
    };
    fi.onchange = () => {
      if (fi.files.length) uploadFiles(fi.files);
    };

    document.getElementById("copy-all-pending").onclick = async () => {
      const res = await api("/api/prompts?kind=pending");
      copyText(res.prompt);
    };

    document.querySelectorAll(".lec-course-sel").forEach((sel) => {
      sel.onchange = async () => {
        const cid = sel.value ? Number(sel.value) : null;
        await api(`/api/lectures/${sel.dataset.id}`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ course_id: cid }),
        });
        toast("课程归属已更新");
      };
    });

    document.querySelectorAll(".lec-time-in").forEach((inp) => {
      inp.onchange = async () => {
        const val = inp.value ? inp.value + ":00" : "";
        await api(`/api/lectures/${inp.dataset.id}`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ start_at: val }),
        });
        toast("开始时间已更新并重新匹配课程");
        lectures = await api("/api/lectures");
        draw();
      };
    });

    document.querySelectorAll(".lec-transcribe-btn").forEach((btn) => {
      btn.onclick = async () => {
        await api(`/api/lectures/${btn.dataset.id}/transcribe`, { method: "POST" });
        toast("已加入转写队列");
        lectures = await api("/api/lectures");
        draw();
        ensurePolling();
      };
    });

    document.querySelectorAll(".lec-prompt-btn").forEach((btn) => {
      btn.onclick = async () => {
        const res = await api(`/api/prompts?lecture_id=${btn.dataset.id}`);
        copyText(res.prompt);
      };
    });

    document.querySelectorAll(".lec-del-btn").forEach((btn) => {
      btn.onclick = async () => {
        if (!confirm("确定删除该录音记录？")) return;
        await api(`/api/lectures/${btn.dataset.id}`, { method: "DELETE" });
        toast("已删除");
        lectures = await api("/api/lectures");
        draw();
      };
    });
  }

  async function uploadFiles(fileList) {
    const fd = new FormData();
    for (const f of fileList) {
      fd.append("files", f);
      fd.append("last_modified_ms", String(f.lastModified || ""));
    }
    toast(`正在上传 ${fileList.length} 个文件...`);
    try {
      await api("/api/lectures/upload", { method: "POST", body: fd });
      toast("上传完成");
      lectures = await api("/api/lectures");
      draw();
      ensurePolling();
    } catch (err) {
      toast(err.message);
    }
  }

  function ensurePolling() {
    const active = lectures.some((l) => l.transcript_status === "queued" || l.transcript_status === "running");
    if (active && !pollTimer) {
      pollTimer = setInterval(async () => {
        if (!location.hash.startsWith("#/recordings")) {
          stopPoll();
          return;
        }
        lectures = await api("/api/lectures");
        draw();
        if (!lectures.some((l) => l.transcript_status === "queued" || l.transcript_status === "running")) {
          stopPoll();
        }
      }, 3000);
    }
  }

  draw();
  ensurePolling();
}

// ==================== Course Detail ====================
async function renderCourse(courseId) {
  setActiveNav("");
  const appEl = document.getElementById("app");
  appEl.innerHTML = `<div class="card">加载中...</div>`;

  const [course, lectures, tasks] = await Promise.all([
    api(`/api/courses/${courseId}`),
    api(`/api/lectures?course_id=${courseId}`),
    api(`/api/tasks?course_id=${courseId}&include_done=1`),
  ]);

  const gradingColors = ["#2563eb", "#10b981", "#f59e0b", "#8b5cf6", "#ec4899", "#06b6d4"];
  const exam = course.exam_info || {};

  appEl.innerHTML = `
    <div class="card">
      <div class="row-between">
        <div>
          <h2>${esc(course.name)}</h2>
          <div class="muted">教师：${esc(course.teacher || "-")} · 地点：${esc(course.location || "-")}</div>
        </div>
        <div class="row">
          <button class="btn btn-primary" id="course-prompt-btn">复制资料分析指令</button>
          <a class="btn" href="#/schedule">返回课表</a>
        </div>
      </div>
    </div>

    <div class="grid-2">
      <div class="card">
        <h3>成绩构成</h3>
        ${course.grading && course.grading.length ? `
          <div class="grading-bar">
            ${course.grading.map((g, idx) => {
              const w = Number(g.weight_percent || 0);
              return `<div title="${esc(g.component)} ${w}%" style="width:${Math.max(w, 2)}%;background:${gradingColors[idx % gradingColors.length]};"></div>`;
            }).join("")}
          </div>
          <table>
            <thead><tr><th>考核项</th><th>占比</th><th>说明</th></tr></thead>
            <tbody>
              ${course.grading.map((g) => `
                <tr>
                  <td>${esc(g.component)}</td>
                  <td>${g.weight_percent != null ? `${g.weight_percent}%` : "-"}</td>
                  <td class="muted">${esc(g.notes || "")}</td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        ` : `<p class="muted">暂未提取到成绩构成信息。</p>`}
      </div>

      <div class="card">
        <h3>考试 / 考核标准</h3>
        ${(exam.format || exam.time || exam.scope || exam.notes) ? `
          <table>
            <tbody>
              <tr><th>考核形式</th><td>${esc(exam.format || "-")}</td></tr>
              <tr><th>时间</th><td>${esc(exam.time || "-")}</td></tr>
              <tr><th>考试范围</th><td>${esc(exam.scope || "-")}</td></tr>
              <tr><th>补充说明</th><td>${esc(exam.notes || "-")}</td></tr>
            </tbody>
          </table>
        ` : `<p class="muted">暂未提取到考试信息。</p>`}
      </div>
    </div>

    ${course.materials_summary_md ? `
      <div class="card">
        <h3>课程资料总结</h3>
        ${renderMarkdown(course.materials_summary_md)}
      </div>
    ` : ""}

    <div class="card">
      <div class="row-between">
        <h3>课程级资料（大纲 / PPT / PDF / 图片）</h3>
        <label class="btn" style="cursor:pointer;">
          上传课程资料
          <input type="file" id="course-mat-in" accept=".png,.jpg,.jpeg,.webp,.heic,.pptx,.pdf" style="display:none;" />
        </label>
      </div>
      ${course.materials.length === 0 ? `<p class="muted">暂无课程资料。</p>` : `
        <table>
          <thead><tr><th>文件名</th><th>类型</th><th>操作</th></tr></thead>
          <tbody>
            ${course.materials.map((m) => `
              <tr>
                <td><a href="/api/materials/${m.id}/file" target="_blank">${esc(m.original_name)}</a></td>
                <td><span class="badge">${esc(m.kind)}</span></td>
                <td><button class="btn btn-sm btn-danger mat-del-btn" data-id="${m.id}">删除</button></td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      `}
    </div>

    <div class="card">
      <h3>本课程任务 (${tasks.length})</h3>
      ${tasks.length === 0 ? `<p class="muted">暂无任务。</p>` : `
        <table>
          <thead><tr><th>任务</th><th>类型</th><th>截止时间</th><th>状态</th></tr></thead>
          <tbody>
            ${tasks.map((t) => `
              <tr>
                <td><strong>${esc(t.title)}</strong><div class="muted">${esc(t.description)}</div></td>
                <td>${KIND_LABELS[t.kind] || esc(t.kind)}</td>
                <td>${esc(t.due_at ? t.due_at.replace("T", " ") : (t.due_text || "-"))}</td>
                <td>${countdownBadge(t.due_at, t.done)}</td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      `}
    </div>

    <div class="card">
      <h3>课次记录 (${lectures.length})</h3>
      ${lectures.length === 0 ? `<p class="muted">暂无匹配的录音课次。</p>` : `
        <table>
          <thead><tr><th>标题</th><th>时间</th><th>转写</th><th>分析</th></tr></thead>
          <tbody>
            ${lectures.map((l) => `
              <tr>
                <td><a href="#/lecture/${l.id}">${esc(l.title || l.original_name)}</a></td>
                <td>${esc((l.start_at || "").replace("T", " "))}</td>
                <td><span class="badge">${esc(l.transcript_status)}</span></td>
                <td><span class="badge ${l.analysis_status === "done" ? "badge-ok" : "badge-warn"}">${l.analysis_status === "done" ? "已分析" : "待分析"}</span></td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      `}
    </div>
  `;

  document.getElementById("course-prompt-btn").onclick = async () => {
    const res = await api(`/api/prompts?course_id=${courseId}`);
    copyText(res.prompt);
  };
  document.getElementById("course-mat-in").onchange = async (e) => {
    const f = e.target.files[0];
    if (!f) return;
    const fd = new FormData();
    fd.append("file", f);
    fd.append("course_id", String(courseId));
    await api("/api/materials", { method: "POST", body: fd });
    toast("资料已上传并提取内容");
    renderCourse(courseId);
  };
  document.querySelectorAll(".mat-del-btn").forEach((b) => {
    b.onclick = async () => {
      await api(`/api/materials/${b.dataset.id}`, { method: "DELETE" });
      toast("资料已删除");
      renderCourse(courseId);
    };
  });
}

// ==================== Lecture Detail ====================
async function renderLecture(lectureId) {
  setActiveNav("");
  const appEl = document.getElementById("app");
  appEl.innerHTML = `<div class="card">加载中...</div>`;

  const [lec, courses] = await Promise.all([
    api(`/api/lectures/${lectureId}`),
    api("/api/courses"),
  ]);

  appEl.innerHTML = `
    <div class="card">
      <div class="row-between">
        <div>
          <h2>${esc(lec.title || lec.original_name)}</h2>
          <div class="muted">原文件：${esc(lec.original_name)} · 时长：${fmtDuration(lec.duration_sec)} · 状态：${lec.analysis_status === "done" ? "已分析" : "待分析"}</div>
        </div>
        <div class="row">
          <button class="btn" id="lec-prepare-audio">重新切片</button>
          <button class="btn" id="lec-retranscribe">本地转写(可选)</button>
          <button class="btn btn-primary" id="lec-copy-prompt">复制给 Antigravity 的分析指令</button>
        </div>
      </div>

      <div style="margin-top:14px;">
        <audio controls src="/api/lectures/${lec.id}/audio" style="width:100%;"></audio>
      </div>

      <div style="margin-top:10px;">
        <span class="muted">音频切片：</span>
        ${(lec.audio_segments && lec.audio_segments.length)
          ? lec.audio_segments.map((s) => `<span class="badge badge-info" style="margin-right:4px;">第 ${s.index} 段 (${esc(s.label)})</span>`).join("")
          : `<span class="badge">尚未切片</span>`}
      </div>

      <div class="grid-2" style="margin-top:14px;">
        <div class="form-field"><label>课次标题</label><input id="ld-title" value="${esc(lec.title)}" /></div>
        <div class="form-field"><label>所属课程</label>
          <select id="ld-course">
            <option value="">-- 未匹配 --</option>
            ${courses.map((c) => `<option value="${c.id}" ${lec.course_id === c.id ? "selected" : ""}>${esc(c.name)}</option>`).join("")}
          </select>
        </div>
        <div class="form-field"><label>上课开始时间</label><input id="ld-start" type="datetime-local" value="${lec.start_at ? esc(lec.start_at.slice(0, 16)) : ""}" /></div>
      </div>
      <button class="btn" id="ld-save-meta">保存基本信息</button>
    </div>

    ${lec.transcript_error ? `<div class="error-box">转写错误：\n${esc(lec.transcript_error)}</div>` : ""}

    ${lec.analysis_status !== "done" ? `
      <div class="prompt-box">
        本课次尚未由 Antigravity 分析。可直接点击右上角「复制给 Antigravity 的分析指令」，粘贴到 Antigravity (Gemini) 对话中直接听录音并生成总结、提取作业与考核标准。
      </div>
    ` : ""}

    <div class="card">
      <h3>课程总结</h3>
      ${renderMarkdown(lec.summary_md)}
      ${lec.key_points && lec.key_points.length ? `
        <h3 style="margin-top:16px;">核心要点</h3>
        <ul>${lec.key_points.map((p) => `<li>${esc(p)}</li>`).join("")}</ul>
      ` : ""}
      ${lec.announcements && lec.announcements.length ? `
        <h3 style="margin-top:16px;">课堂通知</h3>
        <ul>${lec.announcements.map((a) => `<li>${esc(a)}</li>`).join("")}</ul>
      ` : ""}
    </div>

    <div class="card">
      <h3>本节提取的任务 (${lec.tasks.length})</h3>
      ${lec.tasks.length === 0 ? `<p class="muted">暂无本节关联的任务。</p>` : `
        <table>
          <thead><tr><th>任务</th><th>截止时间</th><th>依据原文</th><th>置信度</th></tr></thead>
          <tbody>
            ${lec.tasks.map((t) => `
              <tr>
                <td><strong>${esc(t.title)}</strong><div class="muted">${esc(t.description)}</div></td>
                <td>${esc(t.due_at ? t.due_at.replace("T", " ") : (t.due_text || "-"))}</td>
                <td class="muted">${esc(t.evidence || "-")}</td>
                <td>${Math.round((t.confidence || 0) * 100)}%</td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      `}
    </div>

    <div class="card">
      <div class="row-between">
        <h3>本节补充资料（板书照片 / PPT / PDF）</h3>
        ${lec.course_id ? `
          <label class="btn" style="cursor:pointer;">
            上传本节资料
            <input type="file" id="lec-mat-in" accept=".png,.jpg,.jpeg,.webp,.heic,.pptx,.pdf" style="display:none;" />
          </label>
        ` : `<span class="muted">请先将本课次归属到一门课程后再上传资料</span>`}
      </div>
      ${lec.materials.length === 0 ? `<p class="muted">暂无本节资料。</p>` : `
        <ul>
          ${lec.materials.map((m) => `
            <li style="margin:6px 0;">
              <a href="/api/materials/${m.id}/file" target="_blank">${esc(m.original_name)}</a>
              <span class="badge">${esc(m.kind)}</span>
              <button class="btn btn-sm btn-danger lmat-del" data-id="${m.id}">删除</button>
            </li>
          `).join("")}
        </ul>
      `}
    </div>

    <div class="card">
      <details>
        <summary style="cursor:pointer;font-weight:600;">可选本地转写稿 (${esc(lec.transcript_status)})</summary>
        <pre style="white-space:pre-wrap;margin-top:12px;font-family:inherit;font-size:13px;">${esc(lec.transcript_text || "未运行本地转写（Gemini 直听模式下无需转写即可分析）")}</pre>
      </details>
    </div>
  `;

  document.getElementById("lec-prepare-audio").onclick = async () => {
    await api(`/api/lectures/${lectureId}/prepare-audio`, { method: "POST" });
    toast("已完成音频压缩切片");
    renderLecture(lectureId);
  };
  document.getElementById("lec-retranscribe").onclick = async () => {
    await api(`/api/lectures/${lectureId}/transcribe`, { method: "POST" });
    toast("已提交重新转写任务");
    renderLecture(lectureId);
  };
  document.getElementById("lec-copy-prompt").onclick = async () => {
    const res = await api(`/api/prompts?lecture_id=${lectureId}`);
    copyText(res.prompt);
  };
  document.getElementById("ld-save-meta").onclick = async () => {
    const cidVal = document.getElementById("ld-course").value;
    const saVal = document.getElementById("ld-start").value;
    await api(`/api/lectures/${lectureId}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        title: document.getElementById("ld-title").value.trim(),
        course_id: cidVal ? Number(cidVal) : null,
        start_at: saVal ? saVal + ":00" : "",
      }),
    });
    toast("已保存课次信息");
    renderLecture(lectureId);
  };
  if (document.getElementById("lec-mat-in")) {
    document.getElementById("lec-mat-in").onchange = async (e) => {
      const f = e.target.files[0];
      if (!f) return;
      const fd = new FormData();
      fd.append("file", f);
      fd.append("course_id", String(lec.course_id));
      fd.append("lecture_id", String(lectureId));
      await api("/api/materials", { method: "POST", body: fd });
      toast("本节资料已上传");
      renderLecture(lectureId);
    };
  }
  document.querySelectorAll(".lmat-del").forEach((b) => {
    b.onclick = async () => {
      await api(`/api/materials/${b.dataset.id}`, { method: "DELETE" });
      toast("资料已删除");
      renderLecture(lectureId);
    };
  });
}

// ==================== Settings ====================
async function renderSettings() {
  setActiveNav("settings");
  const appEl = document.getElementById("app");
  const settings = await api("/api/settings");
  const presetModels = ["small", "medium", "large-v3-turbo"];
  const isPreset = presetModels.includes(settings.whisper_model);

  appEl.innerHTML = `
    <div class="card">
      <h2>系统设置</h2>
      <div class="grid-2">
        <div class="form-field">
          <label>分析方式</label>
          <select id="st-amode">
            <option value="audio" ${(settings.analysis_mode || "audio") === "audio" ? "selected" : ""}>Gemini 直听音频切片（默认，推荐，无需等转写）</option>
            <option value="transcript" ${settings.analysis_mode === "transcript" ? "selected" : ""}>先本地 Whisper 转写为文字再分析</option>
          </select>
        </div>
        <div class="form-field">
          <label>音频切片时长（分钟）</label>
          <input id="st-segmin" type="number" min="1" max="60" value="${settings.segment_minutes ?? 15}" />
        </div>
        <div class="form-field">
          <label>学期第一周所在日期</label>
          <input id="st-sem" type="date" value="${esc(settings.semester_start || "")}" />
          <span class="muted">填第 1 周任意一天即可，程序会自动对齐到该周周一</span>
        </div>
        <div class="form-field">
          <label>匹配时间容差（分钟）</label>
          <input id="st-tol" type="number" min="0" max="120" value="${settings.match_tolerance_min ?? 15}" />
        </div>
      </div>

      <h3 style="margin-top:16px;">本地 Whisper 转写设置（可选）</h3>
      <div class="grid-2">
        <div class="form-field">
          <label>本地转写模型 (faster-whisper)</label>
          <select id="st-wmodel-sel">
            <option value="small" ${settings.whisper_model === "small" ? "selected" : ""}>small（默认，CPU 可流畅运行）</option>
            <option value="medium" ${settings.whisper_model === "medium" ? "selected" : ""}>medium（更准，较慢）</option>
            <option value="large-v3-turbo" ${settings.whisper_model === "large-v3-turbo" ? "selected" : ""}>large-v3-turbo（最准，约 1.6GB，建议 GPU）</option>
            <option value="__custom__" ${!isPreset ? "selected" : ""}>自定义模型名</option>
          </select>
          <input id="st-wmodel-custom" placeholder="自定义模型名或本地路径" value="${!isPreset ? esc(settings.whisper_model) : ""}" style="display:${!isPreset ? "block" : "none"};margin-top:6px;" />
        </div>
        <div class="form-field">
          <label>转写计算设备</label>
          <select id="st-wdev">
            <option value="auto" ${settings.whisper_device === "auto" ? "selected" : ""}>auto（优先 CUDA，失败自动回退 CPU）</option>
            <option value="cuda" ${settings.whisper_device === "cuda" ? "selected" : ""}>cuda（仅 GPU）</option>
            <option value="cpu" ${settings.whisper_device === "cpu" ? "selected" : ""}>cpu（int8）</option>
          </select>
        </div>
        <div class="form-field">
          <label>HuggingFace 镜像地址 (HF_ENDPOINT)</label>
          <input id="st-hf" placeholder="国内可填 https://hf-mirror.com" value="${esc(settings.hf_endpoint || "")}" />
        </div>
        <div class="form-field">
          <label>上传后自动运行本地转写</label>
          <label class="row"><input type="checkbox" id="st-auto" ${settings.auto_transcribe ? "checked" : ""} /> 上传录音后额外排队跑 Whisper 转写（直听模式下可关闭）</label>
        </div>
      </div>

      <h3 style="margin-top:18px;">作息节次时间表</h3>
      <table>
        <thead><tr><th>节次</th><th>开始时间</th><th>结束时间</th></tr></thead>
        <tbody>
          ${(settings.period_times || []).map((p, i) => `
            <tr>
              <td>第 ${p.index} 节</td>
              <td><input class="pt-st" data-i="${i}" type="time" value="${esc(p.start)}" /></td>
              <td><input class="pt-et" data-i="${i}" type="time" value="${esc(p.end)}" /></td>
            </tr>
          `).join("")}
        </tbody>
      </table>

      <div class="row" style="margin-top:16px;">
        <button class="btn btn-primary" id="st-save">保存设置</button>
      </div>
    </div>
  `;

  document.getElementById("st-wmodel-sel").onchange = (e) => {
    document.getElementById("st-wmodel-custom").style.display = e.target.value === "__custom__" ? "block" : "none";
  };

  document.getElementById("st-save").onclick = async () => {
    const sel = document.getElementById("st-wmodel-sel").value;
    const whisperModel = sel === "__custom__"
      ? document.getElementById("st-wmodel-custom").value.trim() || "small"
      : sel;

    const periods = (settings.period_times || []).map((p, i) => ({
      index: p.index,
      start: document.querySelector(`.pt-st[data-i="${i}"]`).value,
      end: document.querySelector(`.pt-et[data-i="${i}"]`).value,
    }));

    await api("/api/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        analysis_mode: document.getElementById("st-amode").value,
        segment_minutes: Number(document.getElementById("st-segmin").value || 15),
        semester_start: document.getElementById("st-sem").value || null,
        match_tolerance_min: Number(document.getElementById("st-tol").value || 15),
        whisper_model: whisperModel,
        whisper_device: document.getElementById("st-wdev").value,
        hf_endpoint: document.getElementById("st-hf").value.trim(),
        auto_transcribe: document.getElementById("st-auto").checked,
        period_times: periods,
      }),
    });
    toast("设置已保存");
  };
}

// ==================== Router ====================
async function router() {
  stopPoll();
  const hash = location.hash || "#/dashboard";
  try {
    if (hash.startsWith("#/schedule")) return await renderSchedule();
    if (hash.startsWith("#/recordings")) return await renderRecordings();
    if (hash.startsWith("#/settings")) return await renderSettings();
    if (hash.startsWith("#/course/")) {
      const cid = Number(hash.split("/")[2]);
      return await renderCourse(cid);
    }
    if (hash.startsWith("#/lecture/")) {
      const lid = Number(hash.split("/")[2]);
      return await renderLecture(lid);
    }
    return await renderDashboard();
  } catch (err) {
    document.getElementById("app").innerHTML = `<div class="error-box">页面加载失败：${esc(err.message)}</div>`;
  }
}

window.addEventListener("hashchange", router);
window.addEventListener("DOMContentLoaded", router);
