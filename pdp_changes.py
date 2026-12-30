"""data/pdp_changes.json + data/pdp_daily.json → docs/changes.html (개편 성과 기록)

첫 화면이나 상세를 바꾼 뒤 "그래서 나아졌나"를 매주 같은 기준으로 적어 두는 화면이다.

손으로 적는 것: 무엇을 언제 바꿨나, 비교할 기준 주, 겹친 행사, 메모.
자동으로 계산하는 것: 바꾼 날부터 7일씩 끊은 주별 숫자와 판정.

판정 기준은 숫자를 보기 전에 정해 둔 것만 쓴다(pdp_changes.json 의 rule).
주문÷세션이 기준 주보다 1.0%p 이상 달라야 '좋아짐/나빠짐'이고, 같은 판정이
2주 연속 나와야 확정이다. 주간 주문÷세션의 오차가 약 ±0.4%p(세션 4,500 기준)라
그보다 작은 차이는 우연과 구분되지 않는다.
"""
import os
from datetime import date, timedelta

import pdp_charts as G
import pdp_common as C

SRC = "data/pdp_daily.json"
CFG = "data/pdp_changes.json"
EVENTS = "data/pdp_events.json"
OUT = "docs"

CSS_CHANGES = """
.chg{border:1px solid #E3E9E8;border-left:5px solid #15776A;border-radius:8px;
 padding:16px 18px;margin:0 0 22px;background:#fff}
.chg.warn{border-left-color:#C77B2E}
.chg.bad{border-left-color:#C0392B}
.chg h3{margin:0 0 4px;font-size:16px}
.chg .meta{font-size:12px;color:#6B7876;margin:0 0 9px}
.chg .what{font-size:13px;color:#3D4C49;margin:0 0 12px;line-height:1.6;white-space:normal}
.chg .state{display:inline-block;font-size:12px;font-weight:650;border-radius:5px;
 padding:2px 8px;margin-left:8px;background:#EEF2F1;color:#3D4C49;vertical-align:middle}
.chg .state.good{background:#E3F2EA;color:#1F6B45}
.chg .state.badv{background:#FBE7E4;color:#9C2F22}
.chg h4{font-size:13px;margin:16px 0 6px;color:#3D4C49}
.chg ul{margin:6px 0 0;padding-left:19px;font-size:13px;color:#3D4C49;line-height:1.65}
.chg li{margin:3px 0;white-space:normal}
.diff{font-size:11px;color:#6B7876;margin-left:4px}
.diff.up{color:#1F6B45}.diff.down{color:#9C2F22}
tr.base td{background:#FBFCFC;color:#6B7876}
tr.part td{color:#9AA5A3;font-style:italic}
tr.ref td{color:#9AA5A3;border-bottom:1px dashed #DDE3E2}
.tag{font-size:10px;border-radius:4px;padding:1px 5px;margin-left:5px;
 background:#FBEEDF;color:#8A5A22;font-style:normal}
.v-good{color:#1F6B45;font-weight:650}.v-bad{color:#9C2F22;font-weight:650}
.v-same{color:#3D4C49;font-weight:650}
.focus{font-size:13px;background:#F1F5F4;border-radius:6px;padding:9px 12px;margin:10px 0 0;
 white-space:normal;line-height:1.6}
"""


def _d(s):
    return date.fromisoformat(s)


def _span(a, b):
    return [(a + timedelta(i)).isoformat() for i in range((b - a).days + 1)]


def _md(s):
    return "%d/%d" % (int(s[5:7]), int(s[8:10]))


