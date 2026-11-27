(function () {
  const atlas = window.ATLAS;
  if (!atlas) {
    document.getElementById("deck").textContent = "Les données ne sont pas encore construites.";
    return;
  }

  const FILLS = {
    comte: ["#d5e4c6", "#c5d6b4", "#b7cba4"],
    duche: ["#f0d5ae", "#e4c598", "#d7b688"],
    cite: ["#f4d3c6", "#e8c2b4", "#dbb2a4"],
    eveche: ["#ddd6f0", "#cdc4e4", "#beb4d6"],
    royaume: ["#f3e3b4", "#e6d4a0", "#d8c48c"],
    province: ["#d3e3f0", "#c2d4e4", "#b3c6d6"],
    lieu: ["#e7e2da", "#dbd5cc", "#cfc8be"],
    micro: ["#f6e7a4", "#ecd888", "#e0c86e"],
  };
  const DENSITY = ["#e7e2da", "#f0d7c2", "#e7c09a", "#d49a72", "#c16e48", "#9d4634", "#7a2e2a"];

  const features = atlas.geojson.features;
  const byId = new Map(features.map((f) => [f.properties.id, f]));
  let mode = "type";
  let selected = null;
  const layers = new Map();

  document.getElementById("deck").textContent =
    "Mille territoires de superficie voisine, posés sur l’Europe d’aujourd’hui. Le nom est celui d’un siège historique sur place, sinon celui de la province ou de la ville.";

  const stats = document.getElementById("stats");
  stats.append(
    stat(String(atlas.compte), "territoires"),
    stat(km(atlas.mediane_km2), "superficie médiane"),
    stat(ratio(atlas.mediane_km2), "fois le Liechtenstein")
  );

  const paysSel = document.getElementById("pays");
  const famSel = document.getElementById("famille");
  const paysCount = new Map();
  const famCount = new Map();
  features.forEach((f) => {
    const p = f.properties;
    famCount.set(p.famille, (famCount.get(p.famille) || 0) + 1);
    (p.pays || []).forEach((c) => {
      if (c.part >= 0.15) paysCount.set(c.nom, (paysCount.get(c.nom) || 0) + 1);
    });
  });
  addOpt(paysSel, "", "Tous les pays");
  [...paysCount.entries()].sort((a, b) => a[0].localeCompare(b[0], "fr")).forEach(([nom, n]) => {
    addOpt(paysSel, nom, nom + " (" + n + ")");
  });
  addOpt(famSel, "", "Tous les types");
  Object.keys(FILLS).forEach((id) => {
    if (!famCount.get(id)) return;
    const sample = features.find((f) => f.properties.famille === id);
    addOpt(famSel, id, (sample.properties.famille_label || id) + " (" + famCount.get(id) + ")");
  });

  document.getElementById("methode").innerHTML = methodeHtml(atlas);

  const map = L.map("map", {
    zoomControl: false,
    attributionControl: true,
    minZoom: 3,
    maxZoom: 9,
    preferCanvas: true,
  });
  L.control.zoom({ zoomInTitle: "Rapprocher", zoomOutTitle: "Éloigner" }).addTo(map);
  L.control.scale({ metric: true, imperial: false }).addTo(map);
  map.attributionControl.setPrefix("");
  map.attributionControl.addAttribution("Natural Earth · Wikidata");

  const labelLayer = L.layerGroup().addTo(map);

  function fillOf(p) {
    if (mode === "densite") {
      const n = p.densite || 0;
      const i = n <= 0 ? 0 : n === 1 ? 1 : n === 2 ? 2 : n <= 4 ? 3 : n <= 8 ? 4 : n <= 14 ? 5 : 6;
      return DENSITY[i];
    }
    const ramp = FILLS[p.famille] || FILLS.lieu;
    return ramp[p.teinte || 0];
  }

  function styleOf(p, on, dim) {
    return {
      fillColor: fillOf(p),
      fillOpacity: dim ? 0.16 : 0.95,
      color: on ? "#7a1f1c" : "#f7f3ec",
      weight: on ? 2.6 : 0.8,
      opacity: 1,
    };
  }

  const layer = L.geoJSON(atlas.geojson, {
    style: (f) => styleOf(f.properties, false, false),
    onEachFeature: (f, l) => {
      layers.set(f.properties.id, l);
      l.bindTooltip(f.properties.nom, { sticky: true, direction: "top", className: "tip", opacity: 0.95 });
      l.on("mouseover", () => {
        if (selected !== f.properties.id) l.setStyle({ weight: 1.8, color: "#3d342c" });
      });
      l.on("mouseout", () => restyle());
      l.on("click", () => select(f.properties.id, true));
    },
  }).addTo(map);
  map.fitBounds(layer.getBounds(), { padding: [16, 16] });

  function restyle() {
    layer.eachLayer((l) => {
      const p = l.feature.properties;
      const dim = !matches(p);
      l.setStyle(styleOf(p, p.id === selected, dim));
    });
  }

  function matches(p) {
    const q = norm(document.getElementById("q").value);
    const pays = paysSel.value;
    const fam = famSel.value;
    if (fam && p.famille !== fam) return false;
    if (pays && !(p.pays || []).some((c) => c.nom === pays && c.part >= 0.15)) return false;
    if (!q) return true;
    const blob = [p.nom, p.type, p.description, (p.pays || []).map((c) => c.nom).join(" "), (p.aussi || []).map((a) => a.nom).join(" "), p.debut, p.fin].join(" ");
    return norm(blob).includes(q);
  }

  function visible() {
    const rows = features.filter((f) => matches(f.properties));
    const tri = document.getElementById("tri").value;
    rows.sort((a, b) => {
      const pa = a.properties, pb = b.properties;
      if (tri === "km2") return pb.km2 - pa.km2;
      if (tri === "debut") return (pa.debut == null ? 99999 : pa.debut) - (pb.debut == null ? 99999 : pb.debut);
      return pa.nom.localeCompare(pb.nom, "fr");
    });
    return rows;
  }

  function renderList() {
    const rows = visible();
    document.getElementById("count").textContent = rows.length + " affichés";
    const ol = document.getElementById("liste");
    ol.replaceChildren();
    const frag = document.createDocumentFragment();
    rows.forEach((f) => {
      const p = f.properties;
      const li = document.createElement("li");
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = p.id === selected ? "on" : "";
      btn.append(document.createTextNode(p.nom));
      const small = document.createElement("small");
      small.textContent = (p.type || "") + " · " + km(p.km2);
      btn.append(small);
      btn.addEventListener("click", () => select(p.id, true));
      li.append(btn);
      frag.append(li);
    });
    ol.append(frag);
  }

  function select(id, fly) {
    selected = id;
    const f = byId.get(id);
    if (!f) return;
    history.replaceState(null, "", "#" + id);
    renderFiche(f.properties);
    restyle();
    renderList();
    const l = layers.get(id);
    if (fly && l) map.fitBounds(l.getBounds(), { padding: [40, 40], maxZoom: 6 });
    document.getElementById("fiche").scrollIntoView({ block: "nearest" });
  }

  function renderFiche(p) {
    const card = document.createElement("article");
    card.className = "card";
    const type = document.createElement("p");
    type.className = "type";
    type.textContent = p.famille_label || p.type || "";
    const h = document.createElement("h2");
    h.textContent = p.nom;
    card.append(type, h);
    const per = periode(p.debut, p.fin);
    if (per) {
      const d = document.createElement("p");
      d.className = "dates";
      d.textContent = per;
      card.append(d);
    }
    if (p.description) {
      const n = document.createElement("p");
      n.className = "note";
      n.textContent = p.description;
      card.append(n);
    }
    const area = document.createElement("p");
    area.className = "area";
    area.textContent = km(p.km2) + " · " + ratio(p.km2) + " fois le Liechtenstein";
    card.append(area);
    if (p.pays && p.pays.length) {
      const t = document.createElement("p");
      t.className = "today";
      t.textContent = "Aujourd’hui : " + p.pays.map((c) => c.nom + " " + Math.round(c.part * 100) + "%").join(", ");
      card.append(t);
    }
    const src = document.createElement("p");
    src.className = "note";
    src.textContent = sourceText(p);
    card.append(src);
    if (p.wiki) {
      const a = document.createElement("a");
      a.href = p.wiki;
      a.target = "_blank";
      a.rel = "noopener";
      a.textContent = p.qid ? "Notice" : "Lire";
      card.append(a);
    }
    if (p.aussi && p.aussi.length) {
      const ul = document.createElement("ul");
      ul.className = "aussi";
      p.aussi.forEach((a) => {
        const li = document.createElement("li");
        const bits = [a.nom, a.type, periode(a.debut, a.fin)].filter(Boolean);
        li.textContent = bits.join(" · ");
        ul.append(li);
      });
      card.append(ul);
    }
    document.getElementById("fiche").replaceChildren(card);
  }

  function sourceText(p) {
    if (p.source === "siege") return "Le siège de cette entité est dans le territoire. La limite, elle, égalise la superficie : ce n’est pas la frontière historique.";
    if (p.source === "proche") {
      const d = Number(p.distance_km);
      const dist = d >= 1 ? d.toLocaleString("fr-FR") + " km" : "moins d’un kilomètre";
      return "Le siège est à " + dist + ". Aucun siège plus net dans le territoire. La limite égalise la superficie.";
    }
    if (p.source === "province") return "Pas d’entité historique assez proche. Le nom est celui de la province actuelle.";
    return "Pas d’entité historique assez proche. Le nom est celui de la ville principale.";
  }

  function refreshLabels() {
    labelLayer.clearLayers();
    if (map.getZoom() < 5) return;
    const b = map.getBounds();
    let n = 0;
    features.forEach((f) => {
      if (n > 45) return;
      const p = f.properties;
      if (!matches(p)) return;
      if (!b.contains([p.lat, p.lon])) return;
      n += 1;
      L.marker([p.lat, p.lon], {
        icon: L.divIcon({ className: "map-label", html: escapeHtml(p.nom), iconSize: null }),
        interactive: false,
        keyboard: false,
      }).addTo(labelLayer);
    });
  }

  function renderLegend() {
    const box = document.getElementById("legend");
    box.replaceChildren();
    if (mode === "densite") {
      DENSITY.forEach((color, i) => {
        const labels = ["aucun siège", "1", "2", "3 à 4", "5 à 8", "9 à 14", "15 et plus"];
        box.append(row(color, labels[i]));
      });
      return;
    }
    const seen = new Set();
    features.forEach((f) => {
      const id = f.properties.famille;
      if (seen.has(id)) return;
      seen.add(id);
      box.append(row((FILLS[id] || FILLS.lieu)[0], f.properties.famille_label || id));
    });
  }

  ["q", "pays", "famille", "tri", "mode"].forEach((id) => {
    document.getElementById(id).addEventListener("input", onFilter);
    document.getElementById(id).addEventListener("change", onFilter);
  });

  function onFilter() {
    mode = document.getElementById("mode").value;
    restyle();
    renderList();
    renderLegend();
    refreshLabels();
  }

  map.on("moveend", refreshLabels);
  map.on("zoomend", refreshLabels);

  renderLegend();
  renderList();
  const hash = parseInt(location.hash.slice(1), 10);
  if (byId.has(hash)) select(hash, true);

  function stat(value, label) {
    const d = document.createElement("div");
    d.className = "stat";
    const b = document.createElement("b");
    b.textContent = value;
    const s = document.createElement("span");
    s.textContent = label;
    d.append(b, s);
    return d;
  }

  function addOpt(sel, value, label) {
    const o = document.createElement("option");
    o.value = value;
    o.textContent = label;
    sel.append(o);
  }

  function row(color, label) {
    const d = document.createElement("div");
    const sw = document.createElement("i");
    sw.className = "swatch";
    sw.style.background = color;
    d.append(sw, document.createTextNode(label));
    return d;
  }
})();

