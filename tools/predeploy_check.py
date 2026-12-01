#!/usr/bin/env python3
"""
predeploy_check.py – Pflichtprüfung vor jedem Deploy der Aufgaben-PWA
(ihrealltagsbegleiter/aufgaben, Branch gh-pages).

Aufruf:
  python3 predeploy_check.py <app-ordner> [--baseline <ordner mit live-version>]

Prüft:
  1  index.html endet sauber (</html>), nicht abgeschnitten
  2  HTML-Struktur: jeder Block auf oberster Ebene (Views, Modals, Panels)
     schließt wieder auf Tiefe 0, keine verwaisten schließenden Tags
  3  Keine doppelten statischen IDs
  4  Inline-JavaScript syntaktisch gültig (inkl. Regex-Literale), via Node
  5  Alle onclick/onchange/... Handler verweisen auf existierende Funktionen
  6  Verdächtige Escapes in new RegExp('...\\d...') (WARNUNG)
  7  Keine Supabase service_role-Schlüssel im Client-Code
  8  sw.js syntaktisch gültig, APP_SHELL-Dateien vorhanden
  9  manifest.json gültiges JSON, Pflichtfelder, Icons vorhanden
  10 Mit --baseline: Cache-Version in sw.js erhöht, falls index.html geändert;
     Dateigröße nicht drastisch geschrumpft
  11 Template-Strings: <div>/</div>-Bilanz je Template (WARNUNG)

Exit-Code 0 + "✅ All checks passed" nur, wenn keine Prüfung FEHLGESCHLAGEN ist.
Warnungen werden angezeigt, blockieren aber nicht.
"""
import base64
import json
import os
import re
import subprocess
import sys
import tempfile
from html.parser import HTMLParser

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link",
        "meta", "source", "track", "wbr"}
# Tags, deren Schließen der Browser toleriert – nicht als Fehler werten
OPTIONAL_CLOSE = {"p", "li", "option", "tr", "td", "th", "thead", "tbody", "tfoot"}

fails, warns, passes = [], [], []


def fail(msg): fails.append(msg)
def warn(msg): warns.append(msg)
def ok(msg): passes.append(msg)


# ---------------------------------------------------------------- HTML
class StructParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []          # (tag, line, label)
        self.body_depth = None
        self.errors = []
        self.ids = {}
        self.handlers = []       # (line, code)
        self.scripts = []        # (start_line, code)
        self._in_script = None

    def label(self, tag, attrs):
        a = dict(attrs)
        if a.get("id"):
            return f'{tag}#{a["id"]}'
        if a.get("class"):
            return f'{tag}.{a["class"].split()[0]}'
        return tag

    def handle_starttag(self, tag, attrs):
        line = self.getpos()[0]
        a = dict(attrs)
        if a.get("id") and "${" not in a["id"]:
            self.ids.setdefault(a["id"], []).append(line)
        for k, v in attrs:
            if k.startswith("on") and v:
                self.handlers.append((line, v))
        if tag == "script":
            self._in_script = (line, [], a.get("src"))
        if tag in VOID:
            return
        self.stack.append((tag, line, self.label(tag, attrs)))
        if tag == "body":
            self.body_depth = len(self.stack)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID and self.stack and self.stack[-1][0] == tag:
            self.stack.pop()

    def handle_data(self, data):
        if self._in_script is not None:
            self._in_script[1].append(data)

    def handle_endtag(self, tag):
        line = self.getpos()[0]
        if tag == "script" and self._in_script is not None:
            start, parts, src = self._in_script
            if not src:
                self.scripts.append((start, "".join(parts)))
            self._in_script = None
        if tag in VOID:
            return
        # passendes offenes Element suchen
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                unclosed = self.stack[i + 1:]
                for t, l, lab in unclosed:
                    if t not in OPTIONAL_CLOSE:
                        self.errors.append(
                            f"Zeile {l}: <{lab}> nicht geschlossen "
                            f"(implizit beendet durch </{tag}> in Zeile {line})")
                del self.stack[i:]
                return
        self.errors.append(f"Zeile {line}: verwaistes </{tag}> ohne öffnendes Tag")