def agg(days, dates, pids=None):
    """날짜 묶음을 합산한다. 평균을 다시 평균 내지 않도록 분자·분모를 따로 쌓는다."""
    o = dict(days=0, sessions=0, sess_sales=0, orders=0, net=0, exits=0, s00=0,
             m_sessions=0, m_exits=0, m_saw=0, m_opt=0, m_buy=0)
    for day in dates:
        rec = days.get(day)
        if not rec or not rec.get("products"):
            continue
        o["days"] += 1
        # 카페24 매출이 안 들어온 날은 주문÷세션 분모에서도 뺀다. 안 그러면
        # 수집이 끊긴 날이 '주문 0건'으로 읽혀 전환이 떨어진 것처럼 보인다.
        sales_ok = (rec.get("sources") or {}).get("cafe24") == "ok"
        for pid, p in rec["products"].items():
            if not str(pid).isdigit() or (pids and pid not in pids):
                continue
            dev = p.get("devices") or {}
            a, m = dev.get("_all") or {}, dev.get("mobile") or {}
            z = m.get("zone_clicks") or {}
            o["sessions"] += a.get("sessions", 0)
            o["exits"] += a.get("exit_events", 0)
            o["s00"] += a.get("exit_s00", 0)
            o["m_sessions"] += m.get("sessions", 0)
            o["m_exits"] += m.get("exit_events", 0)
            o["m_saw"] += m.get("sum_saw_cta", 0) or 0
            o["m_opt"] += z.get("옵션선택", 0)
            o["m_buy"] += z.get("바로구매", 0)
            if sales_ok:
                s = p.get("sales") or {}
                o["sess_sales"] += a.get("sessions", 0)
                o["orders"] += s.get("orders", 0) or 0
                o["net"] += s.get("net", 0) or 0
    r = lambda n, d: (n / d) if d else None
    o["cvr"] = r(o["orders"], o["sess_sales"])
    o["rps"] = r(o["net"], o["sess_sales"])
    o["s00r"] = r(o["s00"], o["exits"])
    o["saw"] = r(o["m_saw"], o["m_exits"])
    o["opt"] = r(o["m_opt"], o["m_sessions"])
    o["buy"] = r(o["m_buy"], o["m_sessions"])
    return o


def last_full_day(days):
    """마지막 날짜는 수집 당일이라 몇 시간치뿐이다. 그 전날까지만 '끝난 날'로 친다."""
    ds = sorted(d for d, rec in days.items() if rec.get("products"))
    return ds[-2] if len(ds) >= 2 else (ds[-1] if ds else None)


def weeks_after(start, last):
    """바꾼 날부터 7일씩. 마지막 덩어리는 덜 찼으면 (진행 중)으로 돌려준다."""
    out, a, end = [], _d(start), _d(last)
    while a <= end:
        b = a + timedelta(6)
        full = b <= end
        out.append((a.isoformat(), (b if full else end).isoformat(), full))
        a = b + timedelta(1)
    return out


def promo_hits(promos, a, b):
    hit = []
    for p in promos or []:
        ps, pe = p.get("start"), p.get("end")
        if ps and ps <= b and (pe is None or pe >= a):
            hit.append(p.get("label") or "행사")
    return hit


def judge(row, base, rule):
    if row["sess_sales"] < rule["min_sessions"]:
        return "표본 부족", "muted"
    if row["cvr"] is None or base["cvr"] is None:
        return "–", "muted"
    diff = (row["cvr"] - base["cvr"]) * 100
    if diff >= rule["cvr_pp"]:
        return "좋아짐", "v-good"
    if diff <= -rule["cvr_pp"]:
        return "나빠짐", "v-bad"
    return "같음", "v-same"


def _pct(v, base=None, good_up=True):
    if v is None:
        return '<span class="muted">–</span>'
    s = "%.1f%%" % (v * 100)
    if base is not None:
        d = (v - base) * 100
        cls = "" if abs(d) < 0.05 else ("up" if (d > 0) == good_up else "down")
        s += '<span class="diff %s">%+.1f</span>' % (cls, d)
    return s


def _won(v):
    return ("%s원" % f"{round(v):,}") if v is not None else '<span class="muted">–</span>'


