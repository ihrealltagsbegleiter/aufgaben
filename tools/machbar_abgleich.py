#!/usr/bin/env python3
"""Abgleich MachBar → persönliches Aufgabenboard.

Aufruf: machbar_abgleich.py <ordner> [--jetzt ISO-UTC]
Liest aus <ordner>:  people.txt work.txt gf.txt tkeys.txt  (db_list mit as_file)
                     board.txt  (Ergebnis der Abfrage aus --sql)
Schreibt:            machbar_ops.json  Änderungen für MachBar (db_write)
                     board.sql         Änderungen für das Aufgabenboard (execute_sql)
                     bericht.txt       Zusammenfassung ohne Aufgabentitel
Das Skript selbst ändert nichts. Fehlt eine Quelle, bricht es ab.

Regeln: Offene Aufgaben, bei denen ICH zuständig ist, stehen im Board. In MachBar geänderter
Titel und Termin gelten; eigene Notizen, Zeitraum und Priorität bleiben. In MachBar erledigt,
gelöscht oder abgegeben: im Board weich gelöscht. Im Board abgehakt: in MachBar erledigt –
außer Entscheidungen, die brauchen dort ein Ergebnis. Im Board gelöscht: MachBar unverändert.
"""
import base64, json, os, re, sys
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

ICH = 'anja'
SQL = """select jsonb_build_object(
 'tasks', coalesce((select jsonb_agg(data) from tasks where id like 'MB%'), '[]'::jsonb),
 'done', coalesce((select jsonb_object_agg(tid, am) from (select data->>'taskId' tid, max(data->>'completedAt') am from log
   where data->>'taskId' like 'MB%' and data->>'type' = 'oneshot' and coalesce(data->>'deleted','false') = 'false' group by 1) x), '{}'::jsonb)) as abgleich"""


def docs(p):
    with open(p, encoding='utf-8') as f:
        return [json.loads(z) for z in f if z.strip().startswith('{')]


def board(p):
    t = open(p, encoding='utf-8').read()
    try:
        j = json.loads(t)
        if isinstance(j, dict) and isinstance(j.get('result'), str): t = j['result']
    except ValueError:
        pass
    for m in re.finditer(r'\[\s*\{\s*"abgleich"', t):
        return json.JSONDecoder().raw_decode(t[m.start():])[0][0]['abgleich']
    raise SystemExit('ABBRUCH: board.txt enthält kein Abfrage-Ergebnis')


def gcm(k):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    return AESGCM(base64.b64decode(k))


def auf(i, x, T):
    k = T[x['th']]['ks'][str(x['kv'])]
    d = json.loads(gcm(k).decrypt(base64.b64decode(x['v']), base64.b64decode(x['x']), f"{x['th']}/{i}".encode()))
    return {**d, 'th': x['th']}


def dicht(i, d, T):
    t, n = T[d['th']], os.urandom(12)
    c = gcm(t['ks'][str(t['cur'])]).encrypt(n, json.dumps(d, ensure_ascii=False).encode(), f"{d['th']}/{i}".encode())
    return {'th': d['th'], 'kv': t['cur'], 'v': base64.b64encode(n).decode(), 'x': base64.b64encode(c).decode()}


def tag(s):
    try: return date.fromisoformat(s or '')
    except ValueError: return None


def monate(d, n):
    y, m = divmod(d.year * 12 + d.month - 1 + n, 12)
    letzter = (date(y + (m == 11), (m + 1) % 12 + 1, 1) - timedelta(1)).day
    return date(y, m + 1, min(d.day, letzter))


def naechster(t, heute):                       # wie nextRep in MachBar
    d = tag(t.get('due')) or heute
    a = tag(t.get('day0')) or d
    while True:
        d = d + timedelta(7) if t['rep'] == 'w' else monate(a, (d.year - a.year) * 12 + d.month - a.month + {'m': 1, 'q': 3, 'y': 12}[t['rep']])
        if d >= heute: return d.isoformat()


def horizont(due, heute, hot=False):
    d = tag(due)
    if hot or (d and d <= heute): return 'today'
    if not d: return None                      # ohne Termin: in den Eingang
    if d <= heute + timedelta(6 - heute.weekday()): return 'week'
    return 'month' if d <= heute + timedelta(31) else 'later'