def check_html(html):
    stripped = html.rstrip()
    if not stripped.lower().endswith("</html>"):
        fail("index.html endet nicht mit </html> – Datei abgeschnitten?")
    else:
        ok("index.html vollständig (</html> am Ende)")

    p = StructParser()
    p.feed(html)
    p.close()

    errs = list(p.errors)
    for t, l, lab in p.stack:
        if t not in OPTIONAL_CLOSE | {"html", "body", "head"}:
            errs.append(f"Zeile {l}: <{lab}> bis Dateiende nicht geschlossen")
    if errs:
        for e in errs[:20]:
            fail("HTML-Struktur: " + e)
        if len(errs) > 20:
            fail(f"HTML-Struktur: … {len(errs) - 20} weitere Fehler")
    else:
        ok("HTML-Struktur: alle Blöcke schließen auf Tiefe 0")

    dups = {k: v for k, v in p.ids.items() if len(v) > 1}
    if dups:
        for k, v in dups.items():
            fail(f"Doppelte ID '{k}' in Zeilen {v}")
    else:
        ok(f"Keine doppelten IDs ({len(p.ids)} statische IDs)")
    return p


# ---------------------------------------------------------------- JS
def node_syntax(code, name):
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False,
                                     encoding="utf-8") as f:
        f.write(code)
        path = f.name
    try:
        r = subprocess.run(
            ["node", "-e",
             "const fs=require('fs'),vm=require('vm');"
             "try{new vm.Script(fs.readFileSync(process.argv[1],'utf8'),"
             "{filename:process.argv[2]});}"
             "catch(e){console.log(e.stack.split('\\n').slice(0,5).join('\\n'));process.exit(1)}",
             path, name],
            capture_output=True, text=True, timeout=60)
        return r.returncode == 0, (r.stdout + r.stderr).strip()
    finally:
        os.unlink(path)


def strip_js_strings_comments(code):
    """Grob: Kommentare entfernen (für Funktionssuche reicht das)."""
    code = re.sub(r"/\*.*?\*/", "", code, flags=re.S)
    return code


def defined_names(js):
    names = set()
    pats = [
        r"\bfunction\s*\*?\s*([A-Za-z_$][\w$]*)\s*\(",
        r"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=",
        r"\bwindow\.([A-Za-z_$][\w$]*)\s*=",
        r"\bclass\s+([A-Za-z_$][\w$]*)",
    ]
    for pat in pats:
        names.update(re.findall(pat, js))
    # Destrukturierung: const {a,b} = / const [a,b] =
    for grp in re.findall(r"\b(?:const|let|var)\s*[{\[]([^}\]]*)[}\]]\s*=", js):
        names.update(re.findall(r"([A-Za-z_$][\w$]*)", grp))
    return names


BUILTINS = {
    "event", "this", "alert", "confirm", "prompt", "document", "window",
    "location", "history", "console", "setTimeout", "clearTimeout",
    "navigator", "localStorage", "if", "return", "void", "parseInt",
    "parseFloat", "Number", "String", "JSON", "Math", "Date", "Array",
    "Object", "encodeURIComponent", "decodeURIComponent", "true", "false",
    "null", "undefined", "typeof", "new", "async", "await", "requestAnimationFrame",
    "function", "try", "catch", "finally", "while", "for", "switch",
}


def handler_calls(code):
    """Funktionsnamen, die in einem Handler-Ausdruck direkt aufgerufen werden."""
    code = re.sub(r"(['\"`]).*?\1", "", code)      # String-Inhalte raus
    calls = set()
    for m in re.finditer(r"(?<![\w$.])([A-Za-z_$][\w$]*)\s*\(", code):
        calls.add(m.group(1))
    return calls


def template_handlers(js):
    """onclick="..." innerhalb von JS-Template-/String-Literalen."""
    out = []
    for m in re.finditer(r"\bon[a-z]+\s*=\s*\\?\"([^\"]*)\\?\"", js):
        out.append(m.group(1))
    for m in re.finditer(r"\bon[a-z]+\s*=\s*'([^']*)'", js):
        out.append(m.group(1))
    return out


