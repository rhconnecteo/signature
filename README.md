# DigiSign Local - circuit hiérarchique

Application locale Windows/WSL, sans Docker ni PostgreSQL.
Python 3.12 recommandé. Le PDF original est conservé, les versions signées
sont enregistrées dans PDF_signes et les circuits dans circuits/ (JSON local).

## Installation Windows
Dans le dossier du dépôt, terminal PowerShell VS Code :
```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe setup_env.py
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8087 --workers 1
```
Ouvrir http://127.0.0.1:8087. Ouvrir le fichier .env avec VS Code pour
retrouver les mots de passe générés. Ne jamais publier ce fichier.
Si .env existe déjà, le script ne l'écrase pas : compléter manuellement
les variables manquantes d'après .env.example puis redémarrer le serveur.
Sous WSL : utiliser python3 -m venv .venv-wsl, puis
.venv-wsl/bin/python à la place du Python Windows.

## Comptes
- administrateur : consulte et télécharge tous les dossiers.
- demandeur : importe un PDF et choisit 1 à 3 signataires distincts.
- signataire1, signataire2, signataire3 : consultent leurs dossiers et ne
  peuvent signer que lorsque leur étape est active.

Exemple : signataire3 → signataire1 → signataire2.
Le signataire 1 attend le 3, le 2 attend le 1. Une signature validée ne peut
être refaite. Après la dernière signature, le dossier est verrouillé.
L'ordre est fixé à l'envoi. Le backend vérifie toutes ces règles, même
si une requête API est faite directement. L'interface se rafraîchit toutes
les 5 secondes. Les dates sont enregistrées en UTC et affichées en heure locale.
Les sessions expirent après 8h ou au redémarrage.

## Stockage
Conserver ensemble PDF_originaux/, PDF_signes/, circuits/ et .env (sauvegarde
privée). Les anciens PDF sans fichier de circuit restent sur le disque,
mais ne sont pas affectés automatiquement à un circuit : réimporter un
original pour créer une nouvelle demande. Ne pas modifier les JSON ou les PDF
manuellement, ni lancer plusieurs instances sur le même dossier.
Un seul worker Uvicorn est requis pour le verrou de signature concurrente.

Ce projet est pédagogique et local, sans certificat numérique ni audit
inviolable. Ne pas l'exposer sur Internet ni y mettre des fichiers RH
confidentiels sans mesures de sécurité supplémentaires.

## Tests
```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-test.txt
.\.venv\Scripts\python.exe -m unittest -v test_workflow
```

## Préparer les zones de signature
1. Le demandeur clique sur Nouvelle demande, sélectionne un PDF et l'ordre
   des signataires. Le PDF est enregistré en brouillon : aucun signataire
   ne peut encore le voir ni le signer.
2. Choisir un signataire dans le panneau droit, aller à la page voulue,
   cliquer ou glisser pour positionner sa zone, ajuster largeur et hauteur.
   Recommencer pour chaque signataire. Les zones ne peuvent pas se chevaucher.
3. Enregistrer le brouillon pour conserver les emplacements ou cliquer sur
   Envoyer pour signature une fois toutes les zones placées.
4. Au tour du signataire, l'application ouvre la page prévue. Il dessine sa
   signature, qui se place automatiquement dans le rectangle attribué.
   Le backend refuse toute autre page ou position.
5. L'ordre et les zones sont verrouillés après l'envoi.
Les circuits envoyés avant cette version restent utilisables avec leur ancien
placement libre ; les nouveaux dossiers exigent des zones.
