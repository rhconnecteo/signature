from pathlib import Path
from secrets import token_urlsafe

path = Path(__file__).resolve().with_name(".env")
names = ("ADMINISTRATEUR", "DEMANDEUR", "SIGNATAIRE1", "SIGNATAIRE2", "SIGNATAIRE3")
try:
    with path.open("x", encoding="utf-8") as out:
        for name in names:
            out.write(f"{name}_PASSWORD={token_urlsafe(18)}\n")
        out.write("COOKIE_SECURE=false\n")
    print(".env créé. Ouvrez-le dans VS Code pour connaître les 5 mots de passe.")
except FileExistsError:
    print(".env existe déjà : il n'a pas été modifié.")
