import os

def load_env_from_file(path="config.env"):
    if not os.path.exists(path):
        print(f"Fichier {path} introuvable")
        return
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ[key] = value

if __name__ == "__main__":
    load_env_from_file()
    # ici tu peux lancer ton bot
    from main import bot, TOKEN  # adapte si besoin
    bot.run(TOKEN)