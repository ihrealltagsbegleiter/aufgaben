#!/usr/bin/env python3
"""Test des Abgleichs mit erfundenen Daten: mehrere Läufe hintereinander auf einem nachgebauten Stand."""
import base64, json, os, re, sys, tempfile
from datetime import datetime, timezone
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import machbar_abgleich as A
o = tempfile.mkdtemp(); fehler = 0
K = {'th1': {'name': 'Vertraulich', 'cur': 1, 'ks': {'1': base64.b64encode(os.urandom(32)).decode()}}}
MB, BO, LOG, V = {'work': {}, 'gf': {}}, {}, {}, {}
def ck(c, m):
    global fehler; fehler += not c; print('✔' if c else '✘', m)
def w(n, L): open(f'{o}/{n}.txt', 'w').write('\n'.join(json.dumps(x) for x in L))
def lauf(tag, zeit='08:00:00'):
    w('people', [{'id': 'anja', 'data': {'name': 'Anja X'}}, {'id': 'bo', 'data': {'name': 'Bo Y'}}])
    w('tkeys', [{'id': i, 'data': d} for i, d in K.items()])
    for c in MB: w(c, [{'id': i, 'version': V.setdefault(i, 1), 'data': A.dicht(i, d, K) if d.get('th') else d} for i, d in MB[c].items()])
    erg = [{'abgleich': {'tasks': list(BO.values()), 'done': LOG}}]
    open(f'{o}/board.txt', 'w').write(json.dumps({'result': 'x <untrusted-data-1>\n' + json.dumps(erg) + '\n</untrusted-data-1> [ ]'}))
    ops, sql, z = A.main(o, datetime.fromisoformat(f'{tag}T{zeit}+00:00'))
    for p in ops:
        c, i = p['path'].split('/'); d = p['data']
        if 'x' in d: ck(p['op'] == 'set', 'Verschlüsseltes wird ganz ersetzt'); d = A.auf(i, d, K)
        MB[c][i] = {**MB[c].get(i, {}), **d}; V[i] = V.get(i, 0) + 1
    for s in sql:
        d = json.loads(re.search(r"(?:set data = |#>>'\{\}', )'(.*?)'::jsonb(?:, updated_at|, now)", s, re.S)[1].replace("''", "'"))
        if 'into log' in s: LOG[d['taskId']] = d['completedAt']
        else: BO[d['id']] = d
    return z
def T(t, **k): return {'k': 't', 'title': t, 's': 'offen', 'who': 'anja', 'by': 'anja', 'due': '', 'kind': 'a', **k}
def haken(b, am): BO[b].update(deleted=True, deletedAt=am); LOG[b] = am
MB['work'].update(p1={'k': 'p', 'name': 'Projekt "Ä"'}, a=T("Anja's Aufgabe", due='2027-01-04', p='p1'), b=T('Fremd', who='bo'), c=T('Heute', due='2026-12-24', by='bo', after='b'),
    d=T('Entscheiden', kind='e', due='2027-03-01'), e=T('Geheim', th='th1', due='2026-12-25'), f=T('Monatlich', rep='m', due='2026-12-31', day0='2026-10-31'), g=T('Schon fertig', s='fertig'))
