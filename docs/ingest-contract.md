# Contrat d'ingestion TowerFall → towerstats

Statut : **v1 approuvée par Louis le 2026-12-08** (amendements C0, C4 à C7, C12 à C20 ; règles cibles R1 à R7 listées au §7.2). Règle R3 appliquée le 2026-12-09 (règles v2). Ce document est la seule référence commune
entre la session « towerstats » et la session « TowerFall (mod WinCounters) ».
Toute divergence se règle en modifiant ce document, pas le code d'un seul côté.

## 1. Qui possède quoi

| Élément | Propriétaire | Règle |
|---|---|---|
| Mod WinCounters (dépôt `ebe1kenobi/tf-mod-fortrise-wincounters`) | l'ami de Louis (auteur) | Louis propose des pull requests depuis son fork ; changements petits, isolés, désactivés par défaut |
| Feuille Google « TowerFallStat » et son Apps Script | l'ami de Louis | **on n'y touche jamais** ; towerstats lit seulement le CSV publié |
| towerstats (dépôt `lcrespin/towerstats`, VPS Infomaniak, https://towerstats.cresma.fr/) | Louis | stockage SQLite et tous les calculs ; le mot de passe éventuel du site ne s'applique **pas** à `/api/snapshots`, qui a sa propre signature |

## 2. Principe

Le mod continue de fonctionner exactement comme aujourd'hui (compteurs, fichier local,
envoi à l'Apps Script). On ajoute **un envoi de plus** : à chaque fin de match, le mod
envoie à towerstats **la même photo de soirée** que celle qu'il envoie déjà à
l'Apps Script (le JSON `WinCounterData` v4, celui qu'on trouve dans la colonne
`value` de la feuille).

Le mod ne calcule rien de nouveau. towerstats décide de tout : à quel match, quelle
soirée, quelle saison appartient la photo, et tous les cumuls.

Une ligne du CSV de la feuille et un POST du mod ont **le même contenu** : l'import
de l'historique et la réception en direct passent par le même code.

## 3. La requête

```
POST /api/snapshots
Content-Type: application/json; charset=utf-8
X-TS-Key:       k1
X-TS-Timestamp: 1796760000
X-TS-Nonce:     0f1e2d3c4b5a69788796a5b4c3d2e1f0
X-TS-Signature: a689f1b1…
```

Corps : un objet JSON avec **exactement** ces trois champs, comme une ligne de la feuille :

```json
{"id":"HeadHunters-ERIC-LOUIS-MEHDI","date":"2026-10-28","value":"{\"version\":\"v4\",…}"}
```

- `id` : la clé d'équipe du mod (`getTeamName()` : mode puis joueurs triés, séparés par `-`).
- `date` : le jour de la ligne, `AAAA-MM-JJ` (le `today` de `SaveCurrentResult`).
- `value` : **la chaîne** JSON `WinCounterData` sérialisée par le mod, telle qu'envoyée à l'Apps Script.

Taille maximale du corps : **64 Kio**.

## 4. Signature (HMAC-SHA256)

Chaque PC de jeu a sa clé : un identifiant neutre (`k1`, `k2`…) et un secret aléatoire
d'au moins 32 octets, affiché une seule fois à la création. Le secret ne circule jamais
dans une requête.

Chaîne signée (séparateur `\n`, pas de `\n` final) :

```
TS1
<X-TS-Timestamp>
<X-TS-Nonce>
POST
/api/snapshots
<sha256 hexadécimal minuscule des octets exacts du corps>
```

`X-TS-Signature` = HMAC-SHA256(secret en octets UTF-8, chaîne signée en UTF-8), en
hexadécimal minuscule.

- `X-TS-Timestamp` : secondes Unix, écart toléré **±300 s** avec l'horloge du serveur.
- `X-TS-Nonce` : 32 caractères hexadécimaux aléatoires (16 octets), **jamais réutilisé**
  pour une même clé (le serveur les retient au moins 10 minutes).
