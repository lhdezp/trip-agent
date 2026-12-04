const MAX_IMAGE_BYTES = 10 * 1024 * 1024;
const ALLOWED_IMAGE_TYPES = new Set(["image/png", "image/jpeg", "image/webp"]);

const state = {
  imageDataUrl: null,
  gps: null,
  loading: false,
};

const dom = {
  form: document.querySelector("#analyze-form"),
  imageInput: document.querySelector("#image-input"),
  dropzone: document.querySelector("#dropzone"),
  dropzoneEmpty: document.querySelector("#dropzone-empty"),
  imagePreview: document.querySelector("#image-preview"),
  previewImg: document.querySelector("#preview-img"),
  removeImage: document.querySelector("#remove-image"),
  geolocateButton: document.querySelector("#geolocate-button"),
  locationStatus: document.querySelector("#location-status"),
  gpsCard: document.querySelector("#gps-card"),
  gpsDetail: document.querySelector("#gps-detail"),
  clearLocation: document.querySelector("#clear-location"),
  manualLocation: document.querySelector("#manual-location"),
  locationInput: document.querySelector("#location-input"),
  formError: document.querySelector("#form-error"),
  submitButton: document.querySelector("#submit-button"),
  submitLabel: document.querySelector("#submit-label"),
  submitSpinner: document.querySelector("#submit-spinner"),
  results: document.querySelector("#results"),
  resultsStatus: document.querySelector("#results-status"),
  emptyState: document.querySelector("#empty-state"),
  toast: document.querySelector("#toast"),
};

const moneyFormatter = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
});
const integerFormatter = new Intl.NumberFormat("en-US", {
  maximumFractionDigits: 0,
});

const RECOMMENDATION = {
  accept: { label: "Aceptar", tone: "green", icon: "✅" },
  negotiate: { label: "Negociar", tone: "yellow", icon: "🤝" },
  reject: { label: "Rechazar", tone: "red", icon: "⛔" },
};
const STATUS = {
  green: { label: "Bueno", tone: "green" },
  yellow: { label: "Precaución", tone: "yellow" },
  red: { label: "Malo", tone: "red" },
  unknown: { label: "Sin datos", tone: "unknown" },
};
const LEVELS = {
  green: { label: "Empieza aquí", tone: "green" },
  yellow: { label: "Buen precio", tone: "yellow" },
  red: { label: "No bajes de aquí", tone: "red" },
};
const POSTED_LEVEL = {
  green: { label: "Verde", tone: "green" },
  yellow: { label: "Amarillo", tone: "yellow" },
  red: { label: "Rojo", tone: "red" },
};
const COVERAGE = {
  state: "Estado",
  padd: "PADD",
  national: "Nacional",
  lane: "Lane",
  route: "Ruta",
  endpoints: "Extremos",
  unavailable: "No disponible",
};
const WEIGHT = {
  light: "Liviano",
  normal: "Normal",
  heavy: "Pesado",
  unknown: "Desconocido",
};
const TRANSIT = {
  road: "Ruta",
  estimated: "Estimado",
  unavailable: "No disponible",
};
const APPOINTMENT = {
  ok: { label: "En horario", tone: "green" },
  at_risk: { label: "En riesgo", tone: "yellow" },
  expired: { label: "Vencida", tone: "red" },
  unknown: { label: "Sin datos", tone: "unknown" },
};
const DRIVER = {
  solo: "Solo",
  team: "Equipo",
  unknown: "Desconocido",
};

function isFiniteNumber(value) {
  return (
    value !== null &&
    value !== undefined &&
    value !== "" &&
    Number.isFinite(Number(value))
  );
}

function money(value) {
  return isFiniteNumber(value) ? moneyFormatter.format(Number(value)) : "n/d";
}

function miles(value) {
  return isFiniteNumber(value)
    ? `${integerFormatter.format(Math.round(Number(value)))} mi`
    : "n/d";
}

function number(value, digits = 1) {
  return isFiniteNumber(value)
    ? Number(value).toLocaleString("en-US", { maximumFractionDigits: digits })
    : "n/d";
}

function rpm(value) {
  return isFiniteNumber(value) ? `${money(value)}/mi` : "n/d";
}

function durationText(seconds) {
  return isFiniteNumber(seconds)
    ? `${(Number(seconds) / 3600).toFixed(1)} h`
    : "n/d";
}

function hoursText(hours) {
  if (!isFiniteNumber(hours)) return "n/d";
  const totalMinutes = Math.round(Number(hours) * 60);
  const wholeHours = Math.floor(totalMinutes / 60);
  const minutes = totalMinutes % 60;
  if (wholeHours <= 0) return `${minutes} min`;
  return minutes ? `${wholeHours} h ${minutes} min` : `${wholeHours} h`;
}

function dateTimeText(value) {
  if (!value) return "n/d";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "n/d";
  return date.toLocaleString("es-US", {
    weekday: "short",
    day: "numeric",
    month: "short",
    hour: "numeric",
    minute: "2-digit",
  });
}