def check_js(p, html):
    if not p.scripts:
        fail("Kein Inline-<script> gefunden")
        return
    all_js = ""
    for start, code in p.scripts:
        good, msg = node_syntax(code, f"index.html<script@{start}>")
        if good:
            ok(f"JS-Syntax gültig (Skript ab Zeile {start}, {code.count(chr(10))} Zeilen)")
        else:
            # Zeilennummer auf index.html umrechnen
            m = re.search(r":(\d+)", msg)
            hint = f" → index.html Zeile ~{start + int(m.group(1)) - 1}" if m else ""
            fail(f"JS-Syntaxfehler im Skript ab Zeile {start}{hint}:\n      "
                 + msg.replace("\n", "\n      "))
        all_js += "\n" + code

    js_clean = strip_js_strings_comments(all_js)
    names = defined_names(js_clean)

    missing = {}
    sources = [(l, c) for l, c in p.handlers] + \
              [("JS-Template", c) for c in template_handlers(all_js)]
    for where, code in sources:
        for fn in handler_calls(code):
            if fn in BUILTINS or fn in names:
                continue
            missing.setdefault(fn, []).append(where)
    if missing:
        for fn, wh in sorted(missing.items()):
            fail(f"Handler ruft unbekannte Funktion '{fn}()' auf (Fundstellen: "
                 f"{sorted(set(map(str, wh)))[:5]})")
    else:
        ok(f"Alle Event-Handler verweisen auf vorhandene Funktionen "
           f"({len(sources)} Handler geprüft)")

    # RegExp-Konstruktor mit einfach escapeten Klassen in Strings
    sus = []
    for m in re.finditer(r"new\s+RegExp\(\s*(['\"])((?:\\.|(?!\1).)*)\1", all_js):
        s = m.group(2)
        if re.search(r"(?<!\\)\\[dDsSwWbB.]", s):
            line = html[:html.find(m.group(0))].count("\n") + 1 if m.group(0) in html else "?"
            sus.append(f"Zeile {line}: {m.group(0)[:60]}")
    if sus:
        for s in sus:
            warn("new RegExp mit einfachem Backslash im String (wirkt nicht als "
                 "Regex-Escape): " + s)
    else:
        ok("Keine verdächtigen Escapes in new RegExp(...)")

    # div-Bilanz pro Template-Literal (Heuristik)
    unbalanced = []
    for m in re.finditer(r"`((?:\\.|\$\{(?:[^{}]|\{[^{}]*\})*\}|[^`\\])*)`", all_js, re.S):
        t = m.group(1)
        o, c = len(re.findall(r"<div\b", t)), len(re.findall(r"</div>", t))
        if o != c and (o + c) > 0:
            line = html.find(m.group(0))
            line = html[:line].count("\n") + 1 if line >= 0 else "?"
            unbalanced.append(f"Zeile {line}: {o}× <div, {c}× </div>")
    if unbalanced:
        if "--verbose" in sys.argv:
            for u in unbalanced:
                warn("Template mit unausgeglichener div-Bilanz: " + u)
        else:
            warn(f"{len(unbalanced)} JS-Templates mit unausgeglichener div-Bilanz "
                 f"(meist gewollt: HTML wird stückweise zusammengesetzt; "
                 f"Details mit --verbose)")
    else:
        ok("Alle JS-Templates mit ausgeglichener div-Bilanz")

    # service_role-Key
    leaked = False
    for tok in re.findall(r"eyJ[\w-]+\.([\w-]+)\.[\w-]+", html):
        try:
            payload = json.loads(base64.urlsafe_b64decode(tok + "=" * (-len(tok) % 4)))
            if payload.get("role") == "service_role":
                leaked = True
        except Exception:
            pass
    if leaked:
        fail("SICHERHEIT: Supabase service_role-Key im Client-Code gefunden – "
             "niemals deployen, Key sofort rotieren")
    else:
        ok("Kein service_role-Key im Client-Code")


