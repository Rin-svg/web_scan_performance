# Matrix Web Performance Analyzer

Interface graphique façon terminal Matrix (thème vert néon) pour diagnostiquer les causes de lenteur d'un site web : latence réseau, temps de réponse serveur, et poids/structure du frontend.

![Python](https://img.shields.io/badge/Python-3.9+-3776AB?style=for-the-badge&logo=python&logoColor=white)
![CustomTkinter](https://img.shields.io/badge/CustomTkinter-GUI-00CC33?style=for-the-badge)
![License](https://img.shields.io/badge/License-MIT-green?style=for-the-badge)

## Aperçu

L'outil lance une analyse complète d'une URL (résolution DNS, connexion TCP, handshake TLS, temps de première réponse serveur, structure HTML, poids des ressources) et affiche un rapport en direct dans une console rétro-futuriste, avec un score de performance sur 100.

## Fonctionnalités

- **Analyse réseau** : mesure séparée du temps DNS, TCP, et handshake TLS
- **Analyse serveur** : temps jusqu'au premier octet (TTFB), détection des redirections
- **Analyse frontend** :
  - CSS/JS bloquants dans le `<head>`
  - Images sans dimensions définies ou sans lazy loading
  - Domaines tiers chargeant des scripts
  - Compression (gzip/br) et en-têtes de cache
  - Échantillonnage du poids des ressources de la page
- **Score global** sur 100, pénalisé selon la sévérité des problèmes détectés (critique / avertissement / info)
- **Mode comparaison** : analyse deux URLs côte à côte pour comparer leurs performances
- **Interface Matrix** : fond animé façon "pluie de code", console avec coloration par sévérité, écran de démarrage animé

## Prérequis

- Python 3.9 ou supérieur
- Un environnement graphique (l'outil ouvre une fenêtre Tkinter)

## Installation

```bash
pip install customtkinter requests beautifulsoup4
```

## Lancement

```bash
python3 matrix_web_perf_gui.py
```

## Utilisation

1. Lance l'application, l'écran de démarrage animé se joue automatiquement.
2. Saisis l'URL cible dans le champ `CIBLE_URL >` (le préfixe `https://` est ajouté automatiquement si absent).
3. (Optionnel) Active `MODE COMPARAISON` pour renseigner une seconde URL et comparer les deux résultats.
4. Clique sur `[ ANALYSER ]` ou appuie sur Entrée.
5. Le rapport s'affiche en direct dans la console, avec un score final et une barre de progression.

## Interprétation des résultats

Chaque problème détecté est classé par sévérité et pèse sur le score final :

| Sévérité | Pénalité | Exemples |
|---|---|---|
| 🔴 Critique | -15 pts | TTFB très élevé, script JS bloquant, échec DNS/TCP |
| 🟠 Avertissement | -7 pts | DNS/TLS lent, pas de compression, images sans dimensions |
| 🔵 Info | -2 pts | Absence d'en-tête de cache, images sans lazy loading |

Le score part de 100 et ne descend jamais sous 0.

## Structure du code

```
matrix_web_perf_gui.py
├── WebPerformanceAnalyzer   # moteur d'analyse (réseau, HTML, ressources, score)
├── MatrixRain               # animation de fond façon "pluie de caractères"
└── MatrixApp                # application CustomTkinter (écran de boot + interface principale)
```

## Avertissement

Cet outil effectue des requêtes HTTP(S) réelles vers les URLs fournies. Utilise-le uniquement sur des sites que tu es autorisé à analyser.

## Licence

MIT