function km(n) {
  return Math.round(n).toLocaleString("fr-FR") + " km²";
}

function ratio(n) {
  const v = n / 160;
  if (v < 10) return v.toLocaleString("fr-FR", { maximumFractionDigits: 1 });
  return Math.round(v).toLocaleString("fr-FR");
}

function annee(y) {
  if (y == null || y === "") return null;
  y = Number(y);
  if (Number.isNaN(y)) return null;
  if (y < 0) return Math.abs(y) + " av. J.-C.";
  return String(y);
}

function periode(d, f) {
  const a = annee(d);
  const b = annee(f);
  if (a && b) return a + " – " + b;
  if (a) return "à partir de " + a;
  if (b) return "jusqu’en " + b;
  return null;
}

function norm(s) {
  return String(s || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
}

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function methodeHtml(atlas) {
  const p = (t) => "<p>" + t + "</p>";
  return [
    p("La formule est de Hans-Hermann Hoppe : une Europe de mille Liechtenstein. La carte en fait un objet mesurable."),
    p("L’Europe retenue va de l’Islande à l’Oural, et du Svalbard aux détroits turcs. Chypre est incluse. L’Anatolie, le Caucase du Sud, le Groenland, les Açores, Madère, les Canaries, Ceuta et Melilla sont dehors. Superficie des terres : " + km(atlas.total_km2) + "."),
    p("Cette superficie est coupée en " + atlas.compte + " parts. La côte est réelle. À l’intérieur, la maille est hexagonale : elle égalise l’aire, elle ne reconstitue aucune année. Une île lointaine trop petite pour une maille reste entière. Les territoires vont de " + km(atlas.min_km2) + " à " + km(atlas.max_km2) + ". Neuf sur dix se tiennent entre " + km(atlas.p10_km2) + " et " + km(atlas.p90_km2) + "."),
    p("Le nom vient de Wikidata. On retient de préférence un comté, une cité, un évêché ou une principauté dont le siège est dans le territoire, près de la ville principale, plutôt qu’un empire ou un grand royaume. Un micro-État actuel nomme la maille qui contient son siège. Si plusieurs sièges s’y trouvent, les autres restent dans la fiche. Sinon le nom est celui de la province actuelle ou de la ville principale, et il est marqué comme tel."),
    p("Le Liechtenstein mesure 160 km². Un territoire médian en fait " + ratio(atlas.mediane_km2) + " fois cela. Deux territoires ont la même superficie. Ils n’ont pas le même nombre d’habitants."),
    p("Sources : Natural Earth, pour les côtes, les pays actuels et les villes. Wikidata, pour les entités, les dates et les descriptions. Leaflet, pour la carte. Généré le " + atlas.genere + "."),
  ].join("");
}