function percentText(value) {
  return isFiniteNumber(value) ? `${Math.round(Number(value) * 100)}%` : "n/d";
}

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key === "dataset") Object.assign(node.dataset, value);
    else if (key.startsWith("on") && typeof value === "function") {
      node.addEventListener(key.slice(2).toLowerCase(), value);
    } else if (value === true) {
      node.setAttribute(key, "");
    } else {
      node.setAttribute(key, String(value));
    }
  }
  for (const child of children.flat(Infinity)) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

function card(title, ...children) {
  return el(
    "section",
    { class: "card" },
    el("h2", { class: "card-title", text: title }),
    ...children.filter(Boolean),
  );
}

function metric(label, value) {
  return el(
    "div",
    { class: "metric" },
    el("span", { class: "metric-label", text: label }),
    el("strong", {
      class: "metric-value",
      text: value === null || value === undefined || value === "" ? "n/d" : String(value),
    }),
  );
}

function badge(label, tone = "unknown") {
  return el("span", {
    class: `pill tone-${tone}`,
    text: label || "Sin datos",
  });
}

function ul(items, className = "plain-list") {
  return el(
    "ul",
    { class: className },
    ...(items || []).map((item) => el("li", { text: String(item) })),
  );
}

function isSafeUrl(value) {
  return typeof value === "string" && /^https:\/\//i.test(value);
}

function link(label, href) {
  if (!isSafeUrl(href)) return null;
  return el(
    "a",
    {
      class: "text-link",
      href,
      target: "_blank",
      rel: "noopener noreferrer",
    },
    label,
  );
}

function detail(label, value) {
  return el(
    "div",
    { class: "detail" },
    el("dt", { text: label }),
    el("dd", { text: value ?? "n/d" }),
  );
}

function stat(label, value) {
  return el(
    "div",
    { class: "hero-stat" },
    el("span", { class: "hero-stat-label", text: label }),
    el("strong", { class: "hero-stat-value", text: value ?? "n/d" }),
  );
}

function buildRouteLink(geocoding) {
  const points = (geocoding || [])
    .filter((item) => isFiniteNumber(item?.lat) && isFiniteNumber(item?.lon))
    .map((item) => [Number(item.lat), Number(item.lon)]);
  if (points.length < 2) return null;
  const origin = points[0];
  const destination = points[points.length - 1];
  const waypoints = points.slice(1, -1);
  const parts = [
    "api=1",
    `origin=${origin[0]},${origin[1]}`,
    `destination=${destination[0]},${destination[1]}`,
    "travelmode=driving",
  ];
  if (waypoints.length) {
    parts.push(
      `waypoints=${waypoints.map(([lat, lon]) => `${lat},${lon}`).join("|")}`,
    );
  }
  return `https://www.google.com/maps/dir/?${parts.join("&")}`;
}

function routePoint(label, geo, icon, stop) {
  const place =
    [geo?.city, geo?.state].filter(Boolean).join(", ") || geo?.label || "n/d";
  const windowText =
    stop?.window_text ||
    [stop?.window_start, stop?.window_end].filter(Boolean).join(" → ");
  return el(
    "div",
    { class: "route-point" },
    el("span", { class: "route-icon", "aria-hidden": "true", text: icon }),
    el(
      "div",
      { class: "route-copy" },
      el("span", { class: "route-label", text: label }),
      el("strong", { class: "route-place", text: place }),
      windowText
        ? el("span", { class: "hint", text: `Ventana: ${windowText}` })
        : null,
      stop?.notes ? el("span", { class: "hint", text: stop.notes }) : null,
    ),
  );
}

function segment(label, routeSegment) {
  const method =
    routeSegment?.method === "haversine"
      ? "Distancia aproximada"
      : routeSegment?.method === "road"
        ? "Ruta por camino"
        : "Sin ruta";
  return el(
    "div",
    { class: "segment" },
    el("span", { class: "segment-label", text: label }),
    el("strong", {
      class: "segment-value",
      text: miles(routeSegment?.distance_miles),
    }),
    el("span", {
      class: "hint",
      text: `${durationText(routeSegment?.duration_seconds)} · ${method}`,
    }),
  );
}

function tollText(value) {
  if (value === true) return "Presentes (costo no disponible)";
  if (value === false) return "Ninguno reportado";
  return "No disponible";
}

function weightText(load, calc) {
  const weightClass = WEIGHT[calc?.weight_class] || "n/d";
  if (!isFiniteNumber(load?.weight_lbs)) return weightClass;
  return `${integerFormatter.format(Number(load.weight_lbs))} lb (${weightClass})`;
}

function transitText(calc) {
  if (!isFiniteNumber(calc?.transit_hours)) return "n/d";
  const basis =
    TRANSIT[calc?.transit_hours_basis] || calc?.transit_hours_basis || "n/d";
  return `${Number(calc.transit_hours).toFixed(1)} h (${basis})`;
}

function boolLabel(value) {
  if (value === true) return "Sí";
  if (value === false) return "No";
  return "n/d";
}

