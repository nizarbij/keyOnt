# Guide d'utilisation de ONTOGEN

> ONTOGEN construit l'ontologie de votre entreprise à partir de ce que vos équipes ont déjà : code SQL et dbt, modèles Power BI, exports de catalogues, dictionnaires Excel et CSV, fichiers JSON et YAML, et documents métier. Il ne lit **que des métadonnées** : il ne copie ni ne lit jamais les lignes de données.

L'ontologie, c'est le sens partagé de vos données : les **concepts** métier (Client, Prêt, Succursale), leurs **relations**, les **métriques** gouvernées (taux de retard 30 jours+), les **tables** qui les portent, et les **définitions**, en français et en anglais. Des personnes la révisent et la certifient ; les agents (GitHub Copilot, Claude, Genie) l'utilisent pour répondre aux questions sans deviner.

## 1. Démarrer

1. Dans un terminal, depuis le dossier `keyOnt` : `.venv\Scripts\keystone app --open`
2. L'application s'ouvre sur `http://127.0.0.1:8765`. Les projets sont enregistrés dans `keyOnt\keystone-workspace`.
3. En bas à gauche : choisissez **FR** ou **EN**. En haut à droite : saisissez votre nom dans **Réviseur**. Chaque décision est enregistrée sous ce nom dans **Activité**.

Il n'y a pas encore d'authentification : utilisez l'application sur votre poste, ou derrière l'authentification de votre entreprise.

## 2. Construire un domaine, étape par étape

Un projet correspond à un domaine métier (prêts aux particuliers, paiements, RH…). Le menu de gauche suit les étapes ; une coche indique celles déjà faites.

| Étape | Ce que vous faites |
| --- | --- |
| 1 Besoins métier | Nommez le domaine, son responsable (la personne qui certifie les définitions) et les questions que pose le métier. Chaque question devient une **question de référence** : un test que l'ontologie doit réussir. |
| 2 Connexion | Indiquez où sont les fichiers de l'équipe : un **dépôt Git** (URL, branche facultative, jeton en lecture seule pour un dépôt privé, utilisé une fois et jamais conservé), un **dossier local**, ou des **fichiers téléversés** (archives zip, exports, classeurs). |
| 3 Découverte | Cliquez sur **Lancer la découverte**. ONTOGEN lit chaque fichier et montre ce qu'il a reconnu, par type. |
| 4 Inférence | Le brouillon d'ontologie : volumes, avancement de la certification, questions de référence, synthèse de gouvernance. |
| 5 Ontologie | L'arborescence du domaine à gauche, le graphe interactif au centre, la page du concept sélectionné à droite. Cliquez sur un concept pour l'ouvrir, double-cliquez pour centrer le graphe dessus, survolez-le pour voir ses liens. |
| 6 Modifier le modèle | Changez n'importe quelle valeur : élément par élément, ou le fichier entier (YAML). Voir la section 4. |
| 7 Révision | La file des éléments à vérifier, les plus importants d'abord. **Certifier**, **Rejeter**, trancher entre des définitions en conflit côte à côte, ou certifier en lot tout ce qui dépasse un seuil de confiance. |
| 8 Publication | Téléchargez le résultat : vues de métriques Databricks, modèle sémantique OSI, OWL/SHACL, lignage (OpenLineage, Mermaid). |

## 3. Au quotidien

### Choisir votre agent IA

La découverte et les questions sont menées par l'agent IA de votre choix, sur **votre propre abonnement** : aucune clé API n'est jamais utilisée.
Choisissez-le en haut de **Découverte** ou **Questions** ; le choix est gardé dans votre navigateur.

| Agent | Utilise | Connexion, une fois, dans un terminal sur la machine qui fait tourner ONTOGEN |
| --- | --- | --- |
| Claude | votre abonnement Claude (Pro, Max) | `claude` |
| GitHub Copilot | votre abonnement Copilot ; choisissez le modèle dans **Modèle** : `auto`, ou un modèle GPT, Claude ou Gemini proposé par Copilot | `copilot`, puis `/login` |
| ChatGPT (Codex) | votre abonnement ChatGPT | `codex login`, « Sign in with ChatGPT » |
| Gemini | votre compte Google | `gemini`, « Login with Google » |

