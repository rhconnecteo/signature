# DigiSign Local - Windows
Aucun Docker, aucune base de données, aucun cloud. Python 3.12 recommandé.
Extraire le dossier DigiSign_Local dans D:\Miary. Dans VS Code (terminal
PowerShell Windows, pas WSL), exécuter :
```powershell
cd "D:\Miary\DigiSign_Local"
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8087
```
Ouvrir http://127.0.0.1:8087. Pour arrêter Ctrl+C.
Si Python 3.12 n'est pas disponible, installer Python pour Windows ou
utiliser une version Python compatible déjà installée.
Les dossiers PDF_originaux et PDF_signes sont automatiquement créés
à côté du code. L'UUID évite les collisions ; le nom original est conservé.
Pour signer : importer un PDF, choisir une page, dessiner, cliquer sur la
page à l'endroit souhaité, régler la taille, puis Signer et enregistrer.
Une copie est créée. Pour ajouter d'autres signatures, sélectionner la
copie signée et recommencer : une nouvelle version sera créée.
Pour redémarrer, relancer seulement la commande uvicorn.
Alternative WSL : cd /mnt/d/Miary/DigiSign_Local, python3 -m venv .venv-wsl,
source .venv-wsl/bin/activate, pip install -r requirements.txt, puis
python -m uvicorn main:app --host 127.0.0.1 --port 8087.
Ne pas mélanger les environnements virtuels Windows et Linux.

Attention : outil local individuel, sans comptes ni audit, signature
manuscrite visuelle et non signature numérique certifiée. Ne pas exposer
sur Internet. Utiliser des PDF de test et sauvegarder librement les dossiers.
Les PDF chiffrés et les PDF de plus de 200 pages ou 40 Mio sont refusés.
Modifier un PDF déjà signé numériquement peut invalider sa certification :
conserver toujours l'original. Aucun document n'est envoyé par le code
vers un service externe.

Tests optionnels (Windows) :
```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-test.txt
.\.venv\Scripts\python.exe -m unittest -v test_local
```