- Comparaison de signature à temps constant côté serveur.
- Un renvoi (nouvel essai) utilise un **nouveau** timestamp et un **nouveau** nonce,
  avec le même corps.
- **Chemin signé** : toujours la chaîne fixe `/api/snapshots`, sans paramètre d'URL et sans `/`
  final. L'hôte n'est pas signé. Le serveur vérifie la signature avec cette chaîne fixe (pas avec
  le chemin qu'il voit), répond 404 à tout autre chemin et 400 à une requête avec des paramètres
  d'URL.

### Vecteur de test (les deux côtés doivent le reproduire)

- secret : `test-secret-NOT-for-production-0123456789`
- timestamp : `1796760000`
- nonce : `0f1e2d3c4b5a69788796a5b4c3d2e1f0`
- corps : le fichier `docs/ingest-test-vector-body.json` (535 octets, sans fin de ligne)
- sha256 du corps : `1c8b1685dbec70eb4ca57ad4de0c618fd2732c0beda94d735030eef2a062be33`
- signature attendue : `a689f1b138504bd4550572e0702db6901683d385ce21bc6826f7d9d73c9f685d`

## 5. Validation côté serveur

Deux profils de validation :

- **strict** : le POST du mod. Tous les points ci-dessous s'appliquent.
- **historique** : les lignes de la feuille (clé `sheet`). `version`, `mode` et `matchsResults`
  sont facultatifs (sans `mode` : HeadHunters), la date peut être quelconque, et le point 7 ne
  s'applique pas. **Les règles d'anonymat (points 3 et 5) sont identiques** dans les deux profils.

Refus si l'un de ces points échoue (aucune donnée n'est alors stockée) :