Installez ceux que vous voulez avec npm : `@anthropic-ai/claude-code`, `@github/copilot`, `@openai/codex`, `@google/gemini-cli`.
Chaque agent reçoit les mêmes instructions et uniquement les outils d'ONTOGEN (ni fichiers, ni terminal, ni web).
ONTOGEN retire toute clé API de ce que reçoit un agent et refuse une exécution qui en utiliserait une (Codex connecté
avec une clé, un fournisseur « bring your own key » de Copilot). L'usage compte dans votre abonnement : laissez
désactivé le dépassement payant (usage supplémentaire Claude, requêtes premium additionnelles Copilot) dans les
réglages de votre compte pour être sûr que rien n'est facturé. La sortie brute de la dernière exécution de chaque
agent est gardée dans `keystone-workspace/.agent-logs/`.

**Dans VS Code**, GitHub Copilot Chat utilise les mêmes outils ONTOGEN via `.vscode/mcp.json`, avec le sélecteur de
modèles de Copilot ; `.github/copilot-instructions.md` lui dit de s'appuyer dessus. Démarrez le serveur **keystone**
(**MCP: List Servers**), ouvrez Copilot Chat en mode **Agent**, choisissez un modèle, puis posez votre question ou lancez `/keystone-discover <URL Git>`.

### Claude, dans l'application

Le bouton **Claude** en haut de chaque page ouvre un panneau où Claude fait le travail dans l'application même, sans VS Code :

- Collez une URL Git et cliquez **Découvrir** : Claude branche le dépôt, lance la découverte, fait correspondre les fichiers à structure maison, relance la découverte, vérifie la plateforme et les accès, et rend compte. Le projet apparaît dans l'application au fur et à mesure.
- **Vérifier la plateforme**, **Revue de sécurité**, **Structures maison** : la même chose sur le projet ouvert.
- Ou demandez ce que vous voulez : *« Qui peut voir les noms des clients ? »*, *« Que déploie la CI ? »*, *« Découvre https://github.com/… »*. Chaque étape de Claude s'affiche dans le panneau (✓ une fois faite) ; les réponses citent les fichiers et les lignes. **Arrêter** interrompt, **+** commence une nouvelle conversation.

Claude agit uniquement par les outils de ONTOGEN : il n'a accès ni aux fichiers, ni au terminal, ni au web, et comme les autres agents il lit les métadonnées, jamais les données. Il tourne sur le serveur qui fait tourner ONTOGEN, sous forme de Claude Code, avec l'abonnement Claude connecté sur ce serveur : installez-le (`npm i -g @anthropic-ai/claude-code`) et connectez-vous une fois avec `claude` (Pro ou Max). ONTOGEN ne donne jamais de clé API à Claude Code : il retire toute clé de ce que reçoit Claude Code, et arrête l'exécution avant sa première requête si Claude Code en utiliserait encore une (par exemple un réglage `apiKeyHelper`). L'usage compte dans les limites de votre abonnement ; rien n'est facturé au jeton, sauf si vous avez activé l'usage supplémentaire payant dans les réglages de votre compte Claude. Le panneau est disponible quand l'application tourne sur votre machine ; `KEYSTONE_AGENT=off` le retire. Claude tourne sur Sonnet, qui consomme bien moins de votre abonnement qu'Opus ; `KEYSTONE_AGENT_MODEL=opus` le change. Quand la limite d'usage de l'abonnement est atteinte, la page le dit, avec l'heure de remise à zéro ; **Code seul** découvre en attendant.


