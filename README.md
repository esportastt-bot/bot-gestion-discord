# Bot Discord - Gestionnaire de Sessions de Jeu

Un bot Discord en Python conçu pour organiser et gérer des sessions de jeu avec différents niveaux de compétence.

## Fonctionnalités

- 🎮 Création de sessions de jeu via interface modale
- 📅 Planification avec date et heure
- 🏟️ Gestion des arènes (éviter les conflits de créneaux)
- 🎯 Trois niveaux de difficulté (Débutant, Intermédiaire, Confirmé)
- 🔄 Nettoyage automatique des anciennes sessions
- 💾 Persistance des données via fichiers JSON
- 🚀 Message persistant avec bouton (évite les doublons)
- 🌐 Serveur Flask intégré pour maintenir le bot en ligne

## Configuration Requise

### Variables d'Environnement

Créez un fichier `.env` basé sur `.env.example` avec ces valeurs :

```env
DISCORD_BOT_TOKEN=votre_token_discord
FORUM_CHANNEL_ID=id_du_canal_forum
ACTIONS_CHANNEL_ID=id_du_canal_actions
```

### Permissions Discord

Le bot a besoin des permissions suivantes :
- Lire les messages
- Envoyer des messages
- Gérer les messages (pour supprimer les doublons)
- Créer des threads publics
- Gérer les threads
- Utiliser les slash commands
- Envoyer des messages privés

## Installation et Démarrage

1. **Dépendances** : `discord.py`, `python-dotenv`, `pytz`, `flask`
2. **Configuration** : Remplir le fichier `.env`
3. **Lancement** : `python main.py`

## Structure du Projet

- `main.py` : Point d'entrée principal du bot
- `bot_data.json` : Stockage de l'ID du message persistant
- `parties_data.json` : Données des sessions (extensible)
- `.env` : Variables d'environnement (à créer)

## Corrections Apportées

✅ **Messages dupliqués** : Système de message persistant avec vérification
✅ **Erreurs d'interaction** : Gestion appropriée des réponses Discord
✅ **Disponibilité continue** : Serveur Flask + gestion des déconnexions
✅ **Gestion d'erreurs** : Logging détaillé et gestion des exceptions
✅ **Persistance** : Sauvegarde de l'état du bot dans des fichiers JSON

## Utilisation

1. Le bot crée automatiquement un message avec un bouton dans le canal d'actions
2. Les utilisateurs cliquent sur "Je veux jouer !" pour ouvrir le formulaire
3. Ils remplissent : niveau, numéro d'arène, date et heure
4. Le bot crée automatiquement un thread dans le canal forum
5. Les anciennes sessions sont automatiquement supprimées après 2 jours

Le bot maintient un seul message avec bouton et évite les doublons grâce au système de persistance.