function stopItem(stop) {
  const isDelivery = stop.type === "delivery";
  const type = isDelivery ? "Entrega" : "Recogida";
  const icon = isDelivery ? "🏁" : "📦";
  const tone = isDelivery ? "green" : "yellow";
  const place =
    [stop.city, stop.state].filter(Boolean).join(", ") || stop.zip || "n/d";
  const windowText =
    stop.window_text ||
    [stop.window_start, stop.window_end].filter(Boolean).join(" → ");
  return el(
    "article",
    { class: `stop tone-${tone}` },
    el(
      "div",
      { class: "stop-head" },
      el("span", { class: "stop-icon", "aria-hidden": "true", text: icon }),
      el(
        "div",
        {},
        el("strong", { text: type }),
        el("span", { class: "stop-place", text: place }),
      ),
      badge(type, tone),
    ),
    windowText
      ? el("p", { class: "hint", text: `Ventana: ${windowText}` })
      : null,
    stop.notes ? el("p", { class: "hint", text: stop.notes }) : null,
  );
}

function copyButton(text) {
  const button = el("button", {
    class: "button button-small button-ghost",
    type: "button",
    text: "Copiar",
  });
  button.addEventListener("click", () => copyText(text));
  return button;
}

function renderHero(data) {
  const rec = RECOMMENDATION[data.recommendation] || {
    label: "Sin recomendación",
    tone: "unknown",
    icon: "❔",
  };
  const calc = data.calculations || {};
  const negotiation = data.negotiation || {};
  const recommendedAsk = negotiation.recommended_ask ?? calc.recommended_ask;
  const reset = el("button", {
    class: "button button-small button-ghost",
    type: "button",
    text: "Nuevo análisis",
  });
  reset.addEventListener("click", resetAll);
  return el(
    "section",
    { class: `hero card tone-${rec.tone}` },
    el(
      "div",
      { class: "hero-top" },
      el(
        "div",
        { class: "hero-heading" },
        el("span", { class: "hero-icon", "aria-hidden": "true", text: rec.icon }),
        el(
          "div",
          {},
          el("p", { class: "kicker", text: "Recomendación" }),
          el("h2", { class: "hero-title", text: rec.label }),
        ),
      ),
      reset,
    ),
    el("p", {
      class: "hero-summary",
      text: data.summary || "Sin resumen.",
    }),
    el(
      "div",
      { class: "hero-stats" },
      stat("Pedido recomendado", money(recommendedAsk)),
      stat("Tarifa publicada", money(calc.posted_rate)),
      stat("Nivel de la oferta", POSTED_LEVEL[calc.posted_level]?.label || "n/d"),
      stat("Margen vs. costo", money(calc.margin_vs_cost)),
      stat("Al pick up", hoursText(calc.deadhead_hours)),
      stat("Llegada estimada", dateTimeText(calc.arrival_at)),
    ),
  );
}

function renderMetrics(data) {
  const calc = data.calculations || {};
  return card(
    "Métricas clave",
    el(
      "div",
      { class: "metric-grid" },
      metric("Millas totales", miles(calc.total_miles)),
      metric("Cargadas", miles(calc.loaded_miles)),
      metric("Vacías", miles(calc.deadhead_miles)),
      metric("% cargado", percentText(calc.loaded_share)),
      metric("Al pick up", hoursText(calc.deadhead_hours)),
      metric("$/mi total", rpm(calc.posted_rpm_total)),
      metric("$/mi cargado", rpm(calc.posted_rpm_loaded)),
      metric("Break-even $/mi", rpm(calc.break_even_rpm_total)),
    ),
  );
}

function renderRoute(data) {
  const geo = data.geocoding || [];
  const stops = data.load?.stops || [];
  const pickup = stops.find(
    (stop) => stop.type === "pickup" && (stop.city || stop.zip),
  );
  const delivery = [...stops]
    .reverse()
    .find((stop) => stop.type === "delivery" && (stop.city || stop.zip));
  const route = data.routes || {};
  const appointment =
    APPOINTMENT[data.calculations?.appointment_status] || APPOINTMENT.unknown;
  const links = [
    link("Ver tráfico", route.traffic_link),
    link("Ruta completa en Google Maps", buildRouteLink(geo)),
  ].filter(Boolean);
  return card(
    "Ruta",
    el(
      "div",
      { class: "route-timeline" },
      routePoint("Actual", geo[0], "🚚"),
      routePoint("Recogida", geo[1], "📦", pickup),
      routePoint("Entrega", geo[2], "🏁", delivery),
    ),
    el(
      "div",
      { class: "route-segments" },
      segment("Vacío hasta la recogida", route.deadhead),
      segment("Cargado", route.loaded),
    ),
    el(
      "div",
      { class: "badges" },
      badge(`Cita: ${appointment.label}`, appointment.tone),
      data.calculations?.appointment_note
        ? el("p", {
            class: "hint",
            text: data.calculations.appointment_note,
          })
        : null,
    ),
    links.length ? el("div", { class: "link-row" }, ...links) : null,
  );
}