def group_table(days, grp, base_rng, weeks, promos, rule, judged, ref_rng=None):
    pids = set(grp["products"]) if grp.get("products") else None
    base = agg(days, _span(_d(base_rng["start"]), _d(base_rng["end"])), pids)
    head = ('<tr><th>구간</th><th class="num">세션</th><th class="num">주문÷세션</th>'
            '<th class="num">세션당 매출</th><th class="num">상세 미도달</th>'
            '<th class="num">버튼 본 비율<br>(모바일)</th><th class="num">옵션 만짐<br>(모바일)</th>'
            '<th class="num">바로구매 누름<br>(모바일)</th><th>판정</th></tr>')

    def tr(label, r, cls, verdict, with_diff=True):
        b = base if with_diff else None
        return ('<tr class="%s"><td>%s</td><td class="num">%s</td><td class="num">%s</td>'
                '<td class="num">%s</td><td class="num">%s</td><td class="num">%s</td>'
                '<td class="num">%s</td><td class="num">%s</td><td>%s</td></tr>'
                % (cls, label, f"{r['sessions']:,}",
                   _pct(r["cvr"], b and b["cvr"]), _won(r["rps"]),
                   _pct(r["s00r"], b and b["s00r"], good_up=False),
                   _pct(r["saw"], b and b["saw"]), _pct(r["opt"], b and b["opt"]),
                   _pct(r["buy"], b and b["buy"]), verdict))

    rows = []
    if ref_rng:
        # 참고 줄: 판정에 쓰지 않는 긴 평균.
        ref = agg(days, _span(_d(ref_rng["start"]), _d(ref_rng["end"])), pids)
        rows.append(tr("참고 · %s~%s<br><span class='muted'>%s</span>"
                       % (_md(ref_rng["start"]), _md(ref_rng["end"]),
                          G.esc(ref_rng.get("label", ""))), ref, "ref",
                       '<span class="muted">판정 안 함</span>', with_diff=False))
    rows.append(tr("기준 · %s~%s<br><span class='muted'>%s</span>"
                   % (_md(base_rng["start"]), _md(base_rng["end"]),
                      G.esc(base_rng.get("label", ""))), base, "base", "", with_diff=False))
    verdicts, week_rows = [], []
    for i, (a, b, full) in enumerate(weeks, 1):
        r = agg(days, _span(_d(a), _d(b)), pids)
        tags = "".join('<span class="tag" title="%s">행사 중</span>' % G.esc(h)
                       for h in promo_hits(promos, a, b)[:1])
        if full:
            v, cls = judge(r, base, rule) if judged else ("", "")
            verdicts.append(v)
            rows.append(tr("%d주차 · %s~%s%s" % (i, _md(a), _md(b), tags), r, "",
                           '<span class="%s">%s</span>' % (cls, v) if v else ""))
        else:
            rows.append(tr("%d주차 · %s~%s <span class='pendtag'>진행 중 %d/7일</span>%s"
                           % (i, _md(a), _md(b), r["days"], tags), r, "part", ""))
        week_rows.append((i, a, b, full, r))
    html = ('<h4>%s</h4><div class="scroll"><table>%s%s</table></div>'
            % (G.esc(grp["label"]), head, "".join(rows)))
    return html, base, verdicts, week_rows


def status_of(verdicts, rule):
    """확정 = 같은 판정이 confirm_weeks 주 연속. 그 전에는 전부 '관찰 중'."""
    real = [v for v in verdicts if v in ("좋아짐", "나빠짐", "같음")]
    n = rule["confirm_weeks"]
    if len(real) >= n and len(set(real[-n:])) == 1:
        v = real[-1]
        word = {"좋아짐": "확정: 좋아짐", "나빠짐": "확정: 나빠짐", "같음": "확정: 차이 없음"}[v]
        return word, {"좋아짐": "good", "나빠짐": "badv", "같음": ""}[v]
    if not verdicts:
        return "첫 주 진행 중", ""
    return "관찰 중 · %d주 지남(최근 주: %s)" % (len(verdicts), verdicts[-1]), ""


def focus_block(fc, week_rows_by_group, groups):
    rows = week_rows_by_group.get(fc["group"]) or []
    line = fc["line"]
    out = []
    for i, a, b, full, r in rows:
        v = r.get(fc["metric"])
        if v is None:
            continue
        hit = (v <= line) if fc.get("hit_when") == "below" else (v >= line)
        if full:
            out.append("%d주차(%s~%s) <b>%.1f%%</b> → %s"
                       % (i, _md(a), _md(b), v * 100, G.esc(fc["hit"] if hit else fc["miss"])))
        else:
            out.append("%d주차(%s~%s, %d일치) %.1f%% — 한 주가 차면 판정"
                       % (i, _md(a), _md(b), r["days"], v * 100))
    if not out:
        out.append("아직 끝난 날이 없습니다.")
    return ('<div class="focus"><b>미리 정한 확인 기준</b> · %s 의 모바일 구매 버튼 본 비율, '
            '기준선 %.0f%%<br>%s</div>'
            % (G.esc(groups[fc["group"]]["label"]), line * 100, "<br>".join(out)))


