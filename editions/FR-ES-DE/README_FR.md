# S+TTS Reader 1.1 · FR/ES/DE

Lecture vocale hors ligne et recherche dans le texte pour The Witcher 3.

## Configuration et installation

Utilisez Windows x64, The Witcher 3 5.02 sur Steam en DirectX 12 (exécutable `5.0.17.31492`) et TW3SE 1.4.3, à installer séparément. Toute version ultérieure de TW3SE doit prendre en charge cette version du jeu. DirectX 11 et l’édition Classic sortent du cadre des essais. [Télécharger TW3SE](https://www.nexusmods.com/witcher3/mods/13837).

Silero nécessite le redistribuable Microsoft Visual C++ x64. Si Windows signale une bibliothèque MSVC manquante, installez la dernière version x64. [Téléchargement Microsoft](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist).

Fermez le jeu et le lecteur, extrayez le ZIP complet et lancez `INSTALL.cmd`. Indiquez le dossier du jeu qui contient `bin` et `content`. Lancez le jeu en DX12. Le lecteur démarre généralement via TW3SE. Si le démarrage automatique Lua est désactivé, utilisez `START_READER.cmd` dans `Mods\modSTTSRuntime\reader`. Les fonctions natives de TW3SE doivent rester activées.

## Journal du jeu et options de lancement

Ajoutez `-debugscripts` avant de lancer le jeu. Dans Steam, ouvrez **Propriétés → Général → Options de lancement**. Dans GOG Galaxy, ouvrez **Gérer l’installation → Configurer → Exécutables et arguments personnalisés**, puis ajoutez l’option à l’entrée DX12. Redémarrez le jeu après ce changement.

Par défaut, le lecteur utilise `The Witcher 3/scriptslog.txt` dans le dossier Documents actuel de Windows. Pour utiliser un autre emplacement, créez `work/reader-settings.json` dans le dossier du lecteur installé et indiquez un chemin absolu, par exemple `{"script_log_path":"D:/Witcher logs/scriptslog.txt"}`. Redémarrez le lecteur après modification. Le chemin utilisé figure dans `work/startup.log`. Si le panneau signale un journal absent ou inaccessible, ou l’absence d’événements du jeu, vérifiez l’option de lancement, le chemin et l’accès au fichier. Le lecteur reprend la réception lorsque le journal redevient lisible et que le jeu y écrit de nouveaux événements.

## Langues et voix

Ce pack utilise Silero sur le processeur.

- Français — `fr_0` (par défaut), `fr_1`, `fr_2`, `fr_3`, `fr_4`, `fr_5`.
- Espagnol — `es_0` (par défaut), `es_1`, `es_2`.
- Allemand — `bernd_ungerer` (par défaut), `eva_k`, `friedrich`, `hokuspokus`, `karlsson`.

La lecture suit la **langue du texte** du jeu. Après l’avoir modifiée, quittez complètement le jeu puis relancez-le avant de charger une sauvegarde. Pour passer à EN/RU ou CN, fermez le jeu et le lecteur, puis lancez `INSTALL.cmd` depuis le nouveau ZIP intégralement extrait en indiquant le même dossier de jeu. Le pack précédent est remplacé et les réglages compatibles, dont le choix des voix, sont conservés.

## Lecture et recherche

- Ouvrez un livre ou une note dans l’inventaire, ou choisissez une entrée dans Bestiaire, Personnages ou Livres. Utilisez **Lire**, **Pause/Reprendre** et **Stop**. La roue dentée donne accès au volume, à la vitesse (0,7 à 1,7×) et à la voix. Mettez la lecture en pause avant de changer de voix.
- Touches physiques par défaut sur un clavier US — `[` pour lire, `\` pour mettre en pause ou reprendre, `]` pour arrêter. **P** ouvre ou ferme la fenêtre du livre depuis le jeu. Le raccourci privilégie le livre en cours, puis un livre récent de la sauvegarde en cours ou un livre non lu. L’invite habituelle **V** lors du ramassage d’un objet est indépendante.
- La lecture continue en arrière-plan après la fermeture du menu. Vous pouvez consulter un autre texte, puis appuyer sur **Lire** pour le faire lire à la place du texte en cours.
- Saisissez votre recherche. Activez **Chercher dans le texte** lorsqu’il est proposé pour rechercher aussi dans les descriptions. Les résultats s’affichent en doré. Le fond met en évidence la phrase lue dans le paragraphe, y compris en pause. Le défilement reste manuel.
- La lecture peut commencer avant la fin de la synthèse. La durée totale s’affiche et la navigation devient disponible quand la piste entière est prête. Cliquez sur la barre pour avancer ou reculer. Si l’audio disponible est épuisé, la lecture reprend quand la synthèse a fourni la suite.

## Mettre à jour, désinstaller ou dépanner

Pour mettre à jour, extrayez le nouveau ZIP complet et lancez `INSTALL.cmd` après avoir fermé le jeu et le lecteur. Pour désinstaller, lancez `UNINSTALL.cmd` depuis le dossier du lecteur installé. Conservez les sauvegardes dans `STTS-Backups`.

Si le lecteur reste indisponible, vérifiez DX12, TW3SE, ses fonctions natives et l’activation du mod. Les journaux du lecteur installé se trouvent dans `work\startup.log` et `work\reader.log`. Essayez le lanceur manuel en cas d’échec du démarrage automatique. Si une langue manque, installez le pack correspondant. Le collage dépend du jeu et de la méthode de saisie. Les résultats de recherche tiennent compte de l’écran et de ses filtres.
