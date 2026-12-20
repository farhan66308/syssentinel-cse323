"""report.py - export the session (problems, fixes, deadlock scans) as one HTML file."""
import html
import platform
import time

import psutil

MB = 1024 * 1024


def write_report(path, mon, engine, fix_log, scans):
    e = html.escape
    s = mon.sys_hist[-1] if mon.sys_hist else {}
    cpu_hist = [h["cpu"] for h in mon.sys_hist]
    mem_hist = [h["mem_percent"] for h in mon.sys_hist]
    rows_inc = "".join(
        "<tr><td>%s</td><td class='%s'>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>"
        % (time.strftime("%H:%M:%S", time.localtime(i.first_seen)), i.severity, i.severity, i.kind,
           e("%s (%s)" % (i.name, i.pid)), e(i.summary), "active" if i.active else "resolved")
        for i in engine.history)
    rows_fix = "".join(
        "<tr><td>%s</td><td>%s</td><td>%s</td><td class='%s'>%s</td><td><code>%s</code></td><td>%s</td></tr>"
        % (time.strftime("%H:%M:%S", time.localtime(f.t)), e(f.action), e(f.target), "ok" if f.ok else "critical",
           e(f.message), e(", ".join(f.syscalls)), getattr(f, "by", "user"))
        for f in fix_log)
    rows_scan = "".join(
        "<tr><td>%d</td><td>%d</td><td>%d</td><td>%s</td><td>%.1f ms</td></tr>"
        % (r["pid"], len(r["threads"]), len(r["blocked"]),
           e(" | ".join(" → ".join("T%d" % t for t in c + [c[0]]) for c in r["cycles"])) or "none", r["ms"])
        for r in scans)

    def spark(vals, color):
        if len(vals) < 2:
            return ""
        w, h = 600, 80
        pts = " ".join("%.1f,%.1f" % (i * w / (len(vals) - 1), h - v / 100 * h) for i, v in enumerate(vals))
        return "<svg width='%d' height='%d' style='background:#f6f7f9'><polyline fill='none' stroke='%s' stroke-width='2' points='%s'/></svg>" % (w, h, color, pts)

    doc = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>SysSentinel report</title>
<style>body{{font:14px/1.5 Segoe UI,sans-serif;max-width:1100px;margin:30px auto;color:#191919}}
h1{{color:#257de0}} table{{border-collapse:collapse;width:100%;margin:8px 0 24px}}
td,th{{border-bottom:1px solid #ddd;padding:6px 8px;text-align:left;vertical-align:top}} th{{background:#f2f4f7}}
.critical{{color:#c62828;font-weight:600}} .warning{{color:#b26a00;font-weight:600}} .ok{{color:#1b7f2a}}</style></head><body>
<h1>SysSentinel session report</h1>
<p>{e(platform.platform())} · {psutil.cpu_count()} logical CPUs · {psutil.virtual_memory().total / MB / 1024:.1f} GB RAM ·
generated {time.strftime('%Y-%m-%d %H:%M:%S')} · monitored for {int(time.time() - mon.start_time)} s</p>
<h2>Resource history</h2><p>CPU %</p>{spark(cpu_hist, '#257de0')}<p>RAM %</p>{spark(mem_hist, '#f47230')}
<h2>Problems detected ({len(engine.history)})</h2>
<table><tr><th>Time</th><th>Severity</th><th>Type</th><th>Process</th><th>Diagnosis</th><th>State</th></tr>{rows_inc}</table>
<h2>Fixes applied ({len(fix_log)})</h2>
<table><tr><th>Time</th><th>Action</th><th>Target</th><th>Measured effect</th><th>System calls</th><th>By</th></tr>{rows_fix}</table>
<h2>Deadlock scans ({len(scans)})</h2>
<table><tr><th>PID</th><th>Threads</th><th>Blocked</th><th>Wait cycles</th><th>Scan time</th></tr>{rows_scan}</table>
<p style="color:#666">Monitor cost at export: sample {s.get('sample_ms', 0):.0f} ms, SysSentinel CPU {s.get('self_cpu', 0):.1f}%.</p>
</body></html>"""
    with open(path, "w", encoding="utf-8") as f:
        f.write(doc)