1. Signature, clé connue et non révoquée, timestamp, nonce, taille.
2. Corps : exactement `id`, `date`, `value` ; `value` est un JSON valide.
3. `value` ne contient que les clés connues du mod : `version`, `date`, `mode`,
   `matchsResults`, `todayWin`, `totalWin`, `today`, `total`. Toute autre clé est refusée
   (anonymat : rien d'autre ne peut se glisser). Au 2e niveau, les stats d'un joueur
   (`today[joueur]`, `total[joueur]`) n'ont que `win`, `kill`, `death`, `self`, `killFrom`, `killBy`.
   `killFrom` ne contient que des causes de mort : un nom qui n'est pas entièrement en majuscules
   (règle actuelle du site ; une liste fermée viendra avec la règle cible R5).
4. `version` = `v4` ; `mode` connu ; `matchsResults` non vide. Modes connus (profil strict) :
   `HeadHunters`, `13`, `LastManStanding`, `TeamDeathmatch`, `Warlord`, `Power/Power`,
   `Soccer/SOCCER`, `Custom`, `Shift/Shift`, `Scroll/Scroll`,
   `CaptureTheFlag/Capture the Flag`. Sinon 422 `unknown_mode`. Pour les modes du jeu de base,
   le mod envoie `settings.Mode.ToString()` (`TeamDeathmatch`, `Warlord`) ; les modes de mods
   suivent le format `"{mod}/{mode}"`. Respawn sera ajouté quand son nom exact sera relevé.
   Profil historique : tout mode de 40 caractères au plus, fait de lettres, chiffres, `/` et espaces.
   **Affichage** (règles v2, R3) : chaque mode est affiché à part, sous son propre nom ; Head
   Hunters est le mode affiché par défaut et celui des lignes sans `mode` (versions avant v4).
   Un mode inconnu n'est jamais compté dans Head Hunters.
5. **Tous** les noms de joueurs (dans `id`, `matchsResults`, `todayWin`, `today`, `killBy`…)
   appartiennent à la liste approuvée (avec ses alias). Sinon le match est refusé en entier.
6. Cohérence : `id` correspond au `mode` et aux joueurs ; `date` = les 10 premiers
   caractères de `value.date` ; `date` = aujourd'hui ou hier (heure de Paris).
7. Une photo qui ne prolonge pas la précédente du même fil (compteurs qui reculent après un
   redémarrage ou après le bouton « Reset today counter ») **n'est pas refusée** : voir §7.1.

## 6. Réponses

Toujours du JSON. Jamais de trace d'erreur ni d'écho du secret.

| HTTP | `reason` | Cas | Le mod réessaie ? |
|---|---|---|---|
| 200 | `stored` | photo enregistrée | non |
| 200 | `duplicate` | photo déjà reçue à l'identique (§7.1) | non |
| 200 | `superseded` | photo plus ancienne qu'une photo déjà reçue qui la prolonge (§7.1) : gardée au journal, ne compte pas | non |
| 400 | `bad_request` | corps illisible, champs manquants ou paramètres d'URL | non |
| 404 | `not_found` | autre chemin que `/api/snapshots` | non |
| 401 | `unauthorized` | clé, signature, timestamp ou nonce refusés (détail jamais précisé) | non |
| 413 | `too_large` | corps > 64 Kio | non |
| 422 | `players_not_allowed`, `unknown_mode`, `invalid_snapshot`, `inconsistent` | contenu refusé | non |
| 429 | `rate_limited` | plus de 30 POST par minute pour une même IP ou une même clé | oui, après `Retry-After` |
| 503 | `unavailable` | base momentanément indisponible | oui, après `Retry-After` |
| 5xx | `error` | panne serveur | oui |

Les réponses 429 et 503 portent l'en-tête `Retry-After` (en secondes).

Réponse 200 :

```json
{
  "ok": true,
  "reason": "stored",
  "match_number": 3,
  "evening": { "…": "même forme que session dans /api/live aujourd'hui" },
  "season": { "id": "2", "label": "Saison 2" },
  "snapshot": { "id": "HeadHunters-ERIC-LOUIS", "date": "2026-12-09", "matches": 3 },
  "group": {
    "id": "DAVID-ERIC-LOUIS", "mode": "HeadHunters", "mode_label": "Head Hunters",
    "players": ["DAVID", "ERIC", "LOUIS"],
    "current_season": "2",
    "seasons": [
      {
        "id": "2", "label": "Saison 2", "start": "2026-08-15", "end": null,
        "first_evening": "2026-08-29", "last_evening": "2026-12-04",
        "evenings": 6, "matches": 168, "detailed_matches": 168,
        "players": {
          "DAVID": { "wins": 64, "evenings_won": 4, "kills": 1073, "deaths": 1033, "self_kills": 67 },
          "ERIC": { "…": "…" },
          "LOUIS": { "…": "…" }
        }
      }
    ],
    "all_time": {
      "first_evening": "2025-06-03", "last_evening": "2026-12-04",
      "evenings": 31, "matches": 1020, "detailed_matches": 571, "players": { "…": "…" }
    },
    "history": [
      { "date": "2026-12-04", "matches": 18, "wins": { "DAVID": 7, "ERIC": 6, "LOUIS": 5 }, "winners": ["DAVID"] }
    ],
    "history_truncated": false
  }
}
```

`snapshot` est l'écho de la photo reçue : son `id`, sa `date` et le nombre d'éléments de
`value.matchsResults`. `match_number` (le nombre de matchs de la soirée côté serveur) peut en
différer : `matchsResults` peut contenir des matchs d'une autre soirée (fichier rechargé,
passage de minuit) ou un match sans vainqueur. Le mod compare avec `snapshot` ce qu'il a envoyé.

`group` donne les stats du **groupe exact** de la soirée (`evening`) dans **son mode**, avec les
règles en vigueur (§7.0) et les calculs du site (mêmes filtres que la page « Mode + Groupe »).
`null` si `evening` est `null`.

- `players` : les joueurs du groupe, par ordre alphabétique ; chaque bloc `players` les liste
  tous, même à 0, dans le même ordre.
