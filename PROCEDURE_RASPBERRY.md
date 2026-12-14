# Installer le Raspberry Pi d'un rack TMCL

Un Raspberry Pi par rack : il relie la carte TMCM-6110 (USB) au réseau (RJ45), permet à plusieurs
PC de la piloter et garde la configuration des 6 axes. Compter environ 20 minutes par Raspberry Pi.

```
PC ──┐
PC ──┼── réseau ── RJ45 ── Raspberry Pi ── USB ── carte TMCM-6110 (6 axes)
PC ──┘
```

## Plan d'adressage

Adresses données en exemple : **à faire valider par le service réseau** (voir ci-dessous).

| Rack  | Nom du Raspberry Pi | Adresse IP  | Adresse à donner aux PC    | Fait |
|-------|---------------------|-------------|----------------------------|------|
| rack1 | tmcl-rack1          | 10.0.20.11  | `socket://10.0.20.11:4000` |      |
| rack2 | tmcl-rack2          | 10.0.20.12  | `socket://10.0.20.12:4000` |      |
| rack3 | tmcl-rack3          | 10.0.20.13  | `socket://10.0.20.13:4000` |      |
| rack4 | tmcl-rack4          | 10.0.20.14  | `socket://10.0.20.14:4000` |      |
| rack5 | tmcl-rack5          | 10.0.20.15  | `socket://10.0.20.15:4000` |      |
| rack6 | tmcl-rack6          | 10.0.20.16  | `socket://10.0.20.16:4000` |      |

À demander au service réseau :

- 6 adresses libres, hors de la plage distribuée automatiquement (DHCP). Les PC du labo sont dans le
  même réseau : masque `/16`, passerelle `10.0.8.1` ;
- que les PC de pilotage puissent joindre ces adresses sur les ports **4000** (commandes),
  **4001** (configuration) et **22** (SSH).

## Matériel, par rack

- un Raspberry Pi **3, 4 ou 5** avec prise Ethernet, et son alimentation ;
- une carte microSD **neuve**, de 8 Go ou plus. Pour un Raspberry Pi déjà en service, gardez
  l'ancienne carte SD : il suffit de la remettre pour revenir en arrière ;
- un câble réseau, et un câble USB vers **mini-USB** pour la carte TMCM-6110 (câble de données, pas un câble de charge).

## A. À faire une seule fois, sur le PC Linux

Télécharger dans `~/kit_tmcl` le système du Raspberry Pi (550 Mo) et `pyserial` :

```bash
mkdir -p ~/kit_tmcl/image
pip download --no-deps -d ~/kit_tmcl pyserial
wget -c -P ~/kit_tmcl/image https://downloads.raspberrypi.com/raspios_lite_arm64/images/raspios_lite_arm64-2026-12-11/2026-12-11-raspios-trixie-arm64-lite.img.xz
```

Ensuite, ni le PC ni le Raspberry Pi n'ont besoin d'Internet. Raspberry Pi Imager n'est pas nécessaire.

## B. Pour chaque Raspberry Pi

Exemple pour **rack1** : adapter le nom et l'adresse d'après le tableau.

### 1. Écrire la carte SD

Brancher la carte SD au PC et chercher son nom avec `lsblk` : c'est le disque de la taille de la carte,
par exemple `sda`. Puis, dans un terminal :

```bash
cd ~/Documents/python/motorsTMCL
sudo bash ecrireCarteSD.sh ~/kit_tmcl/image/*.img.xz rack1 10.0.20.11/16 10.0.8.1 /dev/sda
```

Le script montre la carte et **l'efface entièrement** après confirmation. Il demande ensuite le mot de
passe à donner au compte `labo` du Raspberry Pi (le même pour les 6, à noter). Attendre « Terminé ».

### 2. Premier démarrage

Mettre la carte SD dans le Raspberry Pi, brancher le câble réseau du labo, puis l'alimentation. Il prend
son adresse fixe et installe le serveur tout seul. **Attendre 5 minutes sans couper le courant.**

### 3. Vérifier l'installation

```bash
ssh labo@10.0.20.11 tail -n 5 /boot/firmware/tmcl/installation.log
```

Doit afficher `INSTALLATION OK`. Pour éteindre ensuite proprement : `ssh -t labo@10.0.20.11 sudo poweroff`.

### 4. Mettre en place

1. Coller une étiquette sur le Raspberry Pi : `rack1 - 10.0.20.11`.
2. Le brancher au réseau du labo et à la carte TMCM-6110 (USB). Alimenter la carte, puis le Raspberry Pi.
3. Attendre 1 minute, puis vérifier depuis un PC du labo :

   ```bash
   ping -c 3 10.0.20.11
   curl http://10.0.20.11:4001/config
   ```

   `curl` doit afficher `{}` : le serveur répond et n'a pas encore de configuration.
   On peut aussi ouvrir cette adresse dans un navigateur.