function renderNegotiation(data) {
  const neg = data.negotiation || {};
  const calc = data.calculations || {};
  const levels = ["green", "yellow", "red"].map((key) => {
    const level = neg[key];
    const meta = LEVELS[key];
    const recommended = neg.recommended_level === key;
    return el(
      "article",
      {
        class: `price-card tone-${meta.tone}${recommended ? " is-recommended" : ""}`,
      },
      el(
        "div",
        { class: "price-head" },
        el("span", { class: "price-dot", "aria-hidden": "true" }),
        el("h3", { text: meta.label }),
        recommended
          ? el("span", {
              class: `pill tone-${meta.tone}`,
              text: "Recomendado",
            })
          : null,
      ),
      el("p", { class: "price-total", text: money(level?.total_price) }),
      el(
        "dl",
        { class: "price-details" },
        detail("$/mi total", rpm(level?.rate_per_total_mile)),
        detail("$/mi cargado", rpm(level?.rate_per_loaded_mile)),
        detail("Chofer", money(level?.driver_pay)),
        detail("Neto dueño", money(level?.owner_net)),
      ),
      level?.owner_net_note
        ? el("p", { class: "hint", text: level.owner_net_note })
        : null,
    );
  });
  const phrases = (neg.broker_phrases || []).map((phrase) => {
    const en = typeof phrase === "string" ? phrase : phrase.en || "";
    const es = typeof phrase === "string" ? "" : phrase.es || "";
    return el(
      "li",
      { class: "phrase" },
      el("p", { text: `"${en}"` }),
      es ? el("p", { class: "hint", text: es }) : null,
      copyButton(en || es),
    );
  });
  const basis =
    neg.basis === "rate-based"
      ? "Rates por milla + extras"
      : "Heurística de costos";
  return card(
    "Precios y negociación",
    el("p", { class: "hint", text: `Base: ${basis}` }),
    el("div", { class: "price-grid" }, ...levels),
    calc.below_minimum
      ? el("p", {
          class: "hint",
          text: "La tarifa publicada está por debajo de tu mínimo (nivel rojo).",
        })
      : null,
    neg.rationale?.length
      ? el(
          "div",
          { class: "subsection" },
          el("h3", { text: "Por qué" }),
          ul(neg.rationale),
        )
      : null,
    el(
      "div",
      { class: "subsection" },
      el("h3", { text: "Qué decir al broker" }),
      phrases.length
        ? el("ul", { class: "phrase-list" }, ...phrases)
        : el("p", { class: "hint", text: "Sin frases disponibles." }),
    ),
  );
}

function renderCosts(data) {
  const calc = data.calculations || {};
  const fuel = data.fuel || {};
  const load = data.load || {};
  const diesel = isFiniteNumber(fuel.used_price_per_gallon)
    ? `${money(fuel.used_price_per_gallon)}/gal`
    : "n/d";
  const coverage =
    COVERAGE[fuel.used_coverage] || fuel.used_coverage || "n/d";
  const period = fuel.used_period ? ` · semana del ${fuel.used_period}` : "";
  const prices = fuel.prices || [];
  return card(
    "Costos y operación",
    el(
      "div",
      { class: "metric-grid" },
      metric("Diésel", diesel),
      metric("Galones", number(calc.fuel_gallons, 2)),
      metric("Costo combustible", money(calc.fuel_cost)),
      metric("Diésel $/mi", rpm(calc.fuel_cost_per_mile)),
      metric("Paradas extra", number(calc.extra_stops, 0)),
      metric("Cargo por paradas", money(calc.extra_stops_cost)),
      metric("Cargo liftgate", money(calc.liftgate_cost)),
      metric("Recargo pesado", money(calc.heavy_surcharge)),
      metric("Recargo directo", money(calc.direct_surcharge)),
      metric("Extras total", money(calc.accessorial_total)),
      metric("Peajes", calc.toll_cost_note || tollText(calc.toll_present)),
      metric("Peso", weightText(load, calc)),
      metric("Tránsito cargado", transitText(calc)),
      metric("Piso de costo", money(calc.cost_floor)),
      metric("Margen vs. costo", money(calc.margin_vs_cost)),
    ),
    el("p", {
      class: "hint",
      text: `Cobertura de diésel: ${coverage}${period}`,
    }),
    el("p", { class: "hint", text: `Calculado: ${dateTimeText(calc.computed_at)}` }),
    fuel.error
      ? el("p", { class: "hint", text: `Diésel: ${fuel.error}` })
      : null,
    el(
      "details",
      { class: "details" },
      el("summary", { text: "Precios de diésel consultados" }),
      prices.length
        ? el(
            "ul",
            { class: "plain-list" },
            ...prices.map((price) =>
              el("li", {
                text: `${price.location}: ${money(price.price_per_gallon)}/gal · ${
                  COVERAGE[price.coverage] || price.coverage || "n/d"
                }${price.period ? ` · ${price.period}` : ""}`,
              }),
            ),
          )
        : el("p", { class: "hint", text: "Sin detalle disponible." }),
    ),
  );
}

