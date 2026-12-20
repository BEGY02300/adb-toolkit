# Contribuer à ADB Toolkit

Merci de votre intérêt. Ce projet tient à rester simple : un seul fichier
Python, aucune dépendance externe, et des commandes ADB exécutées sans shell
intermédiaire.

## Avant de commencer

- Bug : ouvrez une issue avec le modèle **Rapport de bug**.
- Idée : utilisez le modèle **Demande de fonctionnalité**.
- Faille de sécurité : ne créez pas d'issue publique, suivez
  [SECURITY.md](SECURITY.md).
- Pour une refonte importante, discutez d'abord de l'approche dans une issue.

## Installation de développement

```sh
git clone https://github.com/BEGY02300/adb-toolkit.git
cd adb-toolkit
python adb_toolkit.py --help
```

Python 3.9 ou plus récent suffit : le script n'utilise que la bibliothèque
standard. ADB est facultatif pour le développement et les tests ; il n'est
nécessaire que pour vérifier une fonctionnalité réelle sur un appareil.

## Tests

```sh
python -m unittest discover -s tests -v
```

Les tests unitaires ne doivent jamais nécessiter de téléphone connecté : les
appels à ADB, au réseau et au système sont simulés (`unittest.mock`). Si vous
corrigez un bug, ajoutez un test qui échoue avant votre correctif.

Vérification rapide du script :

```sh
python -m py_compile adb_toolkit.py
python adb_toolkit.py --help
```

## Style

- Python : PEP 8, noms explicites, annotations de type quand c'est utile.
- Aucune nouvelle dépendance sans discussion préalable : si une
  bibliothèque devient nécessaire, expliquez pourquoi dans l'issue.
- Les commandes externes passent par `run()` / `adb()` avec une liste
  d'arguments et sans `shell=True`.
- Interface, messages et documentation en français.

## Modèle de workflow Git

Le projet suit **GitHub Flow** : `main` reste stable et déployable, et chaque
changement passe par une branche temporaire puis une pull request.

| Workflow | Principe | Quand l'utiliser |
|---|---|---|
| **Linear** | Tout se fait sur `main`. | Projets personnels ou prototypes (1 à 2 développeurs) ; risqué dès qu'une équipe s'agrandit. |
| **GitHub Flow** | Une branche temporaire par fonctionnalité, PR obligatoire avant fusion dans `main`, puis déploiement. | Choix optimal pour la majorité des projets, équipes de 2 à 15 développeurs, applications web ou SaaS. |
| **GitFlow** | Branches permanentes `develop`, `release`, `hotfix`. | Projets à cycles de release longs (trimestres) et grandes équipes (+20 développeurs) ; complexité significative. |
| **Forking** | Chaque contributeur travaille sur son fork. | Projets open source acceptant des contributions externes sans droit d'écriture direct. |

Pour ce dépôt : GitHub Flow pour les mainteneurs, et un fork pour toute
contribution externe qui n'a pas les droits d'écriture.

## Branches et commits

- Travaillez sur une branche dédiée : `feat/...`, `fix/...`, `docs/...`,
  `test/...` ou `chore/...`.
- Messages de commit : `type: description courte` (`feat:`, `fix:`, `docs:`,
  `test:`, `ci:`, `chore:`).
- Ne poussez jamais directement sur `main`.

## Pull request

1. Les tests passent localement.
2. La description explique le problème et la solution.
3. La checklist de la PR est remplie.
4. Aucun fichier de configuration personnel ni secret n'est inclus.

## Licence

En proposant une contribution, vous acceptez qu'elle soit distribuée sous la
licence MIT du projet (voir [LICENSE](LICENSE)).