- **Accueil** : chaque domaine de l'entreprise sous forme de cercle, dimensionné selon les questions auxquelles il a répondu ces 30 derniers jours. Les domaines en brouillon ne sont pas encore publiés. À droite, la **couverture** : combien de questions avaient besoin de l'ontologie et combien l'ont utilisée, jour par jour, et les **principaux contributeurs** (les responsables dont les définitions répondent aux questions).
- **Domaine** : le domaine au centre, entouré de ses concepts, métriques, vues de métriques, extraits de connaissance, agents, éléments certifiés et autres actifs. Cliquez sur une branche pour voir la liste. À droite : la description (cliquez sur **Modifier** pour l'écrire), les questions qui ont *consulté* ce domaine et celles qui l'ont *cité*, et la file de révision.
- **Questions** : posez une question comme le ferait un agent, en français ou en anglais. La réponse indique son statut (ci-dessous), le SQL et ses sources.
- **FAQ** : les questions que votre équipe pose sans cesse sur les données, avec la réponse de ceux qui savent, en français et/ou en anglais. **Ajouter une question**, la relier aux concepts et métriques concernés, l'enregistrer en brouillon ou la certifier. Les questions auxquelles ONTOGEN n'a pas su répondre attendent à droite : **Répondre** à l'une d'elles la clôt. Depuis **Questions**, une question refusée propose **Y répondre dans la FAQ**. Les agents reçoivent les réponses de la FAQ avec les définitions, marquées certifiées ou brouillon.
- **Architecture** : toute l'architecture en 3D, de bout en bout, comme les étages d'un bâtiment : **Plateforme** (CI/CD, calcul et VM, Kubernetes, réseau, sécurité et identité, services de données, supervision), **Couches de données** (bronze, argent, or), **BI et modèles sémantiques**, **ONTOGEN** (découverte → catalogue → inférence → revue), **Ontologie** et **Utilisateurs** (agents Copilot via MCP, l'application web, SharePoint et Teams, sorties publiées). Les lignes montrent ce qui déploie, alimente, dépend de, protège ou est lié à quoi ; les points en mouvement en donnent le sens.
  - Faites glisser pour tourner, clic droit pour déplacer, molette pour zoomer. Cliquez sur le nom d'un étage, ou tapez **1** à **6**, pour y aller ; **0** pour la vue d'ensemble.
  - Chaque nœud porte l'icône de sa technologie et de son service (icônes d'architecture Azure, AWS et Google Cloud, logos des outils data et IA). La liste **Technologies et services** à gauche les compte ; cliquez-en une pour éclairer tout ce qui l'utilise. **Icônes** les masque.
  - Cliquez sur un élément : le panneau de droite dit ce qu'il est et ses liens, et **Suivre** éclaire tout ce qui est en amont et en aval, d'un étage à l'autre (un pipeline vers les tables qu'il déploie, une table vers ses concepts, un concept vers les agents qui l'utilisent). **Ouvrir le concept**, **Ouvrir la mesure** ou **Suivre le lignage** mène à la page détaillée.
  - **/** cherche une table, un concept, un pipeline ou une ressource par son nom. Les interrupteurs à gauche masquent ou affichent un étage.
  - La vue est **en direct** : elle vérifie toutes les 10 secondes et se redessine après une découverte ou une revue. Ajoutez `&node=<id>` au lien pour l'ouvrir sur un élément, par exemple `?project=retail-lending&node=concept:Customer#architecture`.
- **Santé** : les concepts et métriques que les agents consultent, et ceux qu'ils citent vraiment.
- **Recommandations** : ce qu'il faut corriger ensuite, classé selon le nombre de questions concernées.
- **Gouvernance** : indicateurs de couverture (responsables, définitions, données personnelles, tests) et constats.
- **Lignage** : cliquez dans la recherche pour voir tout ce que vous pouvez suivre (concepts, mesures, tables, modèles et mesures BI ; tapez deux lettres pour trouver aussi les colonnes), choisissez, et le graphe montre son lignage de bout en bout, de gauche à droite : sources, bronze, argent, or, BI, concepts, mesures. Survolez une boîte pour éclairer son chemin, cliquez pour suivre son propre lignage, double-cliquez un concept ou une mesure pour l'ouvrir. **Voir en 3D** montre le même élément dans **Architecture**.
- **Sources de connaissance** : chaque actif trouvé par la découverte, par type et par fichier, les documents lus et le journal de découverte. **Actualiser** relance la découverte.
- **Activité** : qui a fait quoi, et quand.

## 4. Tout modifier

- Sur la page d'un concept, **Modifier** ouvre un formulaire court : noms et définitions en français et en anglais, synonymes, responsable, sous-domaine.
- **Tous les champs** (sur la page d'un concept ou d'une métrique), ou l'étape **Modifier le modèle**, ouvre l'élément en YAML. Toutes les sections y sont : en-tête, concepts et leurs propriétés, relations, métriques, contraintes, règles, événements, actions, questions de référence, notes, lacunes de connaissance. **+** crée un élément ; **Fichier entier (YAML)** modifie tout d'un coup.
- Tab indente, **Ctrl+S** enregistre.
- Chaque enregistrement est vérifié sur tout le modèle : une relation vers un concept qui n'existe pas est refusée, avec la raison.
- **Renommer** un concept ou une métrique met à jour toutes ses références.
- **Supprimer** un élément dont d'autres dépendent les liste d'abord, et demande avant de les supprimer aussi.
- Modifier un élément **certifié** le repasse en brouillon : il faut le certifier à nouveau.
- **Votre travail est conservé quand la découverte est relancée** : modifications, éléments créés et supprimés, décisions de révision, questions de référence et lacunes. Les extraits tirés des documents sont actualisés à partir des documents.

## 5. Statuts des réponses

| Statut | Signification |
| --- | --- |
| certifié | Réponse fondée sur une métrique certifiée : utilisable telle quelle. |
| brouillon | Réponse fondée sur une métrique pas encore certifiée : à vérifier d'abord. |
| dérivé | Un simple dénombrement d'un concept (« combien de succursales »), à partir de sa clé d'identité. Ce n'est pas une métrique gouvernée : certifiez-en une si le mot doit avoir un sens plus précis (actif, ouvert…). |
| conflit | Plusieurs définitions existent ; le responsable doit en choisir une dans **Révision**. |
| non compilé | La métrique est définie en DAX ou dans un autre langage que ONTOGEN n'a pas encore traduit en SQL. |
| lacune | Rien de gouverné ne répond à la question. ONTOGEN ne devine pas : la question est consignée pour le responsable du domaine. |

ONTOGEN répond avec la **définition et le SQL**, pas avec le chiffre : il ne lit jamais vos données. Exécutez le SQL dans votre entrepôt (Databricks, Snowflake, SQL Server…), ou laissez un agent qui a accès à la base l'exécuter.

## 6. Poser des questions depuis GitHub Copilot dans VS Code

Copilot comprend la question ; ONTOGEN lui donne le sens gouverné.

1. Ouvrez dans VS Code le dossier qui contient `keyOnt`. Le fichier `.vscode/mcp.json` déclare le serveur **keystone**.
2. Ouvrez `.vscode/mcp.json` et cliquez sur **Start** au-dessus de `"keystone"`, ou faites **Ctrl+Maj+P** et lancez **MCP: List Servers** › **keystone** › **Start Server**.
3. Faites confiance au serveur quand VS Code le demande. Indiquez ensuite l'ontologie à utiliser, relative à `keyOnt` : Entrée pour la démo (`examples/retail_lending.yaml`), ou le fichier d'un projet, par exemple `keystone-workspace/retail-lending/draft.yaml`.
4. Ouvrez Copilot Chat (**Ctrl+Alt+I**), choisissez le mode **Agent**, et vérifiez dans le menu des outils que **keystone** est coché.
5. Posez votre question, en français ou en anglais : *« Avec ONTOGEN, quel est le taux de retard 30 jours+ par produit ? »*. Autorisez l'outil la première fois.

Copilot peut appeler : `answer`, `resolve_term`, `describe`, `search_knowledge`, `get_metric`, `compile_query`, `traverse`, `report_gap`, pour la plateforme et ses accès `platform_overview`, `who_can_access`, `access_of` et `security_overview`, et pour la découverte `find_unrecognised_layouts`, `map_layout` et `describe_platform` (section 7). Les modifications faites dans l'application sont prises en compte dès la question suivante ; les questions posées depuis Copilot apparaissent dans la vue **Santé** du projet, marquées *mcp*. En cas de problème : **MCP: List Servers** › **keystone** › **Show Output**.

### Questions sur la plateforme et sur qui peut accéder à quoi

Servez un projet de l'application (`keystone-workspace/<projet>/draft.yaml`) : son `catalog.json` contient la plateforme et les accès. Puis demandez, par exemple :

- *« Qui peut voir les noms des clients ? »* : chaque groupe qui peut lire la table derrière le concept **Customer**, que le droit soit donné sur la table ou hérité de son schéma ou de son catalogue, le masque sur les colonnes de nom et le groupe qui les voit en clair (`who_can_access`).
- *« Que peut faire la Data Factory ? »* : les rôles cloud de son identité managée, sur quel compte de stockage ou coffre de clés (`access_of`).
- *« Fais une revue de sécurité »* : droits à privilèges, données personnelles sans masque, tables gold sans aucun droit, clusters sans mode de sécurité Unity Catalog (`security_overview`). Dans Copilot, `/keystone-security-review`.

Chaque réponse cite le fichier et la ligne du droit. ONTOGEN montre ce que le dépôt déclare : l'appartenance aux groupes et les droits donnés à la main dans une console n'y sont pas.

### Tout le parcours depuis Claude Code (ou Copilot)

Le serveur **keystone** travaille sur les projets de l'application (`keystone-workspace`) : ce que fait l'agent apparaît tout de suite dans l'application, aux liens qu'il donne. Dans Claude Code, ouvert dans le dossier `keyOnt` :

1. `/keystone-discover https://github.com/<owner>/<repo>` : l'agent branche le dépôt, lance la découverte, fait correspondre les fichiers à structure maison, vérifie la plateforme et les accès, et rend compte avec les liens vers le projet dans l'application (Domaine, Architecture, Revue).
2. Posez ensuite vos questions : *« Qui peut voir les noms des clients ? »*, *« Quel est le ratio NPL ? »*, *« Quels pipelines déploient la couche de données ? »*. Changez de projet avec *« ouvre le projet banking-risk »* ; *« relance la découverte »* le rafraîchit en gardant les modifications et décisions des personnes.

Les outils derrière : `list_projects`, `open_project`, `add_git_project`, `add_folder_project`, `run_discovery`, puis les outils de questions. Copilot utilise le même serveur (`.vscode/mcp.json`) et la même commande, `/keystone-discover`.

### La même chose avec Claude Code

Le fichier `.mcp.json` à la racine de `keyOnt` déclare le même serveur **keystone** pour Claude Code, sur l'espace de travail de l'application (`keystone-workspace` ; `KEYSTONE_WORKSPACE` pour un autre). Il ouvre le dernier projet découvert. Ouvrez Claude Code dans le dossier `keyOnt`, approuvez le serveur une fois (`/mcp` l'affiche), puis posez vos questions, ou lancez `/keystone-discover <URL Git>`, `/keystone-security-review`, `/keystone-check-platform <projet>` ou `/keystone-map-layouts <projet>` : ils suivent les mêmes instructions que ceux de Copilot (`.github/prompts/`).

## 7. Ce que ONTOGEN lit

- **dbt** : modèles, sources, tests, documentation, couche sémantique (métriques, entités).
- **Code SQL** : DDL Synapse / SQL Server (T-SQL), Snowflake et Databricks, y compris commentaires, politiques de masquage et de sécurité au niveau des lignes, et le lignage des `CREATE TABLE … AS SELECT`. Les exports de catalogue en direct ajoutent le lignage des vues et des procédures stockées.
- **Power BI** : TMDL et model.bim (tables, relations, mesures, rôles de sécurité).
- **Catalogues** : exports ou API REST Unity Catalog, exports de catalogue SQL Server / Synapse (`keystone sql-export`), modèles et vues sémantiques Snowflake, vues de métriques Databricks.
- **Fichiers métier** : Excel, CSV, JSON, JSON Lines et YAML : glossaires et dictionnaires de données, inventaires de colonnes, tableaux de lignage, journaux de requêtes. Les en-têtes de colonnes peuvent être en français ou en anglais.
- **Documents** : fichiers Markdown, texte et Word. Les passages qui nomment un concept ou une métrique deviennent ses **extraits de connaissance**, avec fichier et ligne.
- **Droits d'accès (RBAC)** : rôle ou groupe, table / schéma / colonne, privilège. Chaque rôle devient une politique d'accès dans **Gouvernance**.
- **Les accès** : `GRANT` et `DENY` SQL (Unity Catalog, Snowflake, SQL Server, PostgreSQL) sur tables, schémas, catalogues, emplacements externes et identifiants de stockage ; masques de colonnes, filtres de lignes et tags Databricks (avec les groupes que chaque masque ou filtre vérifie) ; attributions de rôles Azure (Terraform et Bicep), droits et permissions Databricks, stratégies d'accès Key Vault, et permissions des Databricks Asset Bundles. Un groupe, un utilisateur ou une identité managée devient un principal avec ses privilèges ; les tables Power BI importées de fichiers sont rapprochées par leur nom de la table d'entrepôt qu'elles copient, si bien que les droits sur l'entrepôt valent aussi pour le rapport.
- **La plateforme** : pipelines CI/CD (GitHub Actions, Azure DevOps, GitLab CI, Jenkins, Cloud Build) avec leurs déclencheurs, environnements, les outils qu'ils lancent et les fichiers qu'ils déploient ; infrastructure as code (Terraform, Bicep, modèles ARM) avec les dépendances entre ressources ; manifestes Kubernetes (charges de travail, services, ingress, network policies, RBAC) et charts Helm ; Dockerfiles et Docker Compose ; pipelines de données (Data Factory, Synapse, Fabric), jobs Databricks et Asset Bundles (jobs, clusters et leur mode de sécurité, cibles). Un pipeline qui ne fait que vérifier le code (format, validation, tests) est marqué *valide*, pas *déploie*. Chaque élément reçoit une catégorie : CI/CD, calcul, Kubernetes, réseau, sécurité, services de données, supervision. Seuls les noms, types et liens sont gardés : mots de passe, chaînes de connexion et valeurs secrètes ne sont jamais lus.

### Vérifier la plateforme avec Copilot

Dans Copilot Chat (mode **Agent**, serveur **keystone** démarré), lancez `/keystone-check-platform C:\data\mon-projet`. Copilot appelle `describe_platform` et rend compte, par catégorie, de ce que ONTOGEN a trouvé : pipelines et ce qu'ils déploient, clusters et VM, sécurité (network policies, coffres de clés, pare-feux, identités), couches médaillon. Il signale ce qui semble manquer, comme un pipeline qui ne déploie rien de connu, ou un cluster sans network policy.

### Vos fichiers à structure maison : l'agent de découverte

Chaque entreprise a aussi des fichiers à sa propre structure : configurations d'ingestion, matrices d'accès, dictionnaires aux en-têtes maison. La découverte liste les structures qu'elle ne reconnaît pas dans **Sources de connaissance** › **Fichiers à structure maison**. GitHub Copilot fait correspondre chacune une fois, puis ONTOGEN lit tous les fichiers de cette structure par le code :

1. Dans VS Code, ouvrez Copilot Chat en mode **Agent**, avec le serveur **keystone** démarré (section 6).
2. Lancez la commande affichée dans l'application, par exemple `/keystone-map-layouts C:\data\mon-projet`.
3. Copilot ne voit que les noms de champs et quelques exemples de valeurs raccourcis, jamais de fichiers entiers ni de code. Il décide ce que décrit chaque structure (lignage, accès, dictionnaire, schéma, journal de requêtes, ou à ignorer) et fait correspondre ses champs. ONTOGEN teste chaque correspondance sur les vrais fichiers et ne l'enregistre que si elle lit quelque chose.
4. Les correspondances sont enregistrées dans `keystone.layouts.yml` à la racine du projet : relisez-le, versionnez-le dans Git. Cliquez ensuite sur **Actualiser**.

Ensuite, la découverte n'a plus besoin d'IA : les mêmes structures sont lues par le code à chaque exécution, quel que soit le volume de fichiers. Vous pouvez aussi écrire `keystone.layouts.yml` à la main.

## 8. L'afficher dans SharePoint ou Teams

L'équipe métier ouvre SharePoint ou Teams et travaille dans ONTOGEN depuis là. Les pages SharePoint sont en HTTPS : ONTOGEN doit donc être joignable en **HTTPS**. En production, hébergé par l'informatique derrière la connexion de l'entreprise ; pour un test, par un tunnel depuis votre poste (ci-dessous).

**Ouvrir sur un domaine ou une vue.** Ajoutez à l'adresse `?project=<projet>&lang=fr` (ou `en`) et une vue après `#` : `home`, `domain`, `ask`, `faq`, `health`, `insights`, `governance`, `lineage`, `sources`, `guide`. Exemple : `https://…/?project=retail-lending&lang=fr#faq`. Une page SharePoint par domaine est un bon début.

**Essayez d'abord l'incorporation, sans SharePoint.** Application lancée, ouvrez `examples/sharepoint_embed_test.html` dans votre navigateur : ONTOGEN dans une iframe, à la largeur d'une section pleine largeur SharePoint. Modifiez son `src` pour essayer un autre projet, une autre langue ou une autre vue.

**Tester depuis votre poste (tunnel HTTPS dans VS Code)**

`http://127.0.0.1:8765` ne peut pas être affiché dans SharePoint : l'adresse n'est pas en HTTPS, et seul votre poste la connaît. Un tunnel donne à l'application lancée une adresse HTTPS privée.

1. Lancez l'application (section 1).
2. Dans VS Code, ouvrez l'onglet **Ports** (à côté de Terminal) › **Forward a Port** › `8765`. Connectez-vous avec GitHub ou Microsoft si demandé.
3. Copiez la **Forwarded Address**, par exemple `https://abc123-8765.euw.devtunnels.ms`. Ouvrez-la une fois dans Edge et cliquez sur **Continue** sur l'avertissement du tunnel : ONTOGEN doit s'afficher.
4. Gardez le tunnel **privé** : vous seul, connecté, pouvez l'ouvrir. Votre poste doit rester allumé avec l'application lancée.

**SharePoint : composant Incorporer (Embed)**

1. Un propriétaire du site autorise l'adresse, une fois : **Paramètres** › **Informations sur le site** › **Afficher tous les paramètres du site** › **Sécurité des champs HTML** (sous Administration de la collection de sites) › *Autoriser les collaborateurs à insérer des iframes à partir des domaines suivants* › ajoutez le nom d'hôte du tunnel ou du serveur (`abc123-8765.euw.devtunnels.ms` ; s'il est refusé, `devtunnels.ms`) › **OK**. Raccourci : `https://<tenant>.sharepoint.com/sites/<site>/_layouts/15/HtmlFieldSecurity.aspx`.
2. Sur la page : **Modifier** › **+** › **Incorporer** dans une **section pleine largeur**, pour que l'application ait de la place. Collez le code ci-dessous avec votre adresse, puis **Republiez** la page.

`<iframe src="https://…/?project=retail-lending&lang=fr#domain" width="100%" height="900" style="border:0"></iframe>`

En cas de problème :

- *L'incorporation n'est pas autorisée* : le domaine n'est pas encore dans la Sécurité des champs HTML (étape 1), ou le changement n'a pas encore atteint le site.
- *Une erreur de connexion ou de tunnel dans le cadre* : ouvrez une fois l'adresse du tunnel dans un onglet normal (étape 3 du tunnel), puis rechargez la page SharePoint.
- *Les tunnels de développement ou la Sécurité des champs HTML sont bloqués par l'informatique* : utilisez un lien (ci-dessous), et demandez à l'informatique d'héberger ONTOGEN.

**Sans administrateur : un lien.** Un composant **Bouton** ou **Liens rapides**, ou la navigation du site, vers la même adresse. ONTOGEN s'ouvre dans un nouvel onglet.

**Teams.** Dans un canal : **+** (Ajouter un onglet) › **SharePoint** › choisissez la page qui contient le composant Incorporer. Teams affiche la même page : aucun autre réglage.

**Avant que l'équipe métier l'utilise :** le tunnel de test est pour vous ; vos collègues ne peuvent pas l'ouvrir. Le rendre **public** permettrait à toute personne ayant le lien de lire et de modifier l'ontologie, car ONTOGEN n'a pas encore de connexion : le nom du **Réviseur** est saisi, pas vérifié. Pour une équipe, faites héberger ONTOGEN par l'informatique derrière la connexion de l'entreprise (Microsoft Entra ID) : l'adresse devient permanente, et le réviseur est la personne connectée.

## 9. Bon à savoir

- L'ontologie d'un projet est le fichier `keystone-workspace/<projet>/draft.yaml` : lisible, et prêt à être versionné dans Git.
- `keystone golden <fichier>` exécute les questions de référence et échoue si l'une d'elles ne passe pas : à utiliser en intégration continue avant de publier.
- ONTOGEN refuse plutôt que de deviner : une question à laquelle aucune définition gouvernée ne répond devient une lacune de connaissance, jamais un chiffre inventé.