function renderTrafficLight(data) {
  const items = data.traffic_light || [];
  if (!items.length) return null;
  return card(
    "Semáforo",
    el(
      "ul",
      { class: "status-list" },
      ...items.map((item) => {
        const status = STATUS[item.status] || STATUS.unknown;
        return el(
          "li",
          { class: `status-item tone-${status.tone}` },
          el("span", { class: "status-dot", "aria-hidden": "true" }),
          el(
            "div",
            {},
            el("strong", { text: item.factor }),
            el("p", { class: "hint", text: item.reason }),
          ),
          badge(status.label, status.tone),
        );
      }),
    ),
  );
}

function renderAlerts(data) {
  const alerts = data.alerts || [];
  const risks = data.risks || [];
  if (!alerts.length && !risks.length) return null;
  return card(
    "Alertas y riesgos",
    alerts.length
      ? el(
          "div",
          { class: "subsection" },
          el("h3", { text: "Alertas" }),
          ul(alerts, "alert-list"),
        )
      : null,
    risks.length
      ? el(
          "div",
          { class: "subsection" },
          el("h3", { text: "Riesgos" }),
          ul(risks, "risk-list"),
        )
      : null,
  );
}

function renderWeather(data) {
  const weather = data.weather || {};
  const alerts = weather.alerts || [];
  const trafficLink = link("Ver tráfico en vivo", weather.traffic_link);
  return card(
    "Clima y tráfico",
    alerts.length
      ? el(
          "ul",
          { class: "weather-list" },
          ...alerts.map((alert) =>
            el(
              "li",
              { class: "weather-item" },
              el(
                "div",
                { class: "weather-head" },
                el("strong", { text: alert.event }),
                alert.severity ? badge(alert.severity, "yellow") : null,
              ),
              alert.area ? el("p", { class: "hint", text: alert.area }) : null,
              alert.effective || alert.expires
                ? el("p", {
                    class: "hint",
                    text: [
                      alert.effective ? `Desde ${alert.effective}` : null,
                      alert.expires ? `hasta ${alert.expires}` : null,
                    ]
                      .filter(Boolean)
                      .join(" · "),
                  })
                : null,
              alert.description
                ? el("p", {
                    class: "weather-description",
                    text: alert.description,
                  })
                : null,
            ),
          ),
        )
      : el("p", { class: "hint", text: "Sin alertas activas en la ruta." }),
    weather.note ? el("p", { class: "note", text: weather.note }) : null,
    el("p", {
      class: "hint",
      text: `Cobertura: ${
        COVERAGE[weather.coverage] || weather.coverage || "n/d"
      }`,
    }),
    trafficLink ? el("div", { class: "link-row" }, trafficLink) : null,
  );
}

function renderMarket(data) {
  const market = data.market || {};
  if (!market.available) {
    return card(
      "Mercado",
      el("p", {
        class: "hint",
        text:
          market.error ||
          "No hay datos de mercado disponibles para este análisis.",
      }),
    );
  }
  const lane = market.matched_lane;
  const laneLabel = lane
    ? [lane.origin, lane.destination].filter(Boolean).join(" → ") || "n/d"
    : "n/d";
  return card(
    "Mercado",
    el("p", {
      class: "hint",
      text: "Solo referencia: no entra en el cálculo de precios.",
    }),
    market.headline
      ? el("p", { class: "market-headline", text: market.headline })
      : null,
    market.sentiment ? badge(market.sentiment, "unknown") : null,
    market.takeaways?.length ? ul(market.takeaways) : null,
    el(
      "div",
      { class: "metric-grid market-metrics" },
      metric("Cobertura", COVERAGE[market.coverage] || market.coverage || "n/d"),
      metric(
        "Tarifa de referencia",
        isFiniteNumber(market.reference_rate_per_mile)
          ? `${money(market.reference_rate_per_mile)}/mi`
          : "n/d",
      ),
      lane ? metric("Lane", laneLabel) : null,
      lane && isFiniteNumber(lane.rate_per_mile)
        ? metric("Tarifa del lane", `${money(lane.rate_per_mile)}/mi`)
        : null,
      market.updated_at ? metric("Actualizado", market.updated_at) : null,
    ),
  );
}

