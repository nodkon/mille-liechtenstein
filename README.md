# L'Europe des mille Liechtenstein

L'Europe géographique coupée en 1 000 territoires de superficie voisine. La côte est réelle. L'intérieur égalise l'aire. Le nom vient d'un siège historique sur place, sinon de la province actuelle ou de la ville principale.

Carte : <https://nodkon.github.io/mille-liechtenstein/>

Le dépôt est <https://github.com/nodkon/mille-liechtenstein>. Un push sur `main` republie le dossier `web/`.

La formule est de Hans-Hermann Hoppe : une Europe de mille Liechtenstein. Le Liechtenstein réel fait 160 km². Un territoire médian de la carte en fait plusieurs dizaines.

## Voir la carte

Le site est une page statique. En local, ouvrir `web/index.html`. Les données et Leaflet sont à côté du fichier.

## Ce que la carte mesure

Le masque va de l'Islande à l'Oural, et du Svalbard aux détroits turcs. Chypre est incluse. L'Anatolie, le Caucase du Sud, le Groenland, les Açores, Madère, les Canaries, Ceuta et Melilla sont dehors.

Les limites ne sont pas celles d'une année. Elles rapprochent les superficies. La population n'est pas égalisée. Une île lointaine trop petite pour entrer dans la maille reste entière. Un archipel peut former un seul territoire en plusieurs morceaux.

Le siège retenu est, de préférence, un comté, une cité, un évêché ou une principauté dont le point tombe dans le territoire, près de la ville principale. Un micro-État actuel nomme la maille qui contient son siège : cette maille est beaucoup plus grande que l'État. S'il n'y a pas de siège assez proche, la fiche le dit.

## Reconstruire

Python 3, dans un virtualenv qui voit Shapely et numpy, avec `pyproj` et `pyshp` :

```bash
python3 -m venv .venv --system-site-packages
.venv/bin/pip install pyproj pyshp
```

Les shapefiles Natural Earth 10 m (domaine public) vont dans `data/raw/`, décompressés :

- <https://naciscdn.org/naturalearth/10m/cultural/ne_10m_admin_0_countries.zip>
- <https://naciscdn.org/naturalearth/10m/cultural/ne_10m_admin_1_states_provinces.zip>
- <https://naciscdn.org/naturalearth/10m/cultural/ne_10m_populated_places.zip>

```bash
.venv/bin/python build.py all
```

`land` refait le masque, `geom` les mille territoires, `name` les noms. `name` réutilise le cache Wikidata déjà dans `data/cache/`.

## Sources

- Natural Earth, côtes, pays, provinces, villes. Domaine public.
- Wikidata, entités, dates, descriptions. CC0.
- Leaflet 1.9.4, carte. BSD 2-Clause, voir `web/vendor/LICENSE-Leaflet.txt`.
