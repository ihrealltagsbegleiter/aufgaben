#!/usr/bin/env python3
"""Browser-Regressionstest der Aufgaben-PWA mit simuliertem Supabase.
Aufruf: regression_test.py <app-ordner> <name>"""
import asyncio, json, subprocess, sys, time, os, shutil, tempfile
from playwright.async_api import async_playwright

APP, NAME = sys.argv[1], sys.argv[2]
FORBIDDEN = ["Frosch", "Frösche", "🐸", "Review", "Kalender", "Overwhelm", "Ausweichen", "🙈", "überfordert",
             "Impact", "Aufwand", "Energie", "★", "≤15", "🔅", "Realitäts-Check", "Zerlegen", "🧩", "📞", "Telefonieren", "people pleasing", "@kontext", "in Wahrheit"]

def t(id, title, **kw):
    d = {"id": id, "title": title, "horizon": "today", "impact": 3, "recurring": "none", "created": "2026-11-01"}
    d.update(kw); return {"id": id, "data": d, "updated_at": "2026-11-30T20:00:00Z"}

SEED = [t(f"T{i}", f"Heute-Aufgabe {i}") for i in range(1, 6)] + [
    t("TF", "Alter Frosch", frog=True, dread=5),
    t("TA", "Alte Ausweich-Aufgabe", avoidance=True),
    t("TR", "Routine", recurring="daily"),
    t("TW", "Wochen-Aufgabe", horizon="week"),
    t("TI", "Eingangs-Aufgabe", horizon=None),
    t("TS", "Angefangen", started=True, startedAt="2026-11-01T10:00:00Z"),
    t("TP", "Projekt-Aufgabe", projectId="P1", impact=5, effort="l", energy="high",
      subtasks=[{"id": "S1", "title": "Teil 1", "done": True}]),
    t("TWa", "Wartet", waiting=True, horizon="today", waitingFor="Steuerbüro", waitingSince="2026-11-20",
      waitingDue="2026-11-25", waitingNote="Unterlagen nachgereicht", projectId="P1", context="phone",
      note="Rückfrage zur Umsatzsteuer", due="2026-12-05", eisen=2),
]

IDEAS_REMOTE = [
    {"id": "IR1", "data": {"id": "IR1", "text": "Remote-Idee", "created": "2026-11-20T10:00:00Z", "updatedAt": "2026-11-20T10:00:00Z"}},
    {"id": "IR2", "data": {"id": "IR2", "text": "Lokal gelöschte Idee", "created": "2026-11-20T10:00:00Z", "updatedAt": "2026-11-20T10:00:00Z"}},
    {"id": "IR3", "data": {"id": "IR3", "text": "Remote neuer", "created": "2026-11-20T10:00:00Z", "updatedAt": "2026-11-29T10:00:00Z"}},
]
PROJ_DB = {
    "P1": {"id": "P1", "data": {"id": "P1", "name": "Testprojekt", "color": "#c8a96e", "status": "active"}},
    "PDUP": {"id": "PDUP", "data": {"id": "PDUP", "name": "Doppelt", "color": "#c8a96e", "status": "active", "deleted": True, "deletedAt": "2026-11-30T21:00:00Z"}},
    "PDEL": {"id": "PDEL", "data": {"id": "PDEL", "name": "Wird gelöscht", "color": "#c8a96e", "status": "active"}},
}
TASK_DB = {row["id"]: row for row in SEED}
results, problems = [], []
def check(cond, msg):
    (results if cond else problems).append(("✔ " if cond else "✘ ") + msg)