function renderLoad(data) {
  const load = data.load || {};
  const calc = data.calculations || {};
  const stops = load.stops || [];
  const equipment = load.equipment_type || "n/d";
  const driver = DRIVER[load.driver_type] || "n/d";
  const broker = load.broker || "n/d";
  const posted = isFiniteNumber(load.posted_rate)
    ? money(load.posted_rate)
    : money(calc.posted_rate);
  const missing = load.missing_fields || [];
  const evidence = load.evidence || [];
  return card(
    "Datos de la carga",
    el(
      "div",
      { class: "metric-grid" },
      metric("Equipo", equipment),
      metric("Peso", weightText(load, calc)),
      metric("Piezas", isFiniteNumber(load.pieces) ? integerFormatter.format(Number(load.pieces)) : "n/d"),
      metric("Tarifa publicada", posted),
      metric("Broker", broker),
      metric("Conductor", driver),
      metric("Directo", boolLabel(load.direct)),
      metric("Liftgate", boolLabel(load.liftgate)),
      metric("Pallet jack", boolLabel(load.pallet_jack)),
      metric("Recogidas", isFiniteNumber(load.pickup_count) ? String(load.pickup_count) : "n/d"),
      metric("Entregas", isFiniteNumber(load.drop_count) ? String(load.drop_count) : "n/d"),
      metric("ID de la oferta", load.post_id || "n/d"),
    ),
    stops.length
      ? el("div", { class: "subsection" }, el("h3", { text: "Paradas" }), el("div", { class: "stops" }, ...stops.map(stopItem)))
      : null,
    evidence.length
      ? el(
          "details",
          { class: "details" },
          el("summary", { text: "Evidencia de la captura" }),
          el(
            "ul",
            { class: "plain-list" },
            ...evidence.map((item) =>
              el("li", {
                text: `${String(item.field).replace(/[._]/g, " ")}: “${item.quote}”`,
              }),
            ),
          ),
        )
      : null,
    load.notes ? el("p", { class: "note", text: load.notes }) : null,
    missing.length
      ? el(
          "div",
          { class: "subsection" },
          el("h3", { text: "Datos faltantes en la oferta" }),
          ul(missing.map((field) => String(field).replace(/_/g, " "))),
        )
      : null,
  );
}

function qualityGroup(title, items) {
  if (!items?.length) return null;
  return el(
    "div",
    { class: "subsection" },
    el("h3", { text: title }),
    ul(items.map((item) => (typeof item === "string" ? item : JSON.stringify(item)))),
  );
}

function renderDataQuality(data) {
  const quality = data.data_quality || {};
  const calc = data.calculations || {};
  const groups = [
    qualityGroup("Fuentes con fallas", quality.failed_sources),
    qualityGroup("Datos faltantes", quality.missing_data),
    qualityGroup("Análisis afectados", quality.affected_analysis),
    qualityGroup("Aproximaciones", quality.approximations),
    qualityGroup("Notas de cobertura", quality.coverage_notes),
    qualityGroup("Datos no disponibles", calc.unavailable),
    qualityGroup("Supuestos", calc.assumptions),
  ].filter(Boolean);
  return card(
    "Calidad de los datos",
    groups.length
      ? el("div", { class: "quality" }, ...groups)
      : el("p", { class: "hint", text: "Sin problemas de datos reportados." }),
  );
}

function renderRaw(data) {
  return el(
    "details",
    { class: "details details-card card" },
    el("summary", { text: "Ver respuesta completa (JSON)" }),
    el("pre", { class: "json", text: JSON.stringify(data, null, 2) }),
  );
}

function renderResults(data) {
  dom.results.replaceChildren(
    renderHero(data),
    renderMetrics(data),
    renderRoute(data),
    renderNegotiation(data),
    renderCosts(data),
    renderTrafficLight(data),
    renderAlerts(data),
    renderWeather(data),
    renderMarket(data),
    renderLoad(data),
    renderDataQuality(data),
    renderRaw(data),
  );
  dom.results.hidden = false;
  dom.emptyState.hidden = true;
}

function renderLoading() {
  dom.results.replaceChildren(
    el(
      "section",
      { class: "card loading-card" },
      el("span", { class: "spinner spinner-large", "aria-hidden": "true" }),
      el(
        "div",
        {},
        el("h2", { class: "card-title", text: "Analizando la oferta…" }),
        el("p", {
          class: "hint",
          text: "Estamos leyendo la captura, calculando la ruta y consultando precios. Puede tardar hasta un minuto.",
        }),
      ),
    ),
  );
  dom.results.hidden = false;
  dom.emptyState.hidden = true;
  dom.resultsStatus.textContent = "Analizando la oferta.";
}

function showResultsError(message) {
  dom.results.replaceChildren(
    el(
      "section",
      { class: "card" },
      el("h2", { class: "card-title", text: "No se pudo completar el análisis" }),
      el("div", { class: "alert alert-error" }, el("strong", { text: "Error" }), message),
      el("p", {
        class: "hint",
        text: "Revisá la captura y la ubicación, y volvé a intentar.",
      }),
    ),
  );
  dom.results.hidden = false;
  dom.emptyState.hidden = true;
  dom.resultsStatus.textContent = "El análisis falló.";
}

function clearFormError() {
  dom.formError.hidden = true;
  dom.formError.textContent = "";
}

function showFormError(message, focusTarget) {
  dom.formError.textContent = message;
  dom.formError.hidden = false;
  if (focusTarget) focusTarget.focus();
}

function setLocationStatus(message) {
  dom.locationStatus.textContent = message;
}