def main(o, jetzt):
    P = lambda n: os.path.join(o, n)
    iso = jetzt.strftime('%Y-%m-%dT%H:%M:%S.000Z')
    heute = jetzt.astimezone(ZoneInfo('Europe/Berlin')).date()
    leute = {d['id']: d['data'] for d in docs(P('people.txt'))}
    if ICH not in leute: raise SystemExit('ABBRUCH: MachBar-Personen unvollständig')
    T = {d['id']: d['data'] for d in docs(P('tkeys.txt'))}
    M, zu, ver = {}, set(), {}
    for c in ('work', 'gf'):
        for d in docs(P(c + '.txt')):
            i, x = d['id'], d['data']
            ver[i] = (c, d['version'])
            if 'x' in x:
                try: x = auf(i, x, T)
                except Exception: zu.add(i); continue
            M[i] = x
    if not M: raise SystemExit('ABBRUCH: MachBar lieferte keine Aufgaben')
    B = board(P('board.txt'))
    alt, fertig = {t['id']: t for t in B['tasks']}, B['done']
    ops, sql, z = [], [], dict.fromkeys(['neu', 'geaendert', 'entfernt', 'in_machbar_erledigt', 'entscheidung_offen', 'wieder_da', 'nicht_lesbar'], 0)
    z['nicht_lesbar'] = len(zu)
    q = lambda v: "'" + json.dumps(v, ensure_ascii=False).replace("'", "''") + "'::jsonb"
    name = lambda w: (leute.get(w) or {}).get('name', '').split(' ')[0]

    def bestand(x): return {'title': x['title'], 'due': x.get('due') or None, 'note': notiz(x)}

    def notiz(x):
        p, v = M.get(x.get('p')) or {}, M.get(x.get('after')) or {}
        l = [x.get('note') or '', 'Aus MachBar' + (f", Projekt „{p['name']}“" if p.get('name') else '')]
        if x.get('by') and x['by'] != ICH and name(x['by']): l.append(f"Aufgetragen von {name(x['by'])}")
        if v.get('title') and v.get('s') != 'fertig' and not v.get('gone'): l.append(f"Kommt dran nach: „{v['title']}“")
        if x.get('hot') and x.get('why'): l.append(f"Brennt, weil: {x['why']}")
        if x.get('kind') == 'e': l.append('Entscheidung: das Ergebnis bitte in MachBar festhalten.')
        return '\n'.join(a for a in l if a)

    def update(t):
        vorher = t.pop('_v')
        sql.append(f"update tasks set data = {q(t)}, updated_at = now() where id = {q(t['id'])}#>>'{{}}' and coalesce(data->>'updatedAt','') = '{vorher}';")

    meine = {i: x for i, x in M.items() if x.get('k') == 't' and not x.get('gone') and x.get('s') != 'fertig' and x.get('who') == ICH}
    for i, x in meine.items():
        b, s = 'MB' + i, bestand(x)
        t = alt.get(b)
        warten = {'waiting': x.get('s') == 'wartet', 'waitingFor': x.get('wait') or None if x.get('s') == 'wartet' else None}
        if not t:
            t = {'id': b, **s, 'horizon': horizont(s['due'], heute, x.get('hot')), 'due_time': None, 'eisen': 1 if x.get('hot') else None,
                 'projectId': None, 'people': [], 'places': [], 'recurring': 'none', 'recurDays': None, **warten,
                 'waitingSince': heute.isoformat() if warten['waiting'] else None, 'created': heute.isoformat(), 'updatedAt': iso,
                 'machbar': {'id': i, **s, 's': x.get('s'), 'hot': bool(x.get('hot'))}}
            sql.append(f"insert into tasks (id, data, updated_at) values ({q(b)}#>>'{{}}', {q(t)}, now()) on conflict (id) do nothing;")
            z['neu'] += 1
            continue
        m = t.setdefault('machbar', {'id': i})
        t['_v'] = (t.get('updatedAt') or '').replace("'", '')
        if t.get('deleted'):
            am = fertig.get(b, '')
            if m.get('zu'):                    # in MachBar wieder geöffnet oder wieder übernommen
                for k in ('deleted', 'deletedAt'): t.pop(k, None)
                t.update(**s, horizon=horizont(s['due'], heute, x.get('hot')), updatedAt=iso, **warten)
                t['machbar'] = {'id': i, **s, 's': x.get('s'), 'hot': bool(x.get('hot')), 'wieder': iso}
                update(t); z['wieder_da'] += 1
            elif am and am > m.get('wieder', ''):
                if x.get('kind') == 'e':
                    if not m.get('entscheidung'):
                        m['entscheidung'] = True; update(t); z['entscheidung_offen'] += 1
                    continue
                c, v = ver[i]
                n = {'s': 'fertig', 'doneAt': am, 'doneBy': ICH}
                ops.append({'op': 'set', 'path': f'{c}/{i}', 'data': dicht(i, {**x, **n}, T), 'ifVersion': v} if x.get('th')
                           else {'op': 'update', 'path': f'{c}/{i}', 'data': n, 'ifVersion': v})
                if x.get('rep') in ('w', 'm', 'q', 'y'):
                    d = naechster(x, heute); ni = i.split('_')[0] + '_' + d.replace('-', '')
                    if ni not in ver:
                        f = {**x, 's': 'offen', 'due': d, 'day0': x.get('day0') or x.get('due') or '', 'at': iso, 'cm': {}, 'doneAt': '', 'dec': '', 'hot': False, 'why': '', 'wait': ''}
                        ops.append({'op': 'set', 'path': f'{c}/{ni}', 'data': dicht(ni, f, T) if x.get('th') else f})
                m['zu'] = True; update(t); z['in_machbar_erledigt'] += 1
            continue                           # nur im Board gelöscht: MachBar bleibt, kommt nicht wieder
        neu = {}
        if s['title'] != m.get('title'): neu['title'] = s['title']
        if s['due'] != m.get('due'): neu.update(due=s['due'], horizon=horizont(s['due'], heute, x.get('hot')))
        if s['note'] != m.get('note') and (t.get('note') or '') == (m.get('note') or ''): neu['note'] = s['note']
        if x.get('s') != m.get('s') and 'wartet' in (x.get('s'), m.get('s')): neu.update(warten, waitingSince=heute.isoformat() if warten['waiting'] else None)
        if x.get('hot') and not m.get('hot'): neu.update(horizon='today', eisen=1)
        if neu:
            t.update(neu, updatedAt=iso); m.update(**s, s=x.get('s'), hot=bool(x.get('hot'))); update(t); z['geaendert'] += 1
    for b, t in alt.items():
        i = b[2:]
        if t.get('deleted') or i in meine or i in zu: continue
        x = M.get(i) or {}
        t['_v'] = (t.get('updatedAt') or '').replace("'", '')
        t.update(deleted=True, deletedAt=iso, updatedAt=iso); t.setdefault('machbar', {'id': i})['zu'] = True
        update(t); z['entfernt'] += 1
        if x.get('s') == 'fertig' and x.get('doneBy') == ICH:   # selbst in MachBar erledigt: zählt im Protokoll
            l = {'id': 'LMB' + i, 'taskId': b, 'title': t['title'], 'horizon': t.get('horizon'), 'projectId': t.get('projectId'), 'type': 'oneshot', 'completedAt': x.get('doneAt') or iso}
            sql.append(f"insert into log (id, data, updated_at) values ({q(l['id'])}#>>'{{}}', {q(l)}, now()) on conflict (id) do nothing;")
    json.dump(ops, open(P('machbar_ops.json'), 'w', encoding='utf-8'), ensure_ascii=False)
    open(P('board.sql'), 'w', encoding='utf-8').write('begin;\n' + '\n'.join(sql) + '\ncommit;\n' if sql else '')
    text = ', '.join(f'{k}={v}' for k, v in z.items()) + f', offen_bei_mir={len(meine)}'
    open(P('bericht.txt'), 'w', encoding='utf-8').write(text + '\n')
    print(text)
    return ops, sql, z


if __name__ == '__main__':
    if '--sql' in sys.argv: print(SQL); sys.exit()
    j = datetime.fromisoformat(sys.argv[sys.argv.index('--jetzt') + 1].replace('Z', '+00:00')) if '--jetzt' in sys.argv else datetime.now(timezone.utc)
    main(sys.argv[1], j)
