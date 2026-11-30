#!/usr/bin/env python3
"""Browser-Regressionstest der Aufgaben-PWA mit simuliertem Supabase.
Aufruf: regression_test.py <app-ordner> <name>"""
import asyncio, json, subprocess, sys, time, os, shutil, tempfile
from playwright.async_api import async_playwright

APP, NAME = sys.argv[1], sys.argv[2]
FORBIDDEN = ["Frosch", "Frösche", "🐸", "Review", "Kalender", "Overwhelm", "Ausweichen", "🙈", "überfordert",
             "Impact", "Aufwand", "Energie", "★", "≤15", "🔅", "Realitäts-Check", "Zerlegen", "🧩", "📞", "Telefonieren", "people pleasing", "@kontext"]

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
        dr = await pg.evaluate("document.querySelector('.day-report')?.textContent || ''")
        check(hour < 18 or ("Dein Tag" in dr and "Frosch" not in dr), f"Tagesbericht ohne Frosch-Zeile (Std {hour})")

        # Sync
        await pg.evaluate("manualSync()"); await pg.wait_for_timeout(1500)
        check(await pg.evaluate("document.getElementById('sync-status').textContent") == "✓ Sync", "Manueller Sync erfolgreich")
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
