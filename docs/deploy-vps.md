# Déployer towerstats sur le VPS (procédure à lancer toi-même)

Claude ne se connecte jamais au VPS. Les commandes marquées **PowerShell** se tapent sur ton PC ;
celles marquées **VPS** se tapent dans la session SSH (Linux, donc en bash).

Les fichiers à installer sont dans `deploy/`. Ils supposent :

| Élément | Emplacement supposé |
|---|---|
| Code | `/opt/towerstats` (clone du dépôt), environnement Python dans `/opt/towerstats/.venv` |
| Base SQLite | `/var/lib/towerstats/towerstats.db` (+ `backups/`) |
| Réglages | `/etc/towerstats/env` (voir `deploy/towerstats.env.example`) |
| Utilisateur système | `towerstats` |
| Gunicorn | `127.0.0.1:8000`, derrière Caddy |

Si ton installation actuelle est différente (autre dossier, autre port, autre façon de lancer
le site), adapte les fichiers **avant** de les copier.

## 0. Regarder comment le site tourne aujourd'hui

**PowerShell** (remplace `utilisateur@vps` par ton accès SSH) :
```powershell
ssh utilisateur@vps
```
**VPS** :
```bash
systemctl list-units --type=service | grep -i -E 'tower|gunicorn|flask'
sudo cat /etc/caddy/Caddyfile
ls -la /opt /srv /var/www 2>/dev/null
```
Note le service existant, son dossier et la ligne `basic_auth` du Caddyfile.

## 1. Sauvegarder l'existant (VPS)
```bash
sudo cp /etc/caddy/Caddyfile /etc/caddy/Caddyfile.avant-sqlite
```

## 2. Utilisateur, dossiers, code (VPS)
```bash
sudo useradd --system --home /var/lib/towerstats --shell /usr/sbin/nologin towerstats
sudo install -d -o towerstats -g towerstats -m 700 /var/lib/towerstats /var/lib/towerstats/backups
sudo install -d -m 755 /etc/towerstats
sudo git clone https://github.com/lcrespin/towerstats.git /opt/towerstats   # ou git pull si déjà là
cd /opt/towerstats
sudo python3 -m venv .venv
sudo .venv/bin/pip install -r requirements.txt
```

## 3. Réglages (VPS)
```bash
sudo cp deploy/towerstats.env.example /etc/towerstats/env
sudo chmod 600 /etc/towerstats/env
```
Garde `TOWERSTATS_SOURCE=csv` pour l'instant : les pages restent exactement comme aujourd'hui.

## 4. Base et premier import (VPS)
```bash
sudo -u towerstats env $(sudo cat /etc/towerstats/env | xargs) .venv/bin/python -m src.cli init-db
sudo -u towerstats env $(sudo cat /etc/towerstats/env | xargs) .venv/bin/python -m src.cli import-sheet
sudo -u towerstats env $(sudo cat /etc/towerstats/env | xargs) .venv/bin/python -m src.cli compare
```
`compare` doit répondre **« Identique »**. Sinon, on s'arrête là et tu me montres la sortie.

## 5. Une clé par PC de jeu (VPS)
```bash
sudo -u towerstats env $(sudo cat /etc/towerstats/env | xargs) .venv/bin/python -m src.cli keys create
```
Le secret ne s'affiche **qu'une fois** : copie-le directement dans `FortRise\Saves\WinCounters\towerstats.json` du PC
concerné. Une clé par PC (`k1` chez toi, `k2` chez ton ami…). Pour en couper une :
`... -m src.cli keys revoke k2`.

## 6. Services systemd (VPS)
Arrête d'abord l'ancien service du site s'il en existe un (étape 0), puis :
```bash
sudo cp deploy/towerstats.service deploy/towerstats-import.service deploy/towerstats-import.timer \
        deploy/towerstats-backup.service deploy/towerstats-backup.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now towerstats.service towerstats-import.timer towerstats-backup.timer
systemctl status towerstats.service --no-pager
```

## 7. Caddy (VPS)
Fusionne `deploy/Caddyfile.example` dans `/etc/caddy/Caddyfile` en gardant ta ligne `basic_auth`
actuelle, puis :
```bash
sudo caddy validate --config /etc/caddy/Caddyfile
sudo systemctl reload caddy
```

## 8. Vérifications

**PowerShell** :
```powershell
curl.exe -sI https://towerstats.cresma.fr/ | Select-String -Pattern "content-security-policy|strict-transport|x-content-type"
```
```powershell
curl.exe -s -X POST https://towerstats.cresma.fr/api/snapshots
```
La 2e commande doit répondre en JSON avec `"reason":"bad_request"` ou `"unauthorized"` (pas la page du mot de passe).

Test de signature depuis ton PC, avec le dépôt local (le secret est demandé sans s'afficher) :
```powershell
.\.venv\Scripts\python.exe -m src.cli sign-test --url https://towerstats.cresma.fr --key k1
```
Réponse attendue : `422 ... "inconsistent"` (le corps du vecteur de test est daté d'un autre jour :
ce refus prouve que la signature est acceptée, et rien n'est enregistré).

**VPS** :
```bash
systemctl list-timers 'towerstats-*' --no-pager
sudo -u towerstats sqlite3 /var/lib/towerstats/towerstats.db 'select * from sheet_imports order by run desc limit 3;'
```

## 9. Bascule des pages sur la base, et retour arrière

Quand `compare` dit « Identique » (ou seulement « en avance ») depuis quelques jours :
```bash
sudo sed -i 's/^TOWERSTATS_SOURCE=.*/TOWERSTATS_SOURCE=sqlite/' /etc/towerstats/env
sudo systemctl restart towerstats.service
```
Retour arrière immédiat : remettre `csv` et redémarrer. La base continue d'être remplie dans les
deux cas.

`TOWERSTATS_SOURCE` n'est que la source **par défaut**. Chaque visiteur peut changer de source dans
« 🎚️ Filtrer les sessions », menu « Source des données ». Son choix est gardé dans un cookie, et
« Réinitialiser » le ramène à la source par défaut. Si la base est absente, le menu la marque
« indisponible » et le site reste sur la feuille.

## 10. Mettre à jour le code plus tard (VPS)
```bash
cd /opt/towerstats && sudo git pull --ff-only && sudo .venv/bin/pip install -r requirements.txt
sudo systemctl restart towerstats.service
```
Si les règles de calcul ont changé (`RULES_VERSION`), le recalcul se fait tout seul au démarrage.