async def main(port):
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
        ctx = await b.new_context(viewport={"width": 390, "height": 844}, service_workers="block",
                                  timezone_id="Europe/Berlin", locale="de-DE")
        posts = []
        async def handle(route):
            r = route.request
            if r.method == "POST" and "/rest/v1/" in r.url:
                posts.append((r.url.split("/rest/v1/")[1], json.loads(r.post_data or "[]")))
                if r.url.split("/rest/v1/")[1].startswith("tasks"):
                    for row in json.loads(r.post_data or "[]"): TASK_DB[row["id"]] = row
                if r.url.split("/rest/v1/")[1].startswith("projects"):
                    for row in json.loads(r.post_data or "[]"): PROJ_DB[row["id"]] = row
                await route.fulfill(status=201, body="")
            elif r.method == "GET" and "/rest/v1/tasks" in r.url:
                await route.fulfill(status=200, content_type="application/json", body=json.dumps(list(TASK_DB.values())))
            elif r.method == "GET" and "/rest/v1/ideas" in r.url:
                await route.fulfill(status=200, content_type="application/json", body=json.dumps(IDEAS_REMOTE))
            elif r.method == "GET" and "/rest/v1/projects" in r.url:
                await route.fulfill(status=200, content_type="application/json", body=json.dumps(list(PROJ_DB.values())))
            elif "/rest/v1/" in r.url:
                await route.fulfill(status=200, content_type="application/json", body="[]")
            else:
                await route.fulfill(status=204, body="")
        await ctx.route("**/*supabase.co/**", handle)
        await ctx.route("**/fonts.googleapis.com/**", lambda r: r.fulfill(status=200, body=""))
        await ctx.route("**/fonts.gstatic.com/**", lambda r: r.fulfill(status=200, body=""))
        pg = await ctx.new_page()
        errs = []
        pg.on("pageerror", lambda e: errs.append("PAGEERROR " + str(e)[:200]))
        pg.on("console", lambda m: m.type == "error" and "Failed to load resource" not in m.text and errs.append("console " + m.text[:200]))
        pg.on("dialog", lambda d: asyncio.ensure_future(d.accept()))
        await pg.add_init_script("""if (!sessionStorage.getItem('seeded')) { sessionStorage.setItem('seeded','1');
          localStorage.setItem('iab_anthropic_key_v1','sk-ant-test');
          localStorage.setItem('iab_projects_v1', JSON.stringify([{id:'PDUP', name:'Doppelt', color:'#c8a96e', status:'active'}]));
          localStorage.setItem('iab_ideas_v1', JSON.stringify([
            {id:'IR2', text:'Lokal gelöschte Idee', created:'2026-11-20T10:00:00Z', updatedAt:'2026-11-25T10:00:00Z', deleted:true},
            {id:'IR3', text:'Lokal älter', created:'2026-11-20T10:00:00Z', updatedAt:'2026-11-21T10:00:00Z'}])); }""")
        await pg.add_init_script("localStorage.setItem('iab_session', JSON.stringify({access_token:'x',refresh_token:'y',expires_at: Math.floor(Date.now()/1000)+3600, user:{id:'u',email:'a@b.de'}}))")
        await pg.goto(f"http://localhost:{port}/aufgaben/"); await pg.wait_for_timeout(2500)
        check(await pg.evaluate("tasks.length") == len(SEED), f"Daten geladen ({len(SEED)} Aufgaben)")
        if await pg.evaluate("typeof activeIdeas === 'function'"):
            check(await pg.evaluate("localStorage.getItem('iab_anthropic_key_v1')") is None, "Gespeicherter KI-Schlüssel vom Gerät entfernt")
            ai = await pg.evaluate("activeIdeas().map(i=>i.text).sort()")
            check(ai == ["Remote neuer", "Remote-Idee"], f"Ideen-Abgleich: Löschung gewinnt, neuere Änderung gewinnt ({ai})")

        found = set()
        async def scan(where):
            txt = await pg.evaluate("document.body.innerText")
            for w in FORBIDDEN:
                if w in txt and w not in ("Alter Frosch",):
                    # Aufgabentitel "Alter Frosch"/"Ausweich-Aufgabe" sind Testdaten, keine UI
                    cleaned = txt.replace("Alter Frosch", "").replace("Alte Ausweich-Aufgabe", "")
                    if w in cleaned: found.add(f"{w} @ {where}")

        tabs = await pg.evaluate("[...document.querySelectorAll('.nav-item[data-tab]')].map(e=>e.dataset.tab)")
        check("calendar" not in tabs, f"Kalender nicht mehr in Navigation (Tabs: {', '.join(tabs)})")
        for tab in tabs:
            await pg.evaluate(f"switchTab('{tab}')"); await pg.wait_for_timeout(150)
            await scan("Tab " + tab)
        segs = await pg.evaluate("switchTab('focus'); [...document.querySelectorAll('.subnav-seg')].map(e=>e.innerText.trim())")
        check(segs == [] and await pg.evaluate("!!document.querySelector('.matrix-grid')"), f"Fokus zeigt direkt die Matrix (Segmente: {segs})")
        await scan("Fokus/Matrix")

        # Heute: alle Aufgaben sichtbar, kein Overwhelm-Banner
        await pg.evaluate("switchTab('today')"); await pg.wait_for_timeout(200)
        cards = await pg.evaluate("document.querySelectorAll('#task-list .task-card').length")
        banner = await pg.evaluate("!!document.querySelector('.wip-banner')")
        check(cards >= 9 and not banner, f"Heute zeigt alle Aufgaben ohne Ausblenden ({cards} Karten, Banner={banner})")
        check(not await pg.evaluate("!!document.querySelector('.tag-frog, .is-frog')"), "Keine Frosch-Markierung auf Karten")
        tagtxt = await pg.evaluate("document.getElementById('task-list').textContent")
        check("Testprojekt" in tagtxt and "Angefangen" in tagtxt, "Projekt- und Angefangen-Markierung auf Karten vorhanden")
        sortkeys = await pg.evaluate("[...document.querySelectorAll('.sort-menu-item')].map(e=>e.dataset.key)")
        check("impact" not in sortkeys and len(sortkeys) >= 5, f"Sortiermenü ohne Impact: {sortkeys}")
        await pg.evaluate("setSortKey('due')"); await pg.wait_for_timeout(100); await pg.evaluate("setSortKey('urgency')")
        await pg.evaluate("switchTab('today')"); await pg.wait_for_timeout(100)
        check(not await pg.evaluate("!!document.querySelector('[title=\"Review\"]')"), "Review-Knopf entfernt")
        check(not await pg.evaluate("!!document.getElementById('review-overlay')"), "Review-Dialog entfernt")

        # Bearbeiten einer Alt-Frosch-Aufgabe: Datenfeld bleibt erhalten
        await pg.evaluate("openEditModal('TF', {stopPropagation(){}})"); await pg.wait_for_timeout(200)
        await scan("Bearbeiten-Dialog")
        check(not await pg.evaluate("!!document.getElementById('f-frog')"), "Frosch-Feld im Dialog entfernt")
        await pg.evaluate("document.getElementById('f-title').value='Alter Frosch (bearbeitet)'; saveTask()"); await pg.wait_for_timeout(1200)
        tf = await pg.evaluate("tasks.find(t=>t.id==='TF')")
        check(tf and tf["title"].endswith("(bearbeitet)") and tf.get("frog") is True and tf.get("dread") == 5,
              "Bearbeiten speichert, Alt-Datenfeld frog/dread bleibt erhalten")
        await pg.evaluate("openEditModal('TP', {stopPropagation(){}})"); await pg.wait_for_timeout(150)
        check(not await pg.evaluate("!!document.querySelector('#impact-stars, #effort-pills, #energy-pills')"), "Impact/Aufwand/Energie-Felder im Dialog entfernt")
        await pg.evaluate("saveTask()"); await pg.wait_for_timeout(300)
        tp = await pg.evaluate("tasks.find(t=>t.id==='TP')")
        check(tp and tp.get("impact") == 5 and tp.get("effort") == "l" and tp.get("energy") == "high" and tp.get("projectId") == "P1",
              "Bearbeiten: Alt-Datenfelder impact/effort/energy + Projekt bleiben erhalten")
        await pg.evaluate("ttStart('TP', null)"); await pg.wait_for_timeout(200)
        t0 = await pg.evaluate("document.getElementById('tt-time').textContent")
        await pg.wait_for_timeout(2300)
        t1 = await pg.evaluate("document.getElementById('tt-time').textContent")
        check(t0 == "00:00" and t1 in ("00:02", "00:03"), f"Timer zählt ab 0 hoch ({t0} → {t1})")
        check(not await pg.evaluate("document.getElementById('tt-float').classList.contains('overtime')"), "Timer ohne Überzeit-/Countdown-Modus")
        await pg.evaluate("ttState.startedAt -= 3725*1000; ttTick()")
        t2 = await pg.evaluate("document.getElementById('tt-time').textContent")
        check(t2.startswith("1:02:"), f"Timer zeigt Stunden ab 60 Min ({t2})")
        await pg.evaluate("ttStop(true)"); await pg.wait_for_timeout(100)
        check(await pg.evaluate("tasks.find(t=>t.id==='TP').timeSpent") >= 62, "Gestoppte Zeit wird an der Aufgabe erfasst")

        # Neue Aufgabe über Dialog
        await pg.evaluate("openAddModal()"); await pg.wait_for_timeout(150)
        await pg.evaluate("document.getElementById('f-title').value='Neu per Dialog'; saveTask()"); await pg.wait_for_timeout(300)
        nt = await pg.evaluate("tasks.find(t=>t.title==='Neu per Dialog')")
        check(nt and nt.get("frog") is False, "Neue Aufgabe per Dialog angelegt")

        # Schnellerfassung: drei Modi
        await pg.evaluate("openQuick()"); await pg.wait_for_timeout(200)
        await scan("Schnellerfassung")
        modes = await pg.evaluate("[...document.querySelectorAll('#quick-mode-row .quick-alt-btn')].map(e=>e.id)")
        check(modes[:3] == ["quick-capture-btn", "quick-done-btn", "quick-started-btn"] and "pa-avoid-btn" not in modes, f"Schnellerfassungs-Modi: {modes}")
        await pg.evaluate("document.getElementById('quick-input').value='Schnell morgen'; quickSubmit()"); await pg.wait_for_timeout(400)
        check(await pg.evaluate("tasks.some(t=>t.title==='Schnell')"), "Schnellerfassung → Eingang (mit Datum-Parser)")
        logn = await pg.evaluate("logEntries.length")
        await pg.evaluate("setQuickMode('done'); document.getElementById('quick-input').value='Ungeplant erledigt'; quickSubmit()"); await pg.wait_for_timeout(400)
        check(await pg.evaluate("logEntries.length") == logn + 1, "Schnellerfassung → Schon erledigt (Protokoll)")
        await pg.evaluate("setQuickMode('started'); document.getElementById('quick-input').value='Offene Schleife'; quickSubmit()"); await pg.wait_for_timeout(400)
        check(await pg.evaluate("tasks.some(t=>t.title==='Offene Schleife' && t.started)"), "Schnellerfassung → Angefangen")
        await pg.keyboard.press("Escape"); await pg.wait_for_timeout(150)

        # Erledigen
        await pg.evaluate("switchTab('today'); checkTask('T1', {stopPropagation(){}, clientX:0, clientY:0})"); await pg.wait_for_timeout(1800)
        toast = await pg.evaluate("document.getElementById('toast').innerText")
        check(await pg.evaluate("!tasks.some(t=>t.id==='T1')") and "Erledigt" in toast, f"Aufgabe erledigen (Meldung: {toast!r})")

        # Warteliste: volle Kartendarstellung
        await pg.evaluate("switchTab('waiting')"); await pg.wait_for_timeout(200)
        wtxt = await pg.evaluate("document.getElementById('task-list').textContent")
        need = ["Steuerbüro", "Testprojekt", "Unterlagen nachgereicht", "seit 20.11.2026", "QII"]
        miss = [w for w in need if w not in wtxt]
        check(not miss, f"Warteliste zeigt Projekt, Warte-Details, Eisenhower (fehlt: {miss})")
        check(await pg.evaluate("!!document.querySelector('#card-TWa .task-expand-btn')"), "Warteliste: Karte aufklappbar wie überall")
        if not await pg.evaluate("typeof setContextPill === 'function'"):
            check(not await pg.evaluate("!!document.querySelector('#context-pills, #fp-context, [id$=-context].qe-panel')"), "Kontext: Dialogfeld, Filter und Schnellbearbeitung entfernt")
            await pg.evaluate("openEditModal('TWa', {stopPropagation(){}})"); await pg.wait_for_timeout(100)
            await pg.evaluate("saveTask()"); await pg.wait_for_timeout(200)
            check(await pg.evaluate("tasks.find(t=>t.id==='TWa').context") == "phone", "Kontext: Alt-Datenfeld bleibt beim Bearbeiten erhalten")
            await pg.evaluate("switchTab('waiting')"); await pg.wait_for_timeout(150)
        check(await pg.evaluate("document.getElementById('card-TWa').classList.contains('wait-overdue')") and "Nachhaken überfällig" in wtxt,
              "Warteliste: überfälliges Nachhaken sichtbar (roter Rand + Hinweis)")
        await pg.evaluate("forceExpand('TWa', {stopPropagation(){}})"); await pg.wait_for_timeout(150)
        btns = await pg.evaluate("[...document.querySelectorAll('#card-TWa .task-actions button')].map(b=>b.textContent.trim())")
        check("Rückfrage zur Umsatzsteuer" in await pg.evaluate("document.getElementById('card-TWa').textContent"), "Warteliste: Notiz beim Aufklappen sichtbar (wie überall)")
        check(all(any(k in b for b in btns) for k in ["Reaktivieren", "Warten bearbeiten", "Timer", "Bearbeiten", "Löschen"]), f"Warteliste: volle Aktionsleiste ({btns})")
        if await pg.evaluate("!!document.getElementById('qep-TWa-waitdue')"):
            wp = await pg.evaluate("[...document.querySelectorAll('#card-TWa .qe-panel')].map(p=>p.id.split('-').pop())")
            check(wp == ["waitdue", "due"], f"Warte-Aufgabe aufgeklappt: Nachhaken + Fällig ({wp})")
            await pg.evaluate("qeSetField('TWa','waitingDue','2099-01-15',{stopPropagation(){}})"); await pg.wait_for_timeout(200)
            tw = await pg.evaluate("tasks.find(t=>t.id==='TWa')")
            check(tw["waitingDue"] == "2099-01-15" and tw["due"] == "2026-12-05", "Nachhak-Datum direkt änderbar (Fälligkeit unverändert)")
            check(not await pg.evaluate("document.getElementById('card-TWa').classList.contains('wait-overdue')")
                  and "Nachhaken 15.01.2099" in await pg.evaluate("document.getElementById('card-TWa').textContent"), "Nach Änderung: kein Überfällig-Hinweis mehr, neues Datum sichtbar")
            await pg.evaluate("openWaitModal('TWa', {stopPropagation(){}}); document.getElementById('fw-note').value='Neue Notiz'; saveWait()"); await pg.wait_for_timeout(200)
            tw = await pg.evaluate("tasks.find(t=>t.id==='TWa')")
            check(tw["waitingSince"] == "2026-11-20" and tw["waitingNote"] == "Neue Notiz" and tw["waitingDue"] == "2099-01-15", "Warten bearbeiten: „seit“ bleibt erhalten")
            await pg.evaluate("switchTab('waiting'); forceExpand('TWa', {stopPropagation(){}})"); await pg.wait_for_timeout(150)
        await pg.evaluate("unWaitTask('TWa', {stopPropagation(){}})"); await pg.wait_for_timeout(300)

        check(await pg.evaluate("!tasks.find(t=>t.id==='TWa').waiting"), "Warteliste: Reaktivieren funktioniert")

        # Aufgeklappte Karte: nur Zeitraum, Datum und Knöpfe
        await pg.evaluate("switchTab('today'); expandedIds.clear(); forceExpand('T2', {stopPropagation(){}})"); await pg.wait_for_timeout(150)
        panels = await pg.evaluate("[...document.querySelectorAll('#card-T2 .qe-panel')].filter(p=>getComputedStyle(p).display!=='none').map(p=>p.id.split('-').pop())")
        check(panels == ["horizon", "due"], f"Aufgeklappt: nur Zeitraum + Datum sichtbar ({panels})")
        check(not await pg.evaluate("!!document.querySelector('#card-T2 .task-meta')"), "Aufgeklappt: keine doppelte Markierungszeile")
        await pg.evaluate("setHorizonDirect('T2','week',{stopPropagation(){}})"); await pg.wait_for_timeout(100)
        check(await pg.evaluate("tasks.find(t=>t.id==='T2').horizon") == "week", "Aufgeklappt: Zeitraum ändern")
        await pg.evaluate("switchTab('planned'); forceExpand('T2', {stopPropagation(){}})"); await pg.wait_for_timeout(150)
        await pg.evaluate("qeSetField('T2','due','2026-12-24',{stopPropagation(){}}); qeSetField('T2','due_time','09:30',{stopPropagation(){}})"); await pg.wait_for_timeout(150)
        t2 = await pg.evaluate("tasks.find(t=>t.id==='T2')")
        check(t2["due"] == "2026-12-24" and t2["due_time"] == "09:30", "Aufgeklappt: Datum und Uhrzeit setzen")
        check(await pg.evaluate("document.querySelector('#qep-T2-due input[type=date]')?.value") == "2026-12-24", "Aufgeklappt: Datumsfeld zeigt gesetztes Datum")

        # Zerlegen entfernt, Alt-Schritte bleiben in den Daten
        await pg.evaluate("switchTab('today'); forceExpand('TP', {stopPropagation(){}})"); await pg.wait_for_timeout(200)
        check(not await pg.evaluate("!!document.querySelector('.st-add-input, .st-list, .st-progress, [id^=ai-btn]')"), "Zerlegen (Schritte + KI) auf aufgeklappter Karte entfernt")
        await scan("aufgeklappte Karte")
        check(await pg.evaluate("tasks.find(t=>t.id==='TP').subtasks.length") == 1, "Alt-Datenfeld subtasks bleibt erhalten")
        expanded_ok = await pg.evaluate("!!document.querySelector('#card-TP .task-actions')")
        check(expanded_ok, "Aufgeklappte Karte zeigt weiterhin Aktionen (Timer/Warten)")

        # Ideen
        if await pg.evaluate("typeof activeIdeas === 'function'"):
            await pg.evaluate("switchTab('ideas')"); await pg.wait_for_timeout(200)
            await scan("Ideen")
            n0 = await pg.evaluate("activeIdeas().length")
            await pg.fill("#idea-input", "Neue Idee\nmit Details"); await pg.evaluate("ideaAdd()"); await pg.wait_for_timeout(1200)
            check(await pg.evaluate("activeIdeas().length") == n0 + 1 and await pg.evaluate("document.querySelectorAll('.idea-card').length") == n0 + 1, "Idee im Ideen-Tab angelegt und angezeigt")
            check(await pg.evaluate("document.getElementById('badge-ideas').textContent") == str(n0 + 1), "Ideen-Zähler in der Navigation")
            check(any(tbl == "ideas" for tbl, _ in posts), "Idee wird nach Supabase (Tabelle ideas) synchronisiert")
            nid = await pg.evaluate("activeIdeas().find(i=>i.text.startsWith('Neue Idee')).id")
            await pg.evaluate(f"ideaEditStart('{nid}')"); await pg.wait_for_timeout(100)
            await pg.fill(f"#idea-edit-{nid}", "Neue Idee (geändert)\nmit Details"); await pg.evaluate(f"ideaEditSave('{nid}')"); await pg.wait_for_timeout(200)
            check(await pg.evaluate(f"ideas.find(i=>i.id==='{nid}').text.startsWith('Neue Idee (geändert)')"), "Idee bearbeiten")
            tn = await pg.evaluate("tasks.length")
            await pg.evaluate("openQuick(); setQuickMode('idea'); document.getElementById('quick-input').value='Idee per Schnellerfassung morgen 14 uhr'; quickSubmit()"); await pg.wait_for_timeout(400)
            check(await pg.evaluate("activeIdeas().some(i=>i.text==='Idee per Schnellerfassung morgen 14 uhr')") and await pg.evaluate("tasks.length") == tn,
                  "Schnellerfassung → 💡 Idee (unverändert, keine Aufgabe)")
            await pg.keyboard.press("Escape")
            await pg.evaluate(f"switchTab('ideas'); ideaToTask('{nid}')"); await pg.wait_for_timeout(300)
            nt = await pg.evaluate("tasks.find(t=>t.fromIdea)")
            check(nt and nt["title"] == "Neue Idee (geändert)" and nt["note"] == "mit Details" and nt["horizon"] is None
                  and await pg.evaluate(f"!activeIdeas().some(i=>i.id==='{nid}')"), "Idee → Aufgabe im Eingang (Titel + Notiz), Idee verschwindet")
            # Aufgabe → Idee → Aufgabe (Felder bleiben erhalten, kein Wiederauftauchen nach Sync)
            if await pg.evaluate("typeof taskToIdea === 'function'"):
                await pg.evaluate("switchTab('today'); forceExpand('TP', {stopPropagation(){}})"); await pg.wait_for_timeout(150)
                check(await pg.evaluate("!!document.querySelector(`#card-TP [onclick^=\"taskToIdea\"]`)"), "Knopf „💡 Zur Idee“ auf aufgeklappter Aufgabe")
                await pg.evaluate("taskToIdea('TP', {stopPropagation(){}})"); await pg.wait_for_timeout(1200)
                idea = await pg.evaluate("activeIdeas().find(i=>i.fromTask && i.text==='Projekt-Aufgabe')")
                check(idea is not None and await pg.evaluate("!tasks.some(t=>t.id==='TP')"), "Aufgabe → Idee: Aufgabe weg, Idee mit Titel angelegt")
                check(TASK_DB["TP"]["data"].get("deleted") is True, "Aufgabe → Idee: Lösch-Marker für die Aufgabe synchronisiert")
                await pg.evaluate("manualSync()"); await pg.wait_for_timeout(1500)
                check(await pg.evaluate("!tasks.some(t=>t.id==='TP')") and await pg.evaluate("activeIdeas().some(i=>i.text==='Projekt-Aufgabe')"),
                      "Nach Sync: Aufgabe bleibt weg, Idee bleibt")
                await pg.evaluate(f"switchTab('ideas'); ideaToTask('{idea['id']}')"); await pg.wait_for_timeout(400)
                back = await pg.evaluate("tasks.find(t=>t.title==='Projekt-Aufgabe')")
                check(back and back["id"] != "TP" and back.get("projectId") == "P1" and back.get("horizon") == "today" and back.get("subtasks"),
                      "Idee → Aufgabe stellt Projekt, Horizont und Daten der früheren Aufgabe wieder her")
                await pg.evaluate("manualSync()"); await pg.wait_for_timeout(1500)
                check(await pg.evaluate("tasks.filter(t=>t.title==='Projekt-Aufgabe').length") == 1, "Nach Sync genau eine Aufgabe (kein Duplikat, kein Verlust)")
            # Ideen Projekten zuordnen
            if await pg.evaluate("typeof ideaSetProject === 'function'"):
                await pg.evaluate("switchTab('ideas')"); await pg.wait_for_timeout(100)
                await pg.select_option("#idea-project", "P1"); await pg.fill("#idea-input", "Idee fürs Projekt"); await pg.evaluate("ideaAdd()"); await pg.wait_for_timeout(200)
                ip = await pg.evaluate("activeIdeas().find(i=>i.text==='Idee fürs Projekt')")
                check(ip and ip.get("projectId") == "P1", "Idee beim Erfassen einem Projekt zuordnen")
                hdrs = await pg.evaluate("[...document.querySelectorAll('#task-list .section-label')].map(e=>e.textContent)")
                check(any("Ohne Projekt" in h for h in hdrs) and any("Testprojekt" in h for h in hdrs) and "Ohne Projekt" in hdrs[0], f"Ideen nach Projekt gruppiert, ohne Projekt zuerst ({hdrs})")
                rid = await pg.evaluate("activeIdeas().find(i=>!i.projectId).id")
                await pg.evaluate(f"ideaSetProject('{rid}','P1')"); await pg.wait_for_timeout(1200)
                check(await pg.evaluate(f"ideas.find(i=>i.id==='{rid}').projectId") == "P1" and any(r["data"].get("projectId") == "P1" and r["id"] == rid for tbl, rows in posts if tbl == "ideas" for r in rows),
                      "Projekt einer Idee nachträglich zuordnen + synchronisieren")
                await pg.evaluate("openQuick(); setQuickMode('idea'); document.getElementById('quick-input').value='Schnelle Idee +test'; quickSubmit()"); await pg.wait_for_timeout(300)
                qi = await pg.evaluate("activeIdeas().find(i=>i.text==='Schnelle Idee')")
                check(qi and qi.get("projectId") == "P1", "Schnellerfassung: +projekt ordnet Idee zu (Kürzel entfernt)")
                await pg.keyboard.press("Escape")
                await pg.evaluate(f"switchTab('ideas'); ideaToTask('{qi['id']}')"); await pg.wait_for_timeout(300)
                check(await pg.evaluate("tasks.find(t=>t.title==='Schnelle Idee')?.projectId") == "P1", "Idee → Aufgabe übernimmt das Projekt")
                await pg.evaluate("ideaAddProject=''")
            n1 = await pg.evaluate("activeIdeas().length")
            await pg.evaluate("ideaDelete('IR1')"); await pg.wait_for_timeout(300)
            check(await pg.evaluate("activeIdeas().length") == n1 - 1, "Idee löschen (mit Rückfrage)")
            await pg.evaluate("switchTab('inbox')"); await pg.wait_for_timeout(150)
            check("Idee per Schnellerfassung" not in await pg.evaluate("document.getElementById('task-list').textContent"), "Ideen tauchen nicht in Aufgabenlisten auf")

        # Projekte: Lösch-Marker verhindern Wiederauferstehung aus altem Zwischenspeicher
        if await pg.evaluate("typeof loadPjTombs === 'function'"):
            check(await pg.evaluate("!projects.some(p=>p.id==='PDUP')"), "Als gelöscht markiertes Projekt wird trotz altem Zwischenspeicher nicht angezeigt")
            await pg.evaluate("manualSync()"); await pg.wait_for_timeout(1500)
            check(PROJ_DB["PDUP"]["data"].get("deleted") is True, "Sync lädt gelöschtes Projekt nicht wieder lebend hoch")
            await pg.evaluate("deleteProject('PDEL', {stopPropagation(){}})"); await pg.wait_for_timeout(800)
            check(PROJ_DB["PDEL"]["data"].get("deleted") is True and await pg.evaluate("!projects.some(p=>p.id==='PDEL')"), "Projekt löschen setzt Lösch-Marker")
            await pg.evaluate("manualSync()"); await pg.wait_for_timeout(1500)
            check(await pg.evaluate("!projects.some(p=>p.id==='PDEL')") and await pg.evaluate("projects.some(p=>p.id==='P1')"),
                  "Gelöschtes Projekt bleibt nach Sync weg, andere bleiben")

        # Eingang: alle Einstellungen direkt in der aufgeklappten Karte (v58)
        if await pg.evaluate("typeof inboxFullPanel === 'function'"):
            await pg.evaluate("switchTab('inbox')"); await pg.wait_for_timeout(150)
            badge0 = int(await pg.evaluate("document.getElementById('badge-inbox').textContent"))
            await pg.click("#card-TI .task-expand-btn"); await pg.wait_for_timeout(150)
            n = await pg.evaluate("""({e:document.querySelectorAll('#card-TI .eisen-mini').length, p:!!document.querySelector('#card-TI .inbox-proj'),
                 r:document.querySelectorAll('#card-TI .qe-panel .horizon-pick-btn').length, n:!!document.querySelector('#card-TI .inbox-note'),
                 f:!!document.querySelector('#card-TI .inbox-done-btn')})""")
            check(n == {"e": 4, "p": True, "r": 13, "n": True, "f": True}, f"Eingang: Panel mit Zeitraum, Eisenhower, Projekt, Wiederholung, Notiz, Fertig ({n})")
            await pg.click("#card-TI .horizon-pick-btn:text-is('Woche')"); await pg.wait_for_timeout(150)
            vis = await pg.evaluate("!!document.getElementById('card-TI')")
            check(vis and await pg.evaluate("tasks.find(t=>t.id==='TI').horizon") == "week",
                  "Zeitraum gewählt: Aufgabe bleibt aufgeklappt im Eingang stehen")
            check(int(await pg.evaluate("document.getElementById('badge-inbox').textContent")) == badge0 - 1, "Eingangs-Zähler sinkt sofort")
            await pg.click("#card-TI .eisen-mini >> nth=1"); await pg.wait_for_timeout(150)
            await pg.select_option("#card-TI .inbox-proj", "P1"); await pg.wait_for_timeout(150)
            await pg.fill("#card-TI input[type=date] >> nth=0", "2026-12-10"); await pg.wait_for_timeout(150)
            await pg.click("#card-TI .inbox-note"); await pg.keyboard.type("Unterlagen von Überblick")
            await pg.click("#card-TI .eisen-mini >> nth=2"); await pg.wait_for_timeout(200)   # Klick direkt nach Tippen
            ti = await pg.evaluate("tasks.find(t=>t.id==='TI')")
            check(ti["eisen"] == 3 and ti["note"] == "Unterlagen von Überblick", f"Notiz gespeichert und Folgeklick nicht verschluckt (eisen={ti['eisen']}, note={ti['note']!r})")
            check(ti["projectId"] == "P1" and ti["due"] == "2026-12-10", f"Projekt und Datum gesetzt ({ti['projectId']}, {ti['due']})")
            await pg.click("#card-TI .inbox-note"); await pg.wait_for_timeout(100)
            check(await pg.evaluate("!!document.querySelector('#card-TI .inbox-note')"), "Klick ins Notizfeld klappt Karte nicht zu")
            ov = await pg.evaluate("(()=>{const c=document.getElementById('card-TI');return c.scrollWidth<=c.clientWidth+1})()")
            check(ov, "Panel passt in Handybreite (390 px), kein Überlauf")
            await pg.screenshot(path="/tmp/inbox_panel.png", full_page=False)
            await pg.click("#card-TI .inbox-done-btn"); await pg.wait_for_timeout(300)
            toast = await pg.evaluate("document.getElementById('toast').textContent")
            check(not await pg.evaluate("!!document.getElementById('card-TI')") and "Woche" in toast, f"Fertig: Karte verlässt den Eingang ({toast})")
            await pg.evaluate("switchTab('week')"); await pg.wait_for_timeout(150)
            check(await pg.evaluate("!!document.getElementById('card-TI')"), "Aufgabe steht danach in Woche")
            await pg.wait_for_timeout(1500)
            row = TASK_DB.get("TI", {}).get("data", {})
            check(row.get("horizon") == "week" and row.get("eisen") == 3 and row.get("projectId") == "P1" and row.get("note") == "Unterlagen von Überblick",
                  "Alle Eingangs-Einstellungen synchronisiert")
            # Wiederholung individuell
            await pg.evaluate("tasks.push({id:'TI2',title:'Zweite Eingangsaufgabe',horizon:null,recurring:'none',created:todayStr()}); save(tasks); switchTab('inbox')")
            await pg.wait_for_timeout(150)
            await pg.click("#card-TI2 .task-expand-btn"); await pg.wait_for_timeout(150)
            await pg.click("#card-TI2 .horizon-pick-btn:text-is('Individuell')"); await pg.wait_for_timeout(150)
            await pg.fill("#card-TI2 input[type=number]", "14"); await pg.keyboard.press("Tab"); await pg.wait_for_timeout(150)
            t2 = await pg.evaluate("tasks.find(t=>t.id==='TI2')")
            check(t2["recurring"] == "custom" and t2["recurDays"] == 14 and await pg.evaluate("!!document.getElementById('card-TI2')"),
                  f"Wiederholung individuell (14 T) im Eingang einstellbar ({t2['recurring']}, {t2.get('recurDays')})")
            await pg.click("#card-TI2 .horizon-pick-btn:text-is('Nein')"); await pg.wait_for_timeout(150)
            check(await pg.evaluate("tasks.find(t=>t.id==='TI2').recurring") == "none" and await pg.evaluate("tasks.find(t=>t.id==='TI2').recurDays") is None, "Wiederholung zurück auf Nein")
            await pg.click("#card-TI2 .inbox-done-btn"); await pg.wait_for_timeout(200)
            check(await pg.evaluate("!!document.getElementById('card-TI2')") and "Eingang" in await pg.evaluate("document.getElementById('toast').textContent"),
                  "Fertig ohne Zeitraum: bleibt im Eingang mit Hinweis")
            await pg.evaluate("switchTab('today')"); await pg.wait_for_timeout(100)
            await pg.click("#task-list .task-card .task-expand-btn >> nth=0"); await pg.wait_for_timeout(100)
            check(await pg.evaluate("document.querySelectorAll('#task-list .task-card.expanded').length") == 1
                  and not await pg.evaluate("!!document.querySelector('#task-list .inbox-note')"), "Andere Tabs: aufgeklappte Karte bleibt kompakt")
            await pg.click("#task-list .task-card.expanded .task-expand-btn")

        # Personen: delegieren / besprechen, Filter, Personen-Ansicht (v58)
        if await pg.evaluate("typeof peopleEditorHtml === 'function'"):
            await pg.evaluate("switchTab('inbox')"); await pg.wait_for_timeout(150)
            await pg.click("#card-TI2 .task-expand-btn"); await pg.wait_for_timeout(150)
            await pg.click("#card-TI2 .ppl-role-btn[data-role=delegate]")
            await pg.fill("#card-TI2 .ppl-editor:not(.pl-editor) .ppl-input", "  Jane  "); await pg.keyboard.press("Enter"); await pg.wait_for_timeout(200)
            focused = await pg.evaluate("document.activeElement?.classList.contains('ppl-input')")
            await pg.keyboard.type("Adrian"); await pg.keyboard.press("Enter"); await pg.wait_for_timeout(200)
            pp = await pg.evaluate("tasks.find(t=>t.id==='TI2').people")
            check(pp == [{"name": "Jane", "role": "delegate"}, {"name": "Adrian", "role": "delegate"}] and focused,
                  f"Eingang: zwei Personen per Enter nacheinander (Fokus bleibt im Feld) ({pp})")
            await pg.click("#card-TI2 .ppl-chip >> nth=1 >> .ppl-chip-role"); await pg.wait_for_timeout(150)
            check(await pg.evaluate("tasks.find(t=>t.id==='TI2').people[1].role") == "discuss", "Tipp auf Person wechselt Delegieren ↔ Besprechen")
            await pg.evaluate("document.querySelector('#card-TI2 .ppl-editor').scrollIntoView({block:'center'})"); await pg.screenshot(path="/tmp/ppl_inbox.png")
            await pg.click("#card-TI2 .ppl-role-btn[data-role=discuss]")
            await pg.fill("#card-TI2 .ppl-editor:not(.pl-editor) .ppl-input", "jane"); await pg.keyboard.press("Enter"); await pg.wait_for_timeout(150)
            pp = await pg.evaluate("tasks.find(t=>t.id==='TI2').people")
            check(len(pp) == 2 and pp[0] == {"name": "Jane", "role": "discuss"}, f"Gleicher Name (andere Schreibweise) wird nicht doppelt angelegt ({pp})")
            await pg.click("#card-TI2 .horizon-pick-btn:text-is('Woche')")
            await pg.fill("#card-TI2 .ppl-editor:not(.pl-editor) .ppl-input", "Marie")   # getippt, aber nicht bestätigt
            await pg.click("#card-TI2 .inbox-done-btn"); await pg.wait_for_timeout(300)
            pp = await pg.evaluate("tasks.find(t=>t.id==='TI2').people.map(p=>p.name)")
            check(pp == ["Jane", "Adrian", "Marie"], f"Fertig übernimmt noch getippten Namen ({pp})")
            # Dialog: Vorschläge bekannter Personen, Speichern
            await pg.evaluate("openEditModal('TW', {stopPropagation(){}})"); await pg.wait_for_timeout(200)
            sugg = await pg.evaluate("[...document.querySelectorAll('#f-people-box .ppl-sugg')].map(b=>b.textContent)")
            check({"+ Jane", "+ Adrian", "+ Marie"} <= set(sugg), f"Dialog schlägt bekannte Personen vor ({sugg})")
            await pg.click("#f-people-box .ppl-role-btn[data-role=delegate]")
            await pg.click("#f-people-box .ppl-sugg:text-is('+ Jane')"); await pg.wait_for_timeout(100)
            await pg.evaluate("saveTask()"); await pg.wait_for_timeout(300)
            check(await pg.evaluate("tasks.find(t=>t.id==='TW').people") == [{"name": "Jane", "role": "delegate"}], "Dialog: Person per Vorschlag mit einem Tipp angehängt")
            await pg.evaluate("openAddModal()"); await pg.wait_for_timeout(150)
            check(await pg.evaluate("document.querySelectorAll('#f-people-box .ppl-chip').length") == 0, "Neue Aufgabe startet ohne Personen")
            await pg.evaluate("closeModal()")
            # Name mit Anführungszeichen/Apostroph darf nichts kaputt machen
            await pg.evaluate("""tasks.find(t=>t.id==='TS').people=[{name:"O'Neil \\\"Bob\\\"",role:'discuss'}]; save(tasks); render();""")
            # Filter
            await pg.evaluate("switchTab('planned')"); await pg.wait_for_timeout(150)
            await pg.evaluate("toggleFilterPanel({stopPropagation(){}})"); await pg.wait_for_timeout(150)
            fpills = await pg.evaluate("[...document.querySelectorAll('#fp-person .filter-pill')].map(e=>e.textContent.trim())")
            check(fpills[0] == "Jane" and len(fpills) == 4, f"Filter listet Personen, häufigste zuerst ({fpills})")
            await pg.click("#fp-person .filter-pill:has-text('Jane')"); await pg.wait_for_timeout(150)
            ids = await pg.evaluate("[...document.querySelectorAll('#task-list .task-card')].map(c=>c.id)")
            check(sorted(ids) == ["card-TI2", "card-TW"], f"Filter Jane in „Geplant“ zeigt nur Jane-Aufgaben ({ids})")
            await pg.click("#fp-prole .filter-pill[data-val=delegate]"); await pg.wait_for_timeout(150)
            ids = await pg.evaluate("[...document.querySelectorAll('#task-list .task-card')].map(c=>c.id)")
            check(ids == ["card-TW"], f"Filter Jane + Delegiert ({ids})")
            await pg.click("#fp-person .filter-pill:has-text('Jane')"); await pg.wait_for_timeout(150)
            ids = await pg.evaluate("[...document.querySelectorAll('#task-list .task-card')].map(c=>c.id)")
            check(ids == ["card-TW"], f"Nur „Delegiert“: alle Aufgaben mit irgendeiner delegierten Person ({ids})")
            await pg.click("#fp-prole .filter-pill[data-val=delegate]")
            await pg.click("#fp-person .filter-pill:has-text('Jane')"); await pg.wait_for_timeout(150)
            check(await pg.evaluate("getComputedStyle(document.getElementById('fp-person-all')).display") != "none", "Bei einer Person: Link „Alle Aufgaben mit … (alle Tabs)“")
            check(await pg.evaluate("document.getElementById('filter-panel').getBoundingClientRect().bottom <= innerHeight"), "Filterfenster passt aufs Handy")
            await pg.click("#fp-person-all .filter-pill"); await pg.wait_for_timeout(200)
            await pg.evaluate("clearAllFilters()"); await pg.wait_for_timeout(100)
            # Personen-Ansicht
            check(await pg.evaluate("currentTab") == "person", "Personen-Ansicht geöffnet")
            heads = await pg.evaluate("[...document.querySelectorAll('#task-list .section-label')].map(e=>e.textContent)")
            ids = await pg.evaluate("[...document.querySelectorAll('#task-list .task-card')].map(c=>c.id)")
            check(heads == ["Delegiert an Jane (1)", "Besprechen mit Jane (1)"] and ids == ["card-TW", "card-TI2"],
                  f"Personen-Ansicht gruppiert tab-übergreifend ({heads}, {ids})")
            await pg.screenshot(path="/tmp/ppl_view.png")
            await pg.click("#subnav .filter-pill:has-text('Bob')"); await pg.wait_for_timeout(150)
            ids = await pg.evaluate("[...document.querySelectorAll('#task-list .task-card')].map(c=>c.id)")
            check(ids == ["card-TS"], f"Name mit Apostroph/Anführungszeichen klickbar ({ids})")
            await pg.click("#zk"); await pg.wait_for_timeout(150)
            check(await pg.evaluate("currentTab") == "planned", "Zurück führt in den vorherigen Tab")
            await pg.evaluate("switchTab('week')"); await pg.wait_for_timeout(150)
            await pg.click("#card-TW .task-expand-btn"); await pg.wait_for_timeout(150)
            await pg.click("#card-TW .tag-person"); await pg.wait_for_timeout(150)
            check(await pg.evaluate("currentTab === 'person' && currentPerson === 'Jane'"), "Tipp auf Personen-Markierung öffnet Personen-Ansicht")
            await pg.evaluate("openSearch()"); await pg.fill("#search-input", "adrian"); await pg.wait_for_timeout(300)
            check("Zweite Eingangsaufgabe" in await pg.evaluate("document.getElementById('search-results').textContent"), "Suche findet Aufgaben über Personennamen")
            await pg.keyboard.press("Escape")
            await pg.evaluate("manualSync()"); await pg.wait_for_timeout(1500)
            check(TASK_DB["TW"]["data"].get("people") == [{"name": "Jane", "role": "delegate"}], "Personen werden mit der Aufgabe synchronisiert")
            await pg.evaluate("switchTab('today')")

        # Fokus-Modus streng: nur Titel + Personen (v60)
        await pg.evaluate("""tasks.push({id:'TFO',title:'Fokus-Test',horizon:'today',recurring:'none',projectId:'P1',eisen:1,created:todayStr(),people:[{name:'Christopher',role:'discuss'}]});
            tasks.push({id:'TFS',title:'Fokus angefangen',horizon:'today',recurring:'none',started:true,startedAt:new Date().toISOString(),created:todayStr()}); save(tasks); clearAllFilters(); expandedIds.clear(); if (!focusMode) toggleFocusMode(); switchTab('today');""")
        await pg.wait_for_timeout(200)
        vis = await pg.evaluate("""(() => { const v = el => !!el && getComputedStyle(el).display !== 'none' && el.offsetParent !== null;
            const c = document.getElementById('card-TFO'), s = document.getElementById('card-TFS');
            return { meta: v(c.querySelector('.task-meta')), people: v(c.querySelector('.task-people')), title: v(c.querySelector('.task-title')),
              sel: v(document.querySelector('.sel-toolbar')), badge: v(document.getElementById('badge-today')),
              started: getComputedStyle(s).borderLeftStyle }; })()""")
        check(vis == {"meta": False, "people": False, "title": True, "sel": False, "badge": False, "started": "none"},
              f"Fokus-Modus: zugeklappt nur der Titel – keine Personen, Markierungen, Badges, Auswahlleiste ({vis})")
        await pg.click("#card-TFO .task-expand-btn"); await pg.wait_for_timeout(150)
        check(await pg.evaluate("[...document.querySelectorAll('#card-TFO .qe-panel')].some(e=>getComputedStyle(e).display!=='none') && getComputedStyle(document.querySelector('#card-TFO .task-actions')).display!=='none'"),
              "Fokus-Modus: aufgeklappte Karte zeigt weiterhin alle Infos")
        check(await pg.evaluate("(e=>!!e && getComputedStyle(e).display!=='none' && e.textContent.includes('Christopher'))(document.querySelector('#card-TFO .task-people'))"),
              "Fokus-Modus: Personen erscheinen erst in der aufgeklappten Karte")
        await pg.click("#card-TFO .task-expand-btn"); await pg.wait_for_timeout(100)
        await pg.evaluate("toggleFocusMode()"); await pg.wait_for_timeout(150)
        vis2 = await pg.evaluate("""(() => { const v = el => !!el && getComputedStyle(el).display !== 'none';
            return { meta: v(document.querySelector('#card-TFO .task-meta')), people: v(document.querySelector('#card-TFO .task-people')), sel: v(document.querySelector('.sel-toolbar')), badge: v(document.getElementById('badge-today')) }; })()""")
        check(vis2 == {"meta": True, "people": True, "sel": True, "badge": True}, f"Ohne Fokus-Modus alles wie bisher ({vis2})")
        await pg.evaluate("tasks.push({id:'TWQ',title:'Wartet Fokus',horizon:'today',recurring:'none',waiting:true,waitingFor:'Jane',waitingSince:todayStr(),created:todayStr()}); save(tasks); clearAllFilters(); toggleFocusMode(); switchTab('waiting')"); await pg.wait_for_timeout(150)
        check(await pg.evaluate("(e=>!!e && getComputedStyle(e).display!=='none')(document.querySelector('#card-TWQ .wq-row'))"),
              "Fokus-Modus: in „Warten“ bleiben die Knöpfe „Rückmeldung da“/„+3 Tage“ sichtbar")

        # Routinen: in „Heute“ ausblendbar; „Regelmäßig“ zeigt auch künftige (v60)
        if await pg.evaluate("typeof toggleRoutinesToday === 'function'"):
            await pg.evaluate("""(() => { const add = (id, title, rec, off, extra) => { const d = new Date(); d.setDate(d.getDate() + off);
                tasks.push(Object.assign({ id, title, horizon: 'today', recurring: rec, due: localDateStr(d), created: todayStr() }, extra || {})); };
              add('RA', 'Routine morgen', 'daily', 1); add('RB', 'Routine in 5 Tagen', 'weekly', 5, { due_time: '09:00' });
              add('RC', 'Routine heute', 'daily', 0); add('RD', 'Routine 14-tägig', 'custom', 9, { recurDays: 14 });
              save(tasks); clearAllFilters(); localStorage.removeItem('iab_hide_routines_today_v1'); switchTab('today'); })()""")
            await pg.wait_for_timeout(200)
            on = await pg.evaluate("[!!document.getElementById('card-RC'), +document.getElementById('badge-today').textContent]")
            await pg.click(".routines-toggle"); await pg.wait_for_timeout(200)
            off = await pg.evaluate("[!!document.getElementById('card-RC'), +document.getElementById('badge-today').textContent, document.querySelector('.routines-toggle').textContent]")
            nroutines = await pg.evaluate("getTabTasks('today').filter(t=>t.recurring&&t.recurring!=='none').length")
            check(on[0] and not off[0] and off[1] == on[1] - nroutines and "anzeigen" in off[2],
                  f"Heute: Routinen per Tipp ausblendbar, Zähler ohne Routinen ({on} → {off})")
            await pg.reload(); await pg.wait_for_timeout(2500); await pg.evaluate("switchTab('today')"); await pg.wait_for_timeout(200)
            check(not await pg.evaluate("!!document.getElementById('card-RC')"), "Ausblenden bleibt nach Neustart erhalten")
            await pg.click(".routines-toggle"); await pg.wait_for_timeout(200)
            check(await pg.evaluate("!!document.getElementById('card-RC')"), "Routinen wieder einblendbar")
            await pg.click(".routines-toggle"); await pg.wait_for_timeout(100)
            await pg.evaluate("switchTab('recurring')"); await pg.wait_for_timeout(200)
            order = await pg.evaluate("""[...document.querySelectorAll('#task-list .recur-upcoming-head ~ *')].map(e => e.classList.contains('recur-day-label') ? 'L:' + e.textContent.split(' · ')[0] : e.id).filter(x=>x)""")
            due_now = await pg.evaluate("!!document.getElementById('card-RC') && [...document.querySelectorAll('#task-list .task-card')].findIndex(c=>c.id==='card-RC') < [...document.querySelectorAll('#task-list .task-card')].findIndex(c=>c.id==='card-RA')")
            check(order[:2] == ["L:Morgen", "card-RA"] and order.index("card-RB") < order.index("card-RD") and "card-RC" not in order and due_now,
                  f"Regelmäßig: heute fällige oben, darunter „Demnächst“ nach Datum ({order})")
            check(int(await pg.evaluate("document.getElementById('badge-recurring').textContent")) == await pg.evaluate("getTabTasks('recurring').length"),
                  "Zähler „Regelmäßig“ zählt weiter nur heute Fällige")
            await pg.click("#card-RB .task-expand-btn"); await pg.wait_for_timeout(150)
            await pg.click("#card-RB .task-action-btn:has-text('Bearbeiten')"); await pg.wait_for_timeout(250)
            m = await pg.evaluate("[document.getElementById('f-title').value, document.querySelector('#recur-pills .pill.selected')?.dataset.val]")
            check(m == ["Routine in 5 Tagen", "weekly"], f"Künftige Routine lässt sich bearbeiten ({m})")
            await pg.evaluate("closeModal()")
            await pg.evaluate("tasks = tasks.filter(t => !(t.recurring && t.recurring !== 'none' && isRecurringDueToday(t)) || ['RA','RB','RD'].includes(t.id)); save(tasks); switchTab('recurring')")
            await pg.wait_for_timeout(200)
            txt = await pg.evaluate("document.getElementById('task-list').textContent")
            check("Heute nichts fällig" in txt and "Demnächst" in txt, "Nichts heute fällig: Vorschau trotzdem sichtbar")

        # Notizen (v61)
        if await pg.evaluate("typeof noteNew === 'function'"):
            await pg.evaluate("clearAllFilters(); switchTab('notes')"); await pg.wait_for_timeout(150)
            check("Noch keine Notizen" in await pg.evaluate("document.getElementById('task-list').textContent"), "Notizen-Tab: leerer Zustand mit Erklärung")
            await pg.click("#fab"); await pg.wait_for_timeout(150)
            check(await pg.evaluate("!!document.getElementById('note-editor') && document.activeElement.id === 'note-ed-text'") and not await pg.evaluate("quickOpen"),
                  "+ im Notizen-Tab öffnet neue Notiz, Cursor im Textfeld")
            await pg.keyboard.type("Telefonat mit Krankenkasse\nRückruf bis Freitag, Ansprechpartnerin Frau Weber")
            await pg.wait_for_timeout(100)
            await pg.fill("#note-ed-person", "Jane"); await pg.keyboard.press("Enter"); await pg.wait_for_timeout(150)
            check(await pg.evaluate("document.activeElement.id") == "note-ed-person", "Nach Person hinzufügen bleibt Cursor im Namensfeld")
            await pg.select_option(".note-ed-row select", "P1"); await pg.wait_for_timeout(150)
            n1 = await pg.evaluate("notes.find(n=>n.id===noteEditingId)")
            check(n1["text"].startswith("Telefonat") and n1["people"] == ["Jane"] and n1["projectId"] == "P1", f"Text, Person und Projekt gespeichert ({n1['people']}, {n1['projectId']})")
            await pg.wait_for_timeout(900)
            check(any(tbl == "notes" for tbl, _ in posts), "Notiz wird nach Supabase (Tabelle notes) synchronisiert")
            await pg.click(".note-ed-top .qe-btn"); await pg.wait_for_timeout(150)
            await pg.evaluate("""(() => { const mk = (id, title, text, extra) => notes.push(Object.assign({ id, title, text, people: [], projectId: null, created: '2026-11-20T10:00:00Z', updatedAt: '2026-11-2' + id.slice(-1) + 'T10:00:00Z' }, extra || {}));
              mk('NA1', 'Besprechung Dienstplan', 'Wochenenddienste <b>neu</b> verteilen & prüfen', { people: ['Dirk'] });
              mk('NA2', '', 'Zugangsdaten Lexware liegen im Tresor', { pinned: true });
              mk('NA3', 'Gelöscht', 'Krankenkasse alt', { deleted: true });
              saveNotes(); renderList(); })()""")
            await pg.wait_for_timeout(150)
            order = await pg.evaluate("[...document.querySelectorAll('#notes-list .note-card')].map(c=>c.id)")
            check(order[0] == "note-NA2" and "note-NA3" not in order and len(order) == 3, f"Angeheftete zuerst, gelöschte unsichtbar ({order})")
            check((await pg.evaluate("document.querySelector('#note-NA2 .note-card-title').textContent")).strip().startswith("Zugangsdaten Lexware"), "Ohne Titel: erste Zeile wird Titel")
            await pg.fill("#note-search", "krankenkasse freitag"); await pg.wait_for_timeout(150)
            order = await pg.evaluate("[...document.querySelectorAll('#notes-list .note-card')].map(c=>c.id)")
            check(len(order) == 1 and await pg.evaluate("document.activeElement.id") == "note-search", f"Suche: alle Wörter müssen vorkommen, Fokus bleibt im Suchfeld ({order})")
            check(await pg.evaluate("document.querySelectorAll('#notes-list mark').length") >= 1, "Treffer werden markiert")
            await pg.fill("#note-search", "neu"); await pg.wait_for_timeout(150)
            snip = await pg.evaluate("document.querySelector('#note-NA1 .note-snippet').innerHTML")
            check("&lt;b&gt;" in snip and "<b>" not in snip, "HTML im Notiztext wird nicht ausgeführt")
            await pg.fill("#note-search", "jane"); await pg.wait_for_timeout(150)
            check(await pg.evaluate("[...document.querySelectorAll('#notes-list .note-card')].length") == 1, "Suche findet über Personennamen")
            await pg.fill("#note-search", "")
            await pg.select_option(".note-filters select >> nth=0", "Dirk"); await pg.wait_for_timeout(150)
            check(await pg.evaluate("[...document.querySelectorAll('#notes-list .note-card')].map(c=>c.id)") == ["note-NA1"], "Filter nach Person")
            await pg.select_option(".note-filters select >> nth=0", ""); await pg.wait_for_timeout(100)
            # Globale Suche
            await pg.evaluate("openSearch()"); await pg.fill("#search-input", "tresor"); await pg.wait_for_timeout(300)
            check("Zugangsdaten Lexware" in await pg.evaluate("document.getElementById('search-results').textContent"), "Globale Suche findet Notizen")
            await pg.click(".search-result-note"); await pg.wait_for_timeout(200)
            check(await pg.evaluate("currentTab === 'notes' && noteEditingId === 'NA2'"), "Tipp auf Treffer öffnet die Notiz")
            # Umwandeln
            await pg.click(".note-ed-actions .qe-btn:has-text('Aufgabe')"); await pg.wait_for_timeout(200)
            t = await pg.evaluate("tasks.filter(t=>t.noteRef==='NA2').pop()")
            check(t and t["title"] == "Zugangsdaten Lexware liegen im Tresor" and t["horizon"] is None and await pg.evaluate("activeNotes().some(n=>n.id==='NA2')"),
                  "Notiz → Aufgabe im Eingang, Notiz bleibt")
            await pg.evaluate("noteOpen('NA1')"); await pg.wait_for_timeout(150)
            await pg.click(".note-ed-actions .qe-btn:has-text('Aufgabe')"); await pg.wait_for_timeout(200)
            t2 = await pg.evaluate("tasks.filter(t=>t.noteRef==='NA1').pop()")
            check(t2["title"] == "Besprechung Dienstplan" and t2["note"].startswith("Wochenenddienste") and t2["people"] == [{"name": "Dirk", "role": "discuss"}],
                  "Mit Titel: Titel → Aufgabe, Text → Notiz, Person → Besprechen")
            n0 = await pg.evaluate("activeIdeas().length")
            await pg.click(".note-ed-actions .qe-btn:has-text('Idee')"); await pg.wait_for_timeout(200)
            check(await pg.evaluate("activeIdeas().length") == n0 + 1, "Notiz → Idee")
            await pg.evaluate(f"switchTab('inbox')"); await pg.wait_for_timeout(150)
            await pg.click(f"#card-{t2['id']} .task-expand-btn"); await pg.wait_for_timeout(150)
            await pg.click(f"#card-{t2['id']} .task-action-btn:has-text('Zur Notiz')"); await pg.wait_for_timeout(200)
            check(await pg.evaluate("currentTab === 'notes' && noteEditingId === 'NA1'"), "Aufgabe verweist zurück auf die Notiz")
            # Personen-Ansicht zeigt Notizen
            await pg.evaluate("openPerson('Dirk')"); await pg.wait_for_timeout(200)
            check("Besprechung Dienstplan" in await pg.evaluate("document.getElementById('task-list').textContent")
                  and await pg.evaluate("[...document.querySelectorAll('#task-list .section-label')].some(e=>e.textContent.startsWith('Notizen'))"),
                  "Personen-Ansicht listet Notizen mit dieser Person")
            # Anheften, Löschen, leere Notiz
            await pg.evaluate("noteOpen('NA1')"); await pg.wait_for_timeout(150)
            await pg.click(".note-ed-actions .qe-btn:has-text('Anheften')"); await pg.wait_for_timeout(150)
            check(await pg.evaluate("notes.find(n=>n.id==='NA1').pinned"), "Notiz anheften")
            await pg.click(".note-ed-actions .idea-del"); await pg.wait_for_timeout(200)
            check(await pg.evaluate("notes.find(n=>n.id==='NA1').deleted === true && noteEditingId === null"), "Notiz löschen (mit Rückfrage)")
            cnt = await pg.evaluate("notes.length")
            await pg.click(".note-filters .idea-save"); await pg.wait_for_timeout(100)
            await pg.click(".note-ed-top .qe-btn"); await pg.wait_for_timeout(150)
            check(await pg.evaluate("notes.length") == cnt, "Leere neue Notiz wird beim Schließen verworfen")
            await pg.screenshot(path="/tmp/notes_list.png")
            await pg.evaluate("noteOpen('NA2')"); await pg.wait_for_timeout(150); await pg.screenshot(path="/tmp/notes_edit.png")
            await pg.evaluate("noteClose(); switchTab('today')")

        # „Wo“ (Ort/System) + Delegiert → Warten mit einem Tipp (v63)
        if await pg.evaluate("typeof placesEditorHtml === 'function'"):
            await pg.evaluate("""tasks.push({id:'TM1',title:'Zugangsdaten Lexware',horizon:'today',recurring:'none',created:todayStr(),people:[{name:'lexware',role:'discuss'},{name:'Dirk',role:'discuss'}]},
                {id:'TM2',title:'Überstundenfrage',horizon:'week',recurring:'none',created:todayStr(),people:[{name:'Büro',role:'delegate'},{name:'Lohnabrechnung',role:'discuss'}],places:['Büro']});
              save(tasks); if (typeof afterCloudLoad === 'function') afterCloudLoad(); clearAllFilters(); switchTab('today');""")
            await pg.wait_for_timeout(200)
            m1 = await pg.evaluate("[tasks.find(t=>t.id==='TM1').people, tasks.find(t=>t.id==='TM1').places, tasks.find(t=>t.id==='TM2').people, tasks.find(t=>t.id==='TM2').places]")
            check(m1 == [[{"name": "Dirk", "role": "discuss"}], ["Lexware"], [], ["Büro", "Lohnabrechnung"]],
                  f"Umstellung: 💬 Lexware/Büro/Lohnabrechnung → 📍 Wo, echte Personen bleiben, keine Dubletten ({m1})")
            await pg.evaluate("if (typeof afterCloudLoad === 'function') { afterCloudLoad(); afterCloudLoad(); } render(); render();"); await pg.wait_for_timeout(100)
            check(await pg.evaluate("JSON.stringify(tasks.find(t=>t.id==='TM2').places)") == '["Büro","Lohnabrechnung"]', "Umstellung ist wiederholbar ohne Nebenwirkung")
            # Anzeige: Fokus-Modus zugeklappt nichts, aufgeklappt 📍 + Person
            if not await pg.evaluate("focusMode"): await pg.evaluate("toggleFocusMode()")
            await pg.wait_for_timeout(100)
            check(not await pg.evaluate("(e=>!!e && e.offsetParent!==null)(document.querySelector('#card-TM1 .task-people'))"), "Fokus-Modus zugeklappt: kein 📍 sichtbar")
            await pg.click("#card-TM1 .task-expand-btn"); await pg.wait_for_timeout(150)
            tg = await pg.evaluate("document.querySelector('#card-TM1 .task-people').textContent")
            check("Lexware" in tg and "Dirk" in tg, f"Aufgeklappt: 📍 Lexware und 💬 Dirk ({tg.strip()})")
            # Eingang: Ort per Vorschlag mit einem Tipp, eigener Ort per Enter
            await pg.evaluate("tasks.push({id:'TM3',title:'Kassenbuch abgleichen',horizon:null,recurring:'none',created:todayStr()}); save(tasks); switchTab('inbox')"); await pg.wait_for_timeout(150)
            await pg.click("#card-TM3 .task-expand-btn"); await pg.wait_for_timeout(150)
            sugg = await pg.evaluate("[...document.querySelectorAll('#card-TM3 .pl-editor .ppl-sugg')].map(b=>b.textContent)")
            check({"+ Lexware", "+ Büro", "+ Lohnabrechnung", "+ Arbeitszeitkonto"} <= set(sugg) and not any("Dirk" in x for x in sugg),
                  f"Eingang: Orts-Vorschläge ohne Personennamen ({sugg})")
            await pg.click("#card-TM3 .pl-editor .ppl-sugg:text-is('+ Lexware')"); await pg.wait_for_timeout(150)
            await pg.fill("#card-TM3 .pl-input", "DATEV"); await pg.keyboard.press("Enter"); await pg.wait_for_timeout(150)
            check(await pg.evaluate("tasks.find(t=>t.id==='TM3').places") == ["Lexware", "DATEV"] and await pg.evaluate("document.activeElement.classList.contains('pl-input')"),
                  "Eingang: Ort per Tipp und per Enter, Cursor bleibt im Feld")
            check(await pg.evaluate("tasks.find(t=>t.id==='TM3').people||[]") == [], "Ort landet nicht bei den Personen")
            await pg.click("#card-TM3 .inbox-done-btn"); await pg.wait_for_timeout(150)
            # Dialog
            await pg.evaluate("openEditModal('TM1', {stopPropagation(){}})"); await pg.wait_for_timeout(200)
            check(await pg.evaluate("[...document.querySelectorAll('#f-places-box .ppl-chip')].map(c=>c.textContent.replace('✕','').trim())") == ["Lexware"], "Dialog zeigt vorhandene Orte")
            await pg.click("#f-places-box .ppl-sugg:text-is('+ Büro')"); await pg.wait_for_timeout(100)
            await pg.evaluate("saveTask()"); await pg.wait_for_timeout(250)
            check(await pg.evaluate("tasks.find(t=>t.id==='TM1').places") == ["Lexware", "Büro"], "Dialog: Ort ergänzt und gespeichert")
            # Filter + Orts-Ansicht
            await pg.evaluate("switchTab('today')"); await pg.wait_for_timeout(150)
            await pg.evaluate("toggleFilterPanel({stopPropagation(){}})"); await pg.wait_for_timeout(150)
            await pg.click("#fp-place .filter-pill:has-text('Lexware')"); await pg.wait_for_timeout(150)
            ids = await pg.evaluate("[...document.querySelectorAll('#task-list .task-card')].map(c=>c.id)")
            check(ids == ["card-TM1"] and await pg.evaluate("document.getElementById('filter-panel').classList.contains('open')"),
                  f"Filter 📍 Lexware zeigt nur Lexware-Aufgaben, Fenster bleibt offen ({ids})")
            await pg.click("#fp-place-all .filter-pill"); await pg.wait_for_timeout(200)
            await pg.evaluate("clearAllFilters()")
            lab = await pg.evaluate("[...document.querySelectorAll('#task-list .section-label')].map(e=>e.textContent)")
            ids = await pg.evaluate("[...document.querySelectorAll('#task-list .task-card')].map(c=>c.id)")
            check(await pg.evaluate("currentTab==='person' && personKind==='place'") and set(ids) == {"card-TM1", "card-TM3"} and lab[0].startswith("In Lexware"),
                  f"Orts-Ansicht über alle Tabs ({lab}, {ids})")
            await pg.click("#subnav .filter-pill:has-text('Büro')"); await pg.wait_for_timeout(150)
            check(set(await pg.evaluate("[...document.querySelectorAll('#task-list .task-card')].map(c=>c.id)")) == {"card-TM1", "card-TM2"}, "Orts-Ansicht wechselt per Tipp")
            await pg.click("#zk"); await pg.wait_for_timeout(150)
            check(await pg.evaluate("currentTab") == "today", "Zurück in den vorherigen Tab")
            await pg.evaluate("openPerson('Dirk')"); await pg.wait_for_timeout(150)
            check(await pg.evaluate("personKind") == "person" and "Zugangsdaten Lexware" in await pg.evaluate("document.getElementById('task-list').textContent"),
                  "Personen-Ansicht funktioniert weiter")
            await pg.evaluate("openSearch()"); await pg.fill("#search-input", "datev"); await pg.wait_for_timeout(300)
            check("Kassenbuch abgleichen" in await pg.evaluate("document.getElementById('search-results').textContent"), "Suche findet über Orte")
            await pg.keyboard.press("Escape")
            # Delegiert → Abgegeben (ein Tipp) + Rückgängig
            await pg.evaluate("tasks.push({id:'TH',title:'Rechner neu aufsetzen',horizon:'today',recurring:'none',created:todayStr(),people:[{name:'Christopher',role:'delegate'},{name:'Nadine',role:'discuss'}]}); save(tasks); switchTab('today')")
            await pg.wait_for_timeout(150)
            await pg.click("#card-TH .task-expand-btn"); await pg.wait_for_timeout(150)
            btn = await pg.evaluate("document.querySelector('#card-TH .handoff-btn')?.textContent")
            check(btn == "An Christopher abgegeben", f"Delegierte Aufgabe: Knopf „An … abgegeben“ ({btn})")
            await pg.click("#card-TH .handoff-btn"); await pg.wait_for_timeout(200)
            th = await pg.evaluate("tasks.find(t=>t.id==='TH')")
            exp = await pg.evaluate("(()=>{const d=new Date();d.setDate(d.getDate()+3);return localDateStr(d)})()")
            check(th["waiting"] is True and th["waitingFor"] == "Christopher" and th["waitingDue"] == exp and th["waitingSince"] == await pg.evaluate("todayStr()")
                  and not await pg.evaluate("!!document.getElementById('card-TH')"),
                  f"Ein Tipp: nach Warten, wartet auf Christopher, nachhaken in 3 Tagen ({th.get('waitingFor')}, {th.get('waitingDue')})")
            check("abgegeben" in await pg.evaluate("document.getElementById('toast').textContent"), "Hinweis mit Rückgängig")
            await pg.evaluate("undoLast()"); await pg.wait_for_timeout(200)
            th = await pg.evaluate("tasks.find(t=>t.id==='TH')")
            check(not th.get("waiting") and await pg.evaluate("!!document.getElementById('card-TH')"), "Rückgängig holt die Aufgabe zurück")
            check(not await pg.evaluate("(()=>{const t=tasks.find(x=>x.id==='TM1'); expandedIds.add('TM1'); render(); return !!document.querySelector('#card-TM1 .handoff-btn')})()"),
                  "Ohne delegierte Person kein Abgegeben-Knopf")
            expandedIds = None
            await pg.evaluate("expandedIds.clear(); render()")
            await pg.wait_for_timeout(1500)
            check(TASK_DB.get("TM3", {}).get("data", {}).get("places") == ["Lexware", "DATEV"], "Orte werden synchronisiert")

        # Filter, Suche, Protokoll, Tagesbericht
        await pg.evaluate("toggleFilterPanel({stopPropagation(){}})"); await pg.wait_for_timeout(150); await scan("Filter")
        await pg.evaluate("toggleFilter('eisen','1')"); await pg.wait_for_timeout(100)
        await pg.evaluate("clearAllFilters()"); await pg.wait_for_timeout(100)
        await pg.evaluate("toggleFilterPanel({stopPropagation(){}})")
        await pg.evaluate("openSearch()"); await pg.wait_for_timeout(150)
        await pg.fill("#search-input", "Frosch"); await pg.wait_for_timeout(300)
        check(await pg.evaluate("!document.querySelector('#search-overlay .tag-frog')"), "Suche ohne Frosch-Tag")
        await pg.keyboard.press("Escape")
        await pg.evaluate("switchTab('log')"); await pg.wait_for_timeout(200); await scan("Protokoll")
        await pg.select_option(".log-filter-select >> nth=3", "recurring"); await pg.wait_for_timeout(200)
        hour = await pg.evaluate("new Date().getHours()")
        await pg.evaluate("localStorage.removeItem('iab_dayreport_seen_v1'); switchTab('today')"); await pg.wait_for_timeout(200)
        if await pg.evaluate("typeof dayReportHtml === 'undefined'"):
            notes = await pg.evaluate("""(() => { const calls = []; const origShow = notifShow, origH = Date.prototype.getHours;
                const origPref = notifPref; const pd = Object.getOwnPropertyDescriptor(Notification, 'permission');
                notifShow = (t, b) => calls.push(t); Date.prototype.getHours = function () { return 20; };
                notifPref = () => true; Object.defineProperty(Notification, 'permission', { get: () => 'granted', configurable: true });
                localStorage.removeItem('iab_notif_sent_v1');
                tasks.push({ id: 'TNOTIF', title: 'Erinnerungstest', horizon: 'today', due: todayStr(), due_time: '00:01', recurring: 'none' });
                try { notifTick(); switchTab('today'); } finally { notifShow = origShow; Date.prototype.getHours = origH; notifPref = origPref; tasks = tasks.filter(t => t.id !== 'TNOTIF');
                  if (pd) Object.defineProperty(Notification, 'permission', pd); else delete Notification.permission; }
                return calls.concat(document.querySelector('.day-report') ? ['KARTE'] : []); })()""")
            check(any("Erinnerungstest" in n for n in notes) and not any("Wahrheit" in n or n == "KARTE" for n in notes),
                  f"Tagesbericht entfernt: keine Karte, keine 18-Uhr-Benachrichtigung; andere Erinnerungen laufen weiter ({notes})")
        else:
            dr = await pg.evaluate("document.querySelector('.day-report')?.textContent || ''")
            check(hour < 18 or ("Dein Tag" in dr and "Frosch" not in dr), f"Tagesbericht ohne Frosch-Zeile (Std {hour})")

        # Jährliche Wiederholung (v64)
        if await pg.evaluate("typeof addYearsStr === 'function'"):
            y = await pg.evaluate("""(() => { const T = todayStr(); const ty = +T.slice(0,4);
                const back = (n) => { const d = new Date(T + 'T12:00:00'); d.setDate(d.getDate() - n); return localDateStr(d); };
                const r = {};
                r.add1 = addYearsStr('2026-12-03', 1); r.leap = addYearsStr('2028-02-29', 1); r.leap4 = addYearsStr('2028-02-29', 4);
                r.next = nextRecurDue({ recurring: 'yearly', due: T }) === addYearsStr(T, 1);
                r.nextLeap = nextRecurDue({ recurring: 'yearly', due: '2024-02-29' });
                r.nextLeapExp = (() => { let y = 2024; let s; do { y++; s = addYearsStr('2024-02-29', y - 2024); } while (s <= T); return s; })();
                r.overdue = nextRecurDue({ recurring: 'yearly', due: addYearsStr(T, -3) }) === addYearsStr(T, 1);
                const done = loadDone(); done['YX1'] = back(400); done['YX2'] = back(100); saveDone(done);
                r.dueOld = isRecurringDueToday({ id: 'YX1', recurring: 'yearly' });
                r.dueNew = isRecurringDueToday({ id: 'YX2', recurring: 'yearly' });
                r.dueNever = isRecurringDueToday({ id: 'YX3', recurring: 'yearly' });
                r.future = isRecurringDueToday({ id: 'YX4', recurring: 'yearly', due: addYearsStr(T, 1) });
                r.upcoming = recurUpcomingDate({ id: 'YX2', recurring: 'yearly' }) === addYearsStr(back(100), 1);
                r.label = recurLabel({ recurring: 'yearly', due: '2027-03-15' }); r.label0 = recurLabel({ recurring: 'yearly' });
                r.csv = CSV_RECUR['jährlich'] === 'yearly' && CSV_RECUR['yearly'] === 'yearly';
                const d2 = loadDone(); delete d2.YX1; delete d2.YX2; saveDone(d2);
                return r; })()""")
            check(y["add1"] == "2027-12-03" and y["leap"] == "2029-02-28" and y["leap4"] == "2032-02-29",
                  f"Jährlich: Datum +1 Jahr, 29.02. → 28.02. ({y['add1']}, {y['leap']}, {y['leap4']})")
            check(y["next"] and y["overdue"] and y["nextLeap"] == y["nextLeapExp"],
                  f"Jährlich: nächster Termin richtig, überfällige springen auf nächsten künftigen ({y['nextLeap']})")
            check(y["dueOld"] and not y["dueNew"] and y["dueNever"] and not y["future"],
                  "Jährlich ohne Datum: fällig ab 1 Jahr nach Erledigen; künftiges Datum nicht fällig")
            check(y["upcoming"], "Jährlich: Vorschau „Demnächst“ zeigt Termin in einem Jahr")
            check(y["label"] == "↻ jährlich 15.03." and y["label0"] == "↻ jährlich", f"Jährlich: Etikett ({y['label']})")
            check(y["csv"], "Jährlich: CSV-Import erkennt „jährlich“")
            # Bearbeiten-Dialog: Knopf und Hinweis
            await pg.evaluate("openAddModal()"); await pg.wait_for_timeout(150)
            has_pill = await pg.evaluate("!!document.querySelector('#recur-pills .pill[data-val=\"yearly\"]')")
            await pg.evaluate("setRecurPill('yearly')")
            hint = await pg.evaluate("getComputedStyle(document.getElementById('recur-yearly-hint')).display")
            await pg.evaluate("setRecurPill('none')")
            hint2 = await pg.evaluate("getComputedStyle(document.getElementById('recur-yearly-hint')).display")
            await pg.evaluate("closeModal()")
            check(has_pill and hint != "none" and hint2 == "none", "Jährlich: Knopf im Dialog, Hinweis nur bei „Jährlich“")
            # Abhaken + Rückgängig
            await pg.evaluate("""tasks.push({ id: 'TY', title: 'Jahres-Aufgabe', horizon: 'today', recurring: 'yearly', due: todayStr(), created: todayStr() });
                save(tasks); switchTab('recurring')"""); await pg.wait_for_timeout(200)
            vis = await pg.evaluate("!!document.querySelector('#card-TY')")
            await pg.evaluate("checkTask('TY', {stopPropagation(){}})"); await pg.wait_for_timeout(400)
            after = await pg.evaluate("tasks.find(t=>t.id==='TY').due === addYearsStr(todayStr(), 1)")
            await pg.evaluate("undoLast()"); await pg.wait_for_timeout(200)
            back = await pg.evaluate("tasks.find(t=>t.id==='TY').due === todayStr()")
            check(vis and after, "Jährlich: in „Regelmäßig“ sichtbar, Abhaken schiebt Datum um ein Jahr")
            check(back, "Jährlich: Rückgängig stellt das alte Datum wieder her")
            await pg.evaluate("tasks = tasks.filter(t => t.id !== 'TY'); save(tasks); switchTab('today')")

        # Fokus-Matrix auf dem Handy: untereinander, I zuerst, nichts abgeschnitten, Felder zuklappbar (v66)
        if await pg.evaluate("typeof toggleMatrixQuadrant === 'function'"):
            await pg.evaluate("""tasks.push({id:'TMX1',title:'Arbeitszeitenerfassungsübertragungslisteabgleichsvorgang für Theresa',horizon:'week',recurring:'none',eisen:1,created:todayStr()},
                {id:'TMX2',title:'Abgleich der Fahrtenbücher mit den Arbeitszeiten',horizon:'week',recurring:'none',eisen:2,created:todayStr()}); save(tasks); document.getElementById('filter-panel').classList.remove('open'); clearAllFilters(); switchTab('matrix')"""); await pg.wait_for_timeout(200)
            mx = await pg.evaluate("""(()=>{const vw=document.documentElement.clientWidth, qs=[...document.querySelectorAll('.matrix-quadrant')];
              return {ov: document.documentElement.scrollWidth>vw || qs.some(q=>q.getBoundingClientRect().right>vw+1),
                order: qs.slice().sort((a,b)=>a.getBoundingClientRect().top-b.getBoundingClientRect().top).map(q=>q.id).join(',')}})()""")
            check(not mx["ov"] and mx["order"] == "matrix-q1,matrix-q2,matrix-q3,matrix-q4", f"Fokus-Matrix (Handy): untereinander, I zuerst, nichts abgeschnitten ({mx})")
            await pg.click("#matrix-q2 .matrix-quadrant-header"); await pg.wait_for_timeout(150)
            check(await pg.evaluate("document.getElementById('matrix-q2').classList.contains('collapsed') && document.querySelector('#card-TMX2, #matrix-q2 .matrix-task-item').offsetParent===null"), "Matrix-Feld zuklappbar")
            await pg.click("#matrix-q2 .matrix-quadrant-header"); await pg.wait_for_timeout(150)
            check(await pg.evaluate("!document.getElementById('matrix-q2').classList.contains('collapsed')"), "Matrix-Feld wieder aufklappbar")
            await pg.evaluate("tasks = tasks.filter(t => !['TMX1','TMX2'].includes(t.id)); save(tasks); switchTab('today')")

        # „Dein nächster Schritt“: einmal durch, dann bis morgen ausgeblendet (v69)
        await pg.evaluate("localStorage.removeItem('iab_schritt_gesehen_v1'); switchTab('start')"); await pg.wait_for_timeout(200)
        soll = await pg.evaluate("gefuehrtListe().map(t=>t.id)"); ist = []
        while len(ist) <= len(soll) and await pg.evaluate("!!document.querySelector('.start .fall')"):
            ist.append(await pg.evaluate("document.querySelector('.start .fall').dataset.id"))
            await pg.click(".start .fall .gross:has-text('Etwas anderes')"); await pg.wait_for_timeout(60)
        check(len(soll) > 1 and ist == soll, f"Nächster Schritt: jede Sache genau einmal, dann weg ({len(ist)} von {len(soll)})")
        await pg.evaluate("switchTab('today'); switchTab('start')"); await pg.wait_for_timeout(100)
        check(not await pg.evaluate("!!document.querySelector('.start .fall')") and await pg.evaluate("!!document.getElementById('schritt-neu')"), "… bleibt nach Seitenwechsel weg, Knopf zum Zurückholen da")
        await pg.evaluate("tasks.push({id:'TNEU',title:'Kam später dazu',horizon:'today',recurring:'none',created:todayStr()}); save(tasks); render()"); await pg.wait_for_timeout(100)
        check(await pg.evaluate("document.querySelector('.start .fall')?.dataset.id") == "TNEU", "… Neues von heute wird trotzdem gezeigt")
        await pg.evaluate("tasks = tasks.filter(t => t.id !== 'TNEU'); save(tasks); render()"); await pg.wait_for_timeout(100)
        await pg.click("#schritt-neu"); await pg.wait_for_timeout(100)
        check(await pg.evaluate("document.querySelector('.start .fall')?.dataset.id") == soll[0], "… Knopf zeigt wieder die erste Sache")
        await pg.evaluate("(()=>{const d=new Date();d.setDate(d.getDate()-1);localStorage.setItem('iab_schritt_gesehen_v1',JSON.stringify({tag:localDateStr(d),ids:gefuehrtListe().map(t=>t.id)}));renderList()})()")
        check(await pg.evaluate("!!document.querySelector('.start .fall')"), "… am nächsten Tag von selbst wieder da")
        # Filter und Ansicht „Aus MachBar“ (v68)
        await pg.evaluate("tasks.push({id:'MBx1',title:'Von MachBar',horizon:'month',recurring:'none',created:todayStr(),machbar:{id:'x1'}}); save(tasks); switchTab('machbar')"); await pg.wait_for_timeout(200)
        check(await pg.evaluate("[...document.querySelectorAll('#task-list .task-card')].map(c=>c.id).join()") == "card-MBx1", "Ansicht „Aus MachBar“ zeigt nur diese Aufgaben")
        await pg.evaluate("switchTab('today'); toggleFilter('type','machbar')"); await pg.wait_for_timeout(150)
        check(await pg.evaluate("document.querySelectorAll('#task-list .task-card').length") == 0, "Filter „Aus MachBar“ blendet eigene aus")
        await pg.evaluate("clearAllFilters()"); await pg.wait_for_timeout(1500)
        check(TASK_DB.get("MBx1", {}).get("data", {}).get("machbar") == {"id": "x1"}, "Kennung aus MachBar bleibt beim Abgleich erhalten")
        await pg.evaluate("tasks = tasks.filter(t => t.id !== 'MBx1'); save(tasks)")
        # Sync
        await pg.evaluate("manualSync()"); await pg.wait_for_timeout(1500)
        check(await pg.evaluate("document.getElementById('sync-status').textContent") == "Gesichert", "Manueller Sync erfolgreich")
        pushed = [r for tbl, rows in posts if tbl == "tasks" for r in rows if r["id"] == "TF"]
        check(bool(pushed) and pushed[-1]["data"].get("frog") is True, "Alt-Datenfeld frog wird unverändert synchronisiert")

        check(not found, "Keine entfernten Begriffe in der Oberfläche" + (f": {sorted(found)}" if found else ""))
        check(not errs, "Keine JavaScript-Fehler" + (f": {errs}" if errs else ""))
        await b.close()

port = 8790
srv_root = tempfile.mkdtemp(); os.makedirs(srv_root + "/aufgaben")
for f in os.listdir(APP):
    if f.split(".")[-1] in ("html", "js", "json", "png"): shutil.copy(os.path.join(APP, f), srv_root + "/aufgaben/")
srv = subprocess.Popen([sys.executable, "-m", "http.server", str(port)], cwd=srv_root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(1)
try:
    asyncio.run(main(port))
finally:
    srv.terminate()
print(f"== {NAME}: {len(results)} bestanden, {len(problems)} fehlgeschlagen")
for r in results + problems: print("  " + r)
sys.exit(1 if problems else 0)
