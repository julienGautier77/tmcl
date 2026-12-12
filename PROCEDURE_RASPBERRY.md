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

- 6 adresses libres, hors de la plage distribuée automatiquement (DHCP) ;
- le **masque** (`/24` dans les exemples) et la **passerelle** (`10.0.20.254` dans les exemples) ;
- que les PC de pilotage puissent joindre ces adresses sur les ports **4000** (commandes),
  **4001** (configuration) et **22** (SSH), surtout s'ils sont dans un autre réseau (10.0.8.X).

## Matériel, par rack

- un Raspberry Pi avec prise Ethernet, et son alimentation ;
- une carte microSD **neuve**, de 8 Go ou plus. Pour un Raspberry Pi déjà en service, gardez
  l'ancienne carte SD : il suffit de la remettre pour revenir en arrière ;
- un câble réseau, et un câble USB vers micro-USB pour la carte TMCM-6110.

## A. À faire une seule fois, sur le PC Linux

1. Installer **Raspberry Pi Imager 2.0.6 ou plus récent** : <https://www.raspberrypi.com/software/>.
   Les versions 1.x (dont celle d'Ubuntu) écrivent la carte sans appliquer les réglages, et sans le
   signaler : le Raspberry Pi est alors inaccessible. Vérifier la version dans la fenêtre du logiciel.

2. Préparer le dossier à copier sur chaque Raspberry Pi :

   ```bash
   cd ~/Documents/python/motorsTMCL
   mkdir -p ~/kit_tmcl
   cp serveurTMCL.py jsonSettings.py dummyRackTMCL.py serveurTMCL.service installRaspberry.sh ~/kit_tmcl/
   pip download --no-deps -d ~/kit_tmcl pyserial
   ```

   `pyserial` étant dans le dossier, le Raspberry Pi n'a pas besoin d'Internet.

## B. Pour chaque Raspberry Pi

Exemple pour **rack1** : adapter le nom et l'adresse d'après le tableau.

### 1. Écrire la carte SD

Dans Raspberry Pi Imager :

1. **Modèle** : celui du Raspberry Pi.
2. **Système** : *Raspberry Pi OS (other)* → **Raspberry Pi OS Lite (64-bit)**
   (32-bit pour un modèle qui ne propose pas le 64-bit).
3. **Stockage** : la carte SD. Elle sera entièrement effacée : vérifier que c'est la bonne.
4. **Personnalisation** :
   - nom d'hôte : `tmcl-rack1` ;
   - localisation : Paris, clavier `fr` ;
   - utilisateur : `labo`, avec un mot de passe (le même pour les 6, à noter) ;
   - Wi-Fi : ne rien mettre ;
   - accès à distance : **activer SSH**, avec mot de passe.
5. Écrire, puis attendre la fin de la vérification.

### 2. Premier démarrage

À ce stade, le Raspberry Pi reçoit son adresse automatiquement. Le brancher, **avec le PC**, sur un
réseau qui distribue des adresses (DHCP) : réseau de bureau ou box.

1. Mettre la carte SD, brancher le câble réseau puis l'alimentation. Attendre 3 minutes.
2. Depuis le PC :

   ```bash
   ssh labo@tmcl-rack1.local
   ```

   Répondre `yes`, puis donner le mot de passe. Une fois connecté, taper `exit` pour revenir au PC.

### 3. Installer le serveur

Depuis le PC :

```bash
scp -r ~/kit_tmcl labo@tmcl-rack1.local:
ssh labo@tmcl-rack1.local
```

Puis sur le Raspberry Pi, avec **l'adresse de ce rack**, le masque et la passerelle :

```bash
sudo bash kit_tmcl/installRaspberry.sh 10.0.20.11/24 10.0.20.254
```

Le script doit finir par « Terminé ». Éteindre ensuite proprement :

```bash
sudo poweroff
```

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

**Mettre à jour le serveur.** Refaire le dossier `~/kit_tmcl` (partie A.2), puis :

```bash
scp -r ~/kit_tmcl labo@10.0.20.11:
ssh labo@10.0.20.11
sudo bash kit_tmcl/installRaspberry.sh
```

Sans adresse, le script garde l'adresse et la configuration des axes.

**Éteindre.** `sudo poweroff` avant de couper le courant, pour ne pas abîmer la carte SD.

## En cas de problème

| Symptôme | À vérifier |
|---|---|
| `tmcl-rack1.local` introuvable | PC et Raspberry Pi sur le même réseau ? Sinon, chercher son adresse dans la box et l'utiliser à la place du nom. |
| SSH refusé, ou mot de passe refusé | Les réglages de la carte SD n'ont pas été appliqués : vérifier la version d'Imager et réécrire la carte. |
| `REMOTE HOST IDENTIFICATION HAS CHANGED` | Normal après avoir refait une carte SD : `ssh-keygen -R tmcl-rack1.local` (ou l'adresse IP). |
| Plus de réponse après l'installation | Adresse, masque ou passerelle. Brancher un écran et un clavier, puis relancer `installRaspberry.sh` avec les bonnes valeurs. |
| L'appli dit « Le rack1 ne répond pas », mais `curl` fonctionne | Carte TMCM-6110 alimentée ? Câble USB ? Sur le Raspberry Pi, `ls /dev/ttyACM*` doit montrer un seul port. |
| Les axes sont grisés dans l'appli | Le rack n'est pas configuré : partie B.5. |

Messages du serveur, en direct, sur le Raspberry Pi :

```bash
sudo journalctl -u serveurTMCL -f
```

À la première commande reçue, il doit afficher `Carte TMCL connectée sur /dev/ttyACM0`.

## Sécurité

Le serveur n'a pas de mot de passe : toute machine qui peut joindre les ports 4000 et 4001 peut
déplacer les moteurs. Ne pas le rendre accessible hors du réseau du labo.