MB['gf']['h'] = T('GF', hot=True, why='eilt')
z = lauf('2026-12-24')
ck(z['neu'] == 7 - 1 and set(BO) == {'MBa', 'MBc', 'MBd', 'MBe', 'MBf', 'MBh'}, 'Nur eigene offene, auch verschlüsselte und GF')
ck([BO['MB' + i]['horizon'] for i in 'acdeh'] == ['month', 'today', 'later', 'week', 'today'], 'Zeitraum nach Termin')
ck('Projekt "Ä"' in BO['MBa']['note'] and BO['MBa']['title'] == "Anja's Aufgabe" and 'Aufgetragen von Bo' in BO['MBc']['note'] and 'nach: „Fremd“' in BO['MBc']['note'], 'Hinweise in der Notiz, Sonderzeichen')
z = lauf('2026-12-24', '12:00:00'); ck(sum(z.values()) == 0, 'Zweiter Lauf ohne Änderung tut nichts')
BO['MBa'].update(note='meine Notiz', horizon='today', eisen=2, updatedAt='2026-12-24T13:00:00.000Z'); MB['work']['a'].update(title='Neuer Titel')
lauf('2026-12-24', '14:00:00'); a = BO['MBa']; ck(a['title'] == 'Neuer Titel' and a['note'] == 'meine Notiz' and a['horizon'] == 'today' and a['eisen'] == 2, 'Titel aus MachBar neu, eigene Einordnung bleibt')
MB['work']['a']['due'] = '2027-02-20'; lauf('2026-12-24', '15:00:00'); ck(BO['MBa']['due'] == '2027-02-20' and BO['MBa']['horizon'] == 'later', 'Neuer Termin übernommen')
for i in 'adef': haken('MB' + i, '2026-12-28T09:00:00.000Z')
BO['MBc'].update(deleted=True, deletedAt='2026-12-28T09:00:00.000Z')
z = lauf('2026-12-28', '12:00:00')
ck(MB['work']['a']['s'] == 'fertig' and MB['work']['a']['doneBy'] == 'anja', 'Abgehakt: in MachBar erledigt')
ck(MB['work']['e']['s'] == 'fertig' and MB['work']['e']['title'] == 'Geheim', 'Abgehakt, verschlüsselt: erledigt und lesbar')
ck(MB['work']['d']['s'] == 'offen' and z['entscheidung_offen'] == 1, 'Entscheidung bleibt offen und wird einmal gemeldet')
ck(MB['work']['c']['s'] == 'offen' and BO['MBc'].get('deleted'), 'Nur gelöscht: MachBar unverändert')
ck(MB['work'].get('f_20261231', {}).get('s') == 'offen' or MB['work'].get('f_20270131', {}).get('due') == '2027-01-31', 'Wiederholung: nächster Termin angelegt')
z = lauf('2026-12-28', '15:00:00'); ck(z['entscheidung_offen'] == 0 and z['neu'] == 1 and z['in_machbar_erledigt'] == 0, 'Danach nur der Folgetermin neu, nichts doppelt')
MB['work']['a']['s'] = 'offen'; z = lauf('2026-12-29'); ck(z['wieder_da'] == 1 and not BO['MBa'].get('deleted'), 'In MachBar wieder geöffnet: wieder im Board')
z = lauf('2026-12-29', '12:00:00'); ck(sum(z.values()) == 0, 'Alter Haken wirkt nicht noch einmal')
haken('MBa', '2026-12-29T13:00:00.000Z'); lauf('2026-12-29', '15:00:00'); ck(MB['work']['a']['s'] == 'fertig', 'Erneut abgehakt: wieder erledigt')
MB['gf']['h']['who'] = 'bo'; z = lauf('2026-12-30'); ck(BO['MBh'].get('deleted') and 'MBh' not in LOG, 'Abgegeben: aus dem Board, nicht als erledigt gezählt')
MB['work']['i'] = T('Dort erledigt', due='2027-01-05'); lauf('2026-12-30', '12:00:00'); MB['work']['i'].update(s='fertig', doneBy='anja', doneAt='2026-12-30T13:00:00.000Z'); lauf('2026-12-30', '15:00:00'); ck(BO['MBi'].get('deleted') and 'MBi' in LOG, 'Selbst in MachBar erledigt: im Protokoll')
MB['work']['j'] = T('Schlüssel weg', th='th1'); lauf('2026-12-31'); k = K.pop('th1'); alt = K.copy()
def ohne():
    w('people', [{'id': 'anja', 'data': {'name': 'Anja X'}}]); w('tkeys', [])
    w('work', [{'id': i, 'version': 1, 'data': A.dicht(i, d, {'th1': k}) if d.get('th') else d} for i, d in MB['work'].items()])
    open(f'{o}/board.txt', 'w').write(json.dumps([{'abgleich': {'tasks': [t for t in BO.values() if t['id'] == 'MBj'], 'done': {}}}]))
    return A.main(o, datetime(2026, 12, 31, 12, tzinfo=timezone.utc))[2]
z = ohne(); ck(z['nicht_lesbar'] == 2 and z['entfernt'] == 0, 'Nicht lesbar: nichts wird entfernt')
w('work', []); w('gf', [])
try: A.main(o, datetime.now(timezone.utc)); ck(False, 'Leere Quelle')
except SystemExit: ck(True, 'Leere Quelle: Abbruch statt Löschen')
print('FEHLER' if fehler else 'ALLES BESTANDEN', fehler); sys.exit(bool(fehler))