# ---------------------------------------------------------------- SW / Manifest
def check_sw_manifest(d):
    sw_path = os.path.join(d, "sw.js")
    version = None
    if not os.path.exists(sw_path):
        fail("sw.js fehlt")
    else:
        sw = open(sw_path, encoding="utf-8").read()
        good, msg = node_syntax(sw, "sw.js")
        (ok("sw.js Syntax gültig") if good else fail("sw.js Syntaxfehler: " + msg))
        m = re.search(r"const\s+CACHE\s*=\s*['\"]([^'\"]+)['\"]", sw)
        version = m.group(1) if m else None
        if not version:
            fail("sw.js: CACHE-Version nicht gefunden")
        shell = re.search(r"APP_SHELL\s*=\s*\[(.*?)\]", sw, re.S)
        if shell:
            miss = []
            for f in re.findall(r"['\"]([^'\"]+)['\"]", shell.group(1)):
                rel = re.sub(r"^/aufgaben/?", "", f)
                if rel and not os.path.exists(os.path.join(d, rel)):
                    miss.append(f)
            (fail(f"APP_SHELL verweist auf fehlende Dateien: {miss}") if miss
             else ok("APP_SHELL-Dateien vorhanden"))

    mp = os.path.join(d, "manifest.json")
    if not os.path.exists(mp):
        fail("manifest.json fehlt")
    else:
        try:
            man = json.load(open(mp, encoding="utf-8"))
            req = [k for k in ("name", "start_url", "icons", "display") if k not in man]
            if req:
                fail(f"manifest.json: Pflichtfelder fehlen: {req}")
            icons_missing = [i.get("src") for i in man.get("icons", [])
                             if not os.path.exists(os.path.join(
                                 d, re.sub(r"^(/aufgaben/|\./)", "", i.get("src", ""))))]
            if icons_missing:
                fail(f"manifest.json: Icon-Dateien fehlen: {icons_missing}")
            if not req and not icons_missing:
                ok("manifest.json gültig, Icons vorhanden")
        except json.JSONDecodeError as e:
            fail(f"manifest.json kein gültiges JSON: {e}")
    return version


def check_baseline(d, base, version):
    def read(p):
        try:
            return open(p, encoding="utf-8").read()
        except FileNotFoundError:
            return None
    new_html, old_html = read(os.path.join(d, "index.html")), read(os.path.join(base, "index.html"))
    old_sw = read(os.path.join(base, "sw.js")) or ""
    m = re.search(r"const\s+CACHE\s*=\s*['\"]([^'\"]+)['\"]", old_sw)
    old_version = m.group(1) if m else None

    if old_html is None:
        warn("Baseline ohne index.html – Vergleich übersprungen")
        return
    if new_html == old_html:
        warn("index.html unverändert gegenüber Live-Version")
    elif version and old_version and version == old_version:
        fail(f"index.html geändert, aber Cache-Version in sw.js unverändert "
             f"('{version}') – Nutzer bekämen die alte Version aus dem Cache")
    else:
        ok(f"Cache-Version erhöht: {old_version} → {version}")

    if len(new_html) < 0.8 * len(old_html):
        fail(f"index.html um >20 % geschrumpft ({len(old_html)} → {len(new_html)} Bytes) "
             f"– versehentlich Inhalt verloren?")
    else:
        ok(f"Dateigröße plausibel ({len(old_html)} → {len(new_html)} Bytes)")


# ---------------------------------------------------------------- main
def main():
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        sys.exit(2)
    d = args[0]
    base = args[args.index("--baseline") + 1] if "--baseline" in args else None

    idx = os.path.join(d, "index.html")
    if not os.path.exists(idx):
        print(f"❌ {idx} nicht gefunden")
        sys.exit(1)
    html = open(idx, encoding="utf-8").read()

    p = check_html(html)
    check_js(p, html)
    version = check_sw_manifest(d)
    if base:
        check_baseline(d, base, version)
    else:
        warn("Ohne --baseline: Cache-Version und Dateigröße nicht gegen Live-Version geprüft")

    for m in passes:
        print("  ✔", m)
    for m in warns:
        print("  ⚠", m)
    for m in fails:
        print("  ✘", m)
    print()
    if fails:
        print(f"❌ {len(fails)} check(s) failed – NICHT deployen")
        sys.exit(1)
    print(f"✅ All checks passed ({len(passes)} bestanden, {len(warns)} Warnungen)")


if __name__ == "__main__":
    main()
