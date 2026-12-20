# Politique de sécurité

## Versions couvertes

Seule la dernière version de `adb_toolkit.py` présente sur la branche `main`
reçoit des correctifs. Le numéro de version est affiché par
`python adb_toolkit.py --version`.

## Signaler une vulnérabilité

**N'ouvrez pas d'issue publique** pour une vulnérabilité : elle serait visible
par tous avant qu'un correctif soit disponible.

1. Ouvrez l'onglet [Security](https://github.com/BEGY02300/adb-toolkit/security)
   du dépôt.
2. Cliquez sur **Report a vulnerability**.
3. Décrivez le problème dans le formulaire privé.

Aucune adresse e-mail de sécurité n'est publiée pour l'instant ; ce formulaire
est le canal officiel et reste privé.

## Ce que le script fait (et les risques associés)

ADB Toolkit est un menu local qui :

- exécute des commandes `adb` sur un appareil que vous avez autorisé ;
- télécharge des APK depuis des URL que vous fournissez, notamment des liens
  GitHub, et peut les installer sur l'appareil ;
- lit et écrit des fichiers sur l'appareil et sur votre ordinateur ;
- enregistre vos dossiers préférés dans un fichier de configuration local.

Points d'attention :

- N'installez que des APK provenant d'une source de confiance : le script
  utilise `adb install -r -g`, qui réinstalle et accorde les permissions
  demandées à l'application.
- Ne lancez pas le script avec des URL ou des chemins fournis par quelqu'un
  d'autre sans les vérifier.
- Le fichier de configuration (`%APPDATA%\ADBToolkit\config.json` ou
  `~/.config/ADBToolkit/config.json`) peut révéler l'arborescence de vos
  dossiers : ne le partagez pas publiquement.

## Ce qu'il ne faut jamais joindre à un rapport

- Les clés ADB (`~/.android/adbkey`, `adbkey.pub`), qui autorisent l'accès à
  vos appareils.
- Le numéro de série d'un appareil, son adresse IP locale ou tout identifiant
  personnel non masqué.
- Le contenu de vos sauvegardes (photos, WhatsApp, téléchargements).
- Un jeton GitHub, un mot de passe ou une clé API réelle.

Masquez ou remplacez ces valeurs par des exemples factices.