- `current_season` : la saison de la soirée.
- `seasons` : de la plus récente à la plus ancienne ; la saison en cours est toujours présente
  (zéros si besoin), une saison passée seulement si le groupe y a joué. `start` / `end` : bornes
  officielles (`end` = `null` pour la saison en cours) ; `first_evening` / `last_evening` :
  première et dernière soirée du groupe dans la période (`null` si aucune).
- `all_time` : toutes les soirées du groupe, y compris celles d'avant la Saison 1 (qui ne sont
  dans aucune saison).
- `evenings` : nombre de soirées ; `matches` : somme des victoires du soir de tous les joueurs ;
  `wins` : victoires du joueur. Pour un groupe exact, % = `wins` / `matches`.
- `evenings_won` : soirées où le joueur est au rang 1 (égalité = plusieurs gagnants ; une soirée
  sans aucune victoire n'a pas de gagnant).
- `kills`, `deaths`, `self_kills` : comptés seulement sur les soirées qui ont des stats
  détaillées, comme sur le site ; `detailed_matches` : nombre de matchs de ces soirées.
- `history` : les soirées, la plus récente en premier, 500 au plus ; `history_truncated` =
  `true` si des soirées plus anciennes ont été coupées (les totaux les comptent toujours).
  `winners` : liste vide si personne n'a de victoire.

`evening` est la soirée à laquelle le serveur a rattaché cette photo, ce match inclus.
C'est ce que le panneau du jeu affiche. Elle est calculée avec les règles en vigueur (§7.0).
Les réponses `duplicate` et `superseded` ont **la même forme** que `stored`
(`match_number`, `evening`, `season`, `snapshot`, `group`).

Réponse d'échec : `{"ok": false, "reason": "…", "detail": "…"}`.

## 7. Règles d'agrégation (côté serveur uniquement)

### 7.0 Règles en vigueur : v2 = reproduction de la feuille, modes séparés

Le serveur reproduit le site qui lit la feuille, plus les règles cibles approuvées par Louis
(§7.2 ; à ce jour : R3, d'où `RULES_VERSION` = `v2`) :

- pour chaque (`id`, `date`), une seule photo compte : la plus récemment reçue parmi celles
  qu'aucune autre photo de la même source ne prolonge (§7.1), comme la feuille qui est réécrite
  à chaque match ;
- les photos de la clé `sheet` ne comptent que si leur ligne est encore dans le dernier import
  réussi. Un (`id`, `date`) déjà vu dans la feuille puis absent du dernier import a été supprimé
  par son propriétaire : il disparaît des résultats, photos POST comprises, mais reste au journal ;
- ces lignes passent ensuite par les corrections actuelles du site : passage de minuit,
  today/total, totaux recalculés depuis `todayWin`, chaque mode à part (R3 ; Head Hunters pour
  les lignes sans mode), fenêtre live de 2 h sur l'heure de `value.date`.

### 7.1 Doublons, ordre d'arrivée, remise à zéro (en vigueur)

- **Doublon** : même `id`, même `date` et même `value` **canonique** (JSON relu puis réécrit avec
  les clés triées et sans espaces). Les octets ne suffisent pas : l'Apps Script ré-indente le JSON.
- **Ordre d'arrivée** : l'ordre se décide par le **contenu**. Une photo qu'une photo déjà reçue
  de la même clé, du même `id` et de la même `date` prolonge (mêmes premiers matchs, aucun
  compteur plus grand) reçoit `superseded`.
- **Bouton « Reset today counter »** (`resetToday()` vide aussi `matchsResults`) : la photo
  suivante ne prolonge pas la précédente ; elle est acceptée. En v1, elle devient la photo du
  jour, comme dans la feuille. Avec la règle cible R1, elle ouvrira un nouveau segment.

### 7.2 Règles cibles (chacune appliquée seulement après l'accord de Louis)

| Règle | Contenu |
|---|---|
| R1 | Fil = clé + `id`, sans la date. Une photo prolonge le fil si elle arrive moins de 6 h après la précédente et prolonge ses matchs ; sinon un nouveau segment commence. Dans la 1re photo d'un segment, les nouveaux matchs sont les N derniers de `matchsResults`, avec N = somme des `todayWin`. |
| R2 | Soirée et jour de la soirée selon les deux points ci-dessous (6 h, heure du 1er match moins 6 h). |
| R3 | Modes affichés séparément. **Appliquée** (v2) : chaque mode a son entrée dans le menu « Mode de jeu » ; Head Hunters reste le mode par défaut et celui des lignes sans mode. |
| R4 | Live calculé sur l'heure réelle du dernier match reçu. |
| R5 | `killFrom` limité à une liste fermée de causes. |
| R6 | Totaux recalculés depuis les matchs ; vainqueur = le joueur dont `todayWin` augmente (pas de vainqueur si ça ne tranche pas) ; `totalWin` ne sert qu'à corriger l'historique de la feuille. |
| R7 | Rapprochement fin entre la feuille et les POST, par prolongement. |

Points de départ des règles cibles (R1 remplace la définition du fil) :

- **Fil** : PC (clé) + `id` (voir R1). Les stats d'un match = différence entre deux photos
  successives du même fil. On ne soustrait jamais les compteurs de deux PC différents.
- **Match** : chaque nouvel élément de `matchsResults` ; vainqueur selon R6.
- **Soirée** : matchs d'un même groupe et d'un même mode, moins de 6 h entre deux matchs.
- **Jour de la soirée** : date à Paris de (heure du premier match − 6 h).
- **Saison** : déduite du jour de la soirée.
- **Horloge de référence** : l'heure de réception par le serveur ; pour l'historique de la
  feuille, l'heure `HH` de `value.date`.
- **Totaux** : toujours recalculés par le serveur (R6).

**Import de la feuille** (en vigueur) : chaque ligne du CSV publié entre comme une photo de la
clé spéciale `sheet`, par le même code que le POST, toutes les 5 min. Une ligne identique (§7.1)
à une photo déjà reçue est un doublon : elle ne laisse aucune ligne au journal, seulement les
compteurs de l'import.

## 8. Anonymat

- Stockés : prénoms de la liste approuvée, scores, stats de combat, heure à la minute.
- Une photo refusée ne laisse que son verdict et son hash, sans contenu. Une requête refusée
  en 401 ne laisse rien.
- Aucun journal d'accès avec IP, ni dans Caddy ni dans Gunicorn.
- Jamais stockés : adresse IP, nom de PC, utilisateur Windows, identifiant Steam, chemins,
  lieu. Les IP servent seulement à limiter le débit, en mémoire.
- Les clés portent des noms neutres (`k1`, `k2`), jamais un lieu ou un nom de personne.

## 9. Côté mod (résumé)

- Réglages d'envoi dans un fichier à part, `towerstats.json`, placé dans le dossier de sauvegarde
  du mod (`FortRise\Saves\WinCounters\`), **jamais dans `ModFile/`** : adresse d'ingestion (URL
  complète `…/api/snapshots`), identifiant de clé, secret. **Fichier absent ou incomplet = envoi
  désactivé**, le mod se comporte exactement comme avant. `ModFile/settings.json` n'est pas modifié.
- Envoi en arrière-plan, jamais sur le fil du jeu. Délais : 5 s pour se connecter, 10 s en tout.
- Nouvel essai seulement après une erreur réseau, un délai dépassé, un 429 ou un 5xx : 3 essais
  au plus, à 10 s, 60 s puis 300 s environ (avec un léger hasard), en respectant `Retry-After`
  sans attendre plus de 15 min. Chaque essai a un nouveau timestamp et un nouveau nonce, avec le
  même corps. Jamais de nouvel essai après un 4xx autre que 429.
- Le mod ne garde que **la photo la plus récente** en attente par fil : elle contient tout.
- Le panneau TowerStats affiche `evening` de la dernière réponse 200 ; sinon il ne s'affiche
  pas et une mention discrète signale « stats en ligne indisponibles ».
