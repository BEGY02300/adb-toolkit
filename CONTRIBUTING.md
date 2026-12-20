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
