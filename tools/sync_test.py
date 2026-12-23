#!/usr/bin/env python3
"""Sync-/Abgleich-/Rückgängig-Tests mit simulierter Supabase-Datenbank.
Aufruf: sync_test.py <app-ordner> <name>"""
import asyncio, json, subprocess, sys, time, os, shutil, tempfile, re
from urllib.parse import urlparse, parse_qs
from playwright.async_api import async_playwright

APP, NAME = sys.argv[1], sys.argv[2]
results, problems = [], []
def check(cond, msg):
    (results if cond else problems).append(("✔ " if cond else "✘ ") + msg)

def T(id, title, **kw):
    d = {"id": id, "title": title, "horizon": "today", "recurring": "none", "created": "2026-11-01"}
    d.update(kw); return d

class DB:
    def __init__(self):
        self.t = {"tasks": {}, "projects": {}, "done_log": {}, "log": {}, "ideas": {}, "notes": {}}
        self.fail = set()      # Tabellen, deren POST fehlschlägt (Gerät „offline“/Serverfehler)
        self.posts = []        # (tabelle, [ids])
        self.dup_error = False
    def put(self, table, data): self.t[table][data["id"]] = {"id": data["id"], "data": data}
    async def handle(self, route):
        r = route.request
        if "/rest/v1/" not in r.url:
            return await route.fulfill(status=204, body="")
        table = urlparse(r.url).path.split("/rest/v1/")[1]
        if table not in self.t:
            return await route.fulfill(status=404, content_type="application/json", body='{"code":"PGRST205","message":"no table"}')
        if r.method == "GET":
            return await route.fulfill(status=200, content_type="application/json", body=json.dumps(list(self.t[table].values())))
        if r.method == "POST":
            rows = json.loads(r.post_data or "[]")
            if table in self.fail:
                return await route.fulfill(status=503, content_type="application/json", body='{"message":"down"}')
            ids = [x["id"] for x in rows]
            self.posts.append((table, ids))
            if len(ids) != len(set(ids)):   # Postgres lehnt doppelte IDs in einem Upsert ab
                self.dup_error = True
                return await route.fulfill(status=500, content_type="application/json", body='{"code":"21000","message":"ON CONFLICT DO UPDATE command cannot affect row a second time"}')
            for x in rows: self.t[table][x["id"]] = x
            return await route.fulfill(status=201, body="")
        if r.method == "DELETE":
            m = re.search(r"id=eq\.([^&]+)", r.url)
            if m: self.t[table].pop(m.group(1), None)
            return await route.fulfill(status=204, body="")
        await route.fulfill(status=204, body="")

