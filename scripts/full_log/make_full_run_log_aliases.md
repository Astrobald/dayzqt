# make_full_run_log_aliases

Script qui génère des aliases bash pour simplifier l'utilisation du script
principal `make_full_run_log.sh` (capture et analyse des logs de DayZQt).

## Aliases générés

| Alias | Action |
|-------|--------|
| `dayz-run` | Lance DayZQt avec capture des logs (`-r`) |
| `dayz-run-verbose` | Idem en mode verbose (`-r -v`) |
| `dayz-run-timestamp` | Idem avec horodatage de chaque ligne (`-r -t`) |
| `dayz-analyze` | Analyse le log le plus récent (`-a`) |
| `dayz-errors` | Affiche uniquement les erreurs (`-a -f "ERROR"`) |
| `dayz-stats` | Affiche les statistiques du log (`-s`) |

Le script résout lui-même la racine du projet à partir de son propre
emplacement : aucun chemin personnel n'est stocké dans le fichier source.
Le chemin absolu résolu est « cuit » dans les aliases au moment de la
génération.

## Comment utiliser

### Générer et installer les aliases (recommandé)

```bash
./scripts/full_log/make_full_run_log_aliases.sh >> ~/.bashrc && source ~/.bashrc
```

Cela ajoute les aliases à `~/.bashrc` de façon permanente.

### Prévisualiser sans installer

```bash
./scripts/full_log/make_full_run_log_aliases.sh
```

Affiche les lignes d'alias prêtes à copier-coller.

## Flux de travail typique

1. **Lancer avec logs** : `dayz-run`
2. **Vérifier les erreurs** : `dayz-errors`
3. **Voir les stats complètes** : `dayz-stats`
4. **Lancer en verbose si problème** : `dayz-run-verbose`

## Script principal `make_full_run_log.sh`

Le script principal qu'il simplifie offre ces fonctionnalités :

- **Capture des logs** avec horodatage optionnel
- **Analyse automatique** des performances et erreurs
- **Nettoyage** des vieux logs (plus de 7 jours)
- **Filtrage** par patterns (ERROR, WARNING, etc.)
- **Statistiques** détaillées sur le contenu des logs

Les aliases rendent l'utilisation plus rapide pour le développement et le
débogage de DayZQt.