def build(days, events=None, names=None):
    cfg = C.load_json(CFG, {}) or {}
    changes = cfg.get("changes") or []
    rule = dict({"cvr_pp": 1.0, "min_sessions": 2000, "confirm_weeks": 2},
                **(cfg.get("rule") or {}))
    groups, promos = cfg.get("groups") or {}, cfg.get("promos") or []
    last = last_full_day(days)

    out = ["<h1>개편 성과 기록</h1>",
           '<p class="sub">화면을 바꾼 뒤 매주 같은 기준으로 다시 봅니다 · 끝난 날 기준 %s 까지 · 생성 %s</p>'
           % (G.esc(last or "–"), C.kst_now().strftime("%m-%d %H:%M"))]
    out.append(
        '<div class="note"><b>판정 기준(숫자를 보기 전에 정해 둔 것)</b><br>'
        '· 주문÷세션이 기준 기간보다 <b>%.1f%%p 이상</b> 달라야 좋아짐/나빠짐입니다. 그 안쪽은 같음입니다.<br>'
        '· 한 주 세션이 %s 미만이면 표본 부족으로 두고 판정하지 않습니다.<br>'
        '· 같은 판정이 <b>%d주 연속</b> 나와야 확정입니다. 행사가 겹친 주는 「행사 중」 표시를 붙입니다.<br>'
        '· 주는 바꾼 날부터 7일씩 끊습니다. 숫자 옆 작은 글씨는 기준 기간과의 차이(%%p)입니다.<br>'
        '· 기준은 바꾸기 직전의 평소 기간입니다. 「참고」 줄(긴 평균)은 판정에 쓰지 않습니다 — '
        '주문÷세션이 주마다 1.0~4.7%%로 크게 달라, 긴 평균과 견주면 개편 전에 이미 오른 것까지 개편 효과로 잡힙니다.</div>'
        % (rule["cvr_pp"], f"{rule['min_sessions']:,}", rule["confirm_weeks"]))

    if not changes:
        out.append('<p class="muted">기록된 개편이 없습니다. data/pdp_changes.json 에 추가하세요.</p>')

    for ch in sorted(changes, key=lambda c: c.get("date", ""), reverse=True):
        weeks = weeks_after(ch["date"], last) if last and ch["date"] <= last else []
        body, by_group, first_verdicts = [], {}, None
        for k, gid in enumerate(ch.get("groups") or ["all"]):
            grp = groups.get(gid) or {"label": gid, "products": None}
            html, _base, verdicts, wrows = group_table(
                days, grp, ch["baseline"], weeks, promos, rule, judged=True,
                ref_rng=ch.get("reference"))
            body.append(html)
            by_group[gid] = wrows
            if k == 0:
                first_verdicts = verdicts
        state, scls = status_of(first_verdicts or [], rule)
        card_cls = {"good": "", "badv": " bad"}.get(scls, " warn")
        out.append('<div class="chg%s"><h3>%s<span class="state %s">%s</span></h3>'
                   '<p class="meta">%s · %s</p><p class="what">%s</p>'
                   % (card_cls, G.esc(ch["title"]), scls, G.esc(state),
                      G.esc(ch["date"]), G.esc(ch.get("who", "")), G.esc(ch.get("what", ""))))
        out += body
        if ch.get("focus"):
            out.append(focus_block(ch["focus"], by_group, groups))
        hits = promo_hits(promos, ch["date"], last or ch["date"])
        if hits:
            out.append('<h4>겹친 일</h4><ul>%s</ul>'
                       % "".join("<li>%s</li>" % G.esc(h) for h in hits))
        notes = sorted(ch.get("notes") or [], key=lambda n: n.get("date", ""), reverse=True)
        if notes:
            out.append('<h4>점검 메모</h4><ul>%s</ul>' % "".join(
                "<li><b>%s</b> %s</li>" % (G.esc(n.get("date", "")), G.esc(n.get("text", "")))
                for n in notes))
        out.append("</div>")

    # 변경 일지 — 상품 페이지마다 흩어진 기록을 한 표로.
    rows = []
    for pid, evs in (events or {}).items():
        for e in evs:
            who = "전 상품" if pid == "*" else "%s번 %s" % (pid, (names or {}).get(pid, "")[:18])
            kind = {"top": "첫 화면", "tracking": "집계 기준"}.get(e.get("kind"), "상세·그 외")
            rows.append((e.get("date", ""), who, kind, e.get("label", "")))
    if rows:
        rows.sort(reverse=True)
        out.append("<h2>변경 일지</h2><div class='scroll'><table><tr><th>날짜</th><th>대상</th>"
                   "<th>종류</th><th>내용</th></tr>%s</table></div>" % "".join(
                       '<tr><td>%s</td><td>%s</td><td>%s</td><td style="white-space:normal">%s</td></tr>'
                       % tuple(G.esc(x) for x in r) for r in rows))

    out.append('<footer>주문·매출은 카페24, 나머지는 GA4 기준입니다. 버튼 본 비율은 본문 안 구매 버튼만 '
               '셉니다(모바일 하단 고정 구매 바는 제외). 2026-12-29 부터 클릭 영역 집계 기준이 '
               '바뀌어 「옵션 만짐」은 그 전후를 참고로만 보세요.</footer>')

    if CSS_CHANGES not in G.CSS:
        G.CSS += CSS_CHANGES
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "changes.html"), "w", encoding="utf-8") as f:
        f.write(G.page("개편 성과 기록", "".join(out), active="changes"))
    return len(changes)