### 5. Configurer le rack

Sur un seul PC : `python rackConfigTMCL.py`

- **Nouveau rack** : « ➕ Nouveau rack », nom `rack1`, adresse `socket://10.0.20.11:4000`.
  Régler les 6 axes, puis « 💾 Enregistrer ».
- **Rack qui existe déjà sur ce PC** : le choisir, « ✏️ Adresse » pour mettre la nouvelle adresse, puis
  « ⬆ Copier la config de ce PC vers le Raspberry Pi ».

La ligne « Config affichée » doit indiquer `Raspberry Pi 10.0.20.11`.

### 6. Essai

1. Lancer l'appli du rack : `python appli_rack1.py`. Elle doit s'ouvrir **sans question**.
2. Ouvrir un moteur et faire un petit aller-retour (+10 µm puis -10 µm). Vérifier que le bon moteur
   bouge et que la position revient à sa valeur de départ.
3. Ouvrir la même appli sur un deuxième PC : la position affichée doit être la même.
4. Redémarrer le Raspberry Pi (`sudo reboot`). L'appli affiche « CONNEXION PERDUE », puis se
   reconnecte seule.

Cocher le rack dans le tableau et passer au suivant.

## C. Sur les autres PC

La configuration des axes vient du Raspberry Pi. Il faut seulement, sur chaque PC :

- la même version du programme ;
- le fichier `fichiersConfig/racksTMCL.json`, qui contient les adresses des 6 racks.

## Entretien

**Sauvegarder la configuration.** Elle n'existe que sur la carte SD. Après chaque changement important,
la recopier avec « ⬇ Copier la config du Raspberry Pi sur ce PC » dans `rackConfigTMCL.py`.

**Remplacer une carte SD en panne.** Refaire la partie B avec la même adresse, puis « ⬆ Copier la config
de ce PC vers le Raspberry Pi ».

**Positions des moteurs.** Le Raspberry Pi les enregistre en permanence et les redonne à la carte quand
elle a été éteinte (<http://10.0.20.11:4001/positions> pour les voir). Limites :

- moteur tourné à la main, ou qui a forcé : la carte ne peut pas le savoir, refaire la référence ;
- courant coupé pendant un mouvement : la position est approximative, l'appli du rack prévient à l'ouverture
  du moteur, jusqu'à la prochaine remise à zéro ;
- carte branchée en USB directement sur un PC : les positions ne sont pas suivies pendant ce temps.

**Mettre à jour le serveur.** Depuis le dossier du programme, sur le PC :

```bash
scp serveurTMCL.py jsonSettings.py dummyRackTMCL.py serveurTMCL.service installRaspberry.sh labo@10.0.20.11:
ssh -t labo@10.0.20.11 sudo bash installRaspberry.sh
```

Sans adresse, le script garde l'adresse et la configuration des axes.

**Éteindre.** `sudo poweroff` avant de couper le courant, pour ne pas abîmer la carte SD.

## En cas de problème

| Symptôme | À vérifier |
|---|---|
| Pas de réponse 5 minutes après le premier démarrage | Câble réseau, voyants de la prise. Sinon éteindre, remettre la carte SD dans le PC et lire `tmcl/installation.log` sur la partition `bootfs`. |
| Retards de plusieurs secondes, Internet lent par le câble | `ping -c 100 -i 0.2 10.0.8.1` : s'il y a des paquets perdus depuis un PC Linux à carte Intel (pilote `e1000e`), `sudo ethtool --set-priv-flags enp0s31f6 disable-k1 on`. |
| `REMOTE HOST IDENTIFICATION HAS CHANGED` | Normal après avoir refait une carte SD : `ssh-keygen -R 10.0.20.11`. |
| Adresse à changer | Refaire la carte SD, ou sur le Raspberry Pi : `sudo bash /boot/firmware/tmcl/installRaspberry.sh 10.0.20.12/16 10.0.8.1` puis `sudo reboot`. |
| L'appli dit « Le rack1 ne répond pas », mais `curl` fonctionne | Câble USB de données, branché directement sans hub ? Sur le Raspberry Pi, `ls /dev/ttyACM*` doit montrer un seul port (même si la carte n'est pas alimentée). |
| Les axes sont grisés dans l'appli | Le rack n'est pas configuré : partie B.5. |

Messages du serveur, en direct, sur le Raspberry Pi :

```bash
sudo journalctl -u serveurTMCL -f
```

À la première commande reçue, il doit afficher `Carte TMCL connectée sur /dev/ttyACM0`.

## Sécurité

Le serveur n'a pas de mot de passe : toute machine qui peut joindre les ports 4000 et 4001 peut
déplacer les moteurs. Ne pas le rendre accessible hors du réseau du labo.