function showGps() {
  if (!state.gps) return;
  const accuracy = isFiniteNumber(state.gps.accuracy)
    ? ` · precisión ±${Math.round(Number(state.gps.accuracy))} m`
    : "";
  dom.gpsDetail.textContent = `Lat ${state.gps.lat.toFixed(4)}, Lon ${state.gps.lon.toFixed(4)}${accuracy}`;
  dom.gpsCard.hidden = false;
  dom.manualLocation.hidden = true;
  setLocationStatus("Usando tu ubicación GPS.");
}

function clearGps() {
  state.gps = null;
  dom.gpsCard.hidden = true;
  dom.manualLocation.hidden = false;
  const text = dom.locationInput.value.trim();
  setLocationStatus(text ? `Ubicación manual: ${text}` : "Sin ubicación.");
}

function clearImage() {
  state.imageDataUrl = null;
  dom.imageInput.value = "";
  dom.previewImg.removeAttribute("src");
  dom.imagePreview.hidden = true;
  dom.dropzoneEmpty.hidden = false;
}

function fileMime(file) {
  if (ALLOWED_IMAGE_TYPES.has(file.type)) return file.type;
  const extension = (file.name.split(".").pop() || "").toLowerCase();
  const byExtension = {
    png: "image/png",
    jpg: "image/jpeg",
    jpeg: "image/jpeg",
    webp: "image/webp",
  };
  return byExtension[extension] || "";
}

function acceptFile(file) {
  if (!file) return;
  if (!fileMime(file)) {
    showFormError("Formato no compatible. Usá PNG, JPEG o WebP.");
    return;
  }
  if (file.size > MAX_IMAGE_BYTES) {
    showFormError("La imagen supera los 10 MB. Probá con una captura más liviana.");
    return;
  }
  clearFormError();
  const reader = new FileReader();
  reader.onload = () => {
    state.imageDataUrl = typeof reader.result === "string" ? reader.result : null;
    if (!state.imageDataUrl) {
      showFormError("No se pudo leer la imagen. Probá con otro archivo.");
      return;
    }
    dom.previewImg.src = state.imageDataUrl;
    dom.imagePreview.hidden = false;
    dom.dropzoneEmpty.hidden = true;
  };
  reader.onerror = () => showFormError("No se pudo leer la imagen. Probá con otro archivo.");
  reader.readAsDataURL(file);
}

function requestLocation() {
  if (!("geolocation" in navigator)) {
    setLocationStatus("Este navegador no soporta geolocalización. Escribí ciudad y estado.");
    return;
  }
  dom.geolocateButton.disabled = true;
  dom.geolocateButton.setAttribute("aria-busy", "true");
  setLocationStatus("Obteniendo tu ubicación…");
  navigator.geolocation.getCurrentPosition(
    (position) => {
      const { latitude, longitude, accuracy } = position.coords;
      state.gps = { lat: latitude, lon: longitude, accuracy };
      showGps();
      dom.geolocateButton.disabled = false;
      dom.geolocateButton.removeAttribute("aria-busy");
    },
    (error) => {
      const messages = {
        1: "Permiso de ubicación denegado. Escribí ciudad y estado.",
        2: "No se pudo determinar tu ubicación. Escribí ciudad y estado.",
        3: "La ubicación tardó demasiado. Escribí ciudad y estado.",
      };
      setLocationStatus(messages[error.code] || "No se pudo obtener la ubicación.");
      dom.geolocateButton.disabled = false;
      dom.geolocateButton.removeAttribute("aria-busy");
    },
    { enableHighAccuracy: false, timeout: 12000, maximumAge: 60000 },
  );
}

let toastTimer = null;

function showToast(message) {
  dom.toast.textContent = message;
  dom.toast.hidden = false;
  if (toastTimer) window.clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => {
    dom.toast.hidden = true;
    toastTimer = null;
  }, 2600);
}

async function copyText(text) {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
    } else {
      const area = el("textarea", { class: "visually-hidden" });
      area.value = text;
      document.body.append(area);
      area.select();
      document.execCommand("copy");
      area.remove();
    }
    showToast("Copiado al portapapeles.");
  } catch {
    showToast("No se pudo copiar. Copialo manualmente.");
  }
}

function setLoading(isLoading) {
  state.loading = isLoading;
  dom.submitButton.disabled = isLoading;
  dom.submitSpinner.hidden = !isLoading;
  dom.submitLabel.textContent = isLoading ? "Analizando…" : "Analizar carga";
  dom.form.setAttribute("aria-busy", isLoading ? "true" : "false");
}

function errorMessageFromPayload(payload, fallback) {
  if (!payload) return fallback;
  if (typeof payload.detail === "string" && payload.detail.trim()) {
    return payload.detail.trim();
  }
  if (Array.isArray(payload.detail)) {
    const parts = payload.detail
      .map((item) => (item && typeof item.msg === "string" ? item.msg : null))
      .filter(Boolean);
    if (parts.length) return parts.join(" · ");
  }
  if (typeof payload.message === "string" && payload.message.trim()) {
    return payload.message.trim();
  }
  return fallback;
}

