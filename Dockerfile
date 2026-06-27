FROM python:3.11-slim

WORKDIR /app

# Installer les dépendances système minimales si besoin (optionnel)
RUN apt-get update && apt-get install -y \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Render fournit souvent PORT, même si ton bot n'a pas besoin de serveur HTTP.
ENV PORT=10000

CMD ["python", "main.py"]
