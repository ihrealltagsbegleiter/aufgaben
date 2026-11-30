# Prüfungen vor jedem Deploy

Die App liegt auf dem Branch `gh-pages`. Vor jeder Veröffentlichung:

```
python3 tools/predeploy_check.py <app-ordner> --baseline <ordner-mit-live-version>
python3 tools/regression_test.py <app-ordner> NEU     # Oberfläche und Funktionen
python3 tools/sync_test.py <app-ordner> NEU           # Abgleich, Offline-Fälle, Rückgängig
```

Die beiden Browsertests brauchen Python mit `playwright` und Google Chrome
(`/usr/bin/google-chrome`). Supabase wird dabei nachgebaut, die echte Datenbank
wird nicht berührt. Alle drei müssen ohne Fehler durchlaufen.