function truncate(text, max = 500) {
  return text.length > max ? `${text.slice(0, max)}…` : text;
}

function currentLocation() {
  if (state.gps) {
    return { lat: state.gps.lat, lon: state.gps.lon };
  }
  const text = dom.locationInput.value.trim();
  return text ? { text } : null;
}

function revealResults() {
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  dom.results.scrollIntoView({ behavior: reduced ? "auto" : "smooth", block: "start" });
  dom.results.focus({ preventScroll: true });
}

async function submitAnalysis(event) {
  event.preventDefault();
  if (state.loading) return;
  clearFormError();

  if (!state.imageDataUrl) {
    showFormError("Subí una captura de la oferta para continuar.", dom.dropzone);
    return;
  }
  const location = currentLocation();
  if (!location) {
    showFormError("Usá tu ubicación GPS o escribí ciudad y estado.", dom.locationInput);
    return;
  }

  setLoading(true);
  renderLoading();
  revealResults();

  try {
    const response = await fetch("/analyze", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        images_base64: [state.imageDataUrl],
        location,
      }),
    });

    if (response.status === 401) {
      window.location.assign("/login?error=session");
      return;
    }

    const contentType = response.headers.get("content-type") || "";
    let payload = null;
    if (contentType.includes("application/json")) {
      try {
        payload = await response.json();
      } catch {
        payload = null;
      }
    }

    if (!response.ok) {
      const message = errorMessageFromPayload(
        payload,
        `El servidor respondió con estado ${response.status}.`,
      );
      showResultsError(truncate(message));
      dom.resultsStatus.textContent = "El análisis falló.";
      return;
    }

    if (!payload || typeof payload !== "object") {
      showResultsError("La respuesta del servidor no tiene el formato esperado.");
      return;
    }

    renderResults(payload);
    dom.resultsStatus.textContent = "Análisis listo.";
    revealResults();
    showToast("Análisis listo.");
  } catch {
    showResultsError(
      "No se pudo conectar con el servidor. Revisá tu conexión y volvé a intentar.",
    );
    dom.resultsStatus.textContent = "El análisis falló.";
  } finally {
    setLoading(false);
  }
}

function resetAll() {
  clearImage();
  clearFormError();
  dom.results.replaceChildren();
  dom.results.hidden = true;
  dom.emptyState.hidden = false;
  dom.resultsStatus.textContent = "";
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  dom.dropzone.scrollIntoView({ behavior: reduced ? "auto" : "smooth", block: "center" });
  dom.dropzone.focus({ preventScroll: true });
}

function bindEvents() {
  dom.form.addEventListener("submit", submitAnalysis);

  dom.dropzone.addEventListener("click", (event) => {
    if (event.target.closest("#remove-image")) return;
    dom.imageInput.click();
  });

  dom.dropzone.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" && event.key !== " ") return;
    event.preventDefault();
    dom.imageInput.click();
  });

  dom.imageInput.addEventListener("change", () => {
    acceptFile(dom.imageInput.files?.[0]);
    dom.imageInput.value = "";
  });

  dom.removeImage.addEventListener("click", (event) => {
    event.stopPropagation();
    clearImage();
    dom.dropzone.focus();
  });

  for (const eventName of ["dragenter", "dragover"]) {
    dom.dropzone.addEventListener(eventName, (event) => {
      event.preventDefault();
      dom.dropzone.classList.add("is-dragging");
    });
  }
  for (const eventName of ["dragleave", "dragend"]) {
    dom.dropzone.addEventListener(eventName, () => {
      dom.dropzone.classList.remove("is-dragging");
    });
  }
  dom.dropzone.addEventListener("drop", (event) => {
    event.preventDefault();
    dom.dropzone.classList.remove("is-dragging");
    acceptFile(event.dataTransfer?.files?.[0]);
  });

  // Dropping a file outside the dropzone must not navigate away from the page.
  window.addEventListener("dragover", (event) => event.preventDefault());
  window.addEventListener("drop", (event) => event.preventDefault());

  document.addEventListener("paste", (event) => {
    const items = event.clipboardData?.items;
    if (!items) return;
    for (const item of items) {
      if (item.kind === "file" && item.type.startsWith("image/")) {
        const file = item.getAsFile();
        if (file) {
          event.preventDefault();
          acceptFile(file);
        }
        return;
      }
    }
  });

  dom.locationInput.addEventListener("input", () => {
    clearFormError();
    if (!state.gps) {
      const text = dom.locationInput.value.trim();
      setLocationStatus(text ? `Ubicación manual: ${text}` : "Sin ubicación.");
    }
  });

  dom.geolocateButton.addEventListener("click", requestLocation);
  dom.clearLocation.addEventListener("click", () => {
    clearGps();
    dom.locationInput.focus();
  });
}

function init() {
  setLocationStatus("Sin ubicación.");
  bindEvents();
}

init();