async def main(port):
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
        errs = []
        async def device(db):
            ctx = await b.new_context(viewport={"width": 390, "height": 844}, service_workers="block", timezone_id="Europe/Berlin", locale="de-DE")
            await ctx.route("**/*supabase.co/**", db.handle)
            await ctx.route("**/fonts.g*/**", lambda r: r.fulfill(status=200, body=""))
            pg = await ctx.new_page()
            pg.on("pageerror", lambda e: errs.append("PAGEERROR " + str(e)[:200]))
            pg.on("dialog", lambda d: asyncio.ensure_future(d.accept()))
            await pg.add_init_script("localStorage.setItem('iab_session', JSON.stringify({access_token:'x',refresh_token:'y',expires_at: Math.floor(Date.now()/1000)+3600, user:{id:'u'}}))")
            await pg.goto(f"http://localhost:{port}/aufgaben/"); await pg.wait_for_timeout(1800)
            return pg
        async def reload(pg):
            await pg.reload(); await pg.wait_for_timeout(1800)
        E = "{stopPropagation(){}, clientX:0, clientY:0}"
        new_ver = None

        # ── 1) Nur Geändertes hochladen ──
        db = DB()
        for i in range(1, 9): db.put("tasks", T(f"T{i}", f"Aufgabe {i}"))
        A = await device(db)
        new_ver = await A.evaluate("typeof sbPushDirtyNow === 'function'")
        db.posts.clear()
        await A.evaluate("tasks.find(t=>t.id==='T3').title='Aufgabe 3 neu'; save(tasks)"); await A.wait_for_timeout(1300)
        tp = [ids for tbl, ids in db.posts if tbl == "tasks"]
        check(tp == [["T3"]], f"Bei einer Änderung wird nur die geänderte Aufgabe hochgeladen ({[len(x) for x in tp]} Zeilen)")
        check(bool(db.t["tasks"]["T3"]["data"].get("updatedAt")), "Geänderte Aufgabe trägt Änderungsstempel")
        db.posts.clear()
        await A.evaluate("save(tasks)"); await A.wait_for_timeout(1200)
        check(not [1 for tbl, _ in db.posts if tbl == "tasks"], "Speichern ohne Änderung löst keinen Upload aus")

        # ── 2) Offline geändert → Neustart: lokale Änderung bleibt und wird nachgeladen ──
        db.fail.add("tasks")
        await A.evaluate("tasks.find(t=>t.id==='T4').title='Offline geändert'; save(tasks)"); await A.wait_for_timeout(1300)
        check(db.t["tasks"]["T4"]["data"]["title"] == "Aufgabe 4", "(Vorbedingung) Upload schlug fehl, Cloud hat alten Stand")
        db.fail.clear()
        await reload(A); await A.wait_for_timeout(800)
        check(await A.evaluate("tasks.find(t=>t.id==='T4').title") == "Offline geändert", "Nach Neustart: nicht hochgeladene Änderung bleibt erhalten (kein Datenverlust)")
        check(db.t["tasks"]["T4"]["data"]["title"] == "Offline geändert", "… und wird automatisch nachgeladen")

        # ── 3) Anderes Gerät hat neuere Änderung → Cloud gewinnt ──
        row = dict(db.t["tasks"]["T5"]["data"]); row.update(title="Vom anderen Gerät", updatedAt="2099-01-01T00:00:00.000Z"); db.put("tasks", row)
        await reload(A)
        check(await A.evaluate("tasks.find(t=>t.id==='T5').title") == "Vom anderen Gerät", "Neuere Änderung eines anderen Geräts wird übernommen")

        # ── 4) Altes Gerät überschreibt Cloud mit veraltetem Stand → heilt sich ──
        old = T("T3", "Aufgabe 3")  # Stand ohne Änderungsstempel, wie von alter App-Version
        db.put("tasks", old)
        await reload(A); await A.wait_for_timeout(800)
        check(await A.evaluate("tasks.find(t=>t.id==='T3').title") == "Aufgabe 3 neu" and db.t["tasks"]["T3"]["data"]["title"] == "Aufgabe 3 neu",
              "Veralteter Stand in der Cloud (altes Gerät) wird durch die neuere lokale Version ersetzt")

        # ── 5) Ohne Stempel auf beiden Seiten: Cloud gewinnt wie bisher ──
        db.put("tasks", T("T6", "Cloud-Fassung"))
        await reload(A)
        check(await A.evaluate("tasks.find(t=>t.id==='T6').title") == "Cloud-Fassung", "Ohne Änderungsstempel gilt wie bisher der Cloud-Stand")

        # ── 6) Offline gelöscht → Neustart: bleibt gelöscht, kein Sync-Fehler durch doppelte IDs ──
        db.fail.add("tasks")
        await A.evaluate(f"deleteTask('T7', {E})"); await A.wait_for_timeout(600)
        db.fail.clear(); db.dup_error = False
        await reload(A)
        gone_local = await A.evaluate("!tasks.some(t=>t.id==='T7')")
        await A.evaluate("manualSync()"); await A.wait_for_timeout(1500)
        check(gone_local and await A.evaluate("!tasks.some(t=>t.id==='T7')"), "Offline gelöschte Aufgabe taucht nach Neustart nicht wieder auf")
        check(not db.dup_error and db.t["tasks"]["T7"]["data"].get("deleted") is True and await A.evaluate("document.getElementById('sync-status').textContent") == "Gesichert",
              "… Lösch-Marker wird nachgeladen, Sync ohne Fehler")

        # ── 7) Rückgängig: Erledigen ──
        logn = len([1 for x in db.t["log"].values() if not x["data"].get("deleted")])
        await A.evaluate("switchTab('today')"); await A.wait_for_timeout(150)
        await A.evaluate(f"checkTask('T1', {E})"); await A.wait_for_timeout(900)
        has_btn = await A.evaluate("!!document.getElementById('undo-btn')")
        check(has_btn and await A.evaluate("!tasks.some(t=>t.id==='T1')"), "Nach Erledigen erscheint „↩ Rückgängig“")
        if has_btn:
            await A.wait_for_timeout(600)
            check(db.t["tasks"]["T1"]["data"].get("deleted") is True, "(Vorbedingung) Erledigt-Marker war bereits in der Cloud")
            await A.click("#undo-btn"); await A.wait_for_timeout(2600)
            check(await A.evaluate("tasks.some(t=>t.id==='T1')") and await A.evaluate("!!document.getElementById('card-T1')"), "Rückgängig stellt die Aufgabe wieder her")
            check(not db.t["tasks"]["T1"]["data"].get("deleted"), "Rückgängig: Cloud-Stand ist wieder aktiv")
            check(await A.evaluate("!logEntries.some(e=>e.taskId==='T1')") and len([1 for x in db.t["log"].values() if not x["data"].get("deleted")]) == logn,
                  "Rückgängig: Protokolleintrag entfernt (Zähler stimmt wieder)")
            await reload(A)
            check(await A.evaluate("tasks.some(t=>t.id==='T1')"), "Wiederhergestellte Aufgabe bleibt nach Neustart/Sync erhalten")
            # zweites Gerät, das die Löschung schon kannte
            Bdev = await device(db)
            check(await Bdev.evaluate("tasks.some(t=>t.id==='T1')"), "Zweites Gerät sieht die wiederhergestellte Aufgabe")
            await Bdev.context.close()

            # ── 8) Rückgängig: Löschen ──
            await A.evaluate("switchTab('today')"); await A.evaluate(f"deleteTask('T2', {E})"); await A.wait_for_timeout(900)
            await A.click("#undo-btn"); await A.wait_for_timeout(2600)
            check(await A.evaluate("tasks.some(t=>t.id==='T2')") and not db.t["tasks"]["T2"]["data"].get("deleted"), "Rückgängig nach Löschen stellt die Aufgabe wieder her")
            await A.evaluate("manualSync()"); await A.wait_for_timeout(1500)
            check(await A.evaluate("tasks.some(t=>t.id==='T2')") and not db.t["tasks"]["T2"]["data"].get("deleted") and not db.dup_error,
                  "… und bleibt nach manuellem Sync (kein erneutes Löschen)")

            # ── 9) Rückgängig: wiederkehrende Aufgabe ──
            db.put("tasks", T("TR", "Tägliche Routine", recurring="daily")); await reload(A)
            await A.evaluate("switchTab('today')"); await A.wait_for_timeout(150)
            due0 = await A.evaluate("isRecurringDueToday(tasks.find(t=>t.id==='TR'))")
            await A.evaluate(f"checkTask('TR', {E})"); await A.wait_for_timeout(500)
            due1 = await A.evaluate("isRecurringDueToday(tasks.find(t=>t.id==='TR'))")
            await A.click("#undo-btn"); await A.wait_for_timeout(1500)
            due2 = await A.evaluate("isRecurringDueToday(tasks.find(t=>t.id==='TR'))")
            check(due0 and not due1 and due2, "Rückgängig bei wiederkehrender Aufgabe: wieder fällig")
            await reload(A)
            check(await A.evaluate("isRecurringDueToday(tasks.find(t=>t.id==='TR'))"), "… bleibt nach Neustart fällig")

            # ── 10) Rückgängig-Knopf verschwindet, normales Erledigen bleibt endgültig ──
            await A.evaluate("switchTab('today')"); await A.evaluate(f"checkTask('T8', {E})"); await A.wait_for_timeout(8200)
            check(not await A.evaluate("document.getElementById('toast').classList.contains('show')"), "Rückgängig-Meldung verschwindet nach wenigen Sekunden")
            await reload(A)
            check(await A.evaluate("!tasks.some(t=>t.id==='T8')") and db.t["tasks"]["T8"]["data"].get("deleted") is True, "Ohne Rückgängig bleibt die Aufgabe erledigt")

        # ── 10b) Regelmäßige Aufgabe mit Datum: Abhaken schiebt das Datum weiter ──
        if await A.evaluate("typeof nextRecurDue === 'function'"):
            cases = await A.evaluate("""(() => {
              const off = n => { const d = new Date(); d.setHours(12,0,0,0); d.setDate(d.getDate()+n); return localDateStr(d); };
              const f = (rec, due, days) => nextRecurDue({ recurring: rec, due, recurDays: days });
              return {
                daily_today: [f('daily', off(0)), off(1)],
                daily_overdue: [f('daily', off(-5)), off(1)],
                weekly_today: [f('weekly', off(0)), off(7)],
                weekly_early: [f('weekly', off(3)), off(10)],
                weekly_overdue: [f('weekly', off(-10)), off(4)],
                custom_14: [f('custom', off(0), 14), off(14)],
                custom_default: [f('custom', off(0), null), off(7)],
                monthly_31: [f('monthly', '2099-01-31'), '2099-02-28'],
                monthly_31_leap: [f('monthly', '2096-01-31'), '2096-02-29'],
                monthly_15: [f('monthly', '2099-03-15'), '2099-04-15'],
                monthly_dec: [f('monthly', '2099-12-31'), '2100-01-31'],
                no_due: [f('weekly', null), null],
              };
            })()""")
            bad = {k: v for k, v in cases.items() if v[0] != v[1]}
            check(not bad, f"Nächster Termin korrekt berechnet (12 Fälle: täglich/wöchentlich/alle X Tage/monatlich, überfällig, vorzeitig, Monatsende, Schaltjahr){' – falsch: ' + str(bad) if bad else ''}")
            due0 = await A.evaluate("(() => { const d = new Date(); d.setHours(12,0,0,0); return localDateStr(d); })()")
            exp = await A.evaluate("(() => { const d = new Date(); d.setHours(12,0,0,0); d.setDate(d.getDate()+7); return localDateStr(d); })()")
            db.put("tasks", T("TRD", "Wöchentlich mit Datum", recurring="weekly", due=due0, due_time="09:00"))
            await reload(A); await A.evaluate("switchTab('today')"); await A.wait_for_timeout(150)
            await A.evaluate(f"checkTask('TRD', {E})"); await A.wait_for_timeout(1600)
            tr = await A.evaluate("tasks.find(t=>t.id==='TRD')")
            msg = await A.evaluate("document.getElementById('toast').textContent")
            check(tr["due"] == exp and tr["due_time"] == "09:00" and exp.split("-")[2] in msg, f"Abhaken schiebt Datum weiter ({due0} → {tr['due']}), Uhrzeit bleibt, Meldung nennt Termin")
            check(db.t["tasks"]["TRD"]["data"]["due"] == exp, "Neues Datum wird synchronisiert")
            await A.click("#undo-btn"); await A.wait_for_timeout(1600)
            check(await A.evaluate("tasks.find(t=>t.id==='TRD').due") == due0 and db.t["tasks"]["TRD"]["data"]["due"] == due0, "Rückgängig setzt das Datum zurück (auch in der Cloud)")
            await reload(A)
            check(await A.evaluate("tasks.find(t=>t.id==='TRD').due") == due0, "… bleibt nach Neustart zurückgesetzt")
            db.put("tasks", T("TRN", "Täglich ohne Datum", recurring="daily")); await reload(A)
            await A.evaluate(f"checkTask('TRN', {E})"); await A.wait_for_timeout(600)
            check(await A.evaluate("tasks.find(t=>t.id==='TRN').due") is None, "Regelmäßige Aufgabe ohne Datum bekommt kein Datum")

        # ── 11) Suche findet Ideen ──
        db.put("projects", {"id": "P1", "name": "Marketing", "color": "#c8a96e", "status": "active"})
        db.put("ideas", {"id": "I1", "text": "Newsletter für Angehörige", "projectId": "P1", "created": "2026-11-28T10:00:00Z", "updatedAt": "2026-11-28T10:00:00Z"})
        db.put("ideas", {"id": "I2", "text": "Gelöschte Idee Newsletter", "deleted": True, "created": "2026-11-28T10:00:00Z", "updatedAt": "2026-11-29T10:00:00Z"})
        await reload(A)
        await A.evaluate("openSearch()"); await A.wait_for_timeout(200)
        await A.fill("#search-input", "newsletter"); await A.wait_for_timeout(300)
        st = await A.evaluate("document.getElementById('search-results').textContent")
        check("Newsletter für Angehörige" in st and "Gelöschte Idee" not in st, "Suche findet Ideen (gelöschte nicht)")
        await A.fill("#search-input", "marketing"); await A.wait_for_timeout(300)
        check("Newsletter für Angehörige" in await A.evaluate("document.getElementById('search-results').textContent"), "Suche findet Ideen auch über den Projektnamen")
        if await A.evaluate("typeof goToIdea === 'function'"):
            await A.evaluate("goToIdea('I1')"); await A.wait_for_timeout(300)
            check(await A.evaluate("currentTab") == "ideas" and await A.evaluate("!document.getElementById('search-overlay').classList.contains('open')"), "Tipp auf Ideen-Treffer öffnet den Ideen-Tab")
        await A.evaluate("openSearch()"); await A.fill("#search-input", "aufgabe 5xyz"); await A.wait_for_timeout(200)
        await A.fill("#search-input", "Vom anderen"); await A.wait_for_timeout(300)
        check("Vom anderen Gerät" in await A.evaluate("document.getElementById('search-results').textContent"), "Suche findet weiterhin Aufgaben")
        await A.keyboard.press("Escape")

        # ── 12) Warteliste: eine Hinweiszeile statt Kacheln ──
        db.put("tasks", T("TW", "Wartet", waiting=True, waitingFor="Amt", waitingDue="2026-11-01", waitingSince="2026-10-20"))
        await reload(A)
        await A.evaluate("switchTab('waiting')"); await A.wait_for_timeout(250)
        bar = await A.evaluate("getComputedStyle(document.getElementById('stats-bar')).display")
        txt = await A.evaluate("document.getElementById('task-list').textContent")
        check(bar == "none" and "Nachhaken überfällig" in txt and await A.evaluate("!!document.querySelector('.wait-summary')"), f"Warteliste: Kacheln weg, Hinweiszeile da (Leiste: {bar})")

        # ── 12b) Regelmäßige Aufgaben: Datum entscheidet über „fällig“ ──
        off = lambda n: A.evaluate(f"(() => {{ const d = new Date(); d.setHours(12,0,0,0); d.setDate(d.getDate()+({n})); return localDateStr(d); }})()")
        d0, dm1, dp5, dp20, dm40 = await off(0), await off(-1), await off(5), await off(20), await off(-40)
        for tid, kw in [("RM_FUT", dict(recurring="monthly", due=dp20)),                       # nie erledigt, Datum in 20 Tagen
                        ("RM_OLD", dict(recurring="monthly", due=dp20)),                       # vor 40 Tagen erledigt, Datum in 20 Tagen
                        ("RM_DUE", dict(recurring="monthly", due=d0)),                         # heute fällig
                        ("RD_PAST", dict(recurring="daily", due=dm1)),                         # überfällig
                        ("RD_DONE", dict(recurring="daily", due=dm1)),                         # heute schon erledigt (alte Version)
                        ("RW_WEEK", dict(recurring="weekly", due=dp5)),                        # später fällig
                        ("RM_NODUE", dict(recurring="monthly"))]:                              # ohne Datum, nie erledigt
            db.put("tasks", T(tid, tid, **kw))
        db.t["done_log"]["RM_OLD"] = {"id": "RM_OLD", "data": {"id": "RM_OLD", "date": dm40}}
        db.t["done_log"]["RD_DONE"] = {"id": "RD_DONE", "data": {"id": "RD_DONE", "date": d0}}
        await reload(A)
        rec = await A.evaluate("getTabTasks('recurring').map(t=>t.id).filter(i=>i.startsWith('R')).sort()")
        check(rec == ["RD_PAST", "RM_DUE", "RM_NODUE"], f"Regelmäßig zeigt nur tatsächlich fällige: {rec}")
        tod = await A.evaluate("getTabTasks('today').map(t=>t.id).filter(i=>/^R[DMW]_/.test(i)).sort()")
        check(tod == ["RD_PAST", "RM_DUE", "RM_NODUE"], f"Heute: gleiche Auswahl ({tod})")
        wk = await A.evaluate("getTabTasks('week').map(t=>t.id).filter(i=>/^R[DMW]_/.test(i)).sort()")
        eow_ok = await A.evaluate(f"(() => {{ const e = new Date(); const dw = e.getDay()===0?6:e.getDay()-1; e.setDate(e.getDate()+(6-dw)); return '{dp5}' <= localDateStr(e); }})()")
        tmr_ok = await A.evaluate("new Date().getDay() !== 0")  # morgen liegt noch in dieser Woche
        exp_wk = sorted((["RW_WEEK"] if eow_ok else []) + (["RD_DONE"] if tmr_ok else []))
        check(wk == exp_wk, f"Woche: nur Aufgaben mit Datum bis Sonntag ({wk}, erwartet {exp_wk})")
        await A.evaluate(f"switchTab('recurring'); checkTask('RM_DUE', {E})"); await A.wait_for_timeout(600)
        check(await A.evaluate("!getTabTasks('recurring').some(t=>t.id==='RM_DUE')"), "Nach Abhaken verschwindet sie bis zum nächsten Termin")
        for tid in ["RM_FUT", "RM_OLD", "RM_DUE", "RD_PAST", "RD_DONE", "RW_WEEK", "RM_NODUE"]:
            db.t["tasks"].pop(tid, None); db.t["done_log"].pop(tid, None)
        await reload(A)

        # ── 13) Filter „Ohne Projekt“ / „Ohne Priorität“ ──
        if await A.evaluate("typeof selEnter === 'function'"):
            for tid, kw in [("F1", dict(projectId="P1", eisen=1)), ("F2", dict(projectId="P1")), ("F3", dict(eisen=2)), ("F4", {}), ("F5", dict(projectId="GELOESCHT"))]:
                db.put("tasks", T(tid, "Filter " + tid, horizon="month", **kw))
            await reload(A)
            await A.evaluate("switchTab('planned'); setPlannedSub('month')"); await A.wait_for_timeout(200)
            ids = lambda: A.evaluate("[...document.querySelectorAll('#task-list .task-card')].map(c=>c.id.replace('card-','')).filter(i=>i.startsWith('F')).sort()")
            await A.evaluate("toggleProjectFilter('__none__')"); await A.wait_for_timeout(150)
            check(await ids() == ["F3", "F4", "F5"], f"Filter „Ohne Projekt“ (inkl. gelöschtem Projekt): {await ids()}")
            await A.evaluate("toggleFilter('eisen','0')"); await A.wait_for_timeout(150)
            check(await ids() == ["F4", "F5"], f"Filter kombiniert „Ohne Projekt“ + „Ohne Priorität“: {await ids()}")
            await A.evaluate("toggleProjectFilter('__none__')"); await A.wait_for_timeout(150)
            check(await ids() == ["F2", "F4", "F5"], f"Filter „Ohne Priorität“ allein: {await ids()}")
            await A.evaluate("clearAllFilters()"); await A.wait_for_timeout(150)

            # ── 14) Mehrfachauswahl ──
            await A.evaluate("switchTab('planned'); setPlannedSub('month')"); await A.wait_for_timeout(200)
            check(await A.evaluate("!!document.querySelector('.sel-toolbar button')"), "Knopf „Mehrere auswählen“ über der Liste")
            await A.evaluate("selEnter()"); await A.wait_for_timeout(150)
            await A.click("#card-F3 .task-check"); await A.click("#card-F4 .task-title"); await A.click("#card-F5 .task-title-row")
            await A.wait_for_timeout(150)
            sel = await A.evaluate("[...selectedIds].sort()")
            not_done = await A.evaluate("['F3','F4','F5'].every(i=>tasks.some(t=>t.id===i))")
            not_exp = await A.evaluate("expandedIds.size === 0")
            check(sel == ["F3", "F4", "F5"] and not_done and not_exp, f"Antippen markiert (kein Abhaken/Aufklappen/Bearbeiten): {sel}")
            check("3" in await A.evaluate("document.querySelector('.sel-bar-head').textContent") and await A.evaluate("getComputedStyle(document.getElementById('fab')).display") == "none", "Leiste zeigt Anzahl, „+“-Knopf ausgeblendet")
            db.posts.clear()
            await A.select_option(".sel-bar-row select >> nth=1", "P1"); await A.wait_for_timeout(1300)
            check(await A.evaluate("['F3','F4','F5'].every(i=>tasks.find(t=>t.id===i).projectId==='P1')"), "Projekt in einem Rutsch zugeordnet")
            up = [ids_ for tbl, ids_ in db.posts if tbl == "tasks"]
            check(up and sorted(up[-1]) == ["F3", "F4", "F5"] and all(db.t["tasks"][i]["data"]["projectId"] == "P1" for i in ["F3", "F4", "F5"]), "… nur die drei Aufgaben hochgeladen und synchronisiert")
            await A.click("#undo-btn"); await A.wait_for_timeout(1300)
            check(await A.evaluate("tasks.find(t=>t.id==='F3').projectId") is None and await A.evaluate("tasks.find(t=>t.id==='F5').projectId") == "GELOESCHT" and db.t["tasks"]["F4"]["data"]["projectId"] is None,
                  "Rückgängig stellt die vorherigen Projekte wieder her")
            await A.evaluate("selAll()"); await A.wait_for_timeout(100)
            n_all = await A.evaluate("selectedIds.size")
            await A.select_option(".sel-bar-row select >> nth=2", "2"); await A.wait_for_timeout(300)
            check(await A.evaluate("tasks.filter(t=>t.horizon==='month').every(t=>t.eisen===2)") and n_all >= 5, f"„Alle“ + Priorität QII für {n_all} Aufgaben")
            await A.evaluate("selectedIds.clear(); ['F1','F2'].forEach(i=>selectedIds.add(i)); selRenderBar()")
            await A.select_option(".sel-bar-row select >> nth=0", "week"); await A.wait_for_timeout(300)
            check(await A.evaluate("['F1','F2'].every(i=>tasks.find(t=>t.id===i).horizon==='week')") and await A.evaluate("!document.getElementById('card-F1')"), "Zeitraum verschieben (Karten verlassen die Liste)")
            await A.evaluate("['F3','F4'].forEach(i=>selectedIds.add(i)); selRenderBar()")
            await A.evaluate("selApply('due','2099-03-01')"); await A.wait_for_timeout(200)
            check(await A.evaluate("['F3','F4'].every(i=>tasks.find(t=>t.id===i).due==='2099-03-01')"), "Datum für mehrere setzen")
            await A.keyboard.press("Escape"); await A.wait_for_timeout(150)
            check(await A.evaluate("!selectMode && !document.getElementById('sel-bar')"), "Esc beendet die Auswahl")
            await A.evaluate("switchTab('today')"); await A.wait_for_timeout(100)
            await A.evaluate(f"checkTask('T5', {E})"); await A.wait_for_timeout(700)
            check(await A.evaluate("!tasks.some(t=>t.id==='T5')"), "Außerhalb des Auswahlmodus funktioniert Abhaken normal")
            await A.click("#undo-btn"); await A.wait_for_timeout(1500)

            # ── 15) Nachhaken-Schnellaktionen ──
            db.put("tasks", T("W1", "Wartet auf Amt", horizon="week", waiting=True, waitingFor="Amt", waitingDue="2026-11-01", waitingSince="2026-10-20", waitingNote="Antrag"))
            await reload(A); await A.evaluate("switchTab('waiting')"); await A.wait_for_timeout(200)
            check(await A.evaluate("document.querySelectorAll('#card-W1 .wq-row button, #card-W1 .wq-row label').length") == 3, "Warteliste: drei Schnellaktionen ohne Aufklappen")
            exp3 = await A.evaluate("(() => { const d = new Date(); d.setHours(12,0,0,0); d.setDate(d.getDate()+3); return localDateStr(d); })()")
            await A.click("#card-W1 .wq-row button >> nth=1"); await A.wait_for_timeout(1300)
            w = await A.evaluate("tasks.find(t=>t.id==='W1')")
            check(w["waiting"] and w["waitingDue"] == exp3 and w["waitingFor"] == "Amt" and w["waitingSince"] == "2026-10-20", f"+3 Tage: Nachhaken {exp3}, bleibt in Warten (Person/seit bleiben)")
            check(await A.evaluate("!getTabTasks('today').some(t=>t.id==='W1')") and await A.evaluate("!!document.getElementById('card-W1')"), "… erscheint nicht in Heute, bleibt auf der Warteliste")
            check(db.t["tasks"]["W1"]["data"]["waitingDue"] == exp3, "… synchronisiert")
            await A.click("#undo-btn"); await A.wait_for_timeout(1300)
            check(await A.evaluate("tasks.find(t=>t.id==='W1').waitingDue") == "2026-11-01", "Rückgängig nach +3 Tage")
            await A.evaluate("waitSetDue('W1','2099-02-02')"); await A.wait_for_timeout(200)
            check(await A.evaluate("tasks.find(t=>t.id==='W1').waitingDue") == "2099-02-02" and await A.evaluate("tasks.find(t=>t.id==='W1').waiting"), "Datum wählen: bleibt in Warten")
            await A.click("#card-W1 .wq-done"); await A.wait_for_timeout(1300)
            w = await A.evaluate("tasks.find(t=>t.id==='W1')")
            msg = await A.evaluate("document.getElementById('toast').textContent")
            check(not w["waiting"] and w["horizon"] == "week" and "Woche" in msg and not db.t["tasks"]["W1"]["data"]["waiting"], "Rückmeldung da: zurück in den Zeitraum (Woche), synchronisiert")
            await A.click("#undo-btn"); await A.wait_for_timeout(1300)
            w = await A.evaluate("tasks.find(t=>t.id==='W1')")
            check(w["waiting"] and w["waitingFor"] == "Amt" and w["waitingNote"] == "Antrag" and w["waitingDue"] == "2099-02-02", "Rückgängig nach „Rückmeldung da“ stellt alle Warte-Angaben wieder her")

        # ── 14) Notizen: zwei Geräte, Löschen, Offline, Bearbeiten nicht überschreiben ──
        if await A.evaluate("typeof noteNew === 'function'"):
            dbN = DB()
            dbN.put("projects", {"id": "P1", "name": "Lohnabrechnung", "color": "#c8a96e", "status": "active"})
            NA = await device(dbN); NB = await device(dbN)
            await NA.evaluate("switchTab('notes')"); await NA.wait_for_timeout(150)
            await NA.click(".note-filters .idea-save"); await NA.wait_for_timeout(150)
            await NA.fill("#note-ed-title", "Gespräch Steuerberater")
            await NA.fill("#note-ed-text", "Lexware Lohnart 43 klären\nFrist 10.12."); await NA.wait_for_timeout(900)
            nid = await NA.evaluate("noteEditingId")
            check(dbN.t["notes"].get(nid, {}).get("data", {}).get("text", "").startswith("Lexware"), "Notiz wird beim Tippen synchronisiert")
            await reload(NB); await NB.evaluate("switchTab('notes')"); await NB.wait_for_timeout(200)
            check("Gespräch Steuerberater" in await NB.evaluate("document.getElementById('task-list').textContent"), "Notiz erscheint auf dem zweiten Gerät")
            # B bearbeitet älteren Stand nicht über A hinweg: A tippt weiter, Sync auf A darf die offene Notiz nicht ersetzen
            dbN.put("notes", dict(dbN.t["notes"][nid]["data"], text="ALTER STAND", updatedAt="2020-01-01T00:00:00Z"))
            await NA.evaluate("manualSync()"); await NA.wait_for_timeout(1200)
            check((await NA.evaluate("document.getElementById('note-ed-text').value")).startswith("Lexware") and dbN.t["notes"][nid]["data"]["text"].startswith("Lexware"),
                  "Älterer Stand aus der Cloud überschreibt die neuere Notiz nicht")
            await NA.click(".note-ed-top .qe-btn"); await NA.wait_for_timeout(150)
            # Offline anlegen → beim Reconnect hochladen
            dbN.fail.add("notes")
            await NA.evaluate("noteNew()"); await NA.fill("#note-ed-text", "Offline-Notiz Kassenprüfung"); await NA.wait_for_timeout(900)
            off_id = await NA.evaluate("noteEditingId")
            await NA.evaluate("noteClose()")
            check(off_id not in dbN.t["notes"], "Offline: Notiz noch nicht in der Cloud")
            dbN.fail.discard("notes")
            await NA.evaluate("manualSync()"); await NA.wait_for_timeout(1200)
            check(off_id in dbN.t["notes"], "Nach Reconnect: Offline-Notiz hochgeladen")
            # Löschen auf B → verschwindet auf A und kommt nicht zurück
            await reload(NB); await NB.evaluate(f"switchTab('notes'); noteDelete('{nid}')"); await NB.wait_for_timeout(1200)
            check(dbN.t["notes"][nid]["data"].get("deleted") is True, "Löschen lädt Lösch-Marker hoch")
            await NA.evaluate("manualSync()"); await NA.wait_for_timeout(1200)
            check(not await NA.evaluate(f"activeNotes().some(n=>n.id==='{nid}')") and dbN.t["notes"][nid]["data"].get("deleted") is True,
                  "Gelöschte Notiz verschwindet auf anderem Gerät und lebt nicht wieder auf")
            # Leere Notiz wird verworfen
            await NA.evaluate("noteNew()"); await NA.wait_for_timeout(100); await NA.evaluate("switchTab('today')"); await NA.wait_for_timeout(900)
            check(await NA.evaluate("activeNotes().every(n => (n.title||'').trim() || (n.text||'').trim())"), "Leere Notiz wird beim Verlassen verworfen")
            # Fehlende Tabelle (älteres Backend) bricht Aufgaben-Sync nicht
            db404 = DB(); del db404.t["notes"]; db404.put("tasks", T("TX", "Aufgabe trotz fehlender Notiz-Tabelle"))
            NC = await device(db404)
            check(await NC.evaluate("tasks.some(t=>t.id==='TX')"), "Ohne Notiz-Tabelle laden Aufgaben trotzdem")
            await NA.context.close(); await NB.context.close(); await NC.context.close()

        # ── 15) Abgehakte Routine springt nicht zurück, wenn ein anderes Gerät mit altem Stand öffnet ──
        if await A.evaluate("typeof afterCloudLoad === 'function'"):
            import datetime as _dt
            today = _dt.date.today()
            d = lambda n: (today + _dt.timedelta(days=n)).isoformat()
            iso = lambda h: (_dt.datetime.utcnow() + _dt.timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
            dbR = DB()
            # Cloud: Gerät A hat vor 1 Std. abgehakt (Datum weitergeschoben) bzw. umbenannt
            dbR.put("tasks", T("R1", "Feiertage erfassen", recurring="monthly", horizon="month", due=d(28), places=["Lohnabrechnung"], people=[], updatedAt=iso(-1)))
            dbR.put("tasks", T("O1", "Edenred neu benannt", horizon="week", due=d(-1), updatedAt=iso(-1)))
            dbR.put("tasks", T("R2", "TaDaa-Liste versenden", recurring="daily", due=d(-1), updatedAt=iso(-1)))
            dbR.put("done_log", {"id": "R1", "date": d(0)})
            # Gerät B: alter lokaler Stand von vorgestern (Ort noch als Person, Datum alt)
            stale = [T("R1", "Feiertage erfassen", recurring="monthly", horizon="month", due=d(-2), people=[{"name": "Lohnabrechnung", "role": "discuss"}], updatedAt=iso(-48)),
                     T("O1", "Edenred alt", horizon="week", due=d(-1), updatedAt=iso(-48)),
                     T("R2", "TaDaa-Liste versenden", recurring="daily", due=d(-1), updatedAt=iso(-48))]
            ctx = await b.new_context(viewport={"width": 390, "height": 844}, service_workers="block", timezone_id="Europe/Berlin", locale="de-DE")
            await ctx.route("**/*supabase.co/**", dbR.handle)
            await ctx.route("**/fonts.g*/**", lambda r: r.fulfill(status=200, body=""))
            await ctx.add_init_script("if (!sessionStorage.getItem('s15')) { sessionStorage.setItem('s15','1'); localStorage.setItem('iab_tasks_v2', " + json.dumps(json.dumps(stale)) + "); }")
            await ctx.add_init_script("localStorage.setItem('iab_session', JSON.stringify({access_token:'x',refresh_token:'y',expires_at: Math.floor(Date.now()/1000)+3600, user:{id:'u'}}))")
            B = await ctx.new_page(); B.on("pageerror", lambda e: errs.append("PAGEERROR " + str(e)[:200]))
            await B.goto(f"http://localhost:{port}/aufgaben/"); await B.wait_for_timeout(2500)
            r1 = dbR.t["tasks"]["R1"]["data"]
            check(r1["due"] == d(28) and await B.evaluate(f"tasks.find(t=>t.id==='R1').due") == d(28),
                  f"Abgehakte Routine bleibt beim nächsten Termin, auch wenn ein Gerät mit altem Stand öffnet (Cloud {r1['due']})")
            check(await B.evaluate("switchTab('overdue'); !document.getElementById('card-R1')"), "Abgehakte Routine erscheint nicht mehr unter Überfällig")
            o1 = dbR.t["tasks"]["O1"]["data"]
            check(o1["title"] == "Edenred neu benannt" and await B.evaluate("tasks.find(t=>t.id==='O1').horizon") == "today",
                  f"Automatik (Heute) läuft auf dem aktuellen Stand und überschreibt keine neuere Änderung ({o1['title']}, {o1.get('horizon')})")
            # A hakt R2 ab, während B offen ist → B holt den Stand beim Zurückkehren
            A2 = await device(dbR)
            await A2.evaluate("switchTab('today')"); await A2.wait_for_timeout(150)
            await A2.evaluate(f"checkTask('R2', {E})"); await A2.wait_for_timeout(1300)
            check(dbR.t["tasks"]["R2"]["data"]["due"] > d(0), "Gerät A: Abhaken schiebt das Datum weiter und lädt hoch")
            await B.evaluate("lastCloudLoadAt = Date.now() - 120000; backgroundSync()"); await B.wait_for_timeout(1500)
            check(await B.evaluate("tasks.find(t=>t.id==='R2').due") > d(0) and dbR.t["tasks"]["R2"]["data"]["due"] > d(0),
                  "Gerät B übernimmt das Abhaken beim Zurückkehren in die App")
            await A2.context.close(); await ctx.close()

        check(not errs, "Keine JavaScript-Fehler" + (f": {errs}" if errs else ""))
        await b.close()

port = 8791
root = tempfile.mkdtemp(); os.makedirs(root + "/aufgaben")
for f in os.listdir(APP):
    if f.split(".")[-1] in ("html", "js", "json", "png"): shutil.copy(os.path.join(APP, f), root + "/aufgaben/")
srv = subprocess.Popen([sys.executable, "-m", "http.server", str(port)], cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(1)
try:
    asyncio.run(main(port))
finally:
    srv.terminate()
print(f"== {NAME}: {len(results)} bestanden, {len(problems)} fehlgeschlagen")
for r in results + problems: print("  " + r)
sys.exit(1 if problems else 0)