def report(days):
    """주간 점검용 글자 요약. 화면과 같은 계산을 쓴다(숫자가 따로 놀지 않게)."""
    cfg = C.load_json(CFG, {}) or {}
    rule = dict({"cvr_pp": 1.0, "min_sessions": 2000, "confirm_weeks": 2},
                **(cfg.get("rule") or {}))
    groups, promos = cfg.get("groups") or {}, cfg.get("promos") or []
    last = last_full_day(days)
    f = lambda v: "–" if v is None else "%.1f%%" % (v * 100)
    lines = ["끝난 날 기준: %s" % last]
    for ch in sorted(cfg.get("changes") or [], key=lambda c: c.get("date", ""), reverse=True):
        weeks = weeks_after(ch["date"], last) if last and ch["date"] <= last else []
        lines.append("\n## [%s] %s (id=%s)" % (ch["date"], ch["title"], ch["id"]))
        first = None
        for k, gid in enumerate(ch.get("groups") or ["all"]):
            grp = groups.get(gid) or {"label": gid, "products": None}
            pids = set(grp["products"]) if grp.get("products") else None
            br = ch["baseline"]
            base = agg(days, _span(_d(br["start"]), _d(br["end"])), pids)
            row = lambda r: ("세션 %s · 주문÷세션 %s · 세션당 %s원 · 상세 미도달 %s · 버튼 본 %s · "
                             "옵션 만짐 %s · 바로구매 누름 %s"
                             % (f"{r['sessions']:,}", f(r["cvr"]),
                                "–" if r["rps"] is None else f"{round(r['rps']):,}",
                                f(r["s00r"]), f(r["saw"]), f(r["opt"]), f(r["buy"])))
            lines.append("- %s" % grp["label"])
            rf = ch.get("reference")
            if rf:
                lines.append("  참고(판정 안 함) %s~%s: %s" % (_md(rf["start"]), _md(rf["end"]), row(
                    agg(days, _span(_d(rf["start"]), _d(rf["end"])), pids))))
            lines.append("  기준 %s~%s: %s" % (_md(br["start"]), _md(br["end"]), row(base)))
            verdicts = []
            for i, (a, b, full) in enumerate(weeks, 1):
                r = agg(days, _span(_d(a), _d(b)), pids)
                v = judge(r, base, rule)[0] if full else "진행 중 %d/7일" % r["days"]
                if full:
                    verdicts.append(v)
                promo = " [행사 중]" if promo_hits(promos, a, b) else ""
                lines.append("  %d주차 %s~%s%s: %s → %s" % (i, _md(a), _md(b), promo, row(r), v))
            if k == 0:
                first = verdicts
        lines.append("  상태: %s" % status_of(first or [], rule)[0])
        fc = ch.get("focus")
        if fc:
            lines.append("  확인 기준: %s 버튼 본 비율 기준선 %.0f%% (%s)"
                         % (groups[fc["group"]]["label"], fc["line"] * 100,
                            "이하면 적중" if fc.get("hit_when") == "below" else "이상이면 적중"))
    return "\n".join(lines)


if __name__ == "__main__":
    import sys
    if "--report" in sys.argv:
        sys.stdout.reconfigure(encoding="utf-8")
        print(report((C.load_json(SRC, {}) or {}).get("days") or {}))
        raise SystemExit(0)
    data = C.load_json(SRC, {}) or {}
    ev = (C.load_json(EVENTS, {}) or {}).get("events") or {}
    nm = {pid: p.get("name", "") for pid, p in ((data.get("period") or {}).get("products") or {}).items()}
    print("개편 기록 %d건 → docs/changes.html" % build(data.get("days") or {}, ev, nm))
