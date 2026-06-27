# Replit.md

## Overview

Bot Discord de gestion de sessions de jeu (EVA arenas). Il crée des posts dans un Forum Matchmaking, synchronise les événements sur Google Calendar via un Service Account, et dispose d'un salon externe pour que des équipes adverses proposent des matchs.

## User Preferences

- Communication : langage simple, en français
- Pas de connecteurs propriétaires Replit pour Google Calendar — utiliser `google-api-python-client` standard (exportable)
- Secrets Replit pour toutes les clés sensibles

## System Architecture

- **Language** : Python 3.11
- **Bot** : discord.py 2.x (slash commands + modals + views)
- **Google Calendar** : `google-api-python-client` + `google-auth` avec Service Account JSON
- **Web** : Flask (keep-alive, port 8080)
- **Persistance** : `bot_data.json` (sessions, proposals, messages persistants)
- **Timezone** : Europe/Paris
- **INTERFACE_VERSION** : `v3` — incrémenter force la recréation des messages persistants

## Environment Variables (Secrets Replit)

| Variable | Obligatoire | Description |
|---|---|---|
| `DISCORD_BOT_TOKEN` | ✅ | Token du bot Discord |
| `FORUM_CHANNEL_ID` | ✅ | ID du salon Forum Matchmaking |
| `ACTIONS_CHANNEL_ID` | ✅ | ID du salon avec les boutons de création |
| `GENERAL_CHANNEL_ID` | ⚙️ optionnel | ID du canal général (@everyone ASTT + notif équipes) |
| `EXTERNAL_CHANNEL_ID` | ⚙️ optionnel | ID du salon propositions extérieures |
| `GOOGLE_CALENDAR_ID` | ⚙️ optionnel | ID du Google Calendar |
| `GOOGLE_CREDENTIALS_JSON` | ⚙️ optionnel | Contenu JSON du Service Account (une seule ligne) |
| `TEAM_FORUMS_JSON` | ⚙️ optionnel | JSON mappant équipe → ID salon forum matchmaking : `{"Supa":"1234567890"}` |
| `TEAM_GENERALS_JSON` | ⚙️ optionnel | JSON mappant équipe → ID salon général : `{"Supa":"1234567890"}` |

## Google Calendar — Configuration Service Account

1. Aller sur https://console.cloud.google.com/
2. Créer un projet → Activer l'API **Google Calendar**
3. IAM & Admin → Comptes de service → Créer un compte
4. Générer une clé JSON → télécharger le fichier
5. Coller le contenu JSON (minifié, une seule ligne) dans le Secret `GOOGLE_CREDENTIALS_JSON`
6. Sur Google Calendar : Partager avec l'email du Service Account (droits "Apporter des modifications aux événements")
7. Copier l'ID du calendrier dans le Secret `GOOGLE_CALENDAR_ID`

## Key Components

### Modal de création (5 champs Discord max)
1. **Équipe** — pré-rempli avec le rôle Discord préfixé `»`, sinon "ASTT"
2. **Niveau** — Débutant / Intermédiaire / Confirmé (pré-rempli via rôle)
3. **Arène** — nom ou numéro
4. **Date** — JJ/MM/AAAA
5. **Créneau(x)** — `20:30` ou `20:30,22:00`

### Format de titre standardisé
```
» [Équipe] - [Arène] - [Date] à [Heure(s)]
```

### Interface de suppression (salon création)
- Bouton **🗑️ Supprimer une session** dans le même salon
- Embed listant les sessions avec détails (équipe, arène, date)
- Select menu pour sélectionner la session
- Embed de confirmation avec tous les détails avant suppression définitive
- Suppression simultanée Discord + Google Calendar

### Salon extérieur (EXTERNAL_CHANNEL_ID)
- Message persistant avec bouton **📩 Proposer un match contre l'ASTT**
- Modal 5 champs : organisation, équipe visée, date, heure, message libre
- Crée un événement Google Calendar : `⏳ En attente — [Org] vs [Équipe]`
- Couleur Google Calendar = couleur du rôle `» Équipe` de l'équipe visée
- Notification envoyée avec mention du rôle `» Équipe` dans le canal général

### Couleur Google Calendar
- La couleur du rôle Discord de l'équipe est mappée vers le colorId Google Calendar le plus proche (distance euclidienne RGB)
- ColorIds disponibles : 1 Lavande · 2 Sauge · 3 Raisin · 4 Flamant · 5 Banane · 6 Mandarine · 7 Paon · 8 Graphite · 9 Myrtille · 10 Basilic · 11 Tomate

### Logique d'équipes
- Rôle Discord préfixé `»` → équipe détectée automatiquement
- Si équipe = ASTT → message @everyone dans le canal général
- Si équipe ≠ ASTT → pas d'annonce dans le général

### Commandes slash
- `/sessions` — liste les sessions actives
- `/participants` — liste les ✅ dans un fil de session
- `/sync` (admin) — synchronise Discord ↔ Google Calendar
- `/conf [equipe]` — confirmer ou refuser les demandes de match en attente
  - Vérifie automatiquement si l'événement GCal existe encore (purge les orphelines)
  - Membres : filtrage automatique par rôle `>>`
  - Admins : peuvent préciser n'importe quelle équipe (autocomplete)
  - Accepté → GCal mis à jour "✅ Confirmé", notif dans le forum privé ou canal général
  - Refusé → événement supprimé de Google Calendar

## Recent Changes

### 13/03/2026 — Salon extérieur + interface suppression + couleurs calendrier
- **Bouton suppression** dédié avec embed listant les sessions + confirmation détaillée
- **Salon extérieur** : bouton proposition de match, modal 5 champs, événement "En attente"
- **Couleur Google Calendar** : mappage automatique couleur rôle Discord → colorId Google
- **Notification équipe** : mention du rôle `» Équipe` dans le canal général à chaque proposition

### 13/03/2026 — Intégration Google Calendar + Équipes
- Champ Équipe dans le formulaire, pré-rempli avec rôle `»`
- Format titre standardisé, @everyone uniquement si ASTT
- Commande /sync, bouton Gérer/Supprimer, persistance enrichie

### 11/11/2025 — Créneaux multiples + prérenseignement + réactivité
### 27/07/2025 — Corrections majeures (dates, doublons, EVA.gg)